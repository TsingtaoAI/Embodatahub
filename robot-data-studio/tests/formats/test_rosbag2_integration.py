from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from robot_data_studio.formats import (
    FormatRegistry,
    Rosbag2DatasetAdapter,
    Rosbag2FieldMapping,
    UnsupportedDatasetFormat,
    save_rosbag2_field_mapping,
)
from robot_data_studio.metadata_scan import MetadataScanner

from apps.api.main import create_app
from tests.formats.test_rosbag2_reader import (
    JOINT_STATE_TOPIC,
    JOINT_STATE_TYPE,
    joint_series,
    write_bag,
    write_metadata,
    write_split_bag,
)


def test_registry_probes_and_opens_rosbag2_by_path_and_hint(tmp_path: Path) -> None:
    bag = write_bag(
        tmp_path / "run_0.db3",
        topics=[(JOINT_STATE_TOPIC, JOINT_STATE_TYPE)],
        series={JOINT_STATE_TOPIC: joint_series(4)},
    )
    registry = FormatRegistry.default()

    assert registry.probe_dataset(str(bag)) == "rosbag2_sqlite"
    assert registry.open_dataset(str(bag)).metadata().format == "rosbag2_sqlite"
    assert registry.open_dataset(str(bag), "rosbag2").metadata().total_episodes == 1
    assert registry.open_dataset(str(bag), "db3").metadata().total_frames == 4

    info = next(item for item in registry.list_formats() if item.id == "rosbag2_sqlite")
    assert info.label == "ROS2 rosbag2 (SQLite)"
    assert info.profile == "rosbag2"
    assert info.can_import is True
    assert info.can_export is False


def test_registry_does_not_claim_non_rosbag_sqlite(tmp_path: Path) -> None:
    import sqlite3

    other = tmp_path / "other.db3"
    connection = sqlite3.connect(other)
    try:
        connection.execute("CREATE TABLE stuff (id INTEGER PRIMARY KEY)")
        connection.commit()
    finally:
        connection.close()

    assert FormatRegistry.default().probe_dataset(str(other)) is None


def test_rosbag2_is_not_an_export_target_but_training_export_still_works(
    tmp_path: Path,
) -> None:
    bag = write_bag(
        tmp_path / "run_0.db3",
        topics=[(JOINT_STATE_TOPIC, JOINT_STATE_TYPE)],
        series={JOINT_STATE_TOPIC: joint_series(6)},
    )
    registry = FormatRegistry.default()
    adapter = registry.open_dataset(str(bag))

    with pytest.raises(UnsupportedDatasetFormat):
        registry.export_dataset(
            adapter=adapter,
            target_format="rosbag2_sqlite",
            episode_indexes=[0],
            output_root=tmp_path / "rejected",
        )

    result = registry.export_dataset(
        adapter=adapter,
        target_format="act_hdf5",
        episode_indexes=[0],
        output_root=tmp_path / "exported" / "episode",
    )
    assert result.format == "act_hdf5"
    assert result.output_path.is_file()
    assert result.report_path.is_file()


def test_scanner_reports_rosbag2_file_and_sidecar(tmp_path: Path) -> None:
    bag = write_bag(
        tmp_path / "run_0.db3",
        topics=[(JOINT_STATE_TOPIC, JOINT_STATE_TYPE)],
        series={JOINT_STATE_TOPIC: joint_series(4)},
    )

    result = MetadataScanner().scan(bag)

    assert len(result.datasets) == 1
    row = result.datasets[0]
    assert row.kind == "dataset"
    assert row.format == "rosbag2_sqlite"
    assert row.format_label == "ROS2 rosbag2 (SQLite)"
    assert row.total_episodes == 1
    assert row.total_frames == 4
    assert row.fps == 10.0
    assert row.duration_seconds == 0.4
    assert row.video_keys == []
    assert row.scalar_keys == ["observation.state", "action"]
    assert row.has_fieldmap is False
    assert row.error is None

    save_rosbag2_field_mapping(bag, Rosbag2FieldMapping(robot_type="lite6"))
    rescanned = MetadataScanner().scan(bag)
    assert rescanned.datasets[0].has_fieldmap is True


def test_scanner_reports_bag_directory_and_loose_bags(tmp_path: Path) -> None:
    bag_dir = write_split_bag(tmp_path / "split_bag")
    (tmp_path / "notes.txt").write_text("not a dataset", encoding="utf-8")

    result = MetadataScanner().scan(tmp_path)
    assert [row.name for row in result.datasets] == ["split_bag"]
    row = result.datasets[0]
    assert row.format == "rosbag2_sqlite"
    assert row.total_episodes == 1
    assert row.total_frames == 8
    assert row.fps == 10.0
    assert row.has_fieldmap is False

    save_rosbag2_field_mapping(bag_dir, Rosbag2FieldMapping())
    assert MetadataScanner().scan(tmp_path).datasets[0].has_fieldmap is True

    loose_dir = tmp_path / "loose"
    for name, frames in (("b.db3", 3), ("a.db3", 4)):
        write_bag(
            loose_dir / name,
            topics=[(JOINT_STATE_TOPIC, JOINT_STATE_TYPE)],
            series={JOINT_STATE_TOPIC: joint_series(frames)},
        )
    loose_result = MetadataScanner().scan(loose_dir)
    assert loose_result.dataset_count == 1
    assert loose_result.datasets[0].total_episodes == 2
    assert loose_result.datasets[0].total_frames == 7


def test_api_formats_reports_rosbag2_sqlite(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path / "artifacts"))

    response = client.get("/api/formats")

    assert response.status_code == 200
    formats = {item["id"]: item for item in response.json()}
    assert formats["rosbag2_sqlite"]["label"] == "ROS2 rosbag2 (SQLite)"
    assert formats["rosbag2_sqlite"]["can_import"] is True
    assert formats["rosbag2_sqlite"]["can_export"] is False


def test_directory_scan_endpoint_reports_rosbag2(tmp_path: Path) -> None:
    data = tmp_path / "data"
    write_bag(
        data / "run_0.db3",
        topics=[(JOINT_STATE_TOPIC, JOINT_STATE_TYPE)],
        series={JOINT_STATE_TOPIC: joint_series(4)},
    )
    client = TestClient(create_app(artifact_root=tmp_path / "artifacts"))

    response = client.post("/api/datasets/scan", json={"path": str(data)})

    assert response.status_code == 200
    payload = response.json()
    assert payload["dataset_count"] == 1
    assert payload["datasets"][0]["format"] == "rosbag2_sqlite"
    assert payload["datasets"][0]["total_frames"] == 4


def test_rosbag2_directory_with_metadata_is_exportable_source(tmp_path: Path) -> None:
    bag_dir = tmp_path / "bag"
    write_bag(
        bag_dir / "seg_0.db3",
        topics=[(JOINT_STATE_TOPIC, JOINT_STATE_TYPE)],
        series={JOINT_STATE_TOPIC: joint_series(4)},
    )
    write_metadata(
        bag_dir,
        relative_file_paths=["seg_0.db3"],
        topics=[{"name": JOINT_STATE_TOPIC, "type": JOINT_STATE_TYPE, "message_count": 4}],
    )
    adapter = Rosbag2DatasetAdapter(bag_dir)
    assert isinstance(adapter, Rosbag2DatasetAdapter)
    assert adapter.metadata().total_episodes == 1
