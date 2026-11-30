from pathlib import Path

import pytest

from robot_data_studio.formats.mapped_hdf5 import HDF5FieldMapping, save_field_mapping
from robot_data_studio.metadata_scan import MetadataScanner

from tests.formats.test_mapped_hdf5 import (
    PRIVATE_MAPPING,
    write_act_shaped_episode,
    write_grouped_file,
    write_private_episode,
)


def test_scan_separates_datasets_from_unmapped_hdf5(tmp_path: Path) -> None:
    mapped = tmp_path / "private_mapped"
    write_private_episode(mapped, 1, frames=5)
    save_field_mapping(mapped, PRIVATE_MAPPING)

    write_private_episode(tmp_path / "private_unmapped", 1, frames=5)
    (tmp_path / "notes.txt").write_text("not a dataset", encoding="utf-8")

    result = MetadataScanner().scan(tmp_path)

    assert result.dataset_count == 1
    assert result.unmapped_count == 1
    assert [row.name for row in result.datasets] == ["private_mapped", "private_unmapped"]

    mapped_row = result.datasets[0]
    assert mapped_row.kind == "dataset"
    assert mapped_row.format == "mapped_hdf5"
    assert mapped_row.format_label == "Mapped HDF5 (field map)"
    assert mapped_row.total_episodes == 1
    assert mapped_row.total_frames == 5
    assert mapped_row.fps == 25.0
    assert mapped_row.duration_seconds == 0.2
    assert mapped_row.has_fieldmap is True
    assert mapped_row.error is None

    unmapped_row = result.datasets[1]
    assert unmapped_row.kind == "unmapped_hdf5"
    assert unmapped_row.format is None
    assert unmapped_row.has_fieldmap is False
    assert "UnsupportedDatasetFormat" in (unmapped_row.error or "")


def test_scan_skips_entries_that_are_not_data_at_all(tmp_path: Path) -> None:
    (tmp_path / "notes.txt").write_text("hello", encoding="utf-8")
    (tmp_path / "subdir").mkdir()

    result = MetadataScanner().scan(tmp_path)

    assert result.datasets == []
    assert result.dataset_count == 0


def test_scan_treats_separate_single_episode_files_as_separate_datasets(tmp_path: Path) -> None:
    for index in range(3):
        write_grouped_file(tmp_path / f"grouped_{index}.hdf5", episodes=1)

    result = MetadataScanner().scan(tmp_path)

    # robomimic 形态的文件本身就是单集数据集, 不该被合并成一行。
    assert len(result.datasets) == 3
    assert all(row.total_episodes == 1 for row in result.datasets)
    assert result.total_size_bytes == sum(
        (tmp_path / f"grouped_{index}.hdf5").stat().st_size for index in range(3)
    )


def _write_bag(path: Path, **kwargs) -> Path:
    """mcap 不在环境里时只跳过用到它的用例, 而不是让整个模块一起跳过。"""
    pytest.importorskip("mcap")
    from tests.formats.test_mcap_reader import write_bag

    return write_bag(path, **kwargs)


def test_scan_treats_a_directory_of_bags_as_one_dataset(tmp_path: Path) -> None:
    """一文件一集: 整个录包目录就是一份数据集, 而不是 N 个 1 集的数据集。"""
    _write_bag(tmp_path / "run_0.mcap", frames=6)
    _write_bag(tmp_path / "run_1.mcap", frames=4)

    result = MetadataScanner().scan(tmp_path)

    assert result.dataset_count == 1
    row = result.datasets[0]
    assert row.format == "mcap_ros2"
    assert row.format_label == "ROS2 MCAP"
    assert row.total_episodes == 2
    assert row.total_frames == 10
    assert row.has_fieldmap is False


def test_scan_sees_loose_bags_next_to_subdirectories(tmp_path: Path) -> None:
    """有子目录时 scanner 只逐个子目录看, 所以裸文件必须被单独算进来。"""
    write_private_episode(tmp_path / "private", 1, frames=5)
    save_field_mapping(tmp_path / "private", PRIVATE_MAPPING)
    _write_bag(tmp_path / "run_0.mcap", frames=3)

    result = MetadataScanner().scan(tmp_path)

    assert [(row.name, row.format) for row in result.datasets] == [
        ("private", "mapped_hdf5"),
        ("run_0.mcap", "mcap_ros2"),
    ]


def test_scan_merges_one_file_per_episode_layout_into_a_single_dataset(tmp_path: Path) -> None:
    for index in range(3):
        write_act_shaped_episode(tmp_path, index, frames=4 + index)

    result = MetadataScanner().scan(tmp_path)

    # 一文件一集: 整个 root 就是一个数据集, 而不是 3 个 1 集的数据集。
    assert len(result.datasets) == 1
    assert result.datasets[0].format == "act_hdf5"
    assert result.datasets[0].total_episodes == 3
    assert result.datasets[0].total_frames == 15


def test_scan_reports_a_private_folder_as_one_unmapped_entry(tmp_path: Path) -> None:
    root = tmp_path / "private_arm"
    write_private_episode(root, 1, frames=5)
    write_private_episode(root, 2, frames=6)

    result = MetadataScanner().scan(root)

    # 一文件一集的私有格式: 整块报一行, 用户才能给整个目录配一份字段映射。
    assert len(result.datasets) == 1
    row = result.datasets[0]
    assert row.kind == "unmapped_hdf5"
    assert row.path == str(root)
    assert row.name == "private_arm"
    assert row.has_fieldmap is False
    assert result.total_size_bytes == sum(item.stat().st_size for item in root.glob("*.hdf5"))


def test_scan_reports_a_mapped_private_folder_as_one_dataset(tmp_path: Path) -> None:
    root = tmp_path / "private_arm"
    write_private_episode(root, 1, frames=5)
    write_private_episode(root, 2, frames=6)
    save_field_mapping(root, PRIVATE_MAPPING)

    result = MetadataScanner().scan(root)

    assert result.dataset_count == 1
    row = result.datasets[0]
    assert row.path == str(root)
    assert row.format == "mapped_hdf5"
    assert row.total_episodes == 2
    assert row.total_frames == 11
    assert row.fps == 25.0
    assert row.duration_seconds == 0.44
    assert row.has_fieldmap is True


def test_scan_truncates_rows_over_limit(tmp_path: Path) -> None:
    for index in range(3):
        directory = tmp_path / f"mapped_{index}"
        write_private_episode(directory, 1, frames=5)
        save_field_mapping(directory, PRIVATE_MAPPING)

    result = MetadataScanner().scan(tmp_path, limit=2)

    assert len(result.datasets) == 2
    assert result.truncated is True
    assert result.dataset_count == 2


def test_scan_reports_missing_path(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        MetadataScanner().scan(tmp_path / "nope")


def test_scan_accepts_a_single_dataset_path(tmp_path: Path) -> None:
    root = write_grouped_file(tmp_path / "grouped.hdf5", episodes=2)
    save_field_mapping(
        root,
        HDF5FieldMapping(
            episode_group="data/demo_*",
            action_dataset="actions",
            state_dataset="obs/qpos",
            fps=20.0,
        ),
    )

    result = MetadataScanner().scan(root)

    assert len(result.datasets) == 1
    assert result.datasets[0].total_episodes == 2
    assert result.datasets[0].format == "mapped_hdf5"
