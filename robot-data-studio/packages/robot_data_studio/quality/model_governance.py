"""Version binding, comparison, rerun, diff, lifecycle and gates for producers.

The module is intentionally pure: it validates declared versions and produces
explicit, auditable results. It never substitutes a current default for a
version that is unavailable, and it never rewrites historical results.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from robot_data_studio.audit import taxonomy

NOT_APPLICABLE = "not_applicable"
PRODUCER_KINDS = ("model", "deterministic")
MODEL_BINDING_FIELDS = ("model", "model_version", "prompt_version")
SHARED_BINDING_FIELDS = ("taxonomy_version", "batch_version")
GATE_STATUSES = ("passed", "blocked", "unavailable")


class ModelGovernanceError(ValueError):
    """Base error for model governance violations."""


class InvalidVersionBindingError(ModelGovernanceError):
    """A producer declaration does not carry a complete, coherent version set."""


class UnresolvedVersionError(ModelGovernanceError):
    """A declared version is missing or unavailable."""


class BatchMismatchError(ModelGovernanceError):
    """Results from different episode sets were submitted as one batch."""


class DeprecatedVersionError(ModelGovernanceError):
    """A deprecated or unknown model version was used for a new task."""


class GateConfigurationError(ModelGovernanceError):
    """Gate configuration is missing, invalid or cannot be rolled back."""


def _nonempty_text(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InvalidVersionBindingError(f"{label} must be a non-empty string")
    return value.strip()


def _canonical_json(payload: Mapping[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


@dataclass(frozen=True)
class VersionBinding:
    """Concrete versions a producer run is bound to."""

    kind: str
    model: str
    model_version: str
    prompt_version: str
    taxonomy_version: str
    batch_version: str

    def as_dict(self) -> dict[str, str]:
        return {
            "kind": self.kind,
            "model": self.model,
            "model_version": self.model_version,
            "prompt_version": self.prompt_version,
            "taxonomy_version": self.taxonomy_version,
            "batch_version": self.batch_version,
        }

    def version_fingerprint(self) -> str:
        payload = _canonical_json(self.as_dict()).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()


def bind_versions(raw: Mapping[str, Any]) -> VersionBinding:
    """Validate a declaration and build an immutable version binding.

    Model producers must declare all five concrete versions. Deterministic
    producers declare only taxonomy and batch versions; model and prompt
    versions are explicitly recorded as ``not_applicable``.
    """
    if not isinstance(raw, Mapping):
        raise InvalidVersionBindingError("producer declaration must be an object")
    kind = raw.get("kind")
    if kind not in PRODUCER_KINDS:
        raise InvalidVersionBindingError(
            f"kind must be one of {PRODUCER_KINDS}, got {kind!r}"
        )
    taxonomy_version = _nonempty_text(raw.get("taxonomy_version"), "taxonomy_version")
    batch_version = _nonempty_text(raw.get("batch_version"), "batch_version")
    if kind == "deterministic":
        for key in MODEL_BINDING_FIELDS:
            declared = raw.get(key)
            if declared not in (None, NOT_APPLICABLE):
                raise InvalidVersionBindingError(
                    f"deterministic producer must not declare {key}; "
                    f"use {NOT_APPLICABLE!r}"
                )
        return VersionBinding(
            kind=kind,
            model=NOT_APPLICABLE,
            model_version=NOT_APPLICABLE,
            prompt_version=NOT_APPLICABLE,
            taxonomy_version=taxonomy_version,
            batch_version=batch_version,
        )
    model = _nonempty_text(raw.get("model"), "model")
    model_version = _nonempty_text(raw.get("model_version"), "model_version")
    prompt_version = _nonempty_text(raw.get("prompt_version"), "prompt_version")
    return VersionBinding(
        kind=kind,
        model=model,
        model_version=model_version,
        prompt_version=prompt_version,
        taxonomy_version=taxonomy_version,
        batch_version=batch_version,
    )


@dataclass(frozen=True)
class VersionRegistry:
    """Registry of versions that are currently resolvable."""

    model_versions: Mapping[str, frozenset[str]] = field(default_factory=dict)
    prompt_versions: frozenset[str] = frozenset()
    taxonomy_versions: frozenset[str] = frozenset()
    batch_versions: frozenset[str] = frozenset()

    def unresolved(self, binding: VersionBinding) -> tuple[str, ...]:
        missing: list[str] = []
        if binding.kind == "model":
            available = self.model_versions.get(binding.model, frozenset())
            if binding.model_version not in available:
                missing.append(f"model {binding.model}@{binding.model_version}")
            if binding.prompt_version not in self.prompt_versions:
                missing.append(f"prompt {binding.prompt_version}")
        if binding.taxonomy_version not in self.taxonomy_versions:
            missing.append(f"taxonomy {binding.taxonomy_version}")
        if binding.batch_version not in self.batch_versions:
            missing.append(f"batch {binding.batch_version}")
        return tuple(missing)

    def require_resolved(self, binding: VersionBinding) -> None:
        missing = self.unresolved(binding)
        if missing:
            raise UnresolvedVersionError(
                "unavailable versions: " + ", ".join(missing)
            )


@dataclass(frozen=True)
class ModelResult:
    """One producer's annotated result for a single episode batch."""

    binding: VersionBinding
    episode_ids: tuple[str, ...]
    items: Mapping[str, Mapping[str, Any]]
    cost: float

    def __post_init__(self) -> None:
        if not self.episode_ids or len(set(self.episode_ids)) != len(self.episode_ids):
            raise BatchMismatchError("a result must carry unique, non-empty episode ids")
        if self.cost < 0:
            raise ModelGovernanceError("cost must be non-negative")


