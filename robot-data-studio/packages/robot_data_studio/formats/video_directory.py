from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from robot_data_studio.formats.video_probe import (
    VIDEO_SUFFIXES,
    VideoProbe,
    probe_video,
)
from robot_data_studio.lerobot.models import DatasetMetadata, EpisodeFrame, EpisodeSummary

CAMERA_KEY_PREFIX = "observation.images."
_NON_ALNUM = re.compile(r"[^0-9A-Za-z]+")


class NotVideoDirectory(ValueError):
    pass


@dataclass(frozen=True)
class _CameraSource:
    relative_path: str
    camera_key: str


@dataclass(frozen=True)
class _EpisodeLayout:
    order_key: str
    cameras: tuple[_CameraSource, ...]


@dataclass(frozen=True)
class _ResolvedCamera:
    relative_path: str
    camera_key: str
    probe: VideoProbe


@dataclass(frozen=True)
class _ResolvedEpisode:
    index: int
    cameras: tuple[_ResolvedCamera, ...]
    fps: float
    length: int
    duration_seconds: float
    summary: EpisodeSummary


def _camera_key(relative: PurePosixPath) -> str:
    raw = "_".join(part for part in relative.with_suffix("").parts)
    normalized = _NON_ALNUM.sub("_", raw).strip("_") or "camera"
    return f"{CAMERA_KEY_PREFIX}{normalized}"


def _ensure_inside_root(root: Path, candidate: Path, display: str) -> None:
    if not candidate.resolve().is_relative_to(root):
        raise NotVideoDirectory(f"Symbolic link escapes dataset root: {display}")


def _collect_videos(directory: Path, root: Path) -> list[Path]:
    videos: list[Path] = []
    visited_dirs: set[Path] = set()

    def walk(current: Path) -> None:
        resolved = current.resolve()
        if resolved in visited_dirs:
            return
        visited_dirs.add(resolved)
        try:
            entries = sorted(current.iterdir(), key=lambda item: item.name)
        except OSError as error:
            raise NotVideoDirectory(f"Unable to read directory {current}: {error}") from error
        for entry in entries:
            if entry.name.startswith("."):
                continue
            display = entry.relative_to(root).as_posix()
            _ensure_inside_root(root, entry, display)
            if entry.is_dir():
                walk(entry)
            elif entry.is_file() and entry.suffix.lower() in VIDEO_SUFFIXES:
                videos.append(entry)

    walk(directory)
    return sorted(videos, key=lambda item: item.relative_to(root).as_posix())


def _ensure_unique_camera_keys(cameras: list[_CameraSource]) -> None:
    seen: dict[str, str] = {}
    for camera in cameras:
        previous = seen.get(camera.camera_key)
        if previous is not None:
            raise NotVideoDirectory(
                f"Duplicate camera key {camera.camera_key!r} in one episode: "
                f"{previous} and {camera.relative_path}"
            )
        seen[camera.camera_key] = camera.relative_path


def _discover_layout(root: Path) -> list[_EpisodeLayout]:
    if not root.is_dir():
        raise NotVideoDirectory(f"Not a video directory: {root}")
    try:
        entries = sorted(root.iterdir(), key=lambda item: item.name)
    except OSError as error:
        raise NotVideoDirectory(f"Unable to read directory {root}: {error}") from error
    episodes: list[_EpisodeLayout] = []
    for entry in entries:
        if entry.name.startswith("."):
            continue
        _ensure_inside_root(root, entry, entry.name)
        if entry.is_file():
            if entry.suffix.lower() in VIDEO_SUFFIXES:
                relative = entry.relative_to(root).as_posix()
                episodes.append(
                    _EpisodeLayout(
                        order_key=relative,
                        cameras=(
                            _CameraSource(
                                relative_path=relative,
                                camera_key=_camera_key(PurePosixPath(entry.name)),
                            ),
                        ),
                    )
                )
            continue
        if entry.is_dir():
            videos = _collect_videos(entry, root)
            if not videos:
                continue
            cameras = [
                _CameraSource(
                    relative_path=video.relative_to(root).as_posix(),
                    camera_key=_camera_key(video.relative_to(entry)),
                )
                for video in videos
            ]
            episodes.append(
                _EpisodeLayout(
                    order_key=f"{entry.name}/",
                    cameras=tuple(cameras),
                )
            )
    episodes.sort(key=lambda episode: episode.order_key)
    return episodes


def _is_valid_probe(probe: VideoProbe) -> bool:
    return bool(
        probe.duration_seconds is not None
        and math.isfinite(probe.duration_seconds)
        and probe.duration_seconds > 0
        and probe.fps is not None
        and math.isfinite(probe.fps)
        and probe.fps > 0
        and probe.width is not None
        and probe.width > 0
        and probe.height is not None
        and probe.height > 0
    )


