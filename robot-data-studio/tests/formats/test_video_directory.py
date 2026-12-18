from __future__ import annotations

from pathlib import Path

import pytest
from robot_data_studio.formats import video_directory
from robot_data_studio.formats.video_directory import (
    NotVideoDirectory,
    VideoDirectoryDatasetAdapter,
)
from robot_data_studio.formats.video_probe import VideoProbe

REPO_ROOT = Path(__file__).resolve().parents[2]
LEROBOT_SAMPLE = REPO_ROOT / "data" / "samples" / "lerobot-pusht"

PROBES = {
    "a.mov": VideoProbe(1.5, 320, 240, 10.0),
    "b.mp4": VideoProbe(2.0, 640, 480, 20.0),
    "left.mp4": VideoProbe(1.0, 100, 80, 10.0),
    "cam_front.mp4": VideoProbe(2.0, 640, 480, 12.0),
    "cam_wrist.mp4": VideoProbe(3.0, 160, 120, 15.0),
    "front.mp4": VideoProbe(2.0, 320, 240, 10.0),
    "clip.mov": VideoProbe(1.0, 100, 80, 10.0),
}


@pytest.fixture(autouse=True)
def fake_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    def _probe(path: Path) -> VideoProbe:
        name = path.name
        if name.startswith("corrupt"):
            raise ValueError(f"File does not contain a readable video stream: {path}")
        if name.startswith("notiming"):
            return VideoProbe(None, 320, 240, None)
        if name in PROBES:
            return PROBES[name]
        if name == "nested_front.mp4":
            return VideoProbe(4.0, 200, 100, 5.0)
        raise ValueError(f"File does not contain a readable video stream: {path}")

    monkeypatch.setattr(video_directory, "probe_video", _probe)


def _touch(path: Path, data: bytes = b"video") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_top_level_videos_become_deterministic_single_camera_episodes(tmp_path: Path) -> None:
    _touch(tmp_path / "b.mp4")
    _touch(tmp_path / "a.mov")
    _touch(tmp_path / ".hidden.mp4")
    _touch(tmp_path / "notes.txt")

    assert VideoDirectoryDatasetAdapter.probe(tmp_path) is True
    adapter = VideoDirectoryDatasetAdapter(tmp_path)
    episodes = adapter.list_episodes()
    metadata = adapter.metadata()

    assert [episode.episode_index for episode in episodes] == [0, 1]
    assert [episode.video_files for episode in episodes] == [
        {"observation.images.a": "a.mov"},
        {"observation.images.b": "b.mp4"},
    ]
    assert metadata.format == "video_directory"
    assert metadata.version == "1.0"
    assert metadata.video_keys == ["observation.images.a", "observation.images.b"]
    assert metadata.scalar_keys == []
    assert metadata.total_episodes == 2
    assert metadata.fps == 10.0
    assert metadata.features["observation.images.a"]["shape"] == [240, 320, 3]
    assert metadata.features["observation.images.b"]["shape"] == [480, 640, 3]
    assert "observation.state" not in metadata.features
    assert "action" not in metadata.features
    assert episodes[0].length == 15
    assert episodes[1].length == 40
    assert metadata.total_frames == 55


def test_child_folders_become_multi_camera_episodes_with_real_timing(tmp_path: Path) -> None:
    _touch(tmp_path / "run2" / "cam_front.mp4")
    _touch(tmp_path / "run2" / "cam_wrist.mp4")
    _touch(tmp_path / "run1" / "left.mp4")
    _touch(tmp_path / "run1" / "nested" / "nested_front.mp4")
    _touch(tmp_path / "empty" / "notes.txt")

    adapter = VideoDirectoryDatasetAdapter(tmp_path)
    episodes = adapter.list_episodes()

    assert [episode.video_files for episode in episodes] == [
        {
            "observation.images.left": "run1/left.mp4",
            "observation.images.nested_nested_front": "run1/nested/nested_front.mp4",
        },
        {
            "observation.images.cam_front": "run2/cam_front.mp4",
            "observation.images.cam_wrist": "run2/cam_wrist.mp4",
        },
    ]
    first = episodes[0]
    assert first.length == 40
    assert first.duration_seconds == 4.0
    assert first.video_start_seconds == {
        "observation.images.left": 0.0,
        "observation.images.nested_nested_front": 0.0,
    }
    assert first.video_end_seconds == {
        "observation.images.left": 1.0,
        "observation.images.nested_nested_front": 4.0,
    }
    second = episodes[1]
    assert second.length == 36
    assert second.duration_seconds == 3.0
    assert second.video_end_seconds == {
        "observation.images.cam_front": 2.0,
        "observation.images.cam_wrist": 3.0,
    }


def test_duplicate_camera_keys_fail_explicitly(tmp_path: Path) -> None:
    _touch(tmp_path / "folder" / "cam_front.mp4")
    _touch(tmp_path / "folder" / "cam_front.mov")

    assert VideoDirectoryDatasetAdapter.probe(tmp_path) is True
    with pytest.raises(NotVideoDirectory, match="Duplicate camera key") as error:
        VideoDirectoryDatasetAdapter(tmp_path)
    message = str(error.value)
    assert "folder/cam_front.mp4" in message
    assert "folder/cam_front.mov" in message


