from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from robot_data_studio.quality.multimodal_evidence import (
    AlignmentThresholds,
    AlignmentThresholdStore,
    SensorTruthAdapterContract,
    SensorTruthAdapterStore,
)

from apps.api.main import create_app

SAMPLE = Path("data/samples/lerobot-pusht").resolve()


def _client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(artifact_root=tmp_path / "artifacts"))


def _create_project(client: TestClient) -> str:
    response = client.post("/api/projects", json={"path": str(SAMPLE)})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _project_dir(tmp_path: Path, project_id: str) -> Path:
    return tmp_path / "artifacts" / "projects" / project_id


def _register_adapter(tmp_path: Path, adapter_id: str = "truth-a", version: str = "v1") -> None:
    store = SensorTruthAdapterStore(tmp_path / "artifacts")
    store.register(
        adapter_id,
        SensorTruthAdapterContract(
            version=version,
            truth_schema="v2-sensor-truth@1",
            required_fields=("sensor_id", "timestamp_seconds"),
            modality_bindings={"tactile": "ft-0"},
        ),
    )


def _save_thresholds(
    tmp_path: Path,
    project_id: str,
    *,
    version: str = "t1",
    min_match_quality: float = 0.8,
) -> None:
    AlignmentThresholdStore(tmp_path / "artifacts").save(
        project_id,
        AlignmentThresholds(
            version=version,
            min_match_quality=min_match_quality,
            time_tolerance_seconds=0.02,
        ),
    )


def _write_bindings(project_dir: Path, multimodal: Any) -> None:
    path = project_dir / "governance" / "bindings.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"schema_version": 1, "multimodal": multimodal}),
        encoding="utf-8",
    )


def _write_episode_result(
    project_dir: Path,
    episode_index: int,
    payload: dict[str, Any],
) -> None:
    path = (
        project_dir
        / "governance"
        / "multimodal"
        / "episodes"
        / f"{episode_index}.json"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"schema_version": 1, **payload}), encoding="utf-8"
    )


def _aligned_result() -> dict[str, Any]:
    return {
        "alignment": {
            "status": "success",
            "offset_seconds": 0.01,
            "match_quality": 0.95,
            "evidence_refs": ["alignment-evidence"],
        },
        "decisions": {
            "contact": {
                "status": "recorded",
                "decision": "contact",
                "evidence_refs": ["tactile-contact"],
                "confidence": 0.9,
                "limitations": ["single sensor"],
            },
            "slip": {
                "status": "recorded",
                "decision": "slip",
                "evidence_refs": ["tactile-slip"],
                "confidence": 0.75,
            },
        },
        "evidence_refs": ["episode-evidence"],
    }


