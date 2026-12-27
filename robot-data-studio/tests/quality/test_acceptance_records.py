"""Version retention, queries and schema validation for acceptance records."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from robot_data_studio.governance.acceptance import AcceptanceRecordStore, RECORD_TYPES
from robot_data_studio.governance.common import (
    GovernanceNotFoundError,
    GovernanceValidationError,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
SCHEMA_PATH = REPOSITORY_ROOT / "contracts" / "acceptance" / "v1" / "record.schema.json"


def test_acceptance_schema_is_valid_and_accepts_each_record_type() -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema, format_checker=FormatChecker())

    for record_type in RECORD_TYPES:
        assert validator.is_valid(
            {
                "schema_version": 1,
                "acceptance_id": "acceptance-2026-01",
                "record_type": record_type,
                "version": 1,
                "created_at": "2026-12-27T00:00:00Z",
                "payload": {"state": "unavailable"},
            }
        )


def test_records_are_individually_queryable_and_new_versions_preserve_history(
    tmp_path: Path,
) -> None:
    store = AcceptanceRecordStore(tmp_path)
    first = store.create("acceptance-1", "formal-run", {"conclusion": "unavailable"})
    second = store.create("acceptance-1", "formal-run", {"conclusion": "not-passed"})
    store.create("acceptance-1", "manifest", {"candidate": "racecar"})

    assert first["version"] == 1
    assert second["version"] == 2
    assert store.get("acceptance-1", "formal-run", 1) == first
    assert store.get("acceptance-1", "formal-run") == second
    assert [record["record_type"] for record in store.list("acceptance-1", "formal-run")] == [
        "formal-run",
        "formal-run",
    ]
    assert len(store.list("acceptance-1")) == 3
    assert json.loads(
        (tmp_path / "governance/acceptance/acceptance-1/formal-run/v1.json").read_text()
    ) == first


def test_invalid_record_and_path_identity_are_rejected_without_writes(tmp_path: Path) -> None:
    store = AcceptanceRecordStore(tmp_path)

    with pytest.raises(GovernanceValidationError):
        store.create("../outside", "manifest", {})  # type: ignore[arg-type]
    with pytest.raises(GovernanceValidationError):
        store.create("acceptance-1", "manifest", {"unsupported": object()})
    with pytest.raises(GovernanceValidationError):
        store.create("acceptance-1", "unknown", {})  # type: ignore[arg-type]
    with pytest.raises(GovernanceValidationError):
        store.create("acceptance-1", [], {})  # type: ignore[arg-type]
    with pytest.raises(GovernanceValidationError):
        store.get("acceptance-1", "manifest", "latest")  # type: ignore[arg-type]

    assert not (tmp_path / "governance/acceptance").exists()


def test_missing_record_is_reported_as_not_found(tmp_path: Path) -> None:
    store = AcceptanceRecordStore(tmp_path)

    with pytest.raises(GovernanceNotFoundError):
        store.get("acceptance-1", "sign-off")
