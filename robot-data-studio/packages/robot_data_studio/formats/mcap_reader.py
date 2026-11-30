"""ROS2 MCAP 读取。

一文件一集(目录形态则逐个文件成为一集), 但 ROS2 bag 是按**消息**记录的: state 与
action 各自有自己的发布频率, 往往不等长也不同步。下游(质量评分/可视化/导出)一律按
「第 i 帧」对齐, 所以这里先把两路话题重采样到统一 fps 网格, 再吐 EpisodeFrame ——
下游代码零改动。

刻意不解码图像话题: 一段 60 秒的四路相机 bag 解出来是几十 GB, 而 RDS 要的是数值轨迹。
图像只登记成 metadata, video_keys 留空 —— 元数据完整性检查会如实报「没有相机」,
而不是假装有。
"""

from __future__ import annotations

import bisect
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from robot_data_studio.formats.hdf5 import _as_float_list
from robot_data_studio.formats.mapped_hdf5 import _natural_key
from robot_data_studio.lerobot.models import DatasetMetadata, EpisodeFrame, EpisodeSummary

try:
    from mcap.exceptions import McapError
    from mcap.reader import make_reader
    from mcap_ros2.decoder import DecoderFactory

    MCAP_AVAILABLE = True
except ImportError:  # 已在 pyproject 里声明依赖; 这里只保证装不上时整站起得来
    MCAP_AVAILABLE = False

MAGIC = b"\x89MCAP0\r\n"
FIELDMAP_FILENAME = "mcap_fieldmap.json"

DEFAULT_FPS = 30.0
MIN_FPS = 1.0
MAX_FPS = 240.0
# 一个 200k 帧的 episode 已经是 1 小时以上的 50Hz 数据; 再往上多半是 fps 估歪了,
# 与其拼出几十 GB 的帧列表, 不如按上限截断。
DEFAULT_MAX_FRAMES = 200_000

_READ_ERRORS: tuple[type[BaseException], ...] = (
    (OSError, ValueError, McapError) if MCAP_AVAILABLE else (OSError, ValueError)
)


class NotMcapProfile(ValueError):
    pass


def _short_schema_name(schema_name: str) -> str:
    """``sensor_msgs/msg/JointState`` 与 ``sensor_msgs/JointState`` 都归到 ``JointState``。"""
    return schema_name.rsplit("/", 1)[-1]


def _joint_state_vector(message: Any) -> list[float]:
    # position 优先, 其次是 velocity/effort —— 三者取第一个非空的, 而不是拼在一起,
    # 否则同一条话题在不同录包里会得出不同维度。
    for attribute in ("position", "velocity", "effort"):
        values = _as_float_list(getattr(message, attribute, None) or [])
        if values:
            return values
    return []


def _joint_trajectory_vector(message: Any) -> list[float]:
    points = getattr(message, "points", None) or []
    if not points:
        return []
    # 一条消息是一整段轨迹, 马上要执行的是首个路点 —— 取终点等于把未来也当成当前指令。
    return _as_float_list(getattr(points[0], "positions", None) or [])


def _twist_vector(message: Any) -> list[float]:
    linear = getattr(message, "linear", None)
    angular = getattr(message, "angular", None)
    if linear is None or angular is None:
        return []
    return _as_float_list(
        [linear.x, linear.y, linear.z, angular.x, angular.y, angular.z]
    )


def _float_multi_array_vector(message: Any) -> list[float]:
    return _as_float_list(getattr(message, "data", None) or [])


# 键是 schema 短名。只收这一组「本身就是定长向量」的消息类型: 别的类型要么需要专门的
# 语义解读(轨迹、位姿), 要么根本没有动作含义, 硬套只会产出垃圾帧。
_VECTOR_EXTRACTORS: dict[str, Any] = {
    "JointState": _joint_state_vector,
    "JointTrajectory": _joint_trajectory_vector,
    "Twist": _twist_vector,
    "Float64MultiArray": _float_multi_array_vector,
    "Float32MultiArray": _float_multi_array_vector,
}