@dataclass(frozen=True)
class DifferenceEntry:
    item_id: str
    field: str
    before: Any
    after: Any
    before_evidence: Any
    after_evidence: Any
    before_binding: dict[str, str]
    after_binding: dict[str, str]


@dataclass(frozen=True)
class ModelComparisonReport:
    episode_ids: tuple[str, ...]
    compared_items: int
    agreeing_items: int
    agreement: float
    differences: tuple[DifferenceEntry, ...]
    costs: Mapping[str, float]
    bindings: Mapping[str, dict[str, str]]

    def as_dict(self) -> dict[str, Any]:
        return {
            "episode_ids": list(self.episode_ids),
            "compared_items": self.compared_items,
            "agreeing_items": self.agreeing_items,
            "agreement": self.agreement,
            "differences": [
                {
                    "item_id": item.item_id,
                    "field": item.field,
                    "before": item.before,
                    "after": item.after,
                    "before_evidence": item.before_evidence,
                    "after_evidence": item.after_evidence,
                    "before_binding": item.before_binding,
                    "after_binding": item.after_binding,
                }
                for item in self.differences
            ],
            "costs": dict(self.costs),
            "bindings": dict(self.bindings),
        }


def compare_models_on_batch(results: Sequence[ModelResult]) -> ModelComparisonReport:
    """Compare two or more model results produced from the same episode set."""
    if len(results) < 2:
        raise ModelGovernanceError("a batch comparison requires at least two results")
    episode_sets = {frozenset(result.episode_ids) for result in results}
    if len(episode_sets) != 1:
        raise BatchMismatchError(
            "cannot compare results from different episode sets as one batch"
        )
    for result in results:
        if result.binding.kind != "model":
            raise ModelGovernanceError("batch comparison requires model producers")
    labels = [
        f"{result.binding.model}@{result.binding.model_version}" for result in results
    ]
    if len(set(labels)) != len(labels):
        raise ModelGovernanceError("each compared result must use a distinct model")

    common_ids = set.intersection(*(set(result.items) for result in results))
    differing: list[DifferenceEntry] = []
    agreeing = 0
    for item_id in sorted(common_ids):
        fields = set.intersection(
            *(set(result.items[item_id]) for result in results)
        )
        for field_name in sorted(fields):
            values = [result.items[item_id][field_name] for result in results]
            if all(value == values[0] for value in values[1:]):
                agreeing += 1
                continue
            differing.append(
                DifferenceEntry(
                    item_id=item_id,
                    field=field_name,
                    before=values[0],
                    after=values[-1],
                    before_evidence=results[0].items[item_id].get("evidence"),
                    after_evidence=results[-1].items[item_id].get("evidence"),
                    before_binding=results[0].binding.as_dict(),
                    after_binding=results[-1].binding.as_dict(),
                )
            )
    total_fields = agreeing + len(differing)
    return ModelComparisonReport(
        episode_ids=tuple(sorted(episode_sets.pop())),
        compared_items=len(common_ids),
        agreeing_items=agreeing,
        agreement=(agreeing / total_fields) if total_fields else 0.0,
        differences=tuple(differing),
        costs={label: result.cost for label, result in zip(labels, results)},
        bindings={
            label: result.binding.as_dict() for label, result in zip(labels, results)
        },
    )