def test_hidden_entries_ignored_and_escaping_symlinks_rejected(tmp_path: Path) -> None:
    dataset = tmp_path / "dataset"
    _touch(dataset / ".hidden" / "a.mp4")
    _touch(dataset / ".hidden.mp4")
    assert VideoDirectoryDatasetAdapter.probe(dataset) is False

    outside = _touch(tmp_path / "outside.mp4")
    (dataset / "escape.mp4").symlink_to(outside)
    assert VideoDirectoryDatasetAdapter.probe(dataset) is False
    with pytest.raises(NotVideoDirectory, match="escapes dataset root"):
        VideoDirectoryDatasetAdapter(dataset)


def test_unreadable_or_timingless_videos_not_claimed_and_fail_loudly(tmp_path: Path) -> None:
    corrupt_only = tmp_path / "corrupt-only"
    _touch(corrupt_only / "corrupt.mp4")
    assert VideoDirectoryDatasetAdapter.probe(corrupt_only) is False

    notiming_only = tmp_path / "notiming-only"
    _touch(notiming_only / "notiming.mp4")
    assert VideoDirectoryDatasetAdapter.probe(notiming_only) is False

    mixed = tmp_path / "mixed"
    _touch(mixed / "front.mp4")
    _touch(mixed / "corrupt.mp4")
    assert VideoDirectoryDatasetAdapter.probe(mixed) is True
    with pytest.raises(NotVideoDirectory, match="mixed/corrupt.mp4"):
        VideoDirectoryDatasetAdapter(mixed)

    missing_timing = tmp_path / "missing-timing"
    _touch(missing_timing / "front.mp4")
    _touch(missing_timing / "notiming.mp4")
    with pytest.raises(NotVideoDirectory, match="lacks valid duration/fps/resolution") as error:
        VideoDirectoryDatasetAdapter(missing_timing)
    assert "notiming.mp4" in str(error.value)


def test_frames_have_timestamps_and_empty_signals_and_match_length(tmp_path: Path) -> None:
    _touch(tmp_path / "b.mp4")

    adapter = VideoDirectoryDatasetAdapter(tmp_path)
    summary = adapter.episode(0)
    frames = adapter.read_episode_frames(0)

    assert len(frames) == summary.length == 40
    assert frames[0].frame_index == 0
    assert frames[0].timestamp == 0.0
    assert frames[1].timestamp == 0.05
    assert frames[-1].timestamp == 1.95
    assert all(frame.observation_state == [] for frame in frames)
    assert all(frame.action == [] for frame in frames)
    with pytest.raises(KeyError):
        adapter.episode(1)
    with pytest.raises(KeyError):
        adapter.read_episode_frames(1)


def test_adapter_does_not_modify_source_directory(tmp_path: Path) -> None:
    _touch(tmp_path / "run" / "cam_front.mp4", b"front-bytes")
    _touch(tmp_path / "run" / "cam_wrist.mp4", b"wrist-bytes")
    (tmp_path / "notes.txt").write_text("keep")

    def snapshot() -> dict[str, tuple[int, int, bytes]]:
        return {
            path.relative_to(tmp_path).as_posix(): (
                path.stat().st_size,
                path.stat().st_mtime_ns,
                path.read_bytes() if path.is_file() else b"",
            )
            for path in sorted(tmp_path.rglob("*"))
        }

    before = snapshot()
    adapter = VideoDirectoryDatasetAdapter(tmp_path)
    adapter.metadata()
    adapter.list_episodes()
    adapter.read_episode_frames(0)
    assert snapshot() == before


def test_registry_lists_video_directory_after_existing_formats(
    tmp_path: Path,
) -> None:
    from robot_data_studio.formats.registry import FormatRegistry

    registry = FormatRegistry.default()
    formats = {info.id: info for info in registry.list_formats()}
    assert formats["video_directory"].label == "Video directory"
    assert formats["video_directory"].profile == "video"
    assert formats["video_directory"].can_import is True
    assert formats["video_directory"].can_export is False

    _touch(tmp_path / "clip.mov")
    assert registry.probe_dataset(LEROBOT_SAMPLE) == "lerobot_v3"
    assert registry.probe_dataset(tmp_path) == "video_directory"
    assert isinstance(registry.open_dataset(tmp_path), VideoDirectoryDatasetAdapter)


def test_scanner_reports_video_directory_rows(tmp_path: Path) -> None:
    from robot_data_studio.metadata_scan import MetadataScanner

    parent = tmp_path / "parent"
    dataset = parent / "clips"
    _touch(dataset / "b.mp4")
    _touch(dataset / "a.mov")

    parent_result = MetadataScanner().scan(parent)
    assert parent_result.dataset_count == 1
    row = parent_result.datasets[0]
    assert row.name == "clips"
    assert row.kind == "dataset"
    assert row.format == "video_directory"
    assert row.format_label == "Video directory"
    assert row.total_episodes == 2
    assert row.total_frames == 55
    assert row.fps == 10.0
    assert row.duration_seconds == 5.5
    assert row.video_keys == ["observation.images.a", "observation.images.b"]
    assert row.scalar_keys == []
    assert row.size_bytes > 0

    root_result = MetadataScanner().scan(dataset)
    assert root_result.dataset_count == 1
    assert root_result.datasets[0].format == "video_directory"
    assert root_result.datasets[0].total_episodes == 2