_IMAGE_SCHEMAS = {"Image", "CompressedImage"}

_STATE_TOPIC_HINTS = re.compile(r"joint_state|/state|observation|proprio|feedback", re.I)
_ACTION_TOPIC_HINTS = re.compile(r"cmd|command|action|target|traj|jog|setpoint", re.I)


def fieldmap_path(root: str | Path) -> Path:
    """目录数据集 -> <root>/mcap_fieldmap.json;单文件数据集 -> <root>.mcap_fieldmap.json。"""
    path = Path(root).expanduser()
    if path.is_dir():
        return path / FIELDMAP_FILENAME
    return path.with_name(f"{path.name}.{FIELDMAP_FILENAME}")


class McapFieldMapping(BaseModel):
    """MCAP 的字段映射, 以 sidecar 存放, 绝不改动原始录包。

    全是可选项: 话题能按名字自动识别, fps 能从消息数/时长反推。只有当录包里的命名
    太不常规、或需要固定一个和录制频率不同的采样率时才需要写这份 sidecar。
    """

    version: int = 1
    episode_glob: str = "**/*.mcap"
    state_topic: str | None = None
    action_topic: str | None = None
    timestamp_source: Literal["log_time", "publish_time"] = "log_time"
    fps: float | None = Field(default=None, gt=0)
    robot_type: str = "unknown"
    max_frames: int = Field(default=DEFAULT_MAX_FRAMES, gt=0)


def load_field_mapping(root: str | Path) -> McapFieldMapping | None:
    path = fieldmap_path(root)
    if not path.is_file():
        return None
    try:
        return McapFieldMapping.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def save_field_mapping(root: str | Path, mapping: McapFieldMapping) -> Path:
    path = fieldmap_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(mapping.model_dump_json(indent=2), encoding="utf-8")
    return path


def _has_magic(path: Path) -> bool:
    try:
        with path.open("rb") as stream:
            return stream.read(len(MAGIC)) == MAGIC
    except OSError:
        return False


def _episode_files(root: Path, mapping: McapFieldMapping | None) -> list[Path]:
    if root.is_file():
        return [root]
    pattern = (mapping.episode_glob if mapping else None) or "**/*.mcap"
    seen: dict[Path, None] = {}
    for part in pattern.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            for path in root.glob(part):
                if path.is_file():
                    seen[path] = None
        except OSError:
            continue
    return sorted(seen, key=lambda path: _natural_key(str(path.relative_to(root))))


@dataclass
class _ChannelInfo:
    channel_id: int
    topic: str
    schema_name: str


@dataclass
class _FileStats:
    """只从 summary 段读出来的元信息, 不解压任何 chunk。"""

    channels: list[_ChannelInfo] = field(default_factory=list)
    counts: dict[int, int] = field(default_factory=dict)
    start_ns: int = 0
    end_ns: int = 0

    @property
    def span_seconds(self) -> float:
        return max(0.0, (self.end_ns - self.start_ns) / 1e9)


def _frame_count(span_seconds: float, fps: float, max_frames: int) -> int:
    if span_seconds <= 0:
        return 1
    return max(1, min(math.floor(span_seconds * fps) + 1, max_frames))


def _hold(times: list[int], values: list[list[float]], at: float) -> list[float]:
    """取 ``at`` 时刻正在生效的那一条。

    保持(而非插值)更贴近机器人实际行为: 两条指令之间机器人执行的确实是前一条。
    """
    position = bisect.bisect_right(times, at) - 1
    return values[position if position >= 0 else 0]


