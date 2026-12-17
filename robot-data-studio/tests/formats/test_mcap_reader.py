import io
from collections.abc import Callable
from pathlib import Path

import pytest
from robot_data_studio.formats.mcap_reader import (
    McapDatasetAdapter,
    McapFieldMapping,
    load_field_mapping,
    save_field_mapping,
)
from robot_data_studio.formats.registry import FormatRegistry

pytest.importorskip("mcap")
pytest.importorskip("mcap_ros2")

from mcap.reader import make_reader
from mcap.well_known import MessageEncoding, SchemaEncoding
from mcap.writer import Writer
from mcap_ros2._cdr import CdrWriter
from mcap_ros2.decoder import DecoderFactory

JOINT_STATE_DEF = """std_msgs/Header header
string[] name
float64[] position
float64[] velocity
float64[] effort

================================================================================
MSG: std_msgs/Header
builtin_interfaces/Time stamp
string frame_id

================================================================================
MSG: builtin_interfaces/Time
int32 sec
uint32 nanosec
"""

TWIST_DEF = """geometry_msgs/Vector3 linear
geometry_msgs/Vector3 angular

================================================================================
MSG: geometry_msgs/Vector3
float64 x
float64 y
float64 z
"""


def _joint_state(positions: list[float]) -> bytes:
    out = io.BytesIO()
    writer = CdrWriter(out)
    writer.write_int32(0)
    writer.write_uint32(0)
    writer.write_string("base")
    writer.write_uint32(2)
    writer.write_string_array(["j1", "j2"])
    writer.write_uint32(len(positions))
    writer.write_float64_array(positions)
    writer.write_uint32(0)
    writer.write_uint32(0)
    return out.getvalue()


def _twist(x: float, y: float) -> bytes:
    out = io.BytesIO()
    writer = CdrWriter(out)
    for value in (x, y, 0.0):
        writer.write_float64(value)
    for _ in range(3):
        writer.write_float64(0.0)
    return out.getvalue()


