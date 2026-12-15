"""Producer declarations and replay plans for LabelTimeline annotations."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .validator import ValidationResult, _check_producer

_REQUIRED_PARTS = (
    "inputs",
    "output",
    "confidence_semantics",
    "provenance",
)


def _version_key(declaration: Mapping[str, Any]) -> str:
    provenance = declaration.get("provenance") or {}
    if declaration.get("kind") == "model":
        return "/".join(
            str(provenance.get(key))
            for key in ("model", "model_version", "prompt_version", "taxonomy_version")
        )
    return f"{declaration.get('kind')}/{provenance.get('taxonomy_version')}"


def validate_declaration(raw: Any) -> ValidationResult:
    """Validate the input/output/confidence/provenance quartet before emission."""
    errors: list[str] = []
    if not isinstance(raw, Mapping):
        return ValidationResult(False, ("declaration must be an object",))
    _check_producer(dict(raw), "declaration", errors)
    for part in _REQUIRED_PARTS:
        if part not in raw:
            errors.append(f"declaration.{part} is required")
    return ValidationResult(not errors, tuple(errors))


@dataclass(frozen=True)
class ReplayPlan:
    producer_name: str
    version: str
    inputs: tuple[str, ...]
    available: bool
    unavailable_reason: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "producer_name": self.producer_name,
            "version": self.version,
            "inputs": list(self.inputs),
            "available": self.available,
            "unavailable_reason": self.unavailable_reason,
        }


class ProducerRegistry:
    """In-memory registry of admitted producers and their available versions."""

    def __init__(self) -> None:
        self._declarations: dict[str, dict[str, Any]] = {}
        self._versions: dict[str, set[str]] = {}

    def register(self, raw: Mapping[str, Any]) -> str:
        result = validate_declaration(raw)
        if not result.valid:
            raise ValueError(f"invalid producer declaration: {result.first_error}")
        declaration = dict(raw)
        name = str(declaration["name"])
        version = _version_key(declaration)
        self._declarations[name] = declaration
        self._versions.setdefault(name, set()).add(version)
        return version

    def available(self, name: str, version: str) -> bool:
        return version in self._versions.get(name, set())

    def declaration(self, name: str) -> dict[str, Any] | None:
        declaration = self._declarations.get(name)
        return dict(declaration) if declaration else None

    def plan_replay(self, package: Mapping[str, Any]) -> ReplayPlan:
        """Build a replay plan from a stored package without mutating it."""
        name = str(package.get("producer_identity", ""))
        versions = package.get("producer_versions") or {}
        version = str(versions.get("version", ""))
        inputs = tuple(str(item) for item in package.get("canonical_inputs", []))
        available = self.available(name, version)
        reason = None if available else f"producer {name!r} version {version!r} is unavailable"
        return ReplayPlan(name, version, inputs, available, reason)