def test_aligned_evidence_returns_adapter_thresholds_and_decisions(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    project_dir = _project_dir(tmp_path, project_id)
    _register_adapter(tmp_path)
    _save_thresholds(tmp_path, project_id)
    _write_bindings(project_dir, {"adapter_id": "truth-a", "version": "v1"})
    _write_episode_result(project_dir, 0, _aligned_result())

    response = client.get(
        f"/api/projects/{project_id}/episodes/0/multimodal-evidence"
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "recorded"
    assert body["adapter"]["status"] == "available"
    assert body["adapter"]["adapter_id"] == "truth-a"
    assert body["adapter"]["version"] == "v1"
    assert body["adapter"]["truth_schema"] == "v2-sensor-truth@1"
    assert body["thresholds"]["status"] == "recorded"
    assert body["thresholds"]["version"] == "t1"
    assert body["thresholds"]["min_match_quality"] == 0.8
    assert body["thresholds"]["time_tolerance_seconds"] == 0.02
    assert body["alignment"]["status"] == "success"
    assert body["alignment"]["recorded_status"] == "success"
    assert body["alignment"]["offset_seconds"] == 0.01
    assert body["alignment"]["match_quality"] == 0.95
    assert body["alignment"]["adapter_version"] == "v1"
    assert body["alignment"]["threshold_version"] == "t1"
    assert body["contact"]["status"] == "recorded"
    assert body["contact"]["decision"] == "contact"
    assert body["contact"]["confidence"] == 0.9
    assert body["contact"]["evidence_refs"] == ["tactile-contact"]
    assert body["contact"]["limitations"] == ["single sensor"]
    assert body["contact"]["adapter_version"] == "v1"
    assert body["contact"]["threshold_version"] == "t1"
    assert body["contact"]["offset_seconds"] == 0.01
    assert body["slip"]["status"] == "recorded"
    assert body["slip"]["decision"] == "slip"
    assert "alignment-evidence" in body["evidence_refs"]
    assert "episode-evidence" in body["evidence_refs"]


def test_missing_binding_returns_explicit_unavailable(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    _register_adapter(tmp_path)
    _save_thresholds(tmp_path, project_id)

    response = client.get(
        f"/api/projects/{project_id}/episodes/0/multimodal-evidence"
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "unavailable"
    assert body["adapter"]["status"] == "unavailable"
    assert "no multimodal adapter binding" in body["adapter"]["reason"]
    assert body["decisions"]["contact"]["status"] == "indeterminate"
    assert body["decisions"]["contact"]["decision"] is None
    assert body["contact"]["decision"] is None
    assert body["slip"]["decision"] is None
    assert body["alignment"]["evidence_refs"] == []

    explicit = client.get(
        f"/api/projects/{project_id}/episodes/0/multimodal-evidence",
        params={"adapter_id": "truth-a", "version": "v1"},
    )
    assert explicit.status_code == 200, explicit.text
    explicit_body = explicit.json()
    assert explicit_body["adapter"]["status"] == "available"
    assert explicit_body["status"] == "not_recorded"
    assert explicit_body["selection"]["source"] == "explicit"


def test_multiple_adapter_candidates_require_selector(tmp_path: Path) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    project_dir = _project_dir(tmp_path, project_id)
    _register_adapter(tmp_path)
    _save_thresholds(tmp_path, project_id)
    _write_bindings(
        project_dir,
        {
            "candidates": [
                {"adapter_id": "truth-a", "version": "v1"},
                {"adapter_id": "truth-b", "version": "v1"},
            ]
        },
    )

    ambiguous = client.get(
        f"/api/projects/{project_id}/episodes/0/multimodal-evidence"
    )
    assert ambiguous.status_code == 200, ambiguous.text
    body = ambiguous.json()
    assert body["status"] == "unavailable"
    assert "multiple multimodal adapter candidates" in body["reason"]
    assert len(body["selection"]["candidates"]) == 2

    selected = client.get(
        f"/api/projects/{project_id}/episodes/0/multimodal-evidence",
        params={"adapter_id": "truth-a", "version": "v1"},
    )
    assert selected.status_code == 200, selected.text
    assert selected.json()["adapter"]["status"] == "available"


def test_unregistered_adapter_version_is_unavailable(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    project_dir = _project_dir(tmp_path, project_id)
    _register_adapter(tmp_path, version="v1")
    _save_thresholds(tmp_path, project_id)
    _write_bindings(project_dir, {"adapter_id": "truth-a", "version": "v9"})

    response = client.get(
        f"/api/projects/{project_id}/episodes/0/multimodal-evidence"
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "unavailable"
    assert body["adapter"]["status"] == "unavailable"
    assert body["adapter"]["version"] == "v9"
    assert body["decisions"]["contact"]["status"] == "indeterminate"
    assert body["decisions"]["contact"]["decision"] is None


def test_missing_thresholds_keeps_decisions_indeterminate(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    project_dir = _project_dir(tmp_path, project_id)
    _register_adapter(tmp_path)
    _write_bindings(project_dir, {"adapter_id": "truth-a", "version": "v1"})
    _write_episode_result(project_dir, 0, _aligned_result())

    response = client.get(
        f"/api/projects/{project_id}/episodes/0/multimodal-evidence"
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "indeterminate"
    assert body["adapter"]["status"] == "available"
    assert body["thresholds"]["status"] == "unavailable"
    assert body["alignment"]["status"] == "indeterminate"
    assert body["contact"]["status"] == "indeterminate"
    assert body["contact"]["decision"] is None
    assert body["slip"]["decision"] is None


def test_no_alignment_record_is_not_recorded(tmp_path: Path) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    project_dir = _project_dir(tmp_path, project_id)
    _register_adapter(tmp_path)
    _save_thresholds(tmp_path, project_id)
    _write_bindings(project_dir, {"adapter_id": "truth-a", "version": "v1"})

    response = client.get(
        f"/api/projects/{project_id}/episodes/0/multimodal-evidence"
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "not_recorded"
    assert body["alignment"]["status"] == "not_recorded"
    assert "no multimodal alignment result" in body["reason"]
    assert body["contact"]["status"] == "indeterminate"
    assert body["contact"]["decision"] is None
    assert body["selection"]["source"] == "binding"


def test_unaligned_evidence_is_indeterminate(tmp_path: Path) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    project_dir = _project_dir(tmp_path, project_id)
    _register_adapter(tmp_path)
    _save_thresholds(tmp_path, project_id)
    _write_bindings(project_dir, {"adapter_id": "truth-a", "version": "v1"})
    _write_episode_result(
        project_dir,
        0,
        {
            "alignment": {
                "status": "partial",
                "offset_seconds": 0.01,
                "match_quality": 0.5,
                "unaligned_intervals": [["0.2", "0.3"]],
                "evidence_refs": ["alignment-evidence"],
            },
            "decisions": {
                "contact": {
                    "status": "recorded",
                    "decision": "contact",
                    "evidence_refs": ["should-not-leak"],
                }
            },
        },
    )

    response = client.get(
        f"/api/projects/{project_id}/episodes/0/multimodal-evidence"
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "indeterminate"
    assert body["alignment"]["status"] == "partial"
    assert body["alignment"]["recorded_status"] == "partial"
    assert body["alignment"]["unaligned_intervals"] == [["0.2", "0.3"]]
    assert body["contact"]["status"] == "indeterminate"
    assert body["contact"]["decision"] is None
    assert "should-not-leak" not in body["contact"]["evidence_refs"]
    assert body["slip"]["decision"] is None

    missing_episode = client.get(
        f"/api/projects/{project_id}/episodes/999999999/multimodal-evidence"
    )
    assert missing_episode.status_code == 422, missing_episode.text
    assert missing_episode.json()["field"] == "episode_index"