def write_bag(
    path: Path,
    *,
    frames: int = 10,
    period_ns: int = 100_000_000,
    joint_topic: str = "/joint_states",
    action_topic: str | None = None,
    action_schema: str = "sensor_msgs/msg/JointState",
    action_payload: Callable[[int], bytes] | None = None,
    action_frames: int | None = None,
    action_period_ns: int | None = None,
    extra_topic: str | None = None,
    extra_timestamps: list[int] | None = None,
    start_ns: int = 1_000_000_000,
) -> Path:
    """按给定周期写一段 ros2 profile 的 mcap。

    每个消息的 CDR 载荷由 CdrWriter 生成 —— 注意序列(定长数组以外的字段)必须自己
    先写 4 字节长度前缀, mcap_ros2 的 writer 辅助函数只负责元素本身。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    buffer = io.BytesIO()
    writer = Writer(buffer)
    writer.start(profile="ros2", library="rds-tests")
    state_schema = writer.register_schema(
        name="sensor_msgs/msg/JointState",
        encoding=SchemaEncoding.ROS2,
        data=JOINT_STATE_DEF.encode(),
    )
    state_channel = writer.register_channel(
        topic=joint_topic, message_encoding=MessageEncoding.CDR, schema_id=state_schema
    )
    action_channel = None
    is_twist = action_schema.endswith("Twist")
    if action_topic:
        schema_id = state_schema
        if is_twist:
            schema_id = writer.register_schema(
                name=action_schema, encoding=SchemaEncoding.ROS2, data=TWIST_DEF.encode()
            )
        action_channel = writer.register_channel(
            topic=action_topic, message_encoding=MessageEncoding.CDR, schema_id=schema_id
        )
    entries: list[tuple[int, int, int, bytes, int]] = []
    for index in range(frames):
        stamp = start_ns + index * period_ns
        entries.append(
            (stamp, 0, state_channel, _joint_state([float(index), float(index) * 2]), index)
        )
    if action_channel is not None:
        action_total = frames if action_frames is None else action_frames
        action_period = period_ns if action_period_ns is None else action_period_ns
        for index in range(action_total):
            stamp = start_ns + index * action_period
            # 载荷要和话题声明的 schema 对得上; 对不上是坏包, 由测试显式构造。
            if action_payload is not None:
                data = action_payload(index)
            elif is_twist:
                data = _twist(float(index), -float(index))
            else:
                data = _joint_state([float(index), -float(index)])
            entries.append((stamp, 1, action_channel, data, index))
    if extra_topic and extra_timestamps:
        extra_schema = writer.register_schema(
            name="std_msgs/msg/String",
            encoding=SchemaEncoding.ROS2,
            data=b"string data\n",
        )
        extra_channel = writer.register_channel(
            topic=extra_topic, message_encoding=MessageEncoding.CDR, schema_id=extra_schema
        )
        for index, stamp in enumerate(extra_timestamps):
            entries.append((stamp, 2, extra_channel, b"\x00\x01\x00\x00\x00", index))
    entries.sort(key=lambda item: item[0])
    for stamp, _order, channel_id, data, index in entries:
        writer.add_message(
            channel_id=channel_id,
            log_time=stamp,
            publish_time=stamp,
            data=data,
            sequence=index,
        )
    writer.finish()
    path.write_bytes(buffer.getvalue())
    return path


def read_topics(path: Path) -> list[str]:
    with path.open("rb") as stream:
        reader = make_reader(stream, decoder_factories=[DecoderFactory()])
        return sorted(channel.topic for channel in reader.get_summary().channels.values())


def test_single_bag_reads_as_one_episode_with_resampled_frames(tmp_path: Path):
    bag = write_bag(tmp_path / "run_0.mcap", frames=10, period_ns=100_000_000)
    adapter = McapDatasetAdapter(bag)

    # 10 条消息之间是 9 个 0.1s 间隔 -> 10Hz。不写 sidecar 也要把 fps 反推出来。
    assert adapter.metadata().fps == 10.0
    episodes = adapter.list_episodes()
    assert len(episodes) == 1
    assert episodes[0].length == 10

    frames = adapter.read_episode_frames(0)
    assert len(frames) == 10
    assert frames[0].timestamp == 0.0
    assert frames[0].observation_state == [0.0, 0.0]
    assert frames[3].observation_state == [3.0, 6.0]
    # 单话题 bag: 动作只能退回同一路, 否则会是空列表。
    assert frames[3].action == [3.0, 6.0]


def test_state_and_action_topics_are_matched_by_name(tmp_path: Path):
    bag = write_bag(
        tmp_path / "run_0.mcap",
        frames=6,
        action_topic="/arm_controller/command",
        action_schema="geometry_msgs/msg/Twist",
    )
    frames = McapDatasetAdapter(bag).read_episode_frames(0)

    assert frames[2].observation_state == [2.0, 4.0]
    # Twist 展开成 6 维, 且来自命令话题而不是状态话题。
    assert frames[2].action[:2] == [2.0, -2.0]
    assert len(frames[2].action) == 6


def test_directory_of_bags_yields_one_episode_per_file(tmp_path: Path):
    write_bag(tmp_path / "b.mcap", frames=4)
    write_bag(tmp_path / "a.mcap", frames=7)

    adapter = McapDatasetAdapter(tmp_path)

    # 自然序: a 在 b 前, 否则下标和文件名对不上。
    episodes = adapter.list_episodes()
    assert [Path(item.data_file).name for item in episodes] == ["a.mcap", "b.mcap"]
    assert [item.length for item in episodes] == [7, 4]
    assert adapter.metadata().total_episodes == 2
    assert adapter.metadata().total_frames == 11


def test_images_are_registered_without_becoming_video_keys(tmp_path: Path):
    """bag 里的图像没有对应的 mp4, 下游拿 video_keys 去解码必然失败。"""
    bag = write_bag(tmp_path / "run_0.mcap", frames=3)
    metadata = McapDatasetAdapter(bag).metadata()

    assert metadata.video_keys == []
    assert metadata.features["observation.state"]["topic"] == "/joint_states"


def test_sidecar_overrides_topics_and_pins_fps(tmp_path: Path):
    bag = write_bag(
        tmp_path / "run_0.mcap",
        frames=5,
        period_ns=50_000_000,
        joint_topic="/weird/telemetry",
        action_topic="/weird/command",
    )
    mapping = McapFieldMapping(
        state_topic="/weird/telemetry", action_topic="/weird/command", fps=20.0, robot_type="lite6"
    )
    save_field_mapping(bag, mapping)

    adapter = McapDatasetAdapter(bag)

    assert load_field_mapping(bag) == mapping
    assert adapter.metadata().fps == 20.0
    assert adapter.metadata().robot_type == "lite6"
    # 0.2s 跨度按 20Hz 排 -> 5 帧, 而不是探测到的 20Hz*... 之类。
    assert len(adapter.read_episode_frames(0)) == 5


def test_a_sidecar_pointing_at_a_missing_topic_fails_loudly(tmp_path: Path):
    """映射写错话题名却静默换一个, 用户会以为自己配的映射生效了。"""
    bag = write_bag(tmp_path / "run_0.mcap", frames=3)
    save_field_mapping(bag, McapFieldMapping(state_topic="/typo/state"))

    with pytest.raises(ValueError, match="typo/state"):
        McapDatasetAdapter(bag)


def test_a_payload_that_contradicts_its_schema_reads_as_a_topic_error(tmp_path: Path):
    """自研话题/被转过手的包常有这种错配, 解码器抛的是 struct.error —— 不能让它变成 500。"""
    bag = write_bag(
        tmp_path / "run_0.mcap",
        frames=3,
        action_topic="/arm/command",
        action_payload=lambda index: _twist(float(index), 0.0),
    )
    adapter = McapDatasetAdapter(bag)

    with pytest.raises(ValueError, match="/arm/command"):
        adapter.read_episode_frames(0)


def test_non_mcap_files_are_not_claimed(tmp_path: Path):
    other = tmp_path / "notes.mcap"
    other.write_text("definitely not a bag", encoding="utf-8")

    assert McapDatasetAdapter.probe(other) is False
    registry = FormatRegistry.default()
    assert registry.probe_dataset(str(other)) is None


def test_registry_opens_a_bag_by_path_and_by_hint(tmp_path: Path):
    bag = write_bag(tmp_path / "run_0.mcap", frames=4)
    registry = FormatRegistry.default()

    assert registry.probe_dataset(str(bag)) == "mcap_ros2"
    assert registry.open_dataset(str(bag)).metadata().format == "mcap_ros2"
    assert registry.open_dataset(str(bag), "mcap").metadata().total_episodes == 1
    # 反向写出一个 bag 需要话题 schema, 不在「导出训练格式」的范围内。
    assert next(
        info for info in registry.list_formats() if info.id == "mcap_ros2"
    ).can_export is False


def test_extra_longer_topic_does_not_change_episode_timeline(tmp_path: Path):
    bag = write_bag(
        tmp_path / "with_extra.mcap",
        frames=10,
        period_ns=100_000_000,
        extra_topic="/camera/info",
        extra_timestamps=[1_000_000_000 + index * 100_000_000 for index in range(16)],
    )
    adapter = McapDatasetAdapter(bag)

    metadata = adapter.metadata()
    assert metadata.fps == 10.0
    assert metadata.total_frames == 10
    episode = adapter.list_episodes()[0]
    assert episode.length == 10
    frames = adapter.read_episode_frames(0)
    assert len(frames) == 10
    assert frames[-1].observation_state == [9.0, 18.0]


def test_state_and_action_spans_use_overlap_without_extra_frames(tmp_path: Path):
    bag = write_bag(
        tmp_path / "action_short.mcap",
        frames=10,
        action_topic="/arm/controller/command",
        action_schema="geometry_msgs/msg/Twist",
        action_frames=5,
    )
    adapter = McapDatasetAdapter(bag)

    metadata = adapter.metadata()
    assert metadata.fps == 10.0
    assert metadata.total_frames == 5
    assert adapter.list_episodes()[0].length == 5
    frames = adapter.read_episode_frames(0)
    assert len(frames) == 5
    assert frames[-1].timestamp == 0.4
    assert frames[-1].action[0] == 4.0
