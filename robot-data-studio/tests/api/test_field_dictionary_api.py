from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from robot_data_studio.quality.field_dictionary import FieldDictionaryStore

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


def _dictionary(version: str = "1.0.0", *, unit: str = "rad") -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "dictionary_id": "rds-fields",
        "version": version,
        "fields": [
            {
                "path": "observation.state",
                "semantics": "pose",
                "unit": unit,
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
        ],
    }


def _register_dictionary(project_dir: Path, version: str = "1.0.0") -> None:
    store = FieldDictionaryStore(project_dir / "field-dictionaries")
    store.register(_dictionary(version))


def _write_bindings(project_dir: Path, field_dictionary: Any) -> None:
    path = project_dir / "governance" / "bindings.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"schema_version": 1, "field_dictionary": field_dictionary}),
        encoding="utf-8",
    )


def test_current_bound_dictionary_returns_full_declarations(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    project_dir = _project_dir(tmp_path, project_id)
    _register_dictionary(project_dir)
    _write_bindings(
        project_dir, {"dictionary_id": "rds-fields", "version": "1.0.0"}
    )

    response = client.get(f"/api/projects/{project_id}/field-dictionary")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "recorded"
    assert body["dictionary_id"] == "rds-fields"
    assert body["version"] == "1.0.0"
    assert body["dictionary_version"] == "1.0.0"
    assert body["is_current"] is True
    assert body["historical"] is False
    assert body["field_count"] == 2
    assert body["declared_paths"] == ["observation.state", "action"]
    assert body["selection"]["source"] == "binding"
    first = body["fields"][0]
    assert first["path"] == "observation.state"
    assert first["semantics"] == "pose"
    assert first["unit"] == "rad"
    assert first["axis"] == "z"
    assert first["sampling_rate_hz"] == 30.0
    assert first["range"] == {"min": -1.0, "max": 1.0}
    assert first["action_target"] is False
    assert first["version_ref"] == "rds-fields@1.0.0"
    assert first["declaration_ref"] == (
        "rds-fields@1.0.0#observation.state"
    )
    assert body["fields"][1]["action_target"] is True


def test_historical_dictionary_version_selection(tmp_path: Path) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    project_dir = _project_dir(tmp_path, project_id)
    _register_dictionary(project_dir, "1.0.0")
    _register_dictionary(project_dir, "2.0.0")
    _write_bindings(
        project_dir, {"dictionary_id": "rds-fields", "version": "2.0.0"}
    )

    current = client.get(f"/api/projects/{project_id}/field-dictionary")
    assert current.status_code == 200
    assert current.json()["version"] == "2.0.0"
    assert current.json()["is_current"] is True

    historical = client.get(
        f"/api/projects/{project_id}/field-dictionary",
        params={"dictionary_id": "rds-fields", "version": "1.0.0"},
    )
    assert historical.status_code == 200, historical.text
    body = historical.json()
    assert body["status"] == "recorded"
    assert body["version"] == "1.0.0"
    assert body["is_current"] is False
    assert body["historical"] is True
    assert body["selection"]["source"] == "explicit"
    assert all(
        field["version_ref"] == "rds-fields@1.0.0"
        for field in body["fields"]
    )


def test_unbound_and_ambiguous_dictionary_are_unavailable(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    project_dir = _project_dir(tmp_path, project_id)
    _register_dictionary(project_dir)

    unbound = client.get(f"/api/projects/{project_id}/field-dictionary")
    assert unbound.status_code == 200, unbound.text
    body = unbound.json()
    assert body["status"] == "unavailable"
    assert "no field dictionary binding" in body["reason"]
    assert body["fields"] == []
    assert body["field_count"] == 0

    _write_bindings(
        project_dir, {"dictionary_id": "rds-fields", "version": "1.0.0"}
    )
    second = project_dir / "governance" / "field_dictionary_binding.json"
    second.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "dictionary_id": "rds-fields",
                "version": "1.0.0",
            }
        ),
        encoding="utf-8",
    )
    ambiguous = client.get(f"/api/projects/{project_id}/field-dictionary")
    assert ambiguous.status_code == 200, ambiguous.text
    ambiguous_body = ambiguous.json()
    assert ambiguous_body["status"] == "unavailable"
    assert "multiple recorded bindings" in ambiguous_body["reason"]
    assert ambiguous_body["fields"] == []


def test_missing_version_and_corrupt_declaration_are_unavailable(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    project_dir = _project_dir(tmp_path, project_id)
    _register_dictionary(project_dir, "1.0.0")
    _write_bindings(
        project_dir, {"dictionary_id": "rds-fields", "version": "1.0.0"}
    )

    missing = client.get(
        f"/api/projects/{project_id}/field-dictionary",
        params={"dictionary_id": "rds-fields", "version": "9.9.9"},
    )
    assert missing.status_code == 200, missing.text
    missing_body = missing.json()
    assert missing_body["status"] == "unavailable"
    assert "9.9.9" in missing_body["reason"]
    assert missing_body["fields"] == []

    corrupt_path = (
        project_dir
        / "field-dictionaries"
        / "rds-fields"
        / "1.0.0.json"
    )
    corrupt_path.write_text("{not-json", encoding="utf-8")
    corrupt = client.get(f"/api/projects/{project_id}/field-dictionary")
    assert corrupt.status_code == 200, corrupt.text
    corrupt_body = corrupt.json()
    assert corrupt_body["status"] == "unavailable"
    assert corrupt_body["fields"] == []

    no_binding = _create_project(client)
    assert client.get(
        f"/api/projects/{no_binding}/field-dictionary",
        params={"dictionary_id": "rds-fields", "version": "1.0.0"},
    ).status_code == 200
