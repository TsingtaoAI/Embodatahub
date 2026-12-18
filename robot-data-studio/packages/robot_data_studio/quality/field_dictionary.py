"""Versioned field dictionary v1 contract and validation helpers.

The dictionary is the single registry of canonical field semantics, units,
coordinate axes, sampling rates, ranges and action-target flags consumed by
quality checks and annotation producers. Validation is stdlib-only and mirrors
the TypeScript validator and shared fixtures.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "1.0"
DICTIONARY_KEYS = ("schema_version", "dictionary_id", "version", "fields")
DICTIONARY_REFERENCE_KEYS = (
    "dictionary_id",
    "dictionary_version",
    "dictionary_digest",
)
DIGEST_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
DECLARATION_KEYS = (
    "path",
    "semantics",
    "unit",
    "axis",
    "sampling_rate_hz",
    "range",
    "action_target",
)
RANGE_KEYS = ("min", "max")
CONFLICT_KEYS = (
    "semantics",
    "unit",
    "axis",
    "sampling_rate_hz",
    "range",
    "action_target",
)


@dataclass(frozen=True)
class FieldRange:
    min: float
    max: float

    def as_dict(self) -> dict[str, float]:
        return {"min": self.min, "max": self.max}


@dataclass(frozen=True)
class FieldDeclaration:
    path: str
    semantics: str
    unit: str
    axis: str
    sampling_rate_hz: float
    range: FieldRange
    action_target: bool

    def as_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "semantics": self.semantics,
            "unit": self.unit,
            "axis": self.axis,
            "sampling_rate_hz": self.sampling_rate_hz,
            "range": self.range.as_dict(),
            "action_target": self.action_target,
        }


@dataclass(frozen=True)
class FieldDictionary:
    schema_version: str
    dictionary_id: str
    version: str
    fields: tuple[FieldDeclaration, ...]

    def declaration_for(self, path: str) -> FieldDeclaration | None:
        for declaration in self.fields:
            if declaration.path == path:
                return declaration
        return None

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "dictionary_id": self.dictionary_id,
            "version": self.version,
            "fields": [declaration.as_dict() for declaration in self.fields],
        }

    def content_digest(self) -> str:
        payload = json.dumps(
            self.as_dict(),
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def validate_dictionary_reference(
    dictionary_id: str | None,
    dictionary_version: str | None,
    dictionary_digest: str | None,
) -> None:
    """Validate an optional dictionary version/digest reference triple."""
    values = (dictionary_id, dictionary_version, dictionary_digest)
    if all(value is None for value in values):
        return
    if any(value is None for value in values):
        raise ValueError(
            "dictionary_id, dictionary_version and dictionary_digest must be "
            "provided together"
        )
    assert dictionary_id is not None
    assert dictionary_version is not None
    assert dictionary_digest is not None
    if not dictionary_id.strip():
        raise ValueError("dictionary_id must not be empty")
    if not dictionary_version.strip():
        raise ValueError("dictionary_version must not be empty")
    if not DIGEST_PATTERN.fullmatch(dictionary_digest):
        raise ValueError(
            "dictionary_digest must be a lowercase 64-character SHA-256 hex string"
        )


def _check_keys(
    value: Mapping[str, Any], allowed: tuple[str, ...], path: str, errors: list[str]
) -> None:
    for key in allowed:
        if key not in value:
            errors.append(f"{path}.{key} is required")
    for key in value:
        if key not in allowed:
            errors.append(f"{path}.{key} is not allowed")


def _text(value: Any, path: str, errors: list[str]) -> str | None:
    if not isinstance(value, str):
        errors.append(f"{path} must be a string")
        return None
    text = value.strip()
    if not text:
        errors.append(f"{path} must not be empty")
        return None
    return text


def _number(value: Any, path: str, errors: list[str]) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        errors.append(f"{path} must be a number")
        return None
    number = float(value)
    if not math.isfinite(number):
        errors.append(f"{path} must be finite")
        return None
    return number


def _parse_range(raw: Any, path: str, errors: list[str]) -> FieldRange | None:
    if not isinstance(raw, Mapping):
        errors.append(f"{path} must be an object")
        return None
    before = len(errors)
    _check_keys(raw, RANGE_KEYS, path, errors)
    lower = _number(raw["min"], f"{path}.min", errors) if "min" in raw else None
    upper = _number(raw["max"], f"{path}.max", errors) if "max" in raw else None
    if lower is not None and upper is not None and lower > upper:
        errors.append(f"{path}.min must not exceed {path}.max")
    if len(errors) != before or lower is None or upper is None:
        return None
    return FieldRange(min=lower, max=upper)


def _parse_declaration(raw: Any, index: int, errors: list[str]) -> FieldDeclaration | None:
    path = f"fields[{index}]"
    if not isinstance(raw, Mapping):
        errors.append(f"{path} must be an object")
        return None
    before = len(errors)
    _check_keys(raw, DECLARATION_KEYS, path, errors)
    declaration_path = (
        _text(raw["path"], f"{path}.path", errors) if "path" in raw else None
    )
    semantics = (
        _text(raw["semantics"], f"{path}.semantics", errors)
        if "semantics" in raw
        else None
    )
    unit = _text(raw["unit"], f"{path}.unit", errors) if "unit" in raw else None
    axis = _text(raw["axis"], f"{path}.axis", errors) if "axis" in raw else None
    sampling_rate = (
        _number(raw["sampling_rate_hz"], f"{path}.sampling_rate_hz", errors)
        if "sampling_rate_hz" in raw
        else None
    )
    if sampling_rate is not None and sampling_rate <= 0:
        errors.append(f"{path}.sampling_rate_hz must be greater than zero")
        sampling_rate = None
    value_range = (
        _parse_range(raw["range"], f"{path}.range", errors) if "range" in raw else None
    )
    action_target: bool | None = None
    if "action_target" in raw:
        if isinstance(raw["action_target"], bool):
            action_target = raw["action_target"]
        else:
            errors.append(f"{path}.action_target must be a boolean")
    if len(errors) != before:
        return None
    assert declaration_path is not None
    assert semantics is not None
    assert unit is not None
    assert axis is not None
    assert sampling_rate is not None
    assert value_range is not None
    assert action_target is not None
    return FieldDeclaration(
        path=declaration_path,
        semantics=semantics,
        unit=unit,
        axis=axis,
        sampling_rate_hz=sampling_rate,
        range=value_range,
        action_target=action_target,
    )


def validate_field_dictionary(raw: object) -> FieldDictionary:
    """Validate one versioned field dictionary document, failing closed."""
    if not isinstance(raw, Mapping):
        raise TypeError("field dictionary must be an object")
    errors: list[str] = []
    _check_keys(raw, DICTIONARY_KEYS, "field_dictionary", errors)
    schema_version: str | None = None
    if "schema_version" in raw:
        if raw["schema_version"] != SCHEMA_VERSION:
            errors.append(
                f"field_dictionary.schema_version must be {SCHEMA_VERSION!r}"
            )
        else:
            schema_version = SCHEMA_VERSION
    dictionary_id = (
        _text(raw["dictionary_id"], "field_dictionary.dictionary_id", errors)
        if "dictionary_id" in raw
        else None
    )
    version = (
        _text(raw["version"], "field_dictionary.version", errors)
        if "version" in raw
        else None
    )
    declarations: list[FieldDeclaration] = []
    if "fields" in raw:
        raw_fields = raw["fields"]
        if not isinstance(raw_fields, list) or not raw_fields:
            errors.append("field_dictionary.fields must be a non-empty array")
        else:
            seen: dict[str, FieldDeclaration] = {}
            for index, item in enumerate(raw_fields):
                declaration = _parse_declaration(item, index, errors)
                if declaration is None:
                    continue
                declarations.append(declaration)
                previous = seen.get(declaration.path)
                if previous is None:
                    seen[declaration.path] = declaration
                    continue
                conflicts = [
                    name
                    for name in CONFLICT_KEYS
                    if getattr(previous, name) != getattr(declaration, name)
                ]
                if conflicts:
                    errors.append(
                        f"fields[{index}] conflicts with a prior declaration for "
                        f"path {declaration.path!r} on {', '.join(conflicts)}"
                    )
                else:
                    errors.append(f"fields[{index}] duplicates path {declaration.path!r}")
    if errors:
        raise ValueError("; ".join(errors))
    if schema_version is None or dictionary_id is None or version is None:
        raise ValueError("field dictionary identity is incomplete")
    return FieldDictionary(
        schema_version=schema_version,
        dictionary_id=dictionary_id,
        version=version,
        fields=tuple(declarations),
    )


class FieldDictionaryError(ValueError):
    """Base error for field dictionary storage and resolution failures."""


class FieldDictionaryConflictError(FieldDictionaryError):
    """A different document already occupies the dictionary version."""


class FieldDictionaryUnavailableError(FieldDictionaryError):
    """A referenced dictionary version cannot be resolved or verified."""


class FieldDictionaryStore:
    """Content-verified versioned storage for field dictionary documents."""

    def __init__(self, root: str | Path) -> None:
        self._root = Path(root)

    def register(self, document: object) -> FieldDictionary:
        """Persist a versioned dictionary once; reject conflicting replacement."""
        if isinstance(document, FieldDictionary):
            dictionary = document
        else:
            try:
                dictionary = validate_field_dictionary(document)
            except (TypeError, ValueError) as error:
                raise FieldDictionaryConflictError(
                    f"field dictionary registration rejected: {error}"
                ) from error
        path = self._path(dictionary.dictionary_id, dictionary.version)
        expected_digest = dictionary.content_digest()
        if path.exists():
            existing = self.resolve(
                dictionary.dictionary_id,
                dictionary.version,
            )
            if existing.content_digest() != expected_digest:
                raise FieldDictionaryConflictError(
                    f"field dictionary {dictionary.dictionary_id}@{dictionary.version} "
                    "is already registered with different content"
                )
            return existing
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = json.dumps(
                dictionary.as_dict(),
                ensure_ascii=False,
                indent=2,
            ).encode("utf-8")
            handle_fd, temporary = tempfile.mkstemp(
                dir=path.parent,
                prefix=".dictionary-",
                suffix=".tmp",
            )
            try:
                with os.fdopen(handle_fd, "wb") as handle:
                    handle.write(payload)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, path)
            except BaseException:
                Path(temporary).unlink(missing_ok=True)
                raise
        except OSError as error:
            raise FieldDictionaryUnavailableError(
                f"field dictionary {dictionary.dictionary_id}@{dictionary.version} "
                f"could not be stored: {error}"
            ) from error
        return dictionary

    def resolve(
        self,
        dictionary_id: str,
        version: str,
        *,
        expected_digest: str | None = None,
    ) -> FieldDictionary:
        """Load and verify one registered dictionary version, failing closed."""
        path = self._path(dictionary_id, version)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError as error:
            raise FieldDictionaryUnavailableError(
                f"field dictionary {dictionary_id}@{version} is not registered"
            ) from error
        except (OSError, ValueError) as error:
            raise FieldDictionaryUnavailableError(
                f"field dictionary {dictionary_id}@{version} could not be read: {error}"
            ) from error
        try:
            dictionary = validate_field_dictionary(raw)
        except (TypeError, ValueError) as error:
            raise FieldDictionaryUnavailableError(
                f"field dictionary {dictionary_id}@{version} is invalid: {error}"
            ) from error
        if dictionary.dictionary_id != dictionary_id or dictionary.version != version:
            raise FieldDictionaryUnavailableError(
                f"field dictionary {dictionary_id}@{version} content declares "
                f"{dictionary.dictionary_id}@{dictionary.version}"
            )
        actual_digest = dictionary.content_digest()
        if expected_digest is not None and actual_digest != expected_digest:
            raise FieldDictionaryUnavailableError(
                f"field dictionary {dictionary_id}@{version} digest mismatch"
            )
        return dictionary

    def _path(self, dictionary_id: str, version: str) -> Path:
        if not _TOKEN_PATTERN.fullmatch(dictionary_id):
            raise FieldDictionaryUnavailableError(
                f"invalid field dictionary id {dictionary_id!r}"
            )
        if not _TOKEN_PATTERN.fullmatch(version):
            raise FieldDictionaryUnavailableError(
                f"invalid field dictionary version {version!r}"
            )
        return self._root / dictionary_id / f"{version}.json"


@dataclass(frozen=True)
class FieldDictionaryResolution:
    """Resolved dictionary document or the explicit reason it is unavailable."""

    dictionary: FieldDictionary | None = None
    error: str | None = None


def resolve_dictionary_reference(
    store: FieldDictionaryStore | None,
    dictionary_id: str | None,
    dictionary_version: str | None,
    dictionary_digest: str | None,
) -> FieldDictionaryResolution:
    """Resolve an optional profile dictionary reference without guessing."""
    if dictionary_id is None and dictionary_version is None and dictionary_digest is None:
        return FieldDictionaryResolution()
    if dictionary_id is None or dictionary_version is None or dictionary_digest is None:
        return FieldDictionaryResolution(
            error="field dictionary reference is incomplete"
        )
    if store is None:
        return FieldDictionaryResolution(
            error=(
                f"field dictionary {dictionary_id}@{dictionary_version} cannot be "
                "resolved: no field dictionary store is supplied"
            )
        )
    try:
        dictionary = store.resolve(
            dictionary_id,
            dictionary_version,
            expected_digest=dictionary_digest,
        )
    except FieldDictionaryError as error:
        return FieldDictionaryResolution(
            error=(
                f"field dictionary {dictionary_id}@{dictionary_version} is "
                f"unavailable: {error}"
            )
        )
    return FieldDictionaryResolution(dictionary=dictionary)