@dataclass(frozen=True)
class RerunPlan:
    """A recorded-version rerun producing a distinct package identity."""

    binding: VersionBinding
    package_id: str
    available: bool
    unavailable_versions: tuple[str, ...]
    reason: str | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "binding": self.binding.as_dict(),
            "package_id": self.package_id,
            "available": self.available,
            "unavailable_versions": list(self.unavailable_versions),
            "reason": self.reason,
        }


def build_rerun_plan(
    binding: VersionBinding,
    *,
    registry: VersionRegistry,
    package_id: str,
) -> RerunPlan:
    """Reuse recorded versions verbatim; never fall back to current defaults."""
    new_id = _nonempty_text(package_id, "package_id")
    missing = registry.unresolved(binding)
    reason = None if not missing else "unavailable versions: " + ", ".join(missing)
    return RerunPlan(
        binding=binding,
        package_id=new_id,
        available=not missing,
        unavailable_versions=missing,
        reason=reason,
    )


@dataclass(frozen=True)
class AnnotationDiff:
    added: tuple[str, ...]
    removed: tuple[str, ...]
    changed: tuple[DifferenceEntry, ...]
    unchanged: tuple[str, ...]
    unmatched: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "added": list(self.added),
            "removed": list(self.removed),
            "changed": [
                {
                    "item_id": item.item_id,
                    "field": item.field,
                    "before": item.before,
                    "after": item.after,
                    "before_evidence": item.before_evidence,
                    "after_evidence": item.after_evidence,
                    "before_binding": item.before_binding,
                    "after_binding": item.after_binding,
                }
                for item in self.changed
            ],
            "unchanged": list(self.unchanged),
            "unmatched": list(self.unmatched),
        }


def diff_annotation_versions(
    before: Mapping[str, Mapping[str, Any]],
    after: Mapping[str, Mapping[str, Any]],
    *,
    before_binding: VersionBinding,
    after_binding: VersionBinding,
) -> AnnotationDiff:
    """Diff two annotation versions by stable item identity."""
    before_ids = set(before)
    after_ids = set(after)
    changed: list[DifferenceEntry] = []
    unchanged: list[str] = []
    for item_id in sorted(before_ids & after_ids):
        old_item = before[item_id]
        new_item = after[item_id]
        fields = set(old_item) | set(new_item)
        item_changed = False
        for field_name in sorted(fields):
            old_value = old_item.get(field_name)
            new_value = new_item.get(field_name)
            if old_value == new_value:
                continue
            item_changed = True
            changed.append(
                DifferenceEntry(
                    item_id=item_id,
                    field=field_name,
                    before=old_value,
                    after=new_value,
                    before_evidence=old_item.get("evidence"),
                    after_evidence=new_item.get("evidence"),
                    before_binding=before_binding.as_dict(),
                    after_binding=after_binding.as_dict(),
                )
            )
        if not item_changed:
            unchanged.append(item_id)
    return AnnotationDiff(
        added=tuple(sorted(after_ids - before_ids)),
        removed=tuple(sorted(before_ids - after_ids)),
        changed=tuple(changed),
        unchanged=tuple(unchanged),
        unmatched=(),
    )


@dataclass(frozen=True)
class LifecycleAudit:
    model: str
    version: str
    action: str
    actor: str
    at: str
    reason: str
    before: str | None
    after: str | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "version": self.version,
            "action": self.action,
            "actor": self.actor,
            "at": self.at,
            "reason": self.reason,
            "before": self.before,
            "after": self.after,
        }


