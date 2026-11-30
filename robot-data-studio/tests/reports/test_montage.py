from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from robot_data_studio.lerobot.models import (
    DatasetMetadata,
    EpisodeFrame,
    EpisodeSummary,
)
from robot_data_studio.reports import montage
from robot_data_studio.reports.montage import MontageError, create_episode_montage


class FakeReader:
    """只为 montage 用到的接口: metadata / episode / video_path / read_episode_frames。"""

    def __init__(
        self,
        root: Path,
        *,
        video_keys: list[str] | None = None,
        starts: dict[str, float] | None = None,
        fps: float = 10.0,
        duration: float = 2.5,
        frames: list[EpisodeFrame] | None = None,
    ) -> None:
        self.root = root
        self._video_keys = video_keys if video_keys is not None else []
        self._starts = starts or {}
        self._fps = fps
        self._frames = frames if frames is not None else _frames()
        self._episode = EpisodeSummary(
            episode_index=0,
            length=len(self._frames),
            duration_seconds=duration,
            tasks=["pick the cube"],
            data_file="data/chunk-000/file-000.parquet",
            video_files={key: f"videos/{key}/file-000.mp4" for key in self._video_keys},
            video_start_seconds={key: self._starts.get(key, 0.0) for key in self._video_keys},
            video_end_seconds={key: duration for key in self._video_keys},
        )

    def metadata(self) -> DatasetMetadata:
        return DatasetMetadata(
            path=str(self.root),
            format="lerobot",
            version="v3.0",
            robot_type="aloha",
            total_episodes=1,
            total_frames=len(self._frames),
            fps=self._fps,
            video_keys=list(self._video_keys),
            scalar_keys=["observation.state", "action"],
            features={},
        )

    def list_episodes(self, limit: int | None = None) -> list[EpisodeSummary]:
        return [self._episode]

    def episode(self, episode_index: int) -> EpisodeSummary:
        if episode_index != 0:
            raise KeyError(f"Episode {episode_index} not found")
        return self._episode

    def read_episode_frames(self, episode_index: int) -> list[EpisodeFrame]:
        self.episode(episode_index)
        return self._frames

    def video_path(self, episode_index: int, video_key: str) -> Path:
        self.episode(episode_index)
        return self.root / self._episode.video_files[video_key]


class Recorder:
    """假装成 ffmpeg: 记录 argv, 并在目标位置写出一个字节串。"""

    def __init__(self, *, filters_available: bool = True) -> None:
        self.commands: list[list[str]] = []
        self.filters_available = filters_available

    def __call__(self, command, **_kwargs):
        self.commands.append(list(command))
        if "-filters" in command:
            listed = " xstack  N->V\n overlay  VV->V\n" if self.filters_available else " scale  V->V\n"
            return subprocess.CompletedProcess(command, 0, listed, "")
        Path(command[-1]).write_bytes(b"mp4")
        return subprocess.CompletedProcess(command, 0, "", "")


@pytest.fixture(autouse=True)
def _reset_support_probe():
    montage._FILTERS_AVAILABLE = None
    yield
    montage._FILTERS_AVAILABLE = None


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    for name in ("data/chunk-000", "videos/a", "videos/b", "videos/c"):
        (tmp_path / name).mkdir(parents=True)
    (tmp_path / "data/chunk-000/file-000.parquet").write_bytes(b"parquet")
    for key in ("a", "b", "c"):
        (tmp_path / f"videos/{key}/file-000.mp4").write_bytes(b"video")
    return tmp_path


def _reader(workspace: Path, **kwargs) -> FakeReader:
    kwargs.setdefault("video_keys", ["a", "b", "c"])
    return FakeReader(workspace, **kwargs)


def _install(monkeypatch, recorder: Recorder, *, which: str | None = "ffmpeg") -> None:
    monkeypatch.setattr(montage.shutil, "which", lambda _name: which)
    monkeypatch.setattr(montage.subprocess, "run", recorder)


