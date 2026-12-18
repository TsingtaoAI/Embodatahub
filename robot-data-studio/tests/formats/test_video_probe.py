from pathlib import Path

import pytest
from robot_data_studio.formats import video_probe

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_VIDEO = (
    REPO_ROOT
    / "data"
    / "samples"
    / "lerobot-pusht"
    / "videos"
    / "observation.image"
    / "chunk-000"
    / "file-000.mp4"
)


def test_probe_video_reads_fps_resolution_and_duration() -> None:
    probe = video_probe.probe_video(SAMPLE_VIDEO)

    assert probe.width == 96
    assert probe.height == 96
    assert probe.fps == 10.0
    assert probe.duration_seconds is not None
    assert probe.duration_seconds > 0


def test_probe_video_rejects_unreadable_file(tmp_path: Path) -> None:
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video")

    with pytest.raises(ValueError, match="readable video stream"):
        video_probe.probe_video(bad)


def test_probe_video_caches_by_path_size_and_mtime(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"v1")
    stat = video.stat()
    calls: list[Path] = []

    def fake_probe(path: Path) -> video_probe.VideoProbe:
        calls.append(path)
        return video_probe.VideoProbe(
            duration_seconds=1.0,
            width=16,
            height=8,
            fps=10.0,
        )

    monkeypatch.setattr(video_probe, "_probe_uncached", fake_probe)

    first = video_probe.probe_video(video)
    second = video_probe.probe_video(video)
    assert first == second
    assert len(calls) == 1

    video.write_bytes(b"v2-longer")
    video.touch()
    import os

    os.utime(
        video,
        ns=(stat.st_atime_ns + 1_000_000_000, stat.st_mtime_ns + 1_000_000_000),
    )
    video_probe.probe_video(video)
    assert len(calls) == 2
