from __future__ import annotations

import shutil
from pathlib import Path

import h5py
import numpy as np
import pytest
from robot_data_studio.formats import (
    CorruptDatasetError,
    FormatRegistry,
    RoboDojoHDF5DatasetAdapter,
    UnsupportedAdapterVersionError,
    UnsupportedDatasetFormat,
)

from tests.formats.adapter_contract_suite import run_adapter_contract_suite
from tests.formats.robodojo_hdf5_fixture import (
    DEFAULT_CAMERAS,
    expected_signal_vector,
    write_robodojo_episode,
)

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "robodojo_hdf5"
VIDEO_KEYS = [f"observation.images.{camera}" for camera in DEFAULT_CAMERAS]


def _copy_fixture(tmp_path: Path, name: str) -> Path:
    destination = tmp_path / name
    shutil.copytree(FIXTURE, destination)
    return destination


def test_robodojo_hdf5_adapter_passes_shared_contract_suite(tmp_path: Path) -> None:
    root = _copy_fixture(tmp_path, "robodojo_hdf5_copy")
    result = run_adapter_contract_suite(
        RoboDojoHDF5DatasetAdapter,
        root,
        tmp_path=tmp_path,
        expected_episode_count=2,
    )

    assert result.contract.identity.format_id == "robodojo_hdf5"
    assert result.contract.identity.format_version == "v1.0"
    metadata = result.metadata
    assert metadata.format == "robodojo_hdf5"
    assert metadata.version == "v1.0"
    assert metadata.robot_type == "unknown"
    assert metadata.fps == 25.0
    assert metadata.total_episodes == 2
    assert metadata.total_frames == 7
    assert metadata.video_keys == VIDEO_KEYS
    assert metadata.scalar_keys == ["observation.state", "action"]
    assert metadata.features["observation.state"]["shape"] == [28]
    assert metadata.features["action"]["shape"] == [28]
    assert len(metadata.features["observation.state"]["names"]) == 28
    assert metadata.features[VIDEO_KEYS[0]]["shape"] == [16, 16, 3]
    assert metadata.path == str(root.resolve())

    first, second = result.episodes
    assert first.tasks == ["Hang the mugs on the mug rack."]
    assert first.length == 3
    assert first.duration_seconds == round(3 / 25.0, 6)
    assert first.data_file == "episode_0000000.hdf5"
    assert list(first.video_files) == VIDEO_KEYS
    assert first.subtasks == []
    assert second.tasks == ["Hang the second mug."]
    assert second.length == 4
    assert second.duration_seconds == round(4 / 25.0, 6)

    for episode in result.episodes:
        for video_key in VIDEO_KEYS:
            relative = episode.video_files[video_key]
            assert relative.startswith(".robodojo_hdf5_cache/")
            cached = root / relative
            assert cached.is_file() and cached.stat().st_size > 0
            assert episode.video_start_seconds[video_key] == 0.0
            assert episode.video_end_seconds[video_key] == episode.duration_seconds

    frames = result.frames[0]
    assert [frame.timestamp for frame in frames] == [0.0, 0.04, 0.08]
    assert frames[0].observation_state == expected_signal_vector("state", 0)
    assert frames[0].action == expected_signal_vector("action", 0)
    assert frames[2].action == expected_signal_vector("action", 2)


def test_robodojo_hdf5_adapter_opens_through_default_registry(tmp_path: Path) -> None:
    root = _copy_fixture(tmp_path, "robodojo_hdf5_registry")
    registry = FormatRegistry.default()
    assert registry.probe_dataset(root) == "robodojo_hdf5"

    adapter = registry.open_dataset(root)
    hinted = registry.open_dataset(root, format_hint="robodojo_hdf5@v1.0")
    unversioned = registry.open_dataset(root, format_hint="robodojo_hdf5")
    assert isinstance(adapter, RoboDojoHDF5DatasetAdapter)
    assert isinstance(hinted, RoboDojoHDF5DatasetAdapter)
    assert isinstance(unversioned, RoboDojoHDF5DatasetAdapter)
    assert adapter.metadata() == hinted.metadata() == unversioned.metadata()

    info = next(item for item in registry.list_formats() if item.id == "robodojo_hdf5")
    assert info.format_version == "v1.0"
    assert info.capabilities is not None and info.capabilities["supports_video"] is True
    assert info.capabilities["can_export"] is False
    assert info.sidecar_requirements == []
    assert "data_format_version_supported" in info.validation_rules

    adapter.episode(0)
    summary = adapter.list_episodes()[0]
    for relative in summary.video_files.values():
        assert (root / relative).is_file()