def test_generates_a_tiled_video_with_a_playhead(monkeypatch, workspace: Path) -> None:
    recorder = Recorder()
    _install(monkeypatch, recorder)

    output = create_episode_montage(_reader(workspace), 0, workspace / "out", name_prefix="p-e0")

    assert output.is_file()
    assert output.suffix == ".mp4"
    encode = recorder.commands[-1]
    graph = encode[encode.index("-filter_complex") + 1]
    # 三路相机 + 面板 = 四个输入, 面板垫在相机下方那一行
    assert "xstack=inputs=4" in graph
    assert "layout=0_0|480_0|0_360|0_720" in graph
    assert any(
        token.startswith(f"color=c={montage._PLAYHEAD}:s=3x{montage.PANEL_HEIGHT}:")
        for token in encode
    )
    # 播放头的横坐标由 t 推出来, 不靠逐帧重画
    assert "overlay=x='(W-w)*t/2.500'" in graph
    # 时长钉死, 免得某路源更长时拖出画面
    assert encode[encode.index("-t") + 1] == "2.500"
    assert "libx264" in encode and "+faststart" in encode


def test_seeks_into_the_episode_offset_inside_a_shared_file(monkeypatch, workspace: Path) -> None:
    """LeRobot v3 把多集拼进同一个 mp4, 不 seek 就会放成别的集。"""
    recorder = Recorder()
    _install(monkeypatch, recorder)

    create_episode_montage(
        _reader(workspace, starts={"a": 0.0, "b": 2.5, "c": 12.25}),
        0,
        workspace / "out",
        name_prefix="p-e0",
    )

    encode = recorder.commands[-1]
    inputs = [index for index, token in enumerate(encode) if token == "-i"]
    assert len(inputs) == 5  # 3 路相机 + 曲线面板 + 播放头色条
    assert "-ss" not in encode[: inputs[0]]  # 第一路从 0 开始, 不该白白 seek
    # 6 位小数: 偏移要帧级精确, 差一帧就是上一集最后一帧
    assert encode[encode.index("-ss") + 1] == "2.500000"
    assert encode[encode.index("-ss", encode.index("-ss") + 1) + 1] == "12.250000"


def test_reuses_the_previous_output_when_nothing_changed(monkeypatch, workspace: Path) -> None:
    recorder = Recorder()
    _install(monkeypatch, recorder)
    reader = _reader(workspace)

    first = create_episode_montage(reader, 0, workspace / "out", name_prefix="p-e0")
    encodes = len(recorder.commands)
    second = create_episode_montage(reader, 0, workspace / "out", name_prefix="p-e0")

    assert second == first
    assert len(recorder.commands) == encodes  # 没有第二次编码


def test_a_changed_camera_invalidates_the_cache(monkeypatch, workspace: Path) -> None:
    recorder = Recorder()
    _install(monkeypatch, recorder)
    reader = _reader(workspace)

    first = create_episode_montage(reader, 0, workspace / "out", name_prefix="p-e0")
    (workspace / "videos/b/file-000.mp4").write_bytes(b"different video")
    second = create_episode_montage(reader, 0, workspace / "out", name_prefix="p-e0")

    assert second != first


def test_a_changed_data_file_invalidates_the_cache(monkeypatch, workspace: Path) -> None:
    """曲线是从 parquet 读的, 只盯视频会让面板一直停在旧数据上。"""
    recorder = Recorder()
    _install(monkeypatch, recorder)
    reader = _reader(workspace)

    first = create_episode_montage(reader, 0, workspace / "out", name_prefix="p-e0")
    (workspace / "data/chunk-000/file-000.parquet").write_bytes(b"parquet v2")
    second = create_episode_montage(reader, 0, workspace / "out", name_prefix="p-e0")

    assert second != first


def test_quality_settings_are_part_of_the_cache_key(monkeypatch, workspace: Path) -> None:
    recorder = Recorder()
    _install(monkeypatch, recorder)
    reader = _reader(workspace)

    default = create_episode_montage(reader, 0, workspace / "out", name_prefix="p-e0")
    denser = create_episode_montage(reader, 0, workspace / "out", name_prefix="p-e0", fps=20.0)
    rougher = create_episode_montage(reader, 0, workspace / "out", name_prefix="p-e0", crf=30)

    assert len({default, denser, rougher}) == 3


