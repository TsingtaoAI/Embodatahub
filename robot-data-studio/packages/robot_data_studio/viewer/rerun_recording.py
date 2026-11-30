import hashlib
import logging
import os
import re
import shutil
import subprocess
from pathlib import Path

from robot_data_studio.lerobot.features import feature_dim_names
from robot_data_studio.lerobot.reader import LeRobotDatasetReader

logger = logging.getLogger(__name__)

# Rerun 的 web viewer 自带解码器为零(wasm 里 dav1d/rav1d 均为 0),解码全部外包给
# 浏览器的 WebCodecs。Firefox on Linux 没有可用的 AV1 解码器,AV1 视频会直接报
# "failed to decode";H.264/VP8/VP9 各浏览器都稳,放行。
BROWSER_PLAYABLE_CODECS = frozenset({"h264", "vp8", "vp9"})

_CODEC_CACHE: dict[tuple[str, int, int], str | None] = {}


def _probe_video_codec(path: Path) -> str | None:
    ffprobe = shutil.which("ffprobe")
    if ffprobe is None:
        return None
    completed = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=codec_name",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        return None
    return completed.stdout.strip().lower() or None


def _video_codec(path: Path) -> str | None:
    stat = path.stat()
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    if key not in _CODEC_CACHE:
        _CODEC_CACHE[key] = _probe_video_codec(path)
    return _CODEC_CACHE[key]


def _video_cache_dir(artifact_dir: Path) -> Path:
    override = os.environ.get("RDS_VIDEO_CACHE_DIR")
    if override:
        return Path(override)
    # 与 .rds-sign-secret 一样放在产物目录之外 —— 产物目录会被打包进备份
    return Path(artifact_dir).parent / ".rds-video-cache"


def browser_playable_video(
    path: Path,
    cache_dir: Path,
    *,
    start_seconds: float = 0.0,
    duration_seconds: float | None = None,
) -> tuple[Path, float]:
    """返回 (浏览器解得出的视频, 该视频起点在原卷里的时间偏移)。

    LeRobot v3 把整份数据集的多集拼在同一个 mp4 里, 整份嵌入 .rrd 会让**每一集**都背上
    整个文件(实测一集 3 秒的录像 37MB)。给了 duration_seconds 就顺带裁出本集那一段,
    裁完起点即集内 0、偏移返回 0.0, 体积差两个数量级。

    源编码不受支持(AV1)时转成 H.264,按源文件+mtime+区间缓存。
    任何一步失败都退回原文件并沿用原偏移, 不阻断录制。
    """
    trimming = duration_seconds is not None and duration_seconds > 0
    codec = _video_codec(path)
    if not trimming and (codec is None or codec in BROWSER_PLAYABLE_CODECS):
        return path, start_seconds
    offset_seconds = 0.0 if trimming else start_seconds

    stat = path.stat()
    key = f"{path}\n{stat.st_mtime_ns}\n{stat.st_size}"
    suffix = ""
    if trimming:
        key += f"\n{start_seconds:.6f}\n{duration_seconds:.6f}"
        suffix = "-cut"
    digest = hashlib.sha256(key.encode()).hexdigest()[:16]
    target = cache_dir / f"{path.stem}-{digest}{suffix}.mp4"
    if target.is_file() and target.stat().st_size > 0:
        return target, offset_seconds

    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        logger.warning("缺少 ffmpeg,无法把 %s(%s)转码,浏览器可能解不出视频", path, codec)
        return path, start_seconds

    cache_dir.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f"{target.name}.{os.getpid()}.part")
    command = [ffmpeg, "-y", "-v", "error"]
    if trimming and start_seconds > 0:
        # 输入侧 -ss: 只解到需要的偏移, 不用先把前面的集解一遍
        command.extend(["-ss", f"{start_seconds:.6f}"])
    command.extend(["-i", str(path)])
    if trimming:
        # 钉住片段长度, 否则会一路解到文件末尾
        command.extend(["-t", f"{duration_seconds:.6f}"])
    command.extend(
        [
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            "-an",
            # 临时文件以 .part 结尾,ffmpeg 猜不出容器,显式指定
            "-f",
            "mp4",
            str(temporary),
        ]
    )
    completed = subprocess.run(command, capture_output=True, text=True, check=False)
    if completed.returncode != 0 or not temporary.is_file():
        temporary.unlink(missing_ok=True)
        logger.warning(
            "把 %s(%s)转成 H.264 失败,退回原视频: %s",
            path,
            codec,
            completed.stderr.strip(),
        )
        return path, start_seconds
    temporary.replace(target)
    return target, offset_seconds


