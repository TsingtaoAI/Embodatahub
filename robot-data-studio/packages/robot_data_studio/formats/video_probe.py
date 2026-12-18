from __future__ import annotations

import re
import shutil
import subprocess
import threading
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

VIDEO_SUFFIXES = frozenset({".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"})

_PROBE_CACHE_LIMIT = 1024
_PROBE_CACHE: OrderedDict[tuple[str, int, int], VideoProbe] = OrderedDict()
_PROBE_CACHE_LOCK = threading.Lock()


@dataclass(frozen=True)
class VideoProbe:
    duration_seconds: float | None
    width: int | None
    height: int | None
    fps: float | None


def _ffmpeg_path() -> str:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        return ffmpeg
    try:
        import imageio_ffmpeg  # type: ignore[import-not-found]
    except ImportError as error:
        raise ValueError("FFmpeg is required to inspect video files") from error
    return imageio_ffmpeg.get_ffmpeg_exe()


def _probe_uncached(path: Path) -> VideoProbe:
    ffmpeg = _ffmpeg_path()
    try:
        result = subprocess.run(
            [ffmpeg, "-hide_banner", "-i", str(path), "-frames:v", "1", "-f", "null", "-"],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ValueError(f"Unable to probe video {path}: {error}") from error
    output = result.stderr
    if result.returncode != 0 or not re.search(r"Video:", output):
        raise ValueError(f"File does not contain a readable video stream: {path}")
    duration_match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", output)
    duration = None
    if duration_match:
        hours, minutes, seconds = duration_match.groups()
        duration = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    video_line = next((line for line in output.splitlines() if "Video:" in line), "")
    size_match = re.search(r"(\d{2,5})x(\d{2,5})", video_line)
    rate_match = re.search(r"([\d.]+)\s*fps", video_line)
    return VideoProbe(
        duration_seconds=duration,
        width=int(size_match.group(1)) if size_match else None,
        height=int(size_match.group(2)) if size_match else None,
        fps=float(rate_match.group(1)) if rate_match else None,
    )


def probe_video(path: str | Path) -> VideoProbe:
    """Return cached ffmpeg stream metadata for one local video file."""

    video_path = Path(path)
    try:
        resolved = video_path.resolve()
        stat = video_path.stat()
    except OSError as error:
        raise ValueError(f"Unable to probe video {video_path}: {error}") from error
    key = (str(resolved), stat.st_size, stat.st_mtime_ns)
    with _PROBE_CACHE_LOCK:
        cached = _PROBE_CACHE.get(key)
        if cached is not None:
            _PROBE_CACHE.move_to_end(key)
            return cached
    probe = _probe_uncached(video_path)
    with _PROBE_CACHE_LOCK:
        _PROBE_CACHE[key] = probe
        _PROBE_CACHE.move_to_end(key)
        while len(_PROBE_CACHE) > _PROBE_CACHE_LIMIT:
            _PROBE_CACHE.popitem(last=False)
    return probe
