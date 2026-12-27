"""Immutable, schema-validated acceptance evidence records."""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from jsonschema import Draft202012Validator, FormatChecker

from .common import GovernanceNotFoundError, GovernanceUnavailableError, GovernanceValidationError
from .decision_register import validate_decision_register
from .storage import project_lock

AcceptanceRecordType = Literal[
    "manifest",
    "formal-run",
    "runtime-report",
    "budget-calibration",
    "batch-acceptance",
    "decision-register",
    "sign-off",
]
RECORD_TYPES = frozenset(
    {
        "manifest",
        "formal-run",
        "runtime-report",
        "budget-calibration",
        "batch-acceptance",
        "decision-register",
        "sign-off",
    }
)


def _default_schema_path() -> Path:
    return (
        Path(__file__).resolve().parents[4]
        / "contracts"
        / "acceptance"
        / "v1"
        / "record.schema.json"
    )


def _write_once(path: Path, record: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(record, sort_keys=True, ensure_ascii=False, indent=2) + "\n"
    fd, temp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    temporary = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary, path)
    except FileExistsError as error:
        raise GovernanceUnavailableError(
            f"acceptance record already exists: {path.name}"
        ) from error
    finally:
        temporary.unlink(missing_ok=True)


class AcceptanceRecordStore:
    """Store each acceptance record version as a separate immutable JSON file."""

    def __init__(self, artifact_root: str | Path, schema_path: str | Path | None = None) -> None:
        self.artifact_root = Path(artifact_root).expanduser().resolve()
        self.base_dir = self.artifact_root / "governance" / "acceptance"
        schema_file = Path(schema_path) if schema_path is not None else _default_schema_path()
        try:
            schema = json.loads(schema_file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise GovernanceUnavailableError(
                f"acceptance schema is unavailable: {error}"
            ) from error
        Draft202012Validator.check_schema(schema)
        self.validator = Draft202012Validator(schema, format_checker=FormatChecker())

    @staticmethod
    def _validate_identity(acceptance_id: str, record_type: str) -> None:
        if (
            not isinstance(acceptance_id, str)
            or not acceptance_id
            or len(acceptance_id) > 128
            or not acceptance_id[0].isalnum()
            or any(not (char.isalnum() or char in "._-") for char in acceptance_id)
        ):
            raise GovernanceValidationError("acceptance_id has invalid characters")
        if not isinstance(record_type, str) or record_type not in RECORD_TYPES:
            raise GovernanceValidationError(f"unsupported acceptance record type: {record_type}")

    def _directory(self, acceptance_id: str, record_type: str) -> Path:
        self._validate_identity(acceptance_id, record_type)
        return self.base_dir / acceptance_id / record_type

    def _validate(self, record: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(record, Mapping):
            raise GovernanceValidationError("acceptance record must be an object")
        errors = sorted(
            self.validator.iter_errors(dict(record)), key=lambda error: list(error.path)
        )
        if errors:
            first = errors[0]
            location = ".".join(str(part) for part in first.path) or "record"
            raise GovernanceValidationError(
                f"acceptance record schema violation at {location}: {first.message}",
                field=location,
            )
        return dict(record)

    def create(
        self,
        acceptance_id: str,
        record_type: AcceptanceRecordType,
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        directory = self._directory(acceptance_id, record_type)
        if not isinstance(payload, Mapping):
            raise GovernanceValidationError("payload must be an object", field="payload")
        normalized_input = (
            validate_decision_register(dict(payload))
            if record_type == "decision-register"
            else dict(payload)
        )
        try:
            normalized_payload = json.loads(
                json.dumps(normalized_input, ensure_ascii=False, allow_nan=False)
            )
        except (TypeError, ValueError) as error:
            raise GovernanceValidationError(
                f"payload must contain JSON-compatible values: {error}", field="payload"
            ) from error
        lock = project_lock(self.artifact_root)
        with lock:
            versions = (
                [
                    int(path.stem[1:])
                    for path in directory.glob("v*.json")
                    if path.stem[1:].isdigit()
                ]
                if directory.exists()
                else []
            )
            version = max(versions, default=0) + 1
            record = self._validate(
                {
                    "schema_version": 1,
                    "acceptance_id": acceptance_id,
                    "record_type": record_type,
                    "version": version,
                    "created_at": datetime.now(UTC)
                    .isoformat(timespec="microseconds")
                    .replace("+00:00", "Z"),
                    "payload": normalized_payload,
                }
            )
            _write_once(directory / f"v{version}.json", record)
            return record

    def get(
        self,
        acceptance_id: str,
        record_type: AcceptanceRecordType,
        version: int | None = None,
    ) -> dict[str, Any]:
        directory = self._directory(acceptance_id, record_type)
        if version is not None and (
            isinstance(version, bool) or not isinstance(version, int) or version < 1
        ):
            raise GovernanceValidationError("version must be a positive integer", field="version")
        if version is None:
            candidates = (
                sorted(
                    (int(path.stem[1:]), path)
                    for path in directory.glob("v*.json")
                    if path.stem[1:].isdigit()
                )
                if directory.exists()
                else []
            )
            if not candidates:
                raise GovernanceNotFoundError(
                    f"no {record_type} records for acceptance {acceptance_id}"
                )
            path = candidates[-1][1]
        else:
            path = directory / f"v{version}.json"
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError as error:
            raise GovernanceNotFoundError(f"acceptance record not found: {path.name}") from error
        except (OSError, ValueError) as error:
            raise GovernanceUnavailableError(f"acceptance record is unreadable: {error}") from error
        return self._validate(record)

    def list(
        self, acceptance_id: str, record_type: AcceptanceRecordType | None = None
    ) -> list[dict[str, Any]]:
        types = (record_type,) if record_type is not None else tuple(sorted(RECORD_TYPES))
        records: list[dict[str, Any]] = []
        for kind in types:
            directory = self._directory(acceptance_id, kind)
            for path in (
                sorted(
                    directory.glob("v*.json"),
                    key=lambda item: int(item.stem[1:]) if item.stem[1:].isdigit() else -1,
                )
                if directory.exists()
                else ()
            ):
                records.append(self.get(acceptance_id, kind, int(path.stem[1:])))
        return records
