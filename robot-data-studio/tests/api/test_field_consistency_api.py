from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from robot_data_studio.quality.field_dictionary import FieldDictionaryStore

from apps.api.main import create_app

SAMPLE = Path("data/samples/lerobot-pusht").resolve()
ALL_FIELDS = ["observation.state", "action", "camera.front", "camera.back"]
ALL_RATES = {
    "observation.state": 30.0,
    "action": 30.0,
    "camera.front": 30.0,
    "camera.back": 30.0,
}
ALL_UNITS = {
    "observation.state": "rad",
    "action": "rad",
    "camera.front": "px",
    "camera.back": "px",
}


def _client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(artifact_root=tmp_path / "artifacts"))


def _create_project(client: TestClient) -> str:
    response = client.post("/api/projects", json={"path": str(SAMPLE)})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _project_dir(tmp_path: Path, project_id: str) -> Path:
    return tmp_path / "artifacts" / "projects" / project_id


def _dictionary() -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "dictionary_id": "rds-canonical-fields",
        "version": "1.0.0",
        "fields": [
            {
                "path": "observation.state",
                "semantics": "pose",
                "unit": "rad",
                "axis": "z",
                "sampling_rate_hz": 30.0,
                "range": {"min": -1.0, "max": 1.0},
                "action_target": False,
            },
            {
                "path": "action",
                "semantics": "action",
                "unit": "rad",
                "axis": "z",
                "sampling_rate_hz": 30.0,
                "range": {"min": -1.0, "max": 1.0},
                "action_target": True,
            },
            {
                "path": "camera.front",
                "semantics": "camera",
                "unit": "px",
                "axis": "image",
                "sampling_rate_hz": 30.0,
                "range": {"min": 0.0, "max": 255.0},
                "action_target": False,
            },
            {
                "path": "camera.back",
                "semantics": "camera",
                "unit": "px",
                "axis": "image",
                "sampling_rate_hz": 30.0,
                "range": {"min": 0.0, "max": 255.0},
                "action_target": False,
            },
        ],
    }


def _register_and_bind(project_dir: Path) -> None:
    store = FieldDictionaryStore(project_dir / "field-dictionaries")
    store.register(_dictionary())
    binding_path = project_dir / "governance" / "bindings.json"
    binding_path.parent.mkdir(parents=True, exist_ok=True)
    binding_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "field_dictionary": {
                    "dictionary_id": "rds-canonical-fields",
                    "version": "1.0.0",
                },
            }
        ),
        encoding="utf-8",
    )


def _observation(episode_index: int, **overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "episode_index": episode_index,
        "field_names": list(ALL_FIELDS),
        "sampling_rates_hz": dict(ALL_RATES),
        "camera_order": ["camera.front", "camera.back"],
        "units": dict(ALL_UNITS),
    }
    values.update(overrides)
    return values


def _write_observations(project_dir: Path, observations: Any) -> None:
    path = (
        project_dir / "governance" / "field-consistency" / "observations.json"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {"schema_version": 1, "observations": observations},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def test_consistent_dataset_returns_evaluated_report(tmp_path: Path) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    project_dir = _project_dir(tmp_path, project_id)
    _register_and_bind(project_dir)
    _write_observations(
        project_dir, [_observation(0), _observation(1)]
    )

    response = client.get(f"/api/projects/{project_id}/field-consistency")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "consistent"
    assert body["dictionary_id"] == "rds-canonical-fields"
    assert body["dictionary_version"] == "1.0.0"
    assert body["evaluated_episodes"] == 2
    assert body["mismatches"] == []
    assert body["source"] == "recorded"
    assert body["selection"]["source"] == "binding"


def test_unit_and_camera_order_mismatches_are_enumerated(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    project_dir = _project_dir(tmp_path, project_id)
    _register_and_bind(project_dir)
    bad_units = dict(ALL_UNITS)
    bad_units["observation.state"] = "deg"
    _write_observations(
        project_dir,
        [
            _observation(0),
            _observation(
                1,
                units=bad_units,
                camera_order=["camera.back", "camera.front"],
            ),
        ],
    )

    response = client.get(f"/api/projects/{project_id}/field-consistency")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "inconsistent"
    assert body["evaluated_episodes"] == 2
    dimensions = {(item["dimension"], item["code"]) for item in body["mismatches"]}
    assert ("unit", "unit_mismatch") in dimensions
    assert ("camera_order", "camera_order_mismatch") in dimensions
    for mismatch in body["mismatches"]:
        assert mismatch["dictionary_version"] == "1.0.0"
        assert mismatch["version_ref"] == "rds-canonical-fields@1.0.0"
        assert mismatch["episode_indexes"]
        assert mismatch["message"]
    unit = next(
        item for item in body["mismatches"] if item["code"] == "unit_mismatch"
    )
    assert unit["field_path"] == "observation.state"
    assert unit["expected"] == "rad"
    assert unit["observed"] == {"0": "rad", "1": "deg"}
    assert 1 in unit["episode_indexes"]


def test_unbound_or_ambiguous_dictionary_makes_report_unavailable(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    project_dir = _project_dir(tmp_path, project_id)
    store = FieldDictionaryStore(project_dir / "field-dictionaries")
    store.register(_dictionary())
    _write_observations(project_dir, [_observation(0)])

    unbound = client.get(f"/api/projects/{project_id}/field-consistency")
    assert unbound.status_code == 200, unbound.text
    body = unbound.json()
    assert body["status"] == "unavailable"
    assert "no field dictionary binding" in body["reason"]
    assert body["mismatches"] == []
    assert body["limitations"]
    assert body["evaluated_episodes"] == 0

    binding_path = project_dir / "governance" / "bindings.json"
    binding_path.parent.mkdir(parents=True, exist_ok=True)
    binding_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "field_dictionary": {
                    "dictionary_id": "rds-canonical-fields",
                    "version": "1.0.0",
                },
            }
        ),
        encoding="utf-8",
    )
    second = project_dir / "governance" / "field_dictionary_binding.json"
    second.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "dictionary_id": "rds-canonical-fields",
                "version": "1.0.0",
            }
        ),
        encoding="utf-8",
    )
    ambiguous = client.get(f"/api/projects/{project_id}/field-consistency")
    assert ambiguous.status_code == 200, ambiguous.text
    ambiguous_body = ambiguous.json()
    assert ambiguous_body["status"] == "unavailable"
    assert "multiple recorded bindings" in ambiguous_body["reason"]
    assert ambiguous_body["mismatches"] == []


def test_unavailable_observations_are_not_reported_as_pass(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    project_dir = _project_dir(tmp_path, project_id)
    _register_and_bind(project_dir)
    _write_observations(project_dir, [{"episode_index": "bad"}])

    response = client.get(
        f"/api/projects/{project_id}/field-consistency",
        params={"dictionary_id": "rds-canonical-fields", "version": "9.9.9"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "unavailable"
    assert "9.9.9" in body["reason"]
    assert body["mismatches"] == []

    invalid = client.get(
        f"/api/projects/{project_id}/field-consistency",
        params={"dictionary_id": "rds-canonical-fields", "version": "1.0.0"},
    )
    assert invalid.status_code == 200, invalid.text
    invalid_body = invalid.json()
    assert invalid_body["status"] == "unavailable"
    assert "invalid" in invalid_body["reason"]
    assert invalid_body["mismatches"] == []