class McapDatasetAdapter:
    format_id = "mcap_ros2"

    def __init__(self, root: str | Path, mapping: McapFieldMapping | None = None) -> None:
        if not MCAP_AVAILABLE:
            raise NotMcapProfile("mcap / mcap-ros2-support is not installed")
        self.root = Path(root).expanduser().resolve()
        self.mapping = mapping if mapping is not None else load_field_mapping(self.root)
        self._stats_cache: dict[Path, _FileStats | None] = {}
        files = self._episode_files()
        if not files:
            raise NotMcapProfile(f"No .mcap files found under {self.root}")
        # 先验一次首个文件: 否则坏录包会一路静默走到「0 帧数据集」。
        stats = self._stats(files[0])
        if stats is None:
            raise NotMcapProfile(f"Not a readable MCAP file: {files[0]}")
        self._resolve_topics(stats, files[0])

    @classmethod
    def probe(cls, root: str | Path) -> bool:
        """只看首文件的 magic。

        probe 会被扫描器对每个候选目录调用, 所以这里不读 summary —— 真正的话题校验
        留在 __init__, 由 registry 的异常兜底。
        """
        if not MCAP_AVAILABLE:
            return False
        path = Path(root).expanduser().resolve()
        files = _episode_files(path, load_field_mapping(path))
        return bool(files) and _has_magic(files[0])

    @property
    def _max_frames(self) -> int:
        return self.mapping.max_frames if self.mapping else DEFAULT_MAX_FRAMES

    def _episode_files(self) -> list[Path]:
        return _episode_files(self.root, self.mapping)

    def _stats(self, path: Path) -> _FileStats | None:
        if path in self._stats_cache:
            return self._stats_cache[path]
        stats: _FileStats | None = None
        try:
            if _has_magic(path):
                with path.open("rb") as stream:
                    summary = make_reader(stream).get_summary()
                if summary is not None and summary.statistics is not None:
                    statistics = summary.statistics
                    stats = _FileStats(
                        channels=[
                            _ChannelInfo(
                                channel_id=channel.id,
                                topic=channel.topic,
                                schema_name=(
                                    summary.schemas[channel.schema_id].name
                                    if channel.schema_id in summary.schemas
                                    else ""
                                ),
                            )
                            for channel in summary.channels.values()
                        ],
                        counts={int(k): int(v) for k, v in statistics.channel_message_counts.items()},
                        start_ns=int(statistics.message_start_time),
                        end_ns=int(statistics.message_end_time),
                    )
        except _READ_ERRORS:
            stats = None
        self._stats_cache[path] = stats
        return stats

    def _candidates(self, stats: _FileStats) -> list[_ChannelInfo]:
        return [
            channel
            for channel in stats.channels
            if _short_schema_name(channel.schema_name) in _VECTOR_EXTRACTORS
            and stats.counts.get(channel.channel_id, 0) > 0
        ]

    def _resolve_topics(self, stats: _FileStats, path: Path) -> tuple[_ChannelInfo, _ChannelInfo]:
        candidates = self._candidates(stats)
        if not candidates:
            raise NotMcapProfile(f"No joint/command topics found in {path}")
        mapping = self.mapping

        def resolve(
            configured: str | None,
            hints: re.Pattern[str],
            exclude: _ChannelInfo | None,
        ) -> _ChannelInfo | None:
            if configured:
                match = next((item for item in candidates if item.topic == configured), None)
                if match is None:
                    # 映射写错话题名时静默换一个是灾难: 用户会以为自己配的映射生效了。
                    available = ", ".join(sorted(item.topic for item in candidates))
                    raise NotMcapProfile(
                        f"Configured topic {configured!r} not found in {path}; available: {available}"
                    )
                return match
            by_name = next(
                (item for item in candidates if item is not exclude and hints.search(item.topic)),
                None,
            )
            return by_name or next((item for item in candidates if item is not exclude), None)

        state = resolve(mapping.state_topic if mapping else None, _STATE_TOPIC_HINTS, None)
        if state is None:
            raise NotMcapProfile(f"No state topic found in {path}")
        if mapping and mapping.action_topic:
            action = resolve(mapping.action_topic, _ACTION_TOPIC_HINTS, None)
        else:
            action = resolve(None, _ACTION_TOPIC_HINTS, state) or state
        assert action is not None
        return state, action

    def _resolve_fps(
        self, stats: _FileStats, state: _ChannelInfo, action: _ChannelInfo
    ) -> float:
        """sidecar 没写 fps 就从消息数/时长反推。

        直接默认 30 在 100Hz 的包上会把帧数砍掉三分之二, 还会让时间戳整体失真。
        """
        if self.mapping and self.mapping.fps:
            return float(self.mapping.fps)
        span = stats.span_seconds
        count = min(
            stats.counts.get(state.channel_id, 0),
            stats.counts.get(action.channel_id, 0),
        )
        if span > 0 and count > 1:
            # N 个采样点之间只有 N-1 个间隔, 用 N/span 会把频率系统性高估 —— 短录包里
            # 能差出百分之十几, 采样网格随之整体错位。
            estimate = (count - 1) / span
            if MIN_FPS <= estimate <= MAX_FPS:
                return round(estimate, 3)
        return DEFAULT_FPS

    def _read_series(
        self,
        reader: Any,
        channel: _ChannelInfo,
        episode_path: Path,
    ) -> tuple[list[int], list[list[float]]]:
        """返回 (纳秒时间戳, 向量)。

        时间戳一路保持整数纳秒: 先除以 1e9 再相减会因为浮点误差少算一格 —— 曾经因此让
        read_episode_frames 比 list_episodes 少一帧。
        """
        extract = _VECTOR_EXTRACTORS[_short_schema_name(channel.schema_name)]
        use_publish_time = bool(
            self.mapping and self.mapping.timestamp_source == "publish_time"
        )
        samples: list[tuple[int, list[float]]] = []
        try:
            for _schema, _channel, message, decoded in reader.iter_decoded_messages(
                topics=[channel.topic]
            ):
                vector = extract(decoded)
                if not vector:
                    continue
                stamp = message.publish_time if use_publish_time else message.log_time
                samples.append((stamp, vector))
        except Exception as error:
            # 声明的 schema 和实际载荷对不上时(自研消息、被别的工具转过的包), 解码器抛的是
            # struct.error 这类底层异常。原样放出去会变成 500, 而用户需要知道的是哪个话题
            # 读不动、为什么。
            raise NotMcapProfile(
                f"Failed to decode topic {channel.topic!r} in {episode_path}: "
                f"{type(error).__name__}: {error}"
            ) from error
        if not samples:
            raise NotMcapProfile(
                f"Topic {channel.topic!r} carries no decodable vectors in {episode_path}"
            )
        # publish_time 不一定单调, 而 _hold 依赖有序 —— 先排一次再交给调用方。
        samples.sort(key=lambda item: item[0])
        return [item[0] for item in samples], [item[1] for item in samples]

    def _episode_shape(self, path: Path) -> tuple[int, float]:
        """(帧数, fps)。读不出来就返回 (0, DEFAULT_FPS), 让调用方照常占位。"""
        stats = self._stats(path)
        if stats is None:
            return 0, DEFAULT_FPS
        try:
            state, action = self._resolve_topics(stats, path)
        except NotMcapProfile:
            return 0, DEFAULT_FPS
        fps = self._resolve_fps(stats, state, action)
        return _frame_count(stats.span_seconds, fps, self._max_frames), fps

    def metadata(self) -> DatasetMetadata:
        episodes = self.list_episodes()
        files = self._episode_files()
        fps = self._episode_shape(files[0])[1] if files else DEFAULT_FPS
        return DatasetMetadata(
            path=str(self.root),
            format=self.format_id,
            version="mcap",
            robot_type=(self.mapping.robot_type if self.mapping else None) or "unknown",
            total_episodes=len(episodes),
            total_frames=sum(episode.length for episode in episodes),
            fps=fps,
            # 不解码图像, 所以没有 mp4 可供下游取样 —— 留空是如实的, 不是缺省。
            video_keys=[],
            scalar_keys=["observation.state", "action"],
            features=self._features(files[:1]),
        )

    def _features(self, files: list[Path]) -> dict[str, dict]:
        features: dict[str, dict] = {}
        images: list[str] = []
        if files:
            stats = self._stats(files[0])
            if stats is not None:
                try:
                    state, action = self._resolve_topics(stats, files[0])
                    features["observation.state"] = {
                        "dtype": "float32",
                        "topic": state.topic,
                        "schema": state.schema_name,
                    }
                    features["action"] = {
                        "dtype": "float32",
                        "topic": action.topic,
                        "schema": action.schema_name,
                    }
                except NotMcapProfile:
                    pass
                images = [
                    channel.topic
                    for channel in stats.channels
                    if _short_schema_name(channel.schema_name) in _IMAGE_SCHEMAS
                ]
        if images:
            # 只登记话题名, 不做 video_keys: bag 里的图像没有对应的 mp4, 下游解码会失败。
            features["mcap.images"] = {"dtype": "uint8", "topics": images}
        return features

    def list_episodes(self, limit: int | None = None) -> list[EpisodeSummary]:
        summaries: list[EpisodeSummary] = []
        for index, path in enumerate(self._episode_files()):
            length, fps = self._episode_shape(path)
            # 读不出来也要占一个位: 否则 list_episodes 的下标会和 _episode_files 错位。
            summaries.append(
                EpisodeSummary(
                    episode_index=index,
                    length=length,
                    duration_seconds=round(length / fps, 6),
                    tasks=[],
                    data_file=str(path),
                    video_files={},
                    video_start_seconds={},
                    video_end_seconds={},
                )
            )
        return summaries[:limit] if limit is not None else summaries

    def episode(self, episode_index: int) -> EpisodeSummary:
        episodes = self.list_episodes()
        if episode_index < 0 or episode_index >= len(episodes):
            raise KeyError(f"Episode {episode_index} not found")
        return episodes[episode_index]

    def read_episode_frames(self, episode_index: int) -> list[EpisodeFrame]:
        files = self._episode_files()
        if episode_index < 0 or episode_index >= len(files):
            raise KeyError(f"Episode {episode_index} not found")
        path = files[episode_index]
        stats = self._stats(path)
        if stats is None:
            raise NotMcapProfile(f"Not a readable MCAP file: {path}")
        state, action = self._resolve_topics(stats, path)
        fps = self._resolve_fps(stats, state, action)
        with path.open("rb") as stream:
            reader = make_reader(stream, decoder_factories=[DecoderFactory()])
            state_times, state_values = self._read_series(reader, state, path)
            if action.channel_id == state.channel_id:
                action_times, action_values = state_times, state_values
            else:
                action_times, action_values = self._read_series(reader, action, path)

        start_ns = max(state_times[0], action_times[0])
        end_ns = min(state_times[-1], action_times[-1])
        if end_ns <= start_ns:
            # 两路没有重叠区间(例如状态在动作之后才开录): 退回并集, 总比空集强。
            start_ns = min(state_times[0], action_times[0])
            end_ns = max(state_times[-1], action_times[-1])
        span_seconds = (end_ns - start_ns) / 1e9
        count = _frame_count(span_seconds, fps, self._max_frames)
        step_ns = 1e9 / fps
        return [
            EpisodeFrame(
                frame_index=index,
                # 相对本集起点, 而不是 log_time 的绝对 POSIX 时间 —— 全站其他 adapter 的
                # 时间戳都从 0 起, 而 1.7e9 量级的绝对秒数在界面上也没有意义。
                timestamp=round(index / fps, 6),
                observation_state=_hold(state_times, state_values, start_ns + index * step_ns),
                action=_hold(action_times, action_values, start_ns + index * step_ns),
            )
            for index in range(count)
        ]
