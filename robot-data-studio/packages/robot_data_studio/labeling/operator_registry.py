"""Immutable, project-scoped annotation operator manifest registry."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator


class OperatorManifestError(ValueError):
    """A manifest is incomplete or internally ambiguous."""


class OperatorVersionConflict(ValueError):
    """An immutable operator identity and version already has another manifest."""


class OperatorNotFound(KeyError):
    """A requested operator revision is unknown or inactive."""


class OperatorCapabilityError(ValueError):
    """A registered operator does not support the requested input mode."""


class OperatorCapabilities(BaseModel):
    model_config = ConfigDict(extra="forbid")

    windowed: bool
    multi_frame: bool
    signal: bool
    visual: bool
    gpu: bool


class OperatorResolveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    input_types: list[str] = Field(min_length=1)
    windowed: bool = False
    multi_frame: bool = False
    gpu: bool = False


class OperatorOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field_path: str = Field(min_length=1)
    value_type: str = Field(min_length=1)
    description: str = Field(min_length=1)

    @field_validator("field_path", "value_type", "description")
    @classmethod
    def nonempty_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("output fields must not be blank")
        return value.strip()


class ConfidenceSemantics(BaseModel):
    model_config = ConfigDict(extra="forbid")

    minimum: float = Field(ge=0, le=1)
    maximum: float = Field(ge=0, le=1)
    meaning: str = Field(min_length=1)

    @field_validator("meaning")
    @classmethod
    def nonempty_meaning(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("confidence meaning must not be blank")
        return value.strip()

    @model_validator(mode="after")
    def ordered_range(self) -> ConfidenceSemantics:
        if self.minimum >= self.maximum:
            raise ValueError("confidence minimum must be lower than maximum")
        return self


class AnnotationOperatorManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    manifest_version: Literal["1"]
    operator_id: str = Field(min_length=1, pattern=r"^[a-z][a-z0-9._-]*$")
    version: str = Field(min_length=1, pattern=r"^\d+\.\d+\.\d+(?:[-+][a-zA-Z0-9.-]+)?$")
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    inputs: list[str] = Field(min_length=1)
    outputs: list[OperatorOutput] = Field(min_length=1)
    confidence: ConfidenceSemantics
    provenance_requirements: list[str] = Field(min_length=1)
    capabilities: OperatorCapabilities

    @field_validator("name", "description")
    @classmethod
    def nonempty_description(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("manifest text must not be blank")
        return value.strip()

    @field_validator("inputs", "provenance_requirements")
    @classmethod
    def unique_nonempty_entries(cls, values: list[str]) -> list[str]:
        normalized = [item.strip() for item in values]
        if any(not item for item in normalized):
            raise ValueError("entries must not be empty")
        if len(normalized) != len(set(normalized)):
            raise ValueError("entries must not contain duplicates")
        return normalized

    @model_validator(mode="after")
    def unique_output_paths(self) -> AnnotationOperatorManifest:
        paths = [output.field_path for output in self.outputs]
        if len(paths) != len(set(paths)):
            raise ValueError("outputs contain duplicate field_path")
        return self


def builtin_operator_manifests() -> tuple[AnnotationOperatorManifest, ...]:
    """Return the deterministic and VLM producers already shipped by RDS."""
    shared = {
        "inputs": ["observation.state", "action"],
        "outputs": [
            {
                "field_path": "stage/subgoal/outcome",
                "value_type": "label_timeline_v1",
                "description": "Stage, subgoal and outcome annotations",
            }
        ],
        "confidence": {
            "minimum": 0.0,
            "maximum": 1.0,
            "meaning": "confidence declared by the deterministic producer or VLM",
        },
        "provenance_requirements": [
            "producer_kind",
            "producer_version",
            "input_scope",
            "confidence_semantics",
        ],
    }
    capabilities = {
        "windowed": False,
        "multi_frame": True,
        "signal": True,
        "visual": False,
        "gpu": False,
    }
    return tuple(
        AnnotationOperatorManifest.model_validate(
            {
                **shared,
                "manifest_version": "1",
                "operator_id": operator_id,
                "version": "1.0.0",
                "name": name,
                "description": description,
                "capabilities": {
                    **capabilities,
                    "windowed": operator_id == "label-timeline-vlm",
                    "visual": operator_id == "label-timeline-vlm",
                },
            }
        )
        for operator_id, name, description in (
            (
                "deterministic-stage",
                "Deterministic stage segmentation",
                "Derives stage boundaries from trajectory evidence.",
            ),
            (
                "label-timeline-vlm",
                "Label timeline VLM",
                "Names and enriches deterministic stage anchors using a VLM.",
            ),
        )
    )


class AnnotationOperatorRegistry:
    """Persist immutable versions under one project's artifact directory."""

    def __init__(self, project_artifact_dir: str | Path) -> None:
        self.path = Path(project_artifact_dir) / "annotation-operators" / "registry.json"

    def list(self) -> dict[str, Any]:
        records = self._read()
        for manifest in builtin_operator_manifests():
            records.setdefault(manifest.operator_id, {}).setdefault("versions", {})[
                manifest.version
            ] = {"manifest": manifest.model_dump(mode="json"), "active": True, "builtin": True}
        operators = []
        for operator_id, record in sorted(records.items()):
            versions = {
                version: self._revision_view(revision)
                for version, revision in record["versions"].items()
            }
            operators.append({"operator_id": operator_id, "versions": versions})
        return {"operators": operators}

    def register(self, raw: dict[str, Any]) -> dict[str, Any]:
        try:
            manifest = AnnotationOperatorManifest.model_validate(raw)
        except ValidationError as error:
            raise OperatorManifestError(str(error)) from error
        payload = manifest.model_dump(mode="json")
        for builtin in builtin_operator_manifests():
            if (manifest.operator_id, manifest.version) == (builtin.operator_id, builtin.version):
                if builtin.model_dump(mode="json") != payload:
                    raise OperatorVersionConflict(
                        f"built-in operator {manifest.operator_id}@{manifest.version} is immutable"
                    )
                return self._revision_view(
                    {"manifest": payload, "active": True, "builtin": True}
                )
        records = self._read()
        versions = records.setdefault(manifest.operator_id, {}).setdefault("versions", {})
        existing = versions.get(manifest.version)
        if existing is not None:
            if existing["manifest"] != payload:
                raise OperatorVersionConflict(
                    f"operator {manifest.operator_id}@{manifest.version} is immutable"
                )
            return self._revision_view(existing)
        versions[manifest.version] = {"manifest": payload, "active": False}
        self._write(records)
        return self._revision_view(versions[manifest.version])

    def get(self, operator_id: str, version: str, *, require_active: bool = False) -> dict[str, Any]:
        records = {
            item["operator_id"]: item for item in self.list()["operators"]
        }
        try:
            revision = records[operator_id]["versions"][version]
        except KeyError as error:
            raise OperatorNotFound(f"operator {operator_id}@{version} was not found") from error
        if require_active and not revision["active"]:
            raise OperatorNotFound(f"operator {operator_id}@{version} is inactive")
        return self._revision_view(revision)

    def set_active(self, operator_id: str, version: str, active: bool) -> dict[str, Any]:
        if any(
            (manifest.operator_id, manifest.version) == (operator_id, version)
            for manifest in builtin_operator_manifests()
        ):
            raise OperatorVersionConflict("built-in operator activation cannot be changed")
        records = self._read()
        try:
            revision = records[operator_id]["versions"][version]
        except KeyError as error:
            raise OperatorNotFound(f"operator {operator_id}@{version} was not found") from error
        if revision.get("builtin"):
            raise OperatorVersionConflict("built-in operator activation cannot be changed")
        revision["active"] = active
        self._write(records)
        return self._revision_view(revision)

    def resolve(
        self,
        operator_id: str,
        version: str,
        *,
        input_types: list[str],
        windowed: bool = False,
        multi_frame: bool = False,
        gpu: bool = False,
    ) -> dict[str, Any]:
        try:
            revision = self.get(operator_id, version, require_active=True)
        except OperatorNotFound as error:
            self.record_refusal(operator_id, version, str(error))
            raise
        requested = set(input_types)
        unknown = requested - {"signal", "visual"}
        if unknown:
            reason = f"unsupported input type(s): {', '.join(sorted(unknown))}"
            self.record_refusal(operator_id, version, reason)
            raise OperatorCapabilityError(reason)
        capabilities = revision["capabilities"]
        missing = sorted(
            capability
            for capability, required in (
                ("signal", "signal" in requested),
                ("visual", "visual" in requested),
                ("windowed", windowed),
                ("multi_frame", multi_frame),
                ("gpu", gpu),
            )
            if required and not capabilities[capability]
        )
        if missing:
            reason = f"operator lacks requested capability: {', '.join(missing)}"
            self.record_refusal(operator_id, version, reason)
            raise OperatorCapabilityError(reason)
        return {**revision, "requested": {
            "input_types": input_types,
            "windowed": windowed,
            "multi_frame": multi_frame,
            "gpu": gpu,
        }}

    def record_refusal(self, operator_id: str, version: str, reason: str) -> dict[str, str]:
        record = {
            "operator_id": operator_id,
            "version": version,
            "reason": reason,
        }
        directory = self.path.parent / "refusals"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / f"{uuid4().hex}.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return record

    @staticmethod
    def _revision_view(revision: dict[str, Any]) -> dict[str, Any]:
        manifest = revision["manifest"]
        return {
            **revision,
            "manifest_complete": True,
            "capabilities": manifest["capabilities"],
        }

    def _read(self) -> dict[str, Any]:
        if not self.path.exists():
            return {}
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise OperatorManifestError("operator registry must be an object")
        return raw

    def _write(self, records: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
