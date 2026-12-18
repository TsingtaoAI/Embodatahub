"""Versioned dataset adapter contract and declaration validation.

An adapter declares its contract once on the adapter class::

    class MyAdapter:
        @classmethod
        def adapter_contract(cls) -> DatasetAdapterContract:
            ...

The contract carries a format identity (format id, format version and
contract version), capabilities, input validation rules, a normalized metadata
declaration and required sidecar rules. Incomplete declarations and conflicting
registrations are rejected before an adapter can be used.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

ADAPTER_CONTRACT_VERSION = "1.0"
SUPPORTED_CONTRACT_VERSIONS = frozenset({ADAPTER_CONTRACT_VERSION})

NORMALIZED_METADATA_FIELDS = (
    "path",
    "format",
    "version",
    "robot_type",
    "total_episodes",
    "total_frames",
    "fps",
    "video_keys",
    "scalar_keys",
    "features",
)

CAPABILITY_FIELDS = (
    "can_import",
    "can_export",
    "supports_frames",
    "supports_video",
    "supports_subtasks",
)

REQUIRED_CONTRACT_DECLARATIONS = (
    "format_identity",
    "capabilities",
    "validation_rules",
    "normalized_metadata",
    "sidecar_requirements",
)

REQUIRED_SIDECAR_FIELDS = ("name", "path", "required", "description")

_FORMAT_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")


class AdapterContractError(ValueError):
    """Base error for invalid or conflicting adapter contract declarations."""


class IncompleteAdapterContract(AdapterContractError):
    def __init__(self, format_id: str | None, missing: list[str] | tuple[str, ...]) -> None:
        self.format_id = format_id
        self.missing = tuple(missing)
        label = f" for format_id={format_id!r}" if format_id else ""
        detail = ", ".join(self.missing)
        super().__init__(
            f"Adapter declaration{label} is incomplete; missing declarations: {detail}"
        )


class InvalidAdapterContract(AdapterContractError):
    def __init__(self, format_id: str | None, details: str) -> None:
        self.format_id = format_id
        self.details = details
        label = f" for format_id={format_id!r}" if format_id else ""
        super().__init__(f"Invalid adapter declaration{label}: {details}")


class ConflictingAdapterRegistration(AdapterContractError):
    def __init__(self, format_id: str, format_version: str, conflicts: list[str]) -> None:
        self.format_id = format_id
        self.format_version = format_version
        self.conflicts = tuple(conflicts)
        detail = ", ".join(self.conflicts)
        super().__init__(
            f"Conflicting adapter registration for {format_id}@{format_version}: "
            f"conflicting items: {detail}"
        )


class ContractNotFoundError(AdapterContractError):
    pass


class AdapterValidationError(ValueError):
    """Base error for dataset input that fails adapter validation."""


class MissingSidecarError(AdapterValidationError):
    def __init__(self, format_id: str, missing: list[tuple[str, str]] | tuple[tuple[str, str], ...]) -> None:
        self.format_id = format_id
        self.missing = tuple(missing)
        detail = ", ".join(f"{path} ({name})" for name, path in self.missing)
        super().__init__(f"Missing required sidecar(s) for {format_id}: {detail}")


class CorruptDatasetError(AdapterValidationError):
    def __init__(
        self,
        format_id: str,
        path: str | Path,
        reason: str,
        *,
        field: str | None = None,
    ) -> None:
        self.format_id = format_id
        self.path = str(path)
        self.reason = reason
        self.field = field
        location = f"{path} (field {field!r})" if field else f"{path}"
        super().__init__(f"Corrupt or invalid {format_id} input at {location}: {reason}")


class UnsupportedAdapterVersionError(AdapterValidationError):
    def __init__(
        self,
        format_id: str,
        path: str | Path,
        expected_version: str,
        found_version: object,
    ) -> None:
        self.format_id = format_id
        self.path = str(path)
        self.expected_version = expected_version
        self.found_version = found_version
        super().__init__(
            f"Unsupported {format_id} format_version in {path}: "
            f"found {found_version!r}, expected {expected_version!r}"
        )


class FormatIdentity(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    format_id: str
    format_version: str
    contract_version: str = ADAPTER_CONTRACT_VERSION

    @field_validator("format_id")
    @classmethod
    def _validate_format_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not _FORMAT_ID_RE.fullmatch(cleaned):
            raise ValueError(
                "format_id must be lowercase letters/digits/underscores starting with a letter"
            )
        return cleaned

    @field_validator("format_version")
    @classmethod
    def _validate_format_version(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned or any(char.isspace() for char in cleaned):
            raise ValueError("format_version must be non-empty text without whitespace")
        return cleaned

    @field_validator("contract_version")
    @classmethod
    def _validate_contract_version(cls, value: str) -> str:
        if value not in SUPPORTED_CONTRACT_VERSIONS:
            supported = ", ".join(sorted(SUPPORTED_CONTRACT_VERSIONS))
            raise ValueError(
                f"unsupported contract_version {value!r}; supported versions: {supported}"
            )
        return value


class AdapterCapabilities(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    can_import: bool
    can_export: bool
    supports_frames: bool
    supports_video: bool
    supports_subtasks: bool

    def as_dict(self) -> dict[str, bool]:
        return {field: bool(getattr(self, field)) for field in CAPABILITY_FIELDS}


class AdapterValidationRule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    rule_id: str
    description: str
    severity: Literal["error", "warning"] = "error"

    @field_validator("rule_id", "description")
    @classmethod
    def _validate_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("must be non-empty text")
        return cleaned


class NormalizedMetadataDeclaration(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    field_sources: dict[str, str]

    @field_validator("field_sources")
    @classmethod
    def _validate_field_sources(cls, value: dict[str, str]) -> dict[str, str]:
        missing = [field for field in NORMALIZED_METADATA_FIELDS if field not in value]
        if missing:
            raise ValueError(
                f"normalized metadata declaration missing fields: {', '.join(missing)}"
            )
        unexpected = sorted(set(value) - set(NORMALIZED_METADATA_FIELDS))
        if unexpected:
            raise ValueError(
                f"unknown normalized metadata fields: {', '.join(unexpected)}"
            )
        cleaned: dict[str, str] = {}
        for field in NORMALIZED_METADATA_FIELDS:
            source = value[field]
            if not isinstance(source, str) or not source.strip():
                raise ValueError(
                    f"normalized metadata source for {field!r} must be non-empty text"
                )
            cleaned[field] = source.strip()
        return cleaned


class SidecarRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    name: str
    path: str
    required: bool
    description: str
    schema_version: str | None = None

    @field_validator("name", "description")
    @classmethod
    def _validate_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("must be non-empty text")
        return cleaned

    @field_validator("path")
    @classmethod
    def _validate_path(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned or "\\" in cleaned:
            raise ValueError("sidecar path must be a relative POSIX path")
        pure = PurePosixPath(cleaned)
        if pure.is_absolute() or ".." in pure.parts or not pure.parts:
            raise ValueError("sidecar path must stay inside the dataset root")
        return pure.as_posix()

    @field_validator("schema_version")
    @classmethod
    def _validate_schema_version(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("schema_version must be non-empty when provided")
        return value.strip() if isinstance(value, str) else value


class DatasetAdapterContract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    identity: FormatIdentity
    capabilities: AdapterCapabilities
    validation_rules: list[AdapterValidationRule]
    normalized_metadata: NormalizedMetadataDeclaration
    sidecar_requirements: list[SidecarRequirement]

    @field_validator("validation_rules")
    @classmethod
    def _validate_rules(
        cls, value: list[AdapterValidationRule]
    ) -> list[AdapterValidationRule]:
        if not value:
            raise ValueError("validation_rules must declare at least one rule")
        seen: set[str] = set()
        for rule in value:
            if rule.rule_id in seen:
                raise ValueError(f"duplicate validation rule_id {rule.rule_id!r}")
            seen.add(rule.rule_id)
        return value

    @field_validator("sidecar_requirements")
    @classmethod
    def _validate_sidecars(
        cls, value: list[SidecarRequirement]
    ) -> list[SidecarRequirement]:
        names: set[str] = set()
        paths: set[str] = set()
        for requirement in value:
            if requirement.name in names:
                raise ValueError(f"duplicate sidecar name {requirement.name!r}")
            if requirement.path in paths:
                raise ValueError(f"duplicate sidecar path {requirement.path!r}")
            names.add(requirement.name)
            paths.add(requirement.path)
        return value


def _optional_format_id(raw: Mapping[str, Any]) -> str | None:
    identity = raw.get("format_identity")
    if isinstance(identity, Mapping):
        value = identity.get("format_id")
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _missing_declarations(raw: Mapping[str, Any]) -> list[str]:
    missing: list[str] = []
    for field in REQUIRED_CONTRACT_DECLARATIONS:
        if field not in raw or raw[field] is None:
            missing.append(field)
    if missing:
        return missing

    format_id = _optional_format_id(raw)
    identity = raw["format_identity"]
    if not isinstance(identity, Mapping):
        raise InvalidAdapterContract(format_id, "format_identity must be an object")
    for field in ("format_id", "format_version"):
        value = identity.get(field)
        if not isinstance(value, str) or not value.strip():
            missing.append(f"format_identity.{field}")

    capabilities = raw["capabilities"]
    if not isinstance(capabilities, Mapping):
        raise InvalidAdapterContract(format_id, "capabilities must be an object")
    for field in CAPABILITY_FIELDS:
        if field not in capabilities or capabilities[field] is None:
            missing.append(f"capabilities.{field}")
        elif not isinstance(capabilities[field], bool):
            raise InvalidAdapterContract(
                format_id, f"capabilities.{field} must be a boolean"
            )

    rules = raw["validation_rules"]
    if not isinstance(rules, list) or not rules:
        missing.append("validation_rules")
    else:
        for index, rule in enumerate(rules):
            if not isinstance(rule, Mapping):
                raise InvalidAdapterContract(
                    format_id, f"validation_rules[{index}] must be an object"
                )
            for field in ("rule_id", "description"):
                value = rule.get(field)
                if not isinstance(value, str) or not value.strip():
                    missing.append(f"validation_rules[{index}].{field}")

    metadata = raw["normalized_metadata"]
    if not isinstance(metadata, Mapping):
        raise InvalidAdapterContract(format_id, "normalized_metadata must be an object")
    field_sources = metadata.get("field_sources")
    if not isinstance(field_sources, Mapping):
        missing.append("normalized_metadata.field_sources")
    else:
        for field in NORMALIZED_METADATA_FIELDS:
            value = field_sources.get(field)
            if not isinstance(value, str) or not value.strip():
                missing.append(f"normalized_metadata.field_sources.{field}")

    sidecars = raw["sidecar_requirements"]
    if not isinstance(sidecars, list):
        raise InvalidAdapterContract(format_id, "sidecar_requirements must be a list")
    for index, requirement in enumerate(sidecars):
        if not isinstance(requirement, Mapping):
            raise InvalidAdapterContract(
                format_id, f"sidecar_requirements[{index}] must be an object"
            )
        for field in REQUIRED_SIDECAR_FIELDS:
            if field not in requirement or requirement[field] is None:
                missing.append(f"sidecar_requirements[{index}].{field}")
            elif field == "required" and not isinstance(requirement[field], bool):
                raise InvalidAdapterContract(
                    format_id, f"sidecar_requirements[{index}].required must be a boolean"
                )
            elif field != "required" and (
                not isinstance(requirement[field], str) or not requirement[field].strip()
            ):
                missing.append(f"sidecar_requirements[{index}].{field}")
    return missing


def parse_adapter_contract(
    raw: DatasetAdapterContract | Mapping[str, Any],
) -> DatasetAdapterContract:
    """Validate a raw adapter declaration and return the contract model.

    Missing top-level or nested declarations raise :class:`IncompleteAdapterContract`
    and list every missing item. Type or value violations raise
    :class:`InvalidAdapterContract`.
    """

    if isinstance(raw, DatasetAdapterContract):
        return raw
    if not isinstance(raw, Mapping):
        raise InvalidAdapterContract(
            None, f"adapter contract must be a mapping, got {type(raw).__name__}"
        )
    format_id = _optional_format_id(raw)
    missing = _missing_declarations(raw)
    if missing:
        raise IncompleteAdapterContract(format_id, missing)
    normalized = dict(raw)
    normalized["identity"] = normalized.pop("format_identity")
    try:
        return DatasetAdapterContract.model_validate(normalized)
    except ValidationError as error:
        details = "; ".join(
            f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}"
            for item in error.errors()
        )
        raise InvalidAdapterContract(format_id, details) from error


def read_adapter_contract(adapter_cls: type) -> DatasetAdapterContract:
    """Read and validate the contract declared by an adapter class."""

    format_id = getattr(adapter_cls, "format_id", None)
    raw: object | None = None
    contract_method: Callable[[], object] | None = getattr(
        adapter_cls, "adapter_contract", None
    )
    if callable(contract_method):
        raw = contract_method()
    elif hasattr(adapter_cls, "contract"):
        raw = adapter_cls.contract
    if raw is None:
        raise IncompleteAdapterContract(
            format_id if isinstance(format_id, str) else None,
            list(REQUIRED_CONTRACT_DECLARATIONS),
        )
    contract = parse_adapter_contract(raw)  # type: ignore[arg-type]
    required_methods = (
        "probe",
        "validate_input",
        "metadata",
        "list_episodes",
        "episode",
        "read_episode_frames",
    )
    missing_methods = [
        f"adapter.{name}"
        for name in required_methods
        if not callable(getattr(adapter_cls, name, None))
    ]
    if missing_methods:
        raise IncompleteAdapterContract(contract.identity.format_id, missing_methods)
    return contract


def adapter_contract_conflicts(
    existing: DatasetAdapterContract,
    incoming: DatasetAdapterContract,
) -> list[str]:
    """Return the conflicting contract items for the same format id/version."""

    conflicts: list[str] = []
    if existing.identity.contract_version != incoming.identity.contract_version:
        conflicts.append("identity.contract_version")
    for field in CAPABILITY_FIELDS:
        if getattr(existing.capabilities, field) != getattr(incoming.capabilities, field):
            conflicts.append(f"capabilities.{field}")
    if existing.validation_rules != incoming.validation_rules:
        conflicts.append("validation_rules")
    if existing.normalized_metadata != incoming.normalized_metadata:
        conflicts.append("normalized_metadata")
    if existing.sidecar_requirements != incoming.sidecar_requirements:
        conflicts.append("sidecar_requirements")
    if not conflicts:
        conflicts.append("duplicate registration")
    return conflicts


def validate_required_sidecars(
    contract: DatasetAdapterContract,
    root: str | Path,
) -> dict[str, Path]:
    """Check declared sidecars under *root* and return present sidecar paths.

    Required sidecars that are absent raise :class:`MissingSidecarError` listing
    every missing name and path. Sidecar paths escaping the dataset root raise
    :class:`AdapterValidationError`.
    """

    root_path = Path(root).expanduser().resolve()
    present: dict[str, Path] = {}
    missing: list[tuple[str, str]] = []
    for requirement in contract.sidecar_requirements:
        candidate = (root_path / requirement.path).resolve()
        if not candidate.is_relative_to(root_path):
            raise AdapterValidationError(
                f"Sidecar {requirement.name!r} for {contract.identity.format_id} "
                f"escapes dataset root: {requirement.path}"
            )
        if candidate.is_file():
            present[requirement.name] = candidate
        elif requirement.required:
            missing.append((requirement.name, requirement.path))
    if missing:
        raise MissingSidecarError(contract.identity.format_id, missing)
    return present


def resolve_relative_file(
    root: Path,
    relative: object,
    *,
    format_id: str,
    declared_in: Path,
    field: str,
) -> Path:
    """Resolve a manifest file reference and reject unsafe or missing files."""

    if not isinstance(relative, str) or not relative.strip() or "\\" in relative:
        raise CorruptDatasetError(
            format_id,
            declared_in,
            "must be a non-empty relative POSIX path",
            field=field,
        )
    pure = PurePosixPath(relative)
    if pure.is_absolute() or ".." in pure.parts:
        raise CorruptDatasetError(
            format_id,
            declared_in,
            f"path {relative!r} must stay inside the dataset root",
            field=field,
        )
    root_resolved = root.resolve()
    candidate = (root_resolved / pure).resolve()
    if not candidate.is_relative_to(root_resolved):
        raise CorruptDatasetError(
            format_id,
            declared_in,
            f"path {relative!r} escapes the dataset root",
            field=field,
        )
    if not candidate.is_file():
        raise CorruptDatasetError(
            format_id,
            declared_in,
            f"missing file {relative!r}",
            field=field,
        )
    return candidate


def read_json_document(path: Path, *, format_id: str) -> object:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise CorruptDatasetError(
            format_id, path, f"unable to read JSON file: {error}"
        ) from error
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise CorruptDatasetError(
            format_id,
            path,
            f"invalid JSON: {error.msg} at line {error.lineno} column {error.colno}",
        ) from error