@dataclass(frozen=True)
class ModelLifecycle:
    """In-memory model lifecycle with append-only audit history."""

    _versions: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    _deprecated: frozenset[tuple[str, str]] = frozenset()
    _audits: tuple[LifecycleAudit, ...] = ()
    _active: Mapping[str, str] = field(default_factory=dict)

    @classmethod
    def empty(cls) -> ModelLifecycle:
        return cls()

    def register(
        self,
        model: str,
        version: str,
        *,
        actor: str,
        at: str,
        reason: str,
    ) -> ModelLifecycle:
        name = _nonempty_text(model, "model")
        ver = _nonempty_text(version, "version")
        existing = self._versions.get(name, ())
        if ver in existing:
            raise ModelGovernanceError(f"{name}@{ver} is already registered")
        audit = LifecycleAudit(
            model=name,
            version=ver,
            action="register",
            actor=_nonempty_text(actor, "actor"),
            at=_nonempty_text(at, "at"),
            reason=_nonempty_text(reason, "reason"),
            before=None,
            after=ver,
        )
        return ModelLifecycle(
            _versions={**self._versions, name: (*existing, ver)},
            _deprecated=self._deprecated,
            _audits=(*self._audits, audit),
            _active={**self._active, name: ver},
        )

    def deprecate(
        self,
        model: str,
        version: str,
        *,
        actor: str,
        at: str,
        reason: str,
    ) -> ModelLifecycle:
        name = _nonempty_text(model, "model")
        ver = _nonempty_text(version, "version")
        if ver not in self._versions.get(name, ()):
            raise ModelGovernanceError(f"{name}@{ver} is not registered")
        if (name, ver) in self._deprecated:
            raise ModelGovernanceError(f"{name}@{ver} is already deprecated")
        audit = LifecycleAudit(
            model=name,
            version=ver,
            action="deprecate",
            actor=_nonempty_text(actor, "actor"),
            at=_nonempty_text(at, "at"),
            reason=_nonempty_text(reason, "reason"),
            before=ver,
            after=None,
        )
        deprecated = self._deprecated | {(name, ver)}
        active = dict(self._active)
        if active.get(name) == ver:
            retained = [
                candidate
                for candidate in self._versions.get(name, ())
                if (name, candidate) not in deprecated
            ]
            if retained:
                active[name] = retained[-1]
            else:
                active.pop(name, None)
        return ModelLifecycle(
            _versions=self._versions,
            _deprecated=deprecated,
            _audits=(*self._audits, audit),
            _active=active,
        )

    def rollback(
        self,
        model: str,
        *,
        actor: str,
        at: str,
        reason: str,
    ) -> tuple[ModelLifecycle, str]:
        """Activate the most recent retained, non-deprecated version."""
        name = _nonempty_text(model, "model")
        candidates = [
            version
            for version in self._versions.get(name, ())
            if (name, version) not in self._deprecated
        ]
        if not candidates:
            raise ModelGovernanceError(f"no retained version exists for {name}")
        target = candidates[-1]
        audit = LifecycleAudit(
            model=name,
            version=target,
            action="rollback",
            actor=_nonempty_text(actor, "actor"),
            at=_nonempty_text(at, "at"),
            reason=_nonempty_text(reason, "reason"),
            before=self.active_version(name),
            after=target,
        )
        updated = ModelLifecycle(
            _versions=self._versions,
            _deprecated=self._deprecated,
            _audits=(*self._audits, audit),
            _active={**self._active, name: target},
        )
        return updated, target

    def retained_versions(self, model: str) -> tuple[str, ...]:
        """Return registered versions that are not deprecated, in registration order."""
        return tuple(
            version
            for version in self._versions.get(model, ())
            if (model, version) not in self._deprecated
        )

    def rollback_to(
        self,
        model: str,
        version: str,
        *,
        actor: str,
        at: str,
        reason: str,
    ) -> tuple[ModelLifecycle, str]:
        """Activate a specific retained, non-deprecated version."""
        name = _nonempty_text(model, "model")
        ver = _nonempty_text(version, "version")
        if ver not in self._versions.get(name, ()) or (name, ver) in self._deprecated:
            raise ModelGovernanceError(
                f"model version {name}@{ver} is not a retained usable version"
            )
        audit = LifecycleAudit(
            model=name,
            version=ver,
            action="rollback",
            actor=_nonempty_text(actor, "actor"),
            at=_nonempty_text(at, "at"),
            reason=_nonempty_text(reason, "reason"),
            before=self.active_version(name),
            after=ver,
        )
        updated = ModelLifecycle(
            _versions=self._versions,
            _deprecated=self._deprecated,
            _audits=(*self._audits, audit),
            _active={**self._active, name: ver},
        )
        return updated, ver

    def active_version(self, model: str) -> str | None:
        versions = self._versions.get(model, ())
        active = self._active.get(model)
        if active is not None and active in versions and (model, active) not in self._deprecated:
            return active
        candidates = [
            version
            for version in versions
            if (model, version) not in self._deprecated
        ]
        return candidates[-1] if candidates else None

    def require_usable(self, model: str, version: str) -> None:
        ver = _nonempty_text(version, "version")
        if ver not in self._versions.get(model, ()) or (model, ver) in self._deprecated:
            raise DeprecatedVersionError(f"model version {model}@{ver} is not usable")

    @property
    def audits(self) -> tuple[LifecycleAudit, ...]:
        return self._audits


