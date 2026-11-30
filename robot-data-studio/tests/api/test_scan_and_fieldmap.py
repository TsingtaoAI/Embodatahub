from pathlib import Path

from fastapi.testclient import TestClient

from apps.api.main import create_app

from tests.formats.test_mapped_hdf5 import PRIVATE_MAPPING, write_private_episode


def test_scan_endpoint_returns_rows(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path / "artifacts"))
    mapped = tmp_path / "data" / "private_mapped"
    write_private_episode(mapped, 1, frames=5)

    response = client.post("/api/datasets/scan", json={"path": str(tmp_path / "data")})

    assert response.status_code == 200
    payload = response.json()
    assert payload["dataset_count"] == 0
    assert payload["unmapped_count"] == 1
    assert payload["datasets"][0]["kind"] == "unmapped_hdf5"
    assert payload["datasets"][0]["size_bytes"] > 0


def test_scan_endpoint_reports_missing_path(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path / "artifacts"))

    response = client.post("/api/datasets/scan", json={"path": str(tmp_path / "nope")})

    assert response.status_code == 404


def test_inspect_endpoint_suggests_private_layout(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path / "artifacts"))
    root = tmp_path / "private"
    write_private_episode(root, 1, frames=5)

    response = client.get("/api/datasets/inspect", params={"path": str(root)})

    assert response.status_code == 200
    payload = response.json()
    assert payload["file_count"] == 1
    assert payload["suggestions"]["action"] == "actions/cmd"
    assert payload["suggestions"]["state"] == "robot/joint_position"
    assert payload["existing_fieldmap"] is None
    assert payload["fieldmap_path"] == str(root / "fieldmap.json")


def test_inspect_endpoint_reports_missing_path(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path / "artifacts"))

    response = client.get("/api/datasets/inspect", params={"path": str(tmp_path / "nope")})

    assert response.status_code == 404


def test_fieldmap_get_is_404_before_anything_is_saved(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path / "artifacts"))
    root = tmp_path / "private"
    write_private_episode(root, 1, frames=5)

    response = client.get("/api/datasets/fieldmap", params={"path": str(root)})

    assert response.status_code == 404


def test_fieldmap_put_rejects_mapping_that_cannot_read(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path / "artifacts"))
    root = tmp_path / "private"
    write_private_episode(root, 1, frames=5)

    response = client.put(
        "/api/datasets/fieldmap",
        json={
            "path": str(root),
            "mapping": PRIVATE_MAPPING.model_copy(
                update={"action_dataset": "does/not/exist"}
            ).model_dump(),
        },
    )

    assert response.status_code == 400
    # 读不通就不落盘, 免得留下一份坏 sidecar。
    assert not (root / "fieldmap.json").exists()


def test_fieldmap_put_then_get_roundtrip(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path / "artifacts"))
    root = tmp_path / "private"
    write_private_episode(root, 1, frames=5)
    write_private_episode(root, 2, frames=6)

    saved = client.put(
        "/api/datasets/fieldmap",
        json={"path": str(root), "mapping": PRIVATE_MAPPING.model_dump()},
    )

    assert saved.status_code == 200
    assert saved.json()["episode_count"] == 2
    assert saved.json()["fieldmap_path"] == str(root / "fieldmap.json")

    loaded = client.get("/api/datasets/fieldmap", params={"path": str(root)})
    assert loaded.status_code == 200
    assert loaded.json()["action_dataset"] == "actions/cmd"
    assert loaded.json()["fps"] == 25.0


def test_fieldmap_makes_a_private_hdf5_importable(tmp_path: Path) -> None:
    """这是整条链路的兑现点: 映射一次之后, 私有格式就能走完整 pipeline。"""
    client = TestClient(create_app(artifact_root=tmp_path / "artifacts"))
    root = tmp_path / "private"
    write_private_episode(root, 1, frames=5)
    write_private_episode(root, 2, frames=7)

    before = client.post("/api/projects", json={"path": str(root)})
    assert before.status_code == 400

    client.put(
        "/api/datasets/fieldmap",
        json={"path": str(root), "mapping": PRIVATE_MAPPING.model_dump()},
    )

    after = client.post("/api/projects", json={"path": str(root)})
    assert after.status_code == 201
    project = after.json()
    assert project["dataset"]["format"] == "mapped_hdf5"
    assert project["dataset"]["total_episodes"] == 2
    assert project["dataset"]["total_frames"] == 12

    episodes = client.get(f"/api/projects/{project['id']}/episodes")
    assert [item["length"] for item in episodes.json()] == [5, 7]

    frames = client.get(f"/api/projects/{project['id']}/episodes/1/frames")
    assert frames.status_code == 200
    assert len(frames.json()) == 7


def test_scan_endpoint_flags_a_mapped_dataset_as_ready(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path / "artifacts"))
    data_root = tmp_path / "data"
    root = data_root / "private"
    write_private_episode(root, 1, frames=5)
    client.put(
        "/api/datasets/fieldmap",
        json={"path": str(root), "mapping": PRIVATE_MAPPING.model_dump()},
    )

    payload = client.post("/api/datasets/scan", json={"path": str(data_root)}).json()

    assert payload["dataset_count"] == 1
    assert payload["unmapped_count"] == 0
    assert payload["datasets"][0]["has_fieldmap"] is True
    assert payload["datasets"][0]["duration_seconds"] == 0.2
