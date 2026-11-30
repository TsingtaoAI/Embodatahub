"""把一集的相机画面和状态/动作曲线拼成一条 MP4。

刻意不注册成 export format(formats/registry.py): montage 不是一种数据集格式, 没有字段
映射、也不能被下游再读回来, 它只是给人看的一眼概览, 所以单独走一条路由。

产物写进 artifact_root, 复用既有的 /api/artifacts/ 限时签名 URL —— Rerun viewer 那种
「内部 fetch 不带 cookie」的问题这里同样存在, 视频扔给 <video> 也一样过不了 auth_request。
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)

# 拼贴尺寸: 相机 2 列, 曲线面板横跨整幅, 垫在相机下方。
CELL_WIDTH = 480
CELL_HEIGHT = 360
COLUMNS = 2
MAX_CAMERAS = 4
PANEL_HEIGHT = 240
DEFAULT_CRF = 23
MIN_FPS = 5.0
MAX_FPS = 30.0
MAX_CURVES = 12

_BACKGROUND = (16, 20, 24)
_GRID = (44, 52, 60)
_TEXT = (200, 210, 220)
_MUTED = (120, 132, 145)
_PLAYHEAD = "0xFF3B30"

# 12 色足够区分常见自由度(双臂 6+6 或 7+7 会被截断到 12), 色调上刻意避开背景色。
_PALETTE = [
    (255, 99, 132),
    (54, 162, 235),
    (255, 206, 86),
    (75, 192, 192),
    (153, 102, 255),
    (255, 159, 64),
    (46, 204, 113),
    (231, 76, 60),
    (52, 152, 219),
    (241, 196, 15),
    (155, 89, 182),
    (26, 188, 156),
]

_FILTERS_AVAILABLE: bool | None = None


class MontageError(RuntimeError):
    """montage 生成失败。调用方(路由)负责翻译成 HTTP 状态码。"""


def montage_supported() -> bool:
    """xstack/overlay 是否可用。只探一次, 结果缓存到进程退出。

    老版本或精简编译的 ffmpeg 可能没有 xstack, 这时退回单路视频而不是直接报错 ——
    少看几路相机总好过整个功能不可用。
    """
    global _FILTERS_AVAILABLE
    if _FILTERS_AVAILABLE is None:
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg is None:
            _FILTERS_AVAILABLE = False
        else:
            try:
                listed = subprocess.run(
                    [ffmpeg, "-hide_banner", "-filters"],
                    capture_output=True,
                    text=True,
                    check=False,
                ).stdout
            except OSError:
                listed = ""
            _FILTERS_AVAILABLE = " xstack " in listed and " overlay " in listed
        if not _FILTERS_AVAILABLE:
            logger.warning("ffmpeg 缺少 xstack/overlay, montage 将退回单路视频")
    return _FILTERS_AVAILABLE


def create_episode_montage(
    reader: object,
    episode_index: int,
    output_dir: Path,
    *,
    name_prefix: str,
    fps: float | None = None,
    crf: int = DEFAULT_CRF,
) -> Path:
    """生成一集的 montage, 返回产物路径。

    产物名里带内容摘要: 相机文件、数据文件、帧率、画质参数任何一个变了就是新名字,
    没变就直接复用上次的产物, 不重复编码。
    """
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise MontageError("服务器上没有 ffmpeg, 无法生成视频")

    episode = reader.episode(episode_index)
    duration = float(episode.duration_seconds)
    if duration <= 0:
        raise MontageError(f"Episode {episode_index} 时长为 0, 没有可导出的画面")

    frame_rate = float(fps) if fps else _derive_fps(reader)
    cameras = _camera_sources(reader, episode_index)
    digest = _content_digest(reader, episode, cameras, frame_rate, crf)
    target = Path(output_dir) / f"{name_prefix}-{digest}.mp4"
    if target.is_file() and target.stat().st_size > 0:
        return target

    frames = reader.read_episode_frames(episode_index)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    # .part 后缀 + 原子 replace: 中断或并发时不会留下半条能被当成完整产物播放的视频
    # (和 viewer/rerun_recording.py 里的转码缓存同一套写法)。
    temporary = target.with_name(f"{target.name}.{os.getpid()}.part")

    with tempfile.TemporaryDirectory(prefix="rds-montage-") as scratch:
        panel_path = Path(scratch) / "panel.png"
        _render_curve_panel(frames, episode, duration, panel_path)
        if montage_supported():
            command = _tiled_command(
                ffmpeg, cameras, panel_path, temporary, duration, frame_rate, crf
            )
        else:
            command = _single_camera_command(
                ffmpeg, cameras, panel_path, temporary, duration, frame_rate, crf
            )
        completed = subprocess.run(command, capture_output=True, text=True, check=False)
    if completed.returncode != 0 or not temporary.is_file():
        temporary.unlink(missing_ok=True)
        raise MontageError(f"ffmpeg 生成 montage 失败: {completed.stderr.strip()[:500]}")

    temporary.replace(target)
    return target


def _derive_fps(reader: object) -> float:
    """取数据集自身的帧率并夹到 [5, 30] —— 100Hz 的控制数据拿来出片纯属浪费, 5Hz 以下又太跳。"""
    try:
        raw = float(reader.metadata().fps)
    except (AttributeError, TypeError, ValueError):
        raw = 12.0
    return max(MIN_FPS, min(MAX_FPS, round(raw, 2)))


def _camera_sources(reader: object, episode_index: int) -> list[tuple[Path, float]]:
    """[(视频文件, 该集在文件里的起始秒)]。LeRobot v3 把多集拼进同一个 mp4, 这个偏移必须带。"""
    video_path = getattr(reader, "video_path", None)
    if video_path is None:
        return []
    try:
        video_keys = list(reader.metadata().video_keys)
    except AttributeError:
        return []
    episode = reader.episode(episode_index)
    sources: list[tuple[Path, float]] = []
    for key in video_keys[:MAX_CAMERAS]:
        try:
            path = Path(video_path(episode_index, key))
        except (KeyError, OSError):
            continue
        if not path.is_file():
            continue
        sources.append((path, float(episode.video_start_seconds.get(key, 0.0))))
    return sources


def _content_digest(
    reader: object,
    episode: object,
    cameras: list[tuple[Path, float]],
    fps: float,
    crf: int,
) -> str:
    """摘要覆盖「决定画面的一切」: 输入文件本身、集内偏移、以及曲线面板的数据源。

    数据文件也要算进去 —— 曲线是从它读的, 只盯视频的话改了 parquet 会一直播旧面板。
    """
    parts = [
        f"{path}\n{start:.6f}\n{path.stat().st_mtime_ns}\n{path.stat().st_size}"
        for path, start in cameras
    ]
    data_file = Path(reader.root) / episode.data_file
    if data_file.is_file():
        stat = data_file.stat()
        parts.append(f"{data_file}\n{stat.st_mtime_ns}\n{stat.st_size}")
    parts.append(
        f"episode={episode.episode_index}\nfps={fps}\ncrf={crf}\ncolumns={COLUMNS}"
    )
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()[:16]


def _tiled_command(
    ffmpeg: str,
    cameras: list[tuple[Path, float]],
    panel_path: Path,
    target: Path,
    duration: float,
    fps: float,
    crf: int,
) -> list[str]:
    command = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
    for path, start in cameras:
        if start > 0:
            # 输入侧 -ss: 只解到需要的偏移, 不用先解前面的集
            command.extend(["-ss", f"{start:.6f}"])
        command.extend(["-i", str(path)])
    panel_index = len(cameras)
    bar_index = panel_index + 1
    # 面板: 一张静图循环成视频流
    command.extend(["-loop", "1", "-i", str(panel_path)])
    # 播放头: 3px 色条, 位置由 t 决定
    command.extend(
        [
            "-f",
            "lavfi",
            "-i",
            f"color=c={_PLAYHEAD}:s=3x{PANEL_HEIGHT}:r={fps}:d={duration}",
        ]
    )

    rows = (len(cameras) + COLUMNS - 1) // COLUMNS
    chains = []
    for index in range(len(cameras)):
        chains.append(
            f"[{index}:v]scale={CELL_WIDTH}:{CELL_HEIGHT}:force_original_aspect_ratio=decrease,"
            f"pad={CELL_WIDTH}:{CELL_HEIGHT}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps},"
            # 某路相机比本集短的话, xstack 会跟着它一起结束; 克隆最后一帧撑满时长。
            f"tpad=stop_mode=clone:stop_duration={duration:.3f}[cam{index}]"
        )
    chains.append(f"[{panel_index}:v]fps={fps},setpts=PTS-STARTPTS[panel]")
    chains.append(
        f"[panel][{bar_index}:v]overlay=x='(W-w)*t/{duration:.3f}':y=0:eval=frame[panelhead]"
    )
    layout = "|".join(
        [
            *[
                f"{(index % COLUMNS) * CELL_WIDTH}_{(index // COLUMNS) * CELL_HEIGHT}"
                for index in range(len(cameras))
            ],
            f"0_{rows * CELL_HEIGHT}",
        ]
    )
    stream_inputs = "".join(f"[cam{index}]" for index in range(len(cameras)))
    chains.append(
        f"{stream_inputs}[panelhead]xstack=inputs={len(cameras) + 1}:"
        f"layout={layout}:fill=black[vout]"
    )
    return [
        *command,
        "-filter_complex",
        ";".join(chains),
        "-map",
        "[vout]",
        *_output_options(target, duration, crf),
    ]


def _single_camera_command(
    ffmpeg: str,
    cameras: list[tuple[Path, float]],
    panel_path: Path,
    target: Path,
    duration: float,
    fps: float,
    crf: int,
) -> list[str]:
    """降级路径: 只用 scale/fps/tpad 这类基础滤镜, 拼不出网格就只出第一路(没有相机时出曲线)。"""
    command = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
    if cameras:
        path, start = cameras[0]
        if start > 0:
            command.extend(["-ss", f"{start:.6f}"])
        command.extend(["-i", str(path)])
        filters = f"scale={2 * CELL_WIDTH}:-2,fps={fps},tpad=stop_mode=clone:stop_duration={duration:.3f}"
    else:
        command.extend(["-loop", "1", "-i", str(panel_path)])
        filters = f"fps={fps}"
    return [*command, "-vf", filters, *_output_options(target, duration, crf)]


def _output_options(target: Path, duration: float, crf: int) -> list[str]:
    return [
        # 钉住时长: 各路源长度不一致时, 没有它拼贴会错位/拖尾
        "-t",
        f"{duration:.3f}",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        str(crf),
        # yuv420p + H.264: 浏览器和 Rerun viewer 都能直接放(AV1 在 Firefox/Linux 上解不出)
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        "-an",
        "-f",
        "mp4",
        str(target),
    ]


def _render_curve_panel(frames: list, episode: object, duration: float, path: Path) -> None:
    """Pillow 画曲线面板(状态 + 动作), 不含播放头 —— 播放头由 ffmpeg 按 t 叠加。"""
    from PIL import Image, ImageDraw, ImageFont

    width = COLUMNS * CELL_WIDTH
    image = Image.new("RGB", (width, PANEL_HEIGHT), _BACKGROUND)
    draw = ImageDraw.Draw(image)
    font = _font(11)
    small = _font(10)

    cameras = len(list(getattr(episode, "video_files", {}) or {}))
    title = f"episode {episode.episode_index:06d}  ·  {cameras} cam  ·  {duration:.1f}s"
    tasks = list(getattr(episode, "tasks", []) or [])
    if tasks:
        title += f"  ·  {tasks[0]}"
    draw.text((8, 5), title, fill=_TEXT, font=font)

    top = 22
    gutter = 8
    plot_height = (PANEL_HEIGHT - top - gutter - 14) // 2
    left = 46
    right = width - 10
    states = _series(frames, "observation_state")
    actions = _series(frames, "action")
    _draw_plot(
        draw, image, states, label="observation.state", top=top,
        left=left, right=right, height=plot_height, duration=duration,
        font=small,
    )
    _draw_plot(
        draw, image, actions, label="action",
        top=top + plot_height + gutter,
        left=left, right=right, height=plot_height, duration=duration,
        font=small, ticks=True,
    )
    image.save(path)


def _font(size: int):
    from PIL import ImageFont

    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow < 10.1 的 load_default 不认 size
        return ImageFont.load_default()


def _series(frames: list, attribute: str) -> list[list[float]]:
    """按维度转置: [[frame 的该维], ...]。顺便砍掉全 NaN 的维。"""
    values: list[list[float]] = []
    for frame in frames:
        row = list(getattr(frame, attribute, None) or [])
        if not values:
            values = [[] for _ in row]
        for index, value in enumerate(row[: len(values)]):
            values[index].append(float(value))
    return [dimension for dimension in values[:MAX_CURVES]]


def _draw_plot(
    draw,
    image,
    series: list[list[float]],
    *,
    label: str,
    top: int,
    left: int,
    right: int,
    height: int,
    duration: float,
    font,
    ticks: bool = False,
) -> None:
    draw.rectangle([left, top, right, top + height], fill=(10, 13, 16), outline=_GRID)
    draw.text((left + 4, top + 2), f"{label} ({len(series)})", fill=_MUTED, font=font)
    if not series:
        draw.text((left + 4, top + height // 2), "no data", fill=_MUTED, font=font)
        return

    flat = [value for dimension in series for value in dimension]
    low = min(flat)
    high = max(flat)
    span = high - low
    if span <= 1e-9:
        span = 1.0
        low -= 0.5
    draw.text((6, top + 2), f"{high:.2f}", fill=_MUTED, font=font)
    draw.text((6, top + height - 12), f"{low:.2f}", fill=_MUTED, font=font)

    for fraction in (0.25, 0.5, 0.75):
        y = top + fraction * height
        draw.line([left, y, right, y], fill=_GRID)

    plot_width = max(1, right - left)
    for index, dimension in enumerate(series):
        if len(dimension) < 2:
            continue
        step = max(1, len(dimension) // plot_width)
        points = []
        for position in range(0, len(dimension), step):
            x = left + (position / max(1, len(dimension) - 1)) * plot_width
            y = top + height - ((dimension[position] - low) / span) * height
            points.append((x, max(top, min(top + height, y))))
        points.append((right, points[-1][1]))
        draw.line(points, fill=_PALETTE[index % len(_PALETTE)], width=1)
    if ticks:
        for fraction in (0.0, 0.5, 1.0):
            x = left + fraction * plot_width
            draw.text((x + 2, top + height + 1), f"{fraction * duration:.1f}s", fill=_MUTED, font=font)