@dataclass(frozen=True)
class GateConfig:
    version: str
    thresholds: Mapping[str, float]
    review_types: tuple[str, ...]
    review_selector_snapshot: tuple[Mapping[str, Any], ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "thresholds": dict(self.thresholds),
            "review_types": list(self.review_types),
            "review_selector_snapshot": [
                {**selector, "resolved": dict(selector["resolved"])}
                for selector in self.review_selector_snapshot
            ],
        }


_REVIEW_TYPE_VALUE = re.compile(r"[a-z][a-z0-9_-]*\Z")
_SEVERITY_ORDER = ("info", "warn", "error", "critical")


def resolve_review_type_selectors(review_types: Sequence[str]) -> tuple[dict[str, Any], ...]:
    """Parse review selectors and freeze their taxonomy-dependent mapping."""
    if not isinstance(review_types, Sequence) or isinstance(review_types, (str, bytes)):
        raise GateConfigurationError("review_types must be an array of strings")

    resolved: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, raw in enumerate(review_types):
        if not isinstance(raw, str) or not raw.strip():
            raise GateConfigurationError(f"review_types[{index}] must be a non-empty string")
        selector = raw.strip()
        if selector in seen:
            raise GateConfigurationError(f"review_types contains duplicate selector {selector!r}")
        seen.add(selector)

        if ":" in selector:
            kind, value = selector.split(":", 1)
            if not _REVIEW_TYPE_VALUE.fullmatch(value) or ":" in value:
                raise GateConfigurationError(f"review_types[{index}] has an invalid selector value")
            if kind == "event":
                entry = taxonomy.CANONICAL_REGISTRY.get(value)
                if entry is None:
                    raise GateConfigurationError(
                        f"review_types[{index}] references unknown canonical event code {value!r}"
                    )
                mapping = {
                    "code": entry.code,
                    "category": entry.category.value,
                    "severity": entry.severity.value,
                }
            elif kind == "category":
                if value not in {category.value for category in taxonomy.EventCategory}:
                    raise GateConfigurationError(
                        f"review_types[{index}] has unknown event category {value!r}"
                    )
                mapping = {"category": value}
            elif kind == "severity":
                if value not in _SEVERITY_ORDER:
                    raise GateConfigurationError(
                        f"review_types[{index}] has unknown event severity {value!r}"
                    )
                mapping = {
                    "minimum_severity": value,
                    "matched_severities": list(_SEVERITY_ORDER[_SEVERITY_ORDER.index(value) :]),
                }
            elif kind == "finding":
                mapping = {"field": "finding.type", "equals": value}
            elif kind == "mistake":
                mapping = {"field": "label.mistake_type", "equals": value}
            else:
                raise GateConfigurationError(
                    f"review_types[{index}] uses unsupported selector kind {kind!r}"
                )
        else:
            kind = "bare"
            value = selector
            if not _REVIEW_TYPE_VALUE.fullmatch(value):
                raise GateConfigurationError(f"review_types[{index}] contains unsupported characters")
            mapping = {
                "fields": ["finding.type", "event.code", "label.mistake_type"],
                "equals": value,
            }

        resolved.append(
            {
                "selector": selector,
                "kind": kind,
                "value": value,
                "resolved": mapping,
            }
        )
    return tuple(resolved)