def _camera_name(video_key: str) -> str:
    name = video_key.rsplit(".", 1)[-1] or video_key
    return re.sub(r"[^A-Za-z0-9_]+", "_", name).strip("_") or "video"


def _series_names(features: dict, key: str, dimension: int | None) -> list[str]:
    """名字数量对不上维度就整条丢弃,宁可退回 `[i]` 下标,
    也别把名字错位贴到别的曲线上。"""
    names = feature_dim_names(features, key)
    if dimension is None or len(names) != dimension:
        return []
    return names


def _series_colors(count: int) -> list[tuple[int, int, int]]:
    """前半暖色、后半冷色,先把左右臂分开;组内再错开色相和明度。

    Rerun 默认配色区分 16 条线够用,但分不出"这是哪只手臂" —— 冷暖分组才是这里的目的。
    回报的颜色数量必须和维度数一致。
    """
    import colorsys

    split = (count + 1) // 2
    colors = []
    for index in range(count):
        left = index < split
        rank = index if left else index - split
        span = max(1, (split if left else count - split) - 1)
        if left:
            hue = (5 + 55 * rank / span) / 360  # 红 → 橙 → 黄
        else:
            hue = (175 + 95 * rank / span) / 360  # 青 → 蓝 → 紫
        saturation = (0.95 if left else 0.85) if rank % 2 == 0 else 0.65
        value = 0.95 if rank % 2 == 0 else 0.7
        red, green, blue = colorsys.hsv_to_rgb(hue, saturation, value)
        colors.append((round(red * 255), round(green * 255), round(blue * 255)))
    return colors


def _episode_annotation_markdown(episode: object) -> str:
    tasks = list(getattr(episode, "tasks", []) or [])
    subtasks = list(getattr(episode, "subtasks", []) or [])
    lines = ["# Episode task"]
    if tasks:
        lines.extend(f"- {task}" for task in tasks)
    else:
        lines.append("- No task description provided.")
    if subtasks:
        lines.extend(["", "## Subtasks", "| Time | Skill | Prompt |", "| --- | --- | --- |"])
        for subtask in subtasks:
            start = float(getattr(subtask, "start_seconds", 0.0))
            end = float(getattr(subtask, "end_seconds", start))
            skill = getattr(subtask, "skill", None) or ""
            prompt = str(getattr(subtask, "prompt", "")).replace("|", "\\|")
            lines.append(f"| {start:.2f}s - {end:.2f}s | {skill} | {prompt} |")
    return "\n".join(lines)


def _log_episode_annotations(recording: object, rr: object, episode: object) -> bool:
    tasks = list(getattr(episode, "tasks", []) or [])
    subtasks = list(getattr(episode, "subtasks", []) or [])
    if not tasks and not subtasks:
        return False
    recording.log(
        "annotations/task",
        rr.TextDocument(
            _episode_annotation_markdown(episode),
            media_type=rr.MediaType.MARKDOWN,
        ),
        static=True,
    )
    level = getattr(getattr(rr, "TextLogLevel", object()), "INFO", None)
    for subtask in subtasks:
        start = float(getattr(subtask, "start_seconds", 0.0))
        end = float(getattr(subtask, "end_seconds", start))
        skill = getattr(subtask, "skill", None)
        prompt = str(getattr(subtask, "prompt", "")).strip()
        label = f"{skill}: {prompt}" if skill else prompt
        recording.set_time("episode_time", duration=start)
        recording.log("annotations/subtask_log", rr.TextLog(label, level=level))
        recording.log("annotations/subtask_state", rr.StateChange(state=label))
        recording.set_time("episode_time", duration=end)
        recording.log("annotations/subtask_state", rr.StateChange(state=None))
    return True


def _log_series_names(recording: object, rr: object, frames: list, features: dict) -> None:
    """把维度名和左右臂配色挂到曲线图例上。

    数组形式的 Scalars 在 Rerun 里按实例下标命名(action[0] .. action[15]),光看数字
    认不出是哪个关节。features 里的名字用 SeriesLines 覆盖图例文字:它和曲线记在同一个
    实体上,静态数据,不影响时间轴。
    """
    if not frames:
        return
    for entity_path, key, dimension in (
        ("observation/state", "observation.state", len(frames[0].observation_state)),
        ("action", "action", len(frames[0].action)),
    ):
        names = _series_names(features, key, dimension)
        if names:
            recording.log(
                entity_path,
                rr.SeriesLines(names=names, colors=_series_colors(len(names))),
                static=True,
            )


