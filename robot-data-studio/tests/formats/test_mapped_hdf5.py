from pathlib import Path

import h5py
import numpy as np

from robot_data_studio.formats.hdf5_inspect import describe_hdf5
from robot_data_studio.formats.mapped_hdf5 import (
    HDF5FieldMapping,
    MappedHDF5DatasetAdapter,
    fieldmap_path,
    load_field_mapping,
    save_field_mapping,
)
from robot_data_studio.formats.registry import FormatRegistry


PRIVATE_MAPPING = HDF5FieldMapping(
    episode_glob="**/traj_*.hdf5",
    action_dataset="actions/cmd",
    state_dataset="robot/joint_position",
    timestamp_dataset="robot/timestamps",
    fps=25.0,
    robot_type="private_arm",
)


def write_private_episode(root: Path, index: int, frames: int) -> Path:
    """一文件一集, schema 与任何内置 adapter 都不同。"""
    path = root / f"traj_{index:03d}.hdf5"
    path.parent.mkdir(parents=True, exist_ok=True)
    with h5py.File(path, "w") as file:
        file.create_dataset(
            "actions/cmd", data=np.full((frames, 7), float(index), dtype=np.float32)
        )
        file.create_dataset(
            "robot/joint_position", data=np.full((frames, 7), float(index), dtype=np.float32)
        )
        file.create_dataset("robot/timestamps", data=np.arange(frames) / 25.0)
    return path


def write_act_shaped_episode(root: Path, index: int, frames: int) -> Path:
    """ACT 形态: 顶层 action + observations/qpos, 一文件一集。"""
    path = root / f"episode_{index:06d}.hdf5"
    path.parent.mkdir(parents=True, exist_ok=True)
    with h5py.File(path, "w") as file:
        file.create_dataset("action", data=np.zeros((frames, 7), dtype=np.float32))
        file.create_dataset("observations/qpos", data=np.zeros((frames, 7), dtype=np.float32))
    return path