def test_robodojo_hdf5_single_file_root_and_concatenation_order(tmp_path: Path) -> None:
    episode_path = write_robodojo_episode(
        tmp_path / "single" / "episode_0000000.hdf5",
        length=2,
    )
    adapter = RoboDojoHDF5DatasetAdapter(episode_path)
    metadata = adapter.metadata()
    assert adapter.root == episode_path.parent
    assert metadata.path == str(episode_path.parent)
    assert metadata.total_episodes == 1
    assert metadata.total_frames == 2

    summary = adapter.episode(0)
    assert summary.data_file == "episode_0000000.hdf5"
    frames = adapter.read_episode_frames(0)
    assert len(frames) == 2
    assert len(frames[0].observation_state) == 28
    assert len(frames[0].action) == 28
    assert frames[0].observation_state == expected_signal_vector("state", 0)
    assert frames[0].action == expected_signal_vector("action", 0)
    assert frames[1].timestamp == round(1 / 25.0, 6)


def test_robodojo_hdf5_rejects_unsupported_version(tmp_path: Path) -> None:
    root = _copy_fixture(tmp_path, "robodojo_hdf5_future_version")
    episode_path = root / "episode_0000000.hdf5"
    with h5py.File(episode_path, "r+") as file:
        del file["data_format_version"]
        file.create_dataset("data_format_version", data=b"v2.0")

    registry = FormatRegistry.default()
    assert registry.probe_dataset(root) == "robodojo_hdf5"
    with pytest.raises(UnsupportedAdapterVersionError) as exc_info:
        registry.open_dataset(root)
    message = str(exc_info.value)
    assert "robodojo_hdf5" in message
    assert "v2.0" in message
    assert "v1.0" in message
    assert "episode_0000000.hdf5" in message

    with pytest.raises(UnsupportedAdapterVersionError):
        registry.open_dataset(root, format_hint="robodojo_hdf5@v1.0")


def test_robodojo_hdf5_rejects_missing_and_unexpected_schema(tmp_path: Path) -> None:
    missing_version = _copy_fixture(tmp_path, "robodojo_hdf5_missing_version")
    with h5py.File(missing_version / "episode_0000000.hdf5", "r+") as file:
        del file["data_format_version"]
    with pytest.raises(CorruptDatasetError) as exc_info:
        RoboDojoHDF5DatasetAdapter(missing_version)
    message = str(exc_info.value)
    assert "episode_0000000.hdf5" in message
    assert "data_format_version" in message

    missing_field = _copy_fixture(tmp_path, "robodojo_hdf5_missing_field")
    with h5py.File(missing_field / "episode_0000000.hdf5", "r+") as file:
        del file["state/right_ee_poses"]
    with pytest.raises(CorruptDatasetError, match="right_ee_poses"):
        RoboDojoHDF5DatasetAdapter(missing_field)

    unexpected_field = _copy_fixture(tmp_path, "robodojo_hdf5_unexpected_field")
    with h5py.File(unexpected_field / "episode_0000000.hdf5", "r+") as file:
        file.create_dataset("state/extra", data=np.zeros((3, 2)))
    with pytest.raises(CorruptDatasetError, match="unsupported") as exc_info:
        RoboDojoHDF5DatasetAdapter(unexpected_field)
    assert "extra" in str(exc_info.value)

    wrong_width = _copy_fixture(tmp_path, "robodojo_hdf5_wrong_width")
    with h5py.File(wrong_width / "episode_0000000.hdf5", "r+") as file:
        del file["state/left_arm_joint_states"]
        file.create_dataset(
            "state/left_arm_joint_states",
            data=np.zeros((3, 5), dtype=np.float64),
        )
    with pytest.raises(CorruptDatasetError, match="shape") as exc_info:
        RoboDojoHDF5DatasetAdapter(wrong_width)
    assert "left_arm_joint_states" in str(exc_info.value)

    empty_instruction = _copy_fixture(tmp_path, "robodojo_hdf5_empty_instruction")
    with h5py.File(empty_instruction / "episode_0000000.hdf5", "r+") as file:
        del file["instruction"]
        file.create_dataset("instruction", data=b"   ")
    with pytest.raises(CorruptDatasetError, match="instruction"):
        RoboDojoHDF5DatasetAdapter(empty_instruction)