def _validated_probe(relative: str, path: Path) -> VideoProbe:
    try:
        probe = probe_video(path)
    except (ValueError, OSError) as error:
        raise NotVideoDirectory(f"Unable to probe video {relative}: {error}") from error
    if not _is_valid_probe(probe):
        raise NotVideoDirectory(
            f"Video {relative} lacks valid duration/fps/resolution metadata"
        )
    return probe


def _summarize(index: int, cameras: tuple[_ResolvedCamera, ...]) -> tuple[_ResolvedEpisode, EpisodeSummary]:
    fps = float(cameras[0].probe.fps or 0.0)
    duration_seconds = max(float(camera.probe.duration_seconds or 0.0) for camera in cameras)
    length = max(1, round(fps * duration_seconds))
    video_files = {camera.camera_key: camera.relative_path for camera in cameras}
    summary = EpisodeSummary(
        episode_index=index,
        length=length,
        duration_seconds=round(duration_seconds, 6),
        tasks=[],
        subtasks=[],
        data_file="",
        video_files=video_files,
        video_start_seconds={camera.camera_key: 0.0 for camera in cameras},
        video_end_seconds={
            camera.camera_key: round(float(camera.probe.duration_seconds or 0.0), 6)
            for camera in cameras
        },
    )
    episode = _ResolvedEpisode(
        index=index,
        cameras=cameras,
        fps=fps,
        length=length,
        duration_seconds=round(duration_seconds, 6),
        summary=summary,
    )
    return episode, summary


class VideoDirectoryDatasetAdapter:
    root: Path

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()
        layout = _discover_layout(self.root)
        if not layout:
            raise NotVideoDirectory(f"No supported video files found in {self.root}")
        episodes: list[_ResolvedEpisode] = []
        summaries: list[EpisodeSummary] = []
        for index, raw_episode in enumerate(layout):
            _ensure_unique_camera_keys(list(raw_episode.cameras))
            cameras = tuple(
                _ResolvedCamera(
                    relative_path=camera.relative_path,
                    camera_key=camera.camera_key,
                    probe=_validated_probe(
                        camera.relative_path,
                        self.root / camera.relative_path,
                    ),
                )
                for camera in raw_episode.cameras
            )
            episode, summary = _summarize(index, cameras)
            episodes.append(episode)
            summaries.append(summary)
        self._episodes = tuple(episodes)
        self._summaries = tuple(summaries)

    @classmethod
    def probe(cls, root: str | Path) -> bool:
        path = Path(root).expanduser().resolve()
        try:
            layout = _discover_layout(path)
        except (NotVideoDirectory, OSError):
            return False
        for episode in layout:
            for camera in episode.cameras:
                try:
                    probe = probe_video(path / camera.relative_path)
                except (ValueError, OSError):
                    continue
                if _is_valid_probe(probe):
                    return True
        return False

    def metadata(self) -> DatasetMetadata:
        first = self._episodes[0]
        video_keys: list[str] = []
        first_probes: dict[str, VideoProbe] = {}
        for episode in self._episodes:
            for camera in episode.cameras:
                if camera.camera_key not in first_probes:
                    video_keys.append(camera.camera_key)
                    first_probes[camera.camera_key] = camera.probe
        features: dict[str, dict] = {}
        for key in video_keys:
            probe = first_probes[key]
            features[key] = {
                "dtype": "video",
                "shape": [int(probe.height or 0), int(probe.width or 0), 3],
                "fps": float(probe.fps or 0.0),
                "duration_seconds": float(probe.duration_seconds or 0.0),
            }
        return DatasetMetadata(
            path=str(self.root),
            format="video_directory",
            version="1.0",
            robot_type="unknown",
            total_episodes=len(self._episodes),
            total_frames=sum(episode.length for episode in self._episodes),
            fps=first.fps,
            video_keys=video_keys,
            scalar_keys=[],
            features=features,
        )

    def list_episodes(self, limit: int | None = None) -> list[EpisodeSummary]:
        episodes = [summary.model_copy(deep=True) for summary in self._summaries]
        return episodes[:limit] if limit is not None else episodes

    def episode(self, episode_index: int) -> EpisodeSummary:
        if episode_index < 0 or episode_index >= len(self._summaries):
            raise KeyError(f"Episode {episode_index} not found")
        return self._summaries[episode_index].model_copy(deep=True)

    def read_episode_frames(self, episode_index: int) -> list[EpisodeFrame]:
        if episode_index < 0 or episode_index >= len(self._episodes):
            raise KeyError(f"Episode {episode_index} not found")
        episode = self._episodes[episode_index]
        return [
            EpisodeFrame(
                frame_index=index,
                timestamp=round(index / episode.fps, 6),
                observation_state=[],
                action=[],
            )
            for index in range(episode.length)
        ]