def write_grouped_file(path: Path, episodes: int = 3) -> Path:
    """一文件多集: data/demo_0, data/demo_1 ... 每集帧数递增, 便于校验下标对应。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with h5py.File(path, "w") as file:
        data = file.create_group("data")
        for index in range(episodes):
            frames = 4 + index
            demo = data.create_group(f"demo_{index}")
            demo.create_dataset("actions", data=np.zeros((frames, 3), dtype=np.float32))
            demo.create_dataset("obs/qpos", data=np.zeros((frames, 3), dtype=np.float32))
            demo.create_dataset("obs/timestamp", data=np.arange(frames) / 20.0)
    return path


def test_fieldmap_path_follows_root_shape(tmp_path: Path) -> None:
    directory = tmp_path / "private"
    directory.mkdir()
    assert fieldmap_path(directory) == directory / "fieldmap.json"

    single = tmp_path / "episode_000.hdf5"
    single.touch()
    assert fieldmap_path(single) == tmp_path / "episode_000.hdf5.fieldmap.json"


def test_mapped_adapter_reads_glob_layout_in_natural_order(tmp_path: Path) -> None:
    root = tmp_path / "private"
    for index in (1, 2, 10):
        write_private_episode(root, index, frames=5 + index)
    save_field_mapping(root, PRIVATE_MAPPING)

    adapter = MappedHDF5DatasetAdapter(root)
    episodes = adapter.list_episodes()

    # 字典序会把 traj_010 排到 traj_002 之前, 这里必须是自然序。
    assert [Path(episode.data_file).name for episode in episodes] == [
        "traj_001.hdf5",
        "traj_002.hdf5",
        "traj_010.hdf5",
    ]
    assert [episode.length for episode in episodes] == [6, 7, 15]

    metadata = adapter.metadata()
    assert metadata.format == "mapped_hdf5"
    assert metadata.total_episodes == 3
    assert metadata.total_frames == 28
    assert metadata.fps == 25.0
    assert metadata.robot_type == "private_arm"


def test_mapped_adapter_reads_group_layout(tmp_path: Path) -> None:
    root = write_grouped_file(tmp_path / "grouped.hdf5", episodes=3)
    save_field_mapping(
        root,
        HDF5FieldMapping(
            episode_group="data/demo_*",
            action_dataset="actions",
            state_dataset="obs/qpos",
            timestamp_dataset="obs/timestamp",
            fps=20.0,
        ),
    )

    adapter = MappedHDF5DatasetAdapter(root)
    assert [episode.length for episode in adapter.list_episodes()] == [4, 5, 6]

    frames = adapter.read_episode_frames(2)
    assert len(frames) == 6
    assert frames[1].timestamp == 0.05
    assert frames[1].action == [0.0, 0.0, 0.0]


def test_mapped_adapter_synthesises_timestamps_from_fps(tmp_path: Path) -> None:
    root = tmp_path / "private"
    write_private_episode(root, 1, frames=25)
    save_field_mapping(
        root,
        PRIVATE_MAPPING.model_copy(update={"timestamp_dataset": None}),
    )

    frames = MappedHDF5DatasetAdapter(root).read_episode_frames(0)

    assert frames[1].timestamp == 0.04
    assert frames[24].timestamp == 0.96


def test_mapped_adapter_truncates_to_shortest_series(tmp_path: Path) -> None:
    root = tmp_path / "private"
    path = root / "traj_001.hdf5"
    path.parent.mkdir(parents=True, exist_ok=True)
    with h5py.File(path, "w") as file:
        file.create_dataset("actions/cmd", data=np.zeros((10, 7), dtype=np.float32))
        file.create_dataset("robot/joint_position", data=np.zeros((6, 7), dtype=np.float32))
        file.create_dataset("robot/timestamps", data=np.arange(10) / 25.0)
    save_field_mapping(root, PRIVATE_MAPPING)

    # 传感器比动作短时截到最短, 而不是抛 IndexError。
    assert len(MappedHDF5DatasetAdapter(root).read_episode_frames(0)) == 6


def test_fieldmap_takes_precedence_over_auto_detection(tmp_path: Path) -> None:
    root = write_grouped_file(tmp_path / "robomimic_shaped.hdf5", episodes=2)
    registry = FormatRegistry.default()
    assert registry.probe_dataset(root) == "robomimic_hdf5"

    save_field_mapping(
        root,
        HDF5FieldMapping(
            episode_group="data/demo_*",
            action_dataset="actions",
            state_dataset="obs/qpos",
            fps=20.0,
        ),
    )

    # 用户显式写下的映射要压过自动探测。
    assert registry.probe_dataset(root) == "mapped_hdf5"
    assert isinstance(registry.open_dataset(root), MappedHDF5DatasetAdapter)
    assert registry.open_dataset(root).metadata().fps == 20.0


def test_probe_rejects_dir_without_fieldmap(tmp_path: Path) -> None:
    root = tmp_path / "private"
    write_private_episode(root, 1, frames=5)

    assert MappedHDF5DatasetAdapter.probe(root) is False
    assert load_field_mapping(root) is None


def test_probe_rejects_mapping_that_matches_nothing(tmp_path: Path) -> None:
    root = tmp_path / "private"
    write_private_episode(root, 1, frames=5)
    save_field_mapping(root, PRIVATE_MAPPING.model_copy(update={"episode_glob": "**/nope_*.h5"}))

    assert MappedHDF5DatasetAdapter.probe(root) is False


def test_registry_lists_mapped_format_first(tmp_path: Path) -> None:
    formats = FormatRegistry.default().list_formats()
    ids = [info.id for info in formats]

    assert ids[0] == "mapped_hdf5"
    assert ids.count("mapped_hdf5") == 1


def test_describe_hdf5_suggests_mapping_for_private_layout(tmp_path: Path) -> None:
    root = tmp_path / "private"
    write_private_episode(root, 1, frames=5)
    write_private_episode(root, 2, frames=6)

    structure = describe_hdf5(root)

    assert structure.file_count == 2
    assert structure.suggestions["action"] == "actions/cmd"
    assert structure.suggestions["state"] == "robot/joint_position"
    assert structure.suggestions["timestamp"] == "robot/timestamps"
    assert structure.suggestions["image"] is None
    # 前端表单靠这份预填, 所以它必须和 suggestions 一致。
    assert structure.suggested_fieldmap.action_dataset == "actions/cmd"
    assert structure.suggested_fieldmap.state_dataset == "robot/joint_position"
    assert structure.suggested_fieldmap.timestamp_dataset == "robot/timestamps"
    assert structure.suggested_fieldmap.episode_group is None
    assert structure.suggested_fieldmap.episode_glob == "**/*.hdf5"
    assert structure.existing_fieldmap is None
    assert {node.path for node in structure.nodes} >= {
        "actions",
        "actions/cmd",
        "robot/joint_position",
    }
    assert structure.truncated is False


def test_describe_hdf5_suggests_group_layout_for_multi_episode_file(tmp_path: Path) -> None:
    root = write_grouped_file(tmp_path / "grouped.hdf5", episodes=3)

    structure = describe_hdf5(root)

    assert structure.file_count == 1
    assert structure.suggested_fieldmap.episode_group == "data/demo_*"
    assert structure.suggested_fieldmap.episode_glob == "**/*.hdf5,**/*.h5"
    # 组模式下字段名相对 data/demo_0 而言, 不能把组路径一起塞进去。
    assert structure.suggested_fieldmap.action_dataset == "actions"
    assert structure.suggested_fieldmap.state_dataset == "obs/qpos"
    assert structure.suggested_fieldmap.timestamp_dataset == "obs/timestamp"


def test_describe_hdf5_reports_existing_fieldmap(tmp_path: Path) -> None:
    root = tmp_path / "private"
    write_private_episode(root, 1, frames=5)
    save_field_mapping(root, PRIVATE_MAPPING)

    structure = describe_hdf5(root)

    assert structure.existing_fieldmap is not None
    assert structure.existing_fieldmap.action_dataset == "actions/cmd"
    assert structure.fieldmap_path == str(root / "fieldmap.json")