@dataclass(frozen=True)
class ConfigAudit:
    config_id: str
    version: str
    action: str
    actor: str
    at: str
    reason: str
    before: str | None = None
    after: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "config_id": self.config_id,
            "version": self.version,
            "action": self.action,
            "actor": self.actor,
            "at": self.at,
            "reason": self.reason,
            "before": self.before,
            "after": self.after,
        }


class GateConfigStore:
    """File-backed, versioned gate configuration with reversible history."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()

    def _path(self, config_id: str) -> Path:
        name = _nonempty_text(config_id, "config_id")
        if not all(char.isalnum() or char in "._-" for char in name):
            raise GateConfigurationError("config_id contains unsupported characters")
        return self.root / "gate-configs" / f"{name}.json"

    def _read(self, config_id: str) -> dict[str, Any]:
        path = self._path(config_id)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except OSError as error:
            raise GateConfigurationError(
                f"gate config {config_id!r} could not be read: {error}"
            ) from error
        except json.JSONDecodeError as error:
            raise GateConfigurationError(
                f"gate config {config_id!r} is not valid JSON: {error}"
            ) from error
        if not isinstance(raw, Mapping):
            raise GateConfigurationError("gate config file must contain an object")
        return dict(raw)

    @staticmethod
    def _parse(raw: Mapping[str, Any]) -> GateConfig:
        version = _nonempty_text(raw.get("version"), "version")
        thresholds = raw.get("thresholds")
        if not isinstance(thresholds, Mapping):
            raise GateConfigurationError("thresholds must be an object")
        parsed: dict[str, float] = {}
        for key, value in thresholds.items():
            if not isinstance(key, str) or not key:
                raise GateConfigurationError("threshold names must be non-empty strings")
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise GateConfigurationError(f"threshold {key} must be numeric")
            parsed[key] = float(value)
        review_types = raw.get("review_types") or []
        if not isinstance(review_types, list) or not all(
            isinstance(item, str) and item for item in review_types
        ):
            raise GateConfigurationError("review_types must be an array of strings")
        expected_snapshot = resolve_review_type_selectors(review_types)
        stored_snapshot = raw.get("review_selector_snapshot")
        if stored_snapshot is None:
            snapshot = expected_snapshot
        else:
            if not isinstance(stored_snapshot, list) or len(stored_snapshot) != len(expected_snapshot):
                raise GateConfigurationError("review selector snapshot is corrupt")
            snapshot_items: list[dict[str, Any]] = []
            for stored, expected in zip(stored_snapshot, expected_snapshot, strict=True):
                if not isinstance(stored, Mapping) or any(
                    stored.get(key) != expected[key] for key in ("selector", "kind", "value")
                ):
                    raise GateConfigurationError("review selector snapshot does not match review_types")
                mapping = stored.get("resolved")
                if not isinstance(mapping, Mapping):
                    raise GateConfigurationError("review selector mapping snapshot is corrupt")
                snapshot_items.append(
                    {
                        "selector": expected["selector"],
                        "kind": expected["kind"],
                        "value": expected["value"],
                        "resolved": dict(mapping),
                    }
                )
            snapshot = tuple(snapshot_items)
        return GateConfig(version, parsed, tuple(review_types), tuple(snapshot))

    def create(
        self,
        config_id: str,
        *,
        version: str,
        thresholds: Mapping[str, float],
        review_types: Sequence[str],
        actor: str,
        at: str,
        reason: str,
    ) -> GateConfig:
        path = self._path(config_id)
        if path.exists():
            raise GateConfigurationError(f"gate config {config_id!r} already exists")
        config = self._parse(
            {
                "version": version,
                "thresholds": dict(thresholds),
                "review_types": list(review_types),
            }
        )
        audit = ConfigAudit(
            config_id, config.version, "create", actor, at, reason, None, config.version
        ).as_dict()
        payload = {
            "current": config.as_dict(),
            "history": [config.as_dict()],
            "audits": [audit],
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_canonical_json(payload) + "\n", encoding="utf-8")
        return config

    def current(self, config_id: str) -> GateConfig:
        return self._parse(self._read(config_id)["current"])

    def state(self, config_id: str) -> dict[str, Any] | None:
        """Return current config, retained history and audits, or None if absent."""
        path = self._path(config_id)
        if not path.exists():
            return None
        payload = self._read(config_id)
        current = payload.get("current")
        history = payload.get("history")
        audits = payload.get("audits")
        if not isinstance(current, Mapping) or not isinstance(history, list):
            raise GateConfigurationError("gate config state is corrupt")
        if not isinstance(audits, list):
            raise GateConfigurationError("gate config audits are corrupt")
        parsed_history = [self._parse(entry).as_dict() for entry in history]
        parsed_audits = [
            ConfigAudit(
                str(entry["config_id"]),
                str(entry["version"]),
                str(entry["action"]),
                str(entry["actor"]),
                str(entry["at"]),
                str(entry["reason"]),
                str(entry["before"]) if entry.get("before") is not None else None,
                str(entry["after"]) if entry.get("after") is not None else None,
            ).as_dict()
            for entry in audits
            if isinstance(entry, Mapping)
        ]
        return {
            "current": self._parse(current).as_dict(),
            "history": parsed_history,
            "audits": parsed_audits,
        }

    def update(
        self,
        config_id: str,
        *,
        version: str,
        thresholds: Mapping[str, float],
        review_types: Sequence[str],
        actor: str,
        at: str,
        reason: str,
    ) -> GateConfig:
        payload = self._read(config_id)
        config = self._parse(
            {
                "version": version,
                "thresholds": dict(thresholds),
                "review_types": list(review_types),
            }
        )
        history = payload.get("history")
        audits = payload.get("audits")
        if not isinstance(history, list) or not isinstance(audits, list):
            raise GateConfigurationError("gate config history is corrupt")
        if any(
            isinstance(entry, Mapping) and entry.get("version") == config.version
            for entry in history
        ):
            raise GateConfigurationError(
                f"gate config version {config.version} already exists"
            )
        current = payload.get("current")
        current_version = current.get("version") if isinstance(current, Mapping) else None
        updated = {
            "current": config.as_dict(),
            "history": [*history, config.as_dict()],
            "audits": [
                *audits,
                ConfigAudit(
                    config_id,
                    config.version,
                    "update",
                    actor,
                    at,
                    reason,
                    str(current_version) if current_version is not None else None,
                    config.version,
                ).as_dict(),
            ],
        }
        self._path(config_id).write_text(
            _canonical_json(updated) + "\n", encoding="utf-8"
        )
        return config

    def rollback(
        self,
        config_id: str,
        *,
        version: str,
        actor: str,
        at: str,
        reason: str,
    ) -> GateConfig:
        payload = self._read(config_id)
        history = payload.get("history")
        audits = payload.get("audits")
        if not isinstance(history, list) or not isinstance(audits, list):
            raise GateConfigurationError("gate config history is corrupt")
        target = next(
            (
                entry
                for entry in history
                if isinstance(entry, Mapping) and entry.get("version") == version
            ),
            None,
        )
        if target is None:
            raise GateConfigurationError(
                f"gate config version {version} is not retained"
            )
        config = self._parse(target)
        current = payload.get("current")
        current_version = (
            current.get("version") if isinstance(current, Mapping) else None
        )
        updated = {
            "current": config.as_dict(),
            "history": list(history),
            "audits": [
                *audits,
                ConfigAudit(
                    config_id,
                    config.version,
                    "rollback",
                    actor,
                    at,
                    reason,
                    str(current_version) if current_version is not None else None,
                    config.version,
                ).as_dict(),
            ],
        }
        self._path(config_id).write_text(
            _canonical_json(updated) + "\n", encoding="utf-8"
        )
        if current_version == version:
            # A rollback still records an audit entry even when already current.
            return config
        return config

    def audits(self, config_id: str) -> tuple[ConfigAudit, ...]:
        audits = self._read(config_id).get("audits")
        if not isinstance(audits, list):
            raise GateConfigurationError("gate config audits are corrupt")
        return tuple(
            ConfigAudit(
                str(entry["config_id"]),
                str(entry["version"]),
                str(entry["action"]),
                str(entry["actor"]),
                str(entry["at"]),
                str(entry["reason"]),
                str(entry["before"]) if entry.get("before") is not None else None,
                str(entry["after"]) if entry.get("after") is not None else None,
            )
            for entry in audits
            if isinstance(entry, Mapping)
        )


@dataclass(frozen=True)
class RegressionGateResult:
    status: str
    baseline_version: str | None
    candidate_version: str | None
    corpus_ref: str | None
    degraded_metrics: tuple[str, ...]
    reason: str
    metrics: Mapping[str, tuple[float, float]]

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "baseline_version": self.baseline_version,
            "candidate_version": self.candidate_version,
            "corpus_ref": self.corpus_ref,
            "degraded_metrics": list(self.degraded_metrics),
            "reason": self.reason,
            "metrics": {
                name: {"baseline": pair[0], "candidate": pair[1]}
                for name, pair in self.metrics.items()
            },
        }


def _corpus_is_frozen(corpus: object) -> bool:
    frozen = getattr(corpus, "frozen", None)
    if isinstance(frozen, bool):
        return frozen
    if isinstance(corpus, Mapping):
        declared = corpus.get("frozen")
        if isinstance(declared, bool):
            return declared
        return corpus.get("status") == "frozen"
    return False


def _corpus_ref(corpus: object) -> str | None:
    if isinstance(corpus, Mapping):
        version = corpus.get("version")
    else:
        version = getattr(corpus, "version", None)
    return str(version) if version is not None else None


def evaluate_regression_gate(
    *,
    corpus: object | None,
    baseline: Mapping[str, float] | None,
    candidate: Mapping[str, float] | None,
    thresholds: Mapping[str, float] | None,
    baseline_version: str | None,
    candidate_version: str | None,
) -> RegressionGateResult:
    """Gate a model/prompt change against a frozen golden corpus version.

    Missing corpus or metrics is an explicit ``unavailable``/``blocked`` state;
    no release permission is emitted from insufficient evidence.
    """
    if corpus is None or not _corpus_is_frozen(corpus):
        return RegressionGateResult(
            status="unavailable",
            baseline_version=baseline_version,
            candidate_version=candidate_version,
            corpus_ref=None,
            degraded_metrics=(),
            reason="no frozen golden corpus version is available for regression",
            metrics={},
        )
    corpus_ref = _corpus_ref(corpus)
    if not isinstance(baseline, Mapping) or not isinstance(candidate, Mapping):
        return RegressionGateResult(
            status="unavailable",
            baseline_version=baseline_version,
            candidate_version=candidate_version,
            corpus_ref=corpus_ref,
            degraded_metrics=(),
            reason="baseline or candidate regression metrics are unavailable",
            metrics={},
        )
    if not isinstance(thresholds, Mapping) or not thresholds:
        return RegressionGateResult(
            status="unavailable",
            baseline_version=baseline_version,
            candidate_version=candidate_version,
            corpus_ref=corpus_ref,
            degraded_metrics=(),
            reason="no regression threshold configuration is available",
            metrics={},
        )
    names = sorted(set(baseline) | set(candidate))
    if not names:
        return RegressionGateResult(
            status="unavailable",
            baseline_version=baseline_version,
            candidate_version=candidate_version,
            corpus_ref=corpus_ref,
            degraded_metrics=(),
            reason="regression metrics are empty",
            metrics={},
        )
    observed: dict[str, tuple[float, float]] = {}
    degraded: list[str] = []
    for name in names:
        base_value = baseline.get(name)
        cand_value = candidate.get(name)
        if isinstance(base_value, bool) or not isinstance(base_value, (int, float)):
            continue
        if isinstance(cand_value, bool) or not isinstance(cand_value, (int, float)):
            continue
        base = float(base_value)
        cand = float(cand_value)
        observed[name] = (base, cand)
        tolerance = thresholds.get(name)
        if isinstance(tolerance, bool) or not isinstance(tolerance, (int, float)):
            degraded.append(name)
            continue
        if cand < base - float(tolerance):
            degraded.append(name)
    if degraded:
        return RegressionGateResult(
            status="blocked",
            baseline_version=baseline_version,
            candidate_version=candidate_version,
            corpus_ref=corpus_ref,
            degraded_metrics=tuple(sorted(degraded)),
            reason="candidate degraded on frozen golden regression metrics",
            metrics=observed,
        )
    return RegressionGateResult(
        status="passed",
        baseline_version=baseline_version,
        candidate_version=candidate_version,
        corpus_ref=corpus_ref,
        degraded_metrics=(),
        reason="candidate met frozen golden regression thresholds",
        metrics=observed,
    )
