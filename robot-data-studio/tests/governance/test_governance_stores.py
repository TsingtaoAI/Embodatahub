from __future__ import annotations

import json
from pathlib import Path

import pytest
from robot_data_studio.governance.common import (
    SCHEMA_VERSION,
    GovernanceUnavailableError,
    GovernanceValidationError,
)
from robot_data_studio.governance.storage import (
    GovernanceJsonStore,
    ProjectBindingResolver,
    project_lock,
    read_json_artifact,
)


def test_project_paths_are_isolated(tmp_path: Path) -> None:
    first = GovernanceJsonStore(tmp_path / "project-a", "governance/state.json")
    second = GovernanceJsonStore(tmp_path / "project-b", "governance/state.json")
    first.write({"value": "a"})
    second.write({"value": "b"})
    assert first.read().data["value"] == "a"
    assert second.read().data["value"] == "b"
    assert first.path != second.path
    assert tmp_path / "project-a" in first.path.parents
    assert tmp_path / "project-b" in second.path.parents


def test_store_rejects_path_escape(tmp_path: Path) -> None:
    with pytest.raises(GovernanceValidationError):
        GovernanceJsonStore(tmp_path, "../outside.json")
    with pytest.raises(GovernanceValidationError):
        GovernanceJsonStore(tmp_path, "")


def test_atomic_save_writes_schema_version_and_leaves_no_temp_files(tmp_path: Path) -> None:
    store = GovernanceJsonStore(tmp_path, "governance/state.json")
    payload = store.write({"items": [1, 2]})
    assert payload["schema_version"] == SCHEMA_VERSION
    on_disk = json.loads(store.path.read_text(encoding="utf-8"))
    assert on_disk["items"] == [1, 2]
    leftovers = [p.name for p in store.path.parent.iterdir() if p.name.endswith(".tmp")]
    assert leftovers == []


def test_atomic_mutate_persists_result_and_keeps_missing_semantics(tmp_path: Path) -> None:
    store = GovernanceJsonStore(tmp_path, "governance/state.json")
    assert store.read().status == "not_recorded"
    assert store.read(missing_as="unavailable").status == "unavailable"

    def append(current: dict | None) -> tuple[dict, int]:
        bucket = list((current or {}).get("items", []))
        bucket.append("x")
        return {"items": bucket}, len(bucket)

    _, count = store.mutate(append)
    assert count == 1
    _, count = store.mutate(append)
    assert count == 2
    assert store.read().data["items"] == ["x", "x"]


def test_unknown_schema_version_is_unavailable(tmp_path: Path) -> None:
    path = tmp_path / "governance" / "state.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"schema_version": 99, "value": "x"}), encoding="utf-8")
    store = GovernanceJsonStore(tmp_path, "governance/state.json")
    result = store.read()
    assert result.status == "unavailable"
    assert "schema version" in (result.reason or "")
    with pytest.raises(GovernanceUnavailableError):
        store.write({"value": "overwrite"})
    with pytest.raises(GovernanceUnavailableError):
        store.mutate(lambda current: ({"value": "overwrite"}, None))
    assert json.loads(path.read_text(encoding="utf-8"))["schema_version"] == 99


def test_corrupt_file_is_unavailable_and_not_overwritten(tmp_path: Path) -> None:
    path = tmp_path / "governance" / "state.json"
    path.parent.mkdir(parents=True)
    path.write_text("{not valid json", encoding="utf-8")
    store = GovernanceJsonStore(tmp_path, "governance/state.json")
    result = store.read()
    assert result.status == "unavailable"
    assert "not valid JSON" in (result.reason or "")
    with pytest.raises(GovernanceUnavailableError):
        store.write({"value": "overwrite"})
    assert path.read_text(encoding="utf-8") == "{not valid json"


def test_read_json_artifact_validates_object_and_schema(tmp_path: Path) -> None:
    path = tmp_path / "artifact.json"
    path.write_text(json.dumps(["not", "object"]), encoding="utf-8")
    assert read_json_artifact(path).status == "unavailable"

    path.write_text(
        json.dumps({"schema_version": SCHEMA_VERSION, "data": True}), encoding="utf-8"
    )
    result = read_json_artifact(path, schema_version=SCHEMA_VERSION)
    assert result.status == "recorded"
    assert result.ok
    assert result.data["data"] is True

    assert read_json_artifact(path, schema_version=SCHEMA_VERSION + 1).status == "unavailable"
    assert read_json_artifact(tmp_path / "missing.json").status == "not_recorded"


def test_binding_resolution_does_not_guess_between_candidates(tmp_path: Path) -> None:
    artifact_root = tmp_path / "artifacts"
    project_dir = artifact_root / "projects" / "p1"
    resolver = ProjectBindingResolver(project_dir, artifact_root)
    assert resolver.resolve("golden").status == "not_recorded"

    governance = project_dir / "governance"
    governance.mkdir(parents=True)
    (governance / "golden_binding.json").write_text(
        json.dumps({"schema_version": SCHEMA_VERSION, "corpus_id": "c1"}), encoding="utf-8"
    )
    assert resolver.resolve("golden").data["corpus_id"] == "c1"

    (governance / "golden-bindings.json").write_text(
        json.dumps({"schema_version": SCHEMA_VERSION, "corpus_id": "c2"}), encoding="utf-8"
    )
    result = resolver.resolve("golden")
    assert result.status == "unavailable"
    assert "multiple" in (result.reason or "")


def test_binding_corruption_is_unavailable(tmp_path: Path) -> None:
    artifact_root = tmp_path / "artifacts"
    project_dir = artifact_root / "projects" / "p1"
    governance = project_dir / "governance"
    governance.mkdir(parents=True)
    (governance / "field_dictionary_binding.json").write_text("broken", encoding="utf-8")
    resolver = ProjectBindingResolver(project_dir, artifact_root)
    assert resolver.resolve("field_dictionary").status == "unavailable"


def test_resolve_artifact_ref_stays_inside_roots(tmp_path: Path) -> None:
    artifact_root = tmp_path / "artifacts"
    project_dir = artifact_root / "projects" / "p1"
    report = project_dir / "governance" / "report.json"
    report.parent.mkdir(parents=True)
    report.write_text(json.dumps({"schema_version": SCHEMA_VERSION, "ok": 1}), encoding="utf-8")
    resolver = ProjectBindingResolver(project_dir, artifact_root)

    recorded = resolver.resolve_artifact_ref("governance/report.json", schema_version=SCHEMA_VERSION)
    assert recorded.status == "recorded"
    assert recorded.data["ok"] == 1

    assert resolver.resolve_artifact_ref("../../../../escape.json").status == "unavailable"
    assert resolver.resolve_artifact_ref("/etc/passwd").status == "unavailable"


def test_project_lock_is_reentrant_per_project(tmp_path: Path) -> None:
    first = project_lock(tmp_path / "a")
    second = project_lock(tmp_path / "a")
    other = project_lock(tmp_path / "b")
    assert first is second
    assert first is not other
    with first, first:
        pass