def test_falls_back_to_a_single_video_when_filters_are_missing(
    monkeypatch, workspace: Path
) -> None:
    """老 ffmpeg 没有 xstack: 少几路相机可以, 整个功能报错不行。"""
    recorder = Recorder(filters_available=False)
    _install(monkeypatch, recorder)

    output = create_episode_montage(_reader(workspace), 0, workspace / "out", name_prefix="p-e0")

    assert output.is_file()
    encode = recorder.commands[-1]
    assert "-filter_complex" not in encode
    assert encode[encode.index("-vf") + 1].startswith("scale=")


def test_missing_video_files_are_skipped_and_the_cap_is_respected(
    monkeypatch, workspace: Path
) -> None:
    recorder = Recorder()
    _install(monkeypatch, recorder)
    reader = _reader(workspace, video_keys=["a", "b", "c", "d", "e"])
    (workspace / "videos/c/file-000.mp4").unlink()

    create_episode_montage(reader, 0, workspace / "out", name_prefix="p-e0")

    graph = recorder.commands[-1][recorder.commands[-1].index("-filter_complex") + 1]
    # a/b 留下, c 文件不在, d 又超出上限 —— 只剩 2 路
    assert "xstack=inputs=3" in graph


def test_an_episode_without_cameras_still_renders_the_curves(monkeypatch, workspace: Path) -> None:
    recorder = Recorder()
    _install(monkeypatch, recorder)

    output = create_episode_montage(_reader(workspace, video_keys=[]), 0, workspace / "out", name_prefix="p-e0")

    assert output.is_file()
    graph = recorder.commands[-1][recorder.commands[-1].index("-filter_complex") + 1]
    assert "xstack=inputs=1" in graph


def test_without_ffmpeg_the_failure_is_explicit(monkeypatch, workspace: Path) -> None:
    recorder = Recorder()
    _install(monkeypatch, recorder, which=None)

    with pytest.raises(MontageError, match="ffmpeg"):
        create_episode_montage(_reader(workspace), 0, workspace / "out", name_prefix="p-e0")


def test_a_zero_length_episode_is_refused(monkeypatch, workspace: Path) -> None:
    recorder = Recorder()
    _install(monkeypatch, recorder)

    with pytest.raises(MontageError, match="时长为 0"):
        create_episode_montage(
            _reader(workspace, duration=0.0), 0, workspace / "out", name_prefix="p-e0"
        )


def test_a_failing_ffmpeg_leaves_no_half_written_video(monkeypatch, workspace: Path) -> None:
    def failing(command, **_kwargs):
        if "-filters" in command:
            return subprocess.CompletedProcess(command, 0, " xstack \n overlay \n", "")
        Path(command[-1]).write_bytes(b"partial")
        return subprocess.CompletedProcess(command, 1, "", "boom")

    _install(monkeypatch, failing)

    with pytest.raises(MontageError, match="boom"):
        create_episode_montage(_reader(workspace), 0, workspace / "out", name_prefix="p-e0")
    assert list((workspace / "out").iterdir()) == []


def test_renders_a_panel_even_for_constant_and_empty_series(monkeypatch, workspace: Path) -> None:
    """全零的自由度没有量程、空 state 没有曲线 —— 面板仍然要画得出来, 不能除零。"""
    recorder = Recorder()
    _install(monkeypatch, recorder)
    flat = [
        EpisodeFrame(frame_index=0, timestamp=0.0, observation_state=[], action=[1.0, 1.0]),
        EpisodeFrame(frame_index=1, timestamp=0.5, observation_state=[], action=[1.0, 1.0]),
    ]

    output = create_episode_montage(
        _reader(workspace, frames=flat), 0, workspace / "out", name_prefix="p-e0"
    )

    assert output.is_file()


def _frames() -> list[EpisodeFrame]:
    return [
        EpisodeFrame(
            frame_index=index,
            timestamp=index / 4,
            observation_state=[float(index), -float(index), 0.5],
            action=[float(index) / 2, 1.0, float(index) * 2],
        )
        for index in range(4)
    ]