def create_episode_recording(
    reader: LeRobotDatasetReader,
    episode_index: int,
    output_path: Path,
) -> Path:
    import rerun as rr
    import rerun.blueprint as rrb

    episode = reader.episode(episode_index)
    frames = reader.read_episode_frames(episode_index)
    recording = rr.RecordingStream("robot_data_studio")
    recording.set_time("episode_time", duration=0.0)
    has_task_document = _log_episode_annotations(recording, rr, episode)
    has_subtasks = bool(getattr(episode, "subtasks", []) or [])
    _log_series_names(recording, rr, frames, reader.metadata().features)
    for frame in frames:
        recording.set_time("episode_time", duration=frame.timestamp)
        recording.log("observation/state", rr.Scalars(frame.observation_state))
        recording.log("action", rr.Scalars(frame.action))
    video_keys = reader.metadata().video_keys
    if video_keys:
        video_views = []
        episode_timestamps = [frame.timestamp for frame in frames]
        video_cache_dir = _video_cache_dir(output_path.parent)
        for video_key in video_keys:
            camera_name = _camera_name(video_key)
            entity_path = f"observation/videos/{camera_name}"
            video_path = reader.video_path(episode_index, video_key)
            if not video_path.is_file():
                continue
            start_seconds = float(episode.video_start_seconds.get(video_key, 0.0))
            end_seconds = float(episode.video_end_seconds.get(video_key, start_seconds))
            playable_path, offset_seconds = browser_playable_video(
                video_path,
                video_cache_dir,
                start_seconds=start_seconds,
                duration_seconds=max(0.0, end_seconds - start_seconds),
            )
            try:
                video_asset = rr.AssetVideo(path=playable_path)
            except FileNotFoundError:
                continue
            recording.log(entity_path, video_asset, static=True)
            # 片段起点就是本集开头,偏移是 0,帧时间戳直接用集内时间;只有退回整份文件
            # (没裁成)时才要加本集在卷内的起始偏移。episode_time 一律用集内时间,和曲线同域。
            offset_ns = int(round(offset_seconds * 1_000_000_000))
            video_timestamps_ns = [
                offset_ns + int(round(timestamp * 1_000_000_000))
                for timestamp in episode_timestamps
            ]
            recording.send_columns(
                entity_path,
                indexes=[rr.TimeColumn("episode_time", duration=episode_timestamps)],
                columns=rr.VideoFrameReference.columns_nanos(video_timestamps_ns),
            )
            video_views.append(
                rrb.Spatial2DView(origin=f"/{entity_path}", name=camera_name),
            )
        annotation_views = []
        if has_task_document:
            annotation_views.append(rrb.TextDocumentView(origin="/annotations/task", name="Task"))
        if has_subtasks:
            annotation_views.append(
                rrb.StateTimelineView(origin="/annotations/subtask_state", name="Subtasks")
            )
            annotation_views.append(
                rrb.TextLogView(origin="/annotations/subtask_log", name="Subtask prompts")
            )
        # 每条曲线有 16 条 series, 图例竖排要 ~400px 才放得全。与注释区等分的话每格只有
        # stage/5 (实测约 106px), 图例只露 4~5 条 —— 所以两条曲线并排成独立一行吃满该行
        # 高度, 注释区让到 1/8。
        plot_views = rrb.Horizontal(
            contents=[
                rrb.TimeSeriesView(origin="/action", name="Action"),
                rrb.TimeSeriesView(origin="/observation/state", name="Observation state"),
            ]
        )
        recording.send_blueprint(
            rrb.Blueprint(
                rrb.Horizontal(
                    contents=[
                        rrb.Grid(
                            contents=video_views,
                            grid_columns=2,
                            name="Observation videos",
                        ),
                        rrb.Vertical(
                            contents=[*annotation_views, plot_views],
                            row_shares=[*([1.0] * len(annotation_views)), 7.0],
                        ),
                    ]
                ),
                collapse_panels=False,
            )
        )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    # .part + 原子 replace: 上一次下载还在传的时候重录同一集, 就地重写会让在途响应发出的
    # 字节数超过它自己声明的 Content-Length, uvicorn 抛 RuntimeError 直接掐断连接 ——
    # 实测前端就是这样拿到半截 .rrd 的(Rerun 一直转圈 / Failed to fetch)。
    # replace 换的是 inode, 旧连接继续把旧文件读完, 两边互不干扰。
    temporary = output_path.with_name(f"{output_path.name}.{os.getpid()}.part.rrd")
    try:
        recording.save(temporary)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    temporary.replace(output_path)
    return output_path