def test_robodojo_hdf5_rejects_inconsistent_episode_layout(tmp_path: Path) -> None:
    root = _copy_fixture(tmp_path, "robodojo_hdf5_inconsistent_frequency")
    with h5py.File(root / "episode_0000001.hdf5", "r+") as file:
        del file["additional_info/frequency"]
        file["additional_info"].create_dataset("frequency", data=np.int64(30))
    with pytest.raises(CorruptDatasetError, match="frequency") as exc_info:
        RoboDojoHDF5DatasetAdapter(root)
    assert "episode_0000001.hdf5" in str(exc_info.value)

    cameras = _copy_fixture(tmp_path, "robodojo_hdf5_inconsistent_cameras")
    with h5py.File(cameras / "episode_0000001.hdf5", "r+") as file:
        del file["vision/cam_right_wrist"]
    with pytest.raises(CorruptDatasetError, match="camera layout"):
        RoboDojoHDF5DatasetAdapter(cameras)


def test_robodojo_hdf5_rejects_corrupt_jpeg_and_non_finite_signals(
    tmp_path: Path,
) -> None:
    corrupt_later_frame = tmp_path / "jpeg_later" / "dataset"
    episode_path = write_robodojo_episode(
        corrupt_later_frame / "episode_0000000.hdf5",
        length=3,
    )
    with h5py.File(episode_path, "r+") as file:
        file["vision/cam_head/colors"][1] = b"\xff\xd8\xff\xd9"
    adapter = RoboDojoHDF5DatasetAdapter(corrupt_later_frame)
    with pytest.raises(CorruptDatasetError) as exc_info:
        adapter.episode(0)
    message = str(exc_info.value)
    assert "vision/cam_head/colors[1]" in message
    assert "decodable JPEG" in message

    corrupt_first_frame = tmp_path / "jpeg_first" / "dataset"
    episode_path = write_robodojo_episode(
        corrupt_first_frame / "episode_0000000.hdf5",
        length=2,
    )
    with h5py.File(episode_path, "r+") as file:
        file["vision/cam_head/colors"][0] = b"not-a-jpeg"
    with pytest.raises(CorruptDatasetError, match="JPEG"):
        RoboDojoHDF5DatasetAdapter(corrupt_first_frame)

    non_finite = tmp_path / "non_finite" / "dataset"
    episode_path = write_robodojo_episode(
        non_finite / "episode_0000000.hdf5",
        length=2,
    )
    with h5py.File(episode_path, "r+") as file:
        file["state/left_arm_joint_states"][1, 2] = np.nan
    adapter = RoboDojoHDF5DatasetAdapter(non_finite)
    with pytest.raises(CorruptDatasetError, match="non-finite") as exc_info:
        adapter.read_episode_frames(0)
    assert "state/left_arm_joint_states" in str(exc_info.value)


def test_robodojo_hdf5_opens_as_existing_project(tmp_path: Path) -> None:
    from robot_data_studio.projects.service import ProjectService

    root = _copy_fixture(tmp_path, "robodojo_hdf5_project")
    service = ProjectService(tmp_path / "artifacts")
    project = service.create(str(root))
    assert project.dataset.format == "robodojo_hdf5"
    assert project.dataset.version == "v1.0"
    assert project.dataset.total_episodes == 2
    assert project.dataset.total_frames == 7
    frames = service.reader(project.id).read_episode_frames(0)
    assert len(frames) == 3
    assert len(frames[0].observation_state) == 28


def test_robodojo_hdf5_rejects_non_hdf5_input(tmp_path: Path) -> None:
    broken = tmp_path / "broken.hdf5"
    broken.write_text("not an HDF5 file", encoding="utf-8")
    registry = FormatRegistry.default()
    assert registry.probe_dataset(broken) is None
    with pytest.raises(UnsupportedDatasetFormat):
        registry.open_dataset(broken)
    with pytest.raises(CorruptDatasetError, match="HDF5"):
        registry.open_dataset(broken, format_hint="robodojo_hdf5")

    directory = tmp_path / "broken_dir"
    directory.mkdir()
    shutil.copy(broken, directory / "broken.hdf5")
    assert registry.probe_dataset(directory) is None
    with pytest.raises(CorruptDatasetError, match="HDF5"):
        registry.open_dataset(directory, format_hint="robodojo_hdf5")
