"""Read-only episode action-source view through the service and API."""

from __future__ import annotations

from pathlib import Path

import h5py
import numpy as np
from fastapi.testclient import TestClient
from robot_data_studio.projects.provenance_boundary import persist_provenance_binding
from robot_data_studio.projects.service import ProjectService

from apps.api.main import create_app

RECORDED = '{"observation.state": "recorded", "action": "recorded"}'


def _write_act_episode(path: Path, frames: int = 3) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with h5py.File(path, "w") as file:
        file.create_dataset("action", data=np.zeros((frames, 2), dtype=np.float32))
        observations = file.create_group("observations")
        observations.create_dataset("qpos", data=np.zeros((frames, 2), dtype=np.float32))
        observations.create_dataset(
            "timestamp", data=np.arange(frames, dtype=np.float64) / 30.0
        )
    return path


def _dataset(root: Path, count: int = 2) -> Path:
    for index in range(count):
        _write_act_episode(root / f"episode_{index}.hdf5")
    return root


def _provenance_snapshot(service: ProjectService, project_id: str) -> dict[Path, bytes]:
    directory = service.project_artifact_dir(project_id) / "provenance"
    if not directory.is_dir():
        return {}
    return {
        path.relative_to(directory): path.read_bytes()
        for path in sorted(directory.rglob("*"))
        if path.is_file()
    }


def test_view_reports_recorded_actions_without_writing_signal_lineage(
    tmp_path: Path,
) -> None:
    dataset = _dataset(tmp_path / "dataset")
    artifacts = tmp_path / "artifacts"
    service = ProjectService(artifacts)
    service.bind_upload_provenance(str(dataset), "real", signals_json=RECORDED, asset_id="ds")
    project = service.create(str(dataset), format_hint="act_hdf5")
    before = _provenance_snapshot(service, project.id)

    records = service.provenance_action_sources(project.id)

    assert len(records) == 2
    for index, record in enumerate(records):
        assert record["episode_index"] == index
        assert record["origin"] == "real"
        assert record["action_signals"] == ["action"]
        assert record["action_source"] == "recorded"
        assert record["signal_derivations"] == {
            "observation.state": "recorded",
            "action": "recorded",
        }
    after = _provenance_snapshot(service, project.id)
    assert after == before

    client = TestClient(create_app(artifact_root=artifacts))
    api_project = client.post(
        "/api/projects",
        json={"path": str(dataset), "format_hint": "act_hdf5"},
    ).json()
    response = client.get(f"/api/projects/{api_project['id']}/provenance")
    assert response.status_code == 200
    payload = response.json()
    assert payload["project_id"] == api_project["id"]
    assert [item["action_source"] for item in payload["episodes"]] == [
        "recorded",
        "recorded",
    ]
    assert _provenance_snapshot(service, api_project["id"]) == before


def test_view_maps_estimated_and_distilled_to_estimated_and_keeps_derivations(
    tmp_path: Path,
) -> None:
    dataset = _dataset(tmp_path / "dataset", count=2)
    service = ProjectService(tmp_path / "artifacts")
    project = service.create(str(dataset), format_hint="act_hdf5")
    artifact_dir = service.project_artifact_dir(project.id) / "provenance"
    persist_provenance_binding(
        {
            "schema_version": "1.0",
            "asset_type": "episode",
            "asset_id": "0",
            "source": "real",
            "signals": [
                {"signal": "observation.state", "derivation": "recorded"},
                {"signal": "action", "derivation": "estimated"},
            ],
        },
        artifact_dir,
    )
    persist_provenance_binding(
        {
            "schema_version": "1.0",
            "asset_type": "episode",
            "asset_id": "1",
            "source": "real",
            "signals": [
                {"signal": "observation.state", "derivation": "recorded"},
                {
                    "signal": "action",
                    "derivation": "distilled",
                    "producer": {"name": "teacher", "version": "1.0"},
                    "teacher_dataset_refs": ["teacher-ds"],
                    "calibration_refs": ["calibration/action.json"],
                    "human_review_status": "approved",
                },
            ],
        },
        artifact_dir,
    )
    before = _provenance_snapshot(service, project.id)

    records = service.provenance_action_sources(project.id)

    assert [record["action_source"] for record in records] == ["estimated", "estimated"]
    assert records[0]["signal_derivations"]["action"] == "estimated"
    assert records[1]["signal_derivations"]["action"] == "distilled"
    assert _provenance_snapshot(service, project.id) == before


def test_view_reports_absent_actions_without_inventing_recorded(tmp_path: Path) -> None:
    dataset = _dataset(tmp_path / "dataset", count=1)
    service = ProjectService(tmp_path / "artifacts")
    project = service.create(str(dataset), format_hint="act_hdf5")
    persist_provenance_binding(
        {
            "schema_version": "1.0",
            "asset_type": "dataset",
            "asset_id": "0",
            "source": "real",
            "signals": [
                {"signal": "observation.state", "derivation": "recorded"},
                {"signal": "action", "derivation": "absent"},
            ],
        },
        service.project_artifact_dir(project.id) / "provenance",
    )

    records = service.provenance_action_sources(project.id)

    assert len(records) == 1
    assert records[0]["action_source"] == "absent"
    assert records[0]["signal_derivations"]["action"] == "absent"


def test_legacy_episode_without_declarations_stays_unclassified(tmp_path: Path) -> None:
    dataset = _dataset(tmp_path / "dataset", count=2)
    service = ProjectService(tmp_path / "artifacts")
    project = service.create(str(dataset), format_hint="act_hdf5")

    records = service.provenance_action_sources(project.id)

    assert [record["action_source"] for record in records] == [
        "unclassified",
        "unclassified",
    ]
    assert all(record["origin"] == "unclassified" for record in records)
    assert all(record["signal_derivations"] == {} for record in records)
    assert _provenance_snapshot(service, project.id) == {}


def test_view_json_is_read_only_and_rejects_unknown_project(tmp_path: Path) -> None:
    dataset = _dataset(tmp_path / "dataset", count=1)
    artifacts = tmp_path / "artifacts"
    client = TestClient(create_app(artifact_root=artifacts))
    project = client.post(
        "/api/projects",
        json={"path": str(dataset), "format_hint": "act_hdf5"},
    ).json()
    service = ProjectService(artifacts)

    response = client.get(f"/api/projects/{project['id']}/provenance")
    assert response.status_code == 200
    body = response.json()
    assert body == {
        "project_id": project["id"],
        "episodes": [
            {
                "episode_index": 0,
                "episode_id": "0",
                "origin": "unclassified",
                "provenance_ref": None,
                "provenance_sha256": None,
                "signal_derivations": {},
                "action_signals": ["action"],
                "action_source": "unclassified",
            }
        ],
    }
    assert _provenance_snapshot(service, project["id"]) == {}
    missing = client.get("/api/projects/unknown/provenance")
    assert missing.status_code == 404


def test_view_accepts_explicit_action_signal_selection(tmp_path: Path) -> None:
    dataset = _dataset(tmp_path / "dataset", count=1)
    service = ProjectService(tmp_path / "artifacts")
    service.bind_upload_provenance(str(dataset), "real", signals_json=RECORDED, asset_id="ds")
    project = service.create(str(dataset), format_hint="act_hdf5")

    records = service.provenance_action_sources(project.id, action_signals=[])

    assert records[0]["action_signals"] == []
    assert records[0]["action_source"] == "absent"
    assert records[0]["signal_derivations"]["action"] == "recorded"
