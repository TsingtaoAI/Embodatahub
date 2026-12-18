"""Delivery, compliance and main-site contracts for governed datasets.

All functions are pure and explicit. Missing data is reported as ``unrecorded``,
``unavailable`` or a named gap; no default value is invented. Self-check is not a
conformity claim, and commercial grading exposes a basis without pricing or settlement.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

UNRECORDED = "unrecorded"
UNCLASSIFIED = "unclassified"
SOURCES = ("real", "synthetic", "mixed", UNCLASSIFIED)
FIDELITY_STATUSES = ("recorded", "unavailable", "unverified", UNRECORDED)
SELF_CHECK_DIMENSIONS = (
    "provenance",
    "collection_conditions",
    "sensor_coverage",
    "annotation_quality",
    "review_trace",
    "fidelity",
    "safety_isolation",
    "delivery_integrity",
)
REQUIRED_PACKAGE_MEMBERS = (
    "dataset",
    "data_card",
    "quality_report",
    "provenance_manifest",
    "audit_evidence",
)
MONITORED_METRICS = ("provenance_coverage", "isolation_rate", "task_failure_rate")
DISCLAIMER = (
    "Alignment self-check only; the standard full text is not available. "
    "This report is not a conformity statement or certification."
)
PRICING_OUT_OF_SCOPE = (
    "This capability provides a grading basis only; price calculation, quotation "
    "and settlement are out of scope."
)


class DeliveryComplianceError(ValueError):
    """Base error for delivery and compliance violations."""


class MigrationError(DeliveryComplianceError):
    """A main-site migration cannot be applied safely."""


class AuthorizationError(DeliveryComplianceError):
    """A graded access request is denied."""


class PackageError(DeliveryComplianceError):
    """A customer delivery package is incomplete."""


def _nonempty_text(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise DeliveryComplianceError(f"{label} must be a non-empty string")
    return value.strip()


def _canonical_json(payload: Mapping[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


# --- main-site fields, writeback and reversible migration ---

MAIN_SITE_SOURCE_FIELDS = ("source", "provenance_ref", "provenance_hash")
MAIN_SITE_FIDELITY_FIELDS = ("fidelity_status", "fidelity_value", "fidelity_reason")
MAIN_SITE_FIELDS = MAIN_SITE_SOURCE_FIELDS + MAIN_SITE_FIDELITY_FIELDS


def upgrade_row(row: Mapping[str, Any]) -> dict[str, Any]:
    """Add nullable governance fields without rewriting existing values."""
    if not isinstance(row, Mapping):
        raise MigrationError("row must be an object")
    upgraded = dict(row)
    for field_name in MAIN_SITE_FIELDS:
        upgraded.setdefault(field_name, None)
    return upgraded


def downgrade_row(row: Mapping[str, Any]) -> dict[str, Any]:
    """Remove governance fields while preserving all pre-migration data."""
    if not isinstance(row, Mapping):
        raise MigrationError("row must be an object")
    return {key: value for key, value in row.items() if key not in MAIN_SITE_FIELDS}


def read_governed_row(row: Mapping[str, Any]) -> dict[str, Any]:
    """Read legacy rows as unclassified/unrecorded without inventing values."""
    upgraded = upgrade_row(row)
    source = upgraded.get("source")
    fidelity_status = upgraded.get("fidelity_status")
    return {
        **upgraded,
        "source": source if source in SOURCES else UNCLASSIFIED,
        "fidelity_status": (
            fidelity_status if fidelity_status in FIDELITY_STATUSES else UNRECORDED
        ),
        "fidelity_reason": upgraded.get("fidelity_reason"),
    }


def writeback_governed_fields(
    *,
    source: str,
    provenance_ref: str | None,
    provenance_hash: str | None,
    fidelity_status: str,
    fidelity_value: float | None,
    fidelity_reason: str | None,
) -> dict[str, Any]:
    """Build the additive field set written back to main-site records."""
    if source not in SOURCES:
        raise DeliveryComplianceError(f"source must be one of {SOURCES}")
    if fidelity_status not in FIDELITY_STATUSES:
        raise DeliveryComplianceError(f"fidelity_status must be one of {FIDELITY_STATUSES}")
    if fidelity_status == "unavailable" and not (fidelity_reason or "").strip():
        raise DeliveryComplianceError("unavailable fidelity requires a reason")
    return {
        "source": source,
        "provenance_ref": provenance_ref,
        "provenance_hash": provenance_hash,
        "fidelity_status": fidelity_status,
        "fidelity_value": fidelity_value,
        "fidelity_reason": fidelity_reason,
    }


def filter_governed_rows(
    rows: Sequence[Mapping[str, Any]],
    *,
    source: str | None = None,
    fidelity_status: str | None = None,
) -> tuple[dict[str, Any], ...]:
    """Filter by source and fidelity while keeping unknown sources separate."""
    if source is not None and source not in SOURCES:
        raise DeliveryComplianceError(f"source filter must be one of {SOURCES}")
    if fidelity_status is not None and fidelity_status not in FIDELITY_STATUSES:
        raise DeliveryComplianceError(
            f"fidelity_status filter must be one of {FIDELITY_STATUSES}"
        )
    return tuple(
        dict(row)
        for row in rows
        if (source is None or read_governed_row(row)["source"] == source)
        and (
            fidelity_status is None
            or read_governed_row(row)["fidelity_status"] == fidelity_status
        )
    )


# --- dataset audit aggregation ---

@dataclass(frozen=True)
class AuditFinding:
    dataset_id: str
    scene: str
    task: str
    source: str
    severity: str
    code: str
    at: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "dataset_id": self.dataset_id,
            "scene": self.scene,
            "task": self.task,
            "source": self.source if self.source in SOURCES else UNCLASSIFIED,
            "severity": self.severity,
            "code": self.code,
            "at": self.at,
        }


@dataclass(frozen=True)
class AuditDashboard:
    filters: Mapping[str, Any]
    total: int
    by_source: Mapping[str, int]
    by_severity: Mapping[str, int]
    by_task: Mapping[str, int]
    by_scene: Mapping[str, int]
    trend: Mapping[str, int]

    def as_dict(self) -> dict[str, Any]:
        return {
            "filters": dict(self.filters),
            "total": self.total,
            "by_source": dict(self.by_source),
            "by_severity": dict(self.by_severity),
            "by_task": dict(self.by_task),
            "by_scene": dict(self.by_scene),
            "trend": dict(self.trend),
        }


def aggregate_audit(
    findings: Sequence[AuditFinding],
    *,
    dataset_id: str | None = None,
    scene: str | None = None,
    task: str | None = None,
    source: str | None = None,
    severity: str | None = None,
) -> AuditDashboard:
    """Aggregate findings with explicit filters; unknown sources stay separate."""
    if source is not None and source not in SOURCES:
        raise DeliveryComplianceError(f"source filter must be one of {SOURCES}")
    filters = {
        "dataset_id": dataset_id,
        "scene": scene,
        "task": task,
        "source": source,
        "severity": severity,
    }
    kept: list[dict[str, Any]] = []
    for finding in findings:
        item = finding.as_dict()
        if dataset_id is not None and item["dataset_id"] != dataset_id:
            continue
        if scene is not None and item["scene"] != scene:
            continue
        if task is not None and item["task"] != task:
            continue
        if source is not None and item["source"] != source:
            continue
        if severity is not None and item["severity"] != severity:
            continue
        kept.append(item)

    def counts(key: str) -> dict[str, int]:
        result: dict[str, int] = {}
        for item in kept:
            result[item[key]] = result.get(item[key], 0) + 1
        return dict(sorted(result.items()))

    trend = counts("at")
    return AuditDashboard(
        filters=filters,
        total=len(kept),
        by_source=counts("source"),
        by_severity=counts("severity"),
        by_task=counts("task"),
        by_scene=counts("scene"),
        trend=dict(sorted(trend.items())),
    )


# --- data card ---

@dataclass(frozen=True)
class DataCard:
    dataset_id: str
    scale: dict[str, Any]
    scenes: list[str]
    tasks: list[str]
    collection_conditions: dict[str, Any] | str
    sensors: list[str] | str
    source_composition: dict[str, int]
    issue_distribution: dict[str, int]

    def as_dict(self) -> dict[str, Any]:
        return {
            "dataset_id": self.dataset_id,
            "scale": dict(self.scale) if isinstance(self.scale, Mapping) else UNRECORDED,
            "scenes": (
                self.scenes
                if isinstance(self.scenes, str)
                else (list(self.scenes) if self.scenes else UNRECORDED)
            ),
            "tasks": (
                self.tasks
                if isinstance(self.tasks, str)
                else (list(self.tasks) if self.tasks else UNRECORDED)
            ),
            "collection_conditions": (
                dict(self.collection_conditions)
                if isinstance(self.collection_conditions, Mapping)
                else UNRECORDED
            ),
            "sensors": self.sensors if isinstance(self.sensors, str) else (
                list(self.sensors) if self.sensors else UNRECORDED
            ),
            "source_composition": dict(self.source_composition),
            "issue_distribution": dict(self.issue_distribution),
        }


def build_data_card(
    *,
    dataset_id: str,
    scale: Mapping[str, Any] | None,
    scenes: Sequence[str] | None,
    tasks: Sequence[str] | None,
    collection_conditions: Mapping[str, Any] | None,
    sensors: Sequence[str] | None,
    findings: Sequence[AuditFinding],
) -> DataCard:
    """Missing fields are recorded as unrecorded, never guessed or left empty."""
    dashboard = aggregate_audit(findings, dataset_id=dataset_id)
    unknown_sources = sum(
        count
        for source, count in dashboard.by_source.items()
        if source not in {"real", "synthetic", "mixed"}
    )
    composition = {
        source: count for source, count in dashboard.by_source.items()
    }
    if unknown_sources:
        composition[UNCLASSIFIED] = unknown_sources
    return DataCard(
        dataset_id=_nonempty_text(dataset_id, "dataset_id"),
        scale=dict(scale) if isinstance(scale, Mapping) and scale else UNRECORDED,
        scenes=list(scenes) if scenes else UNRECORDED,
        tasks=list(tasks) if tasks else UNRECORDED,
        collection_conditions=(
            dict(collection_conditions)
            if isinstance(collection_conditions, Mapping) and collection_conditions
            else UNRECORDED
        ),
        sensors=list(sensors) if sensors else UNRECORDED,
        source_composition=composition,
        issue_distribution=dict(dashboard.by_severity),
    )


# --- eight-dimension self-check ---

@dataclass(frozen=True)
class DimensionEvidence:
    dimension: str
    source: str
    conclusion: str
    reference: str
    note: str = ""

    def __post_init__(self) -> None:
        if self.dimension not in SELF_CHECK_DIMENSIONS:
            raise DeliveryComplianceError(f"unknown self-check dimension {self.dimension!r}")
        if self.source not in {"rds", "motioncore"}:
            raise DeliveryComplianceError("evidence source must be rds or motioncore")

    def as_dict(self) -> dict[str, Any]:
        return {
            "dimension": self.dimension,
            "source": self.source,
            "conclusion": self.conclusion,
            "reference": self.reference,
            "note": self.note,
        }


@dataclass(frozen=True)
class SelfCheckReport:
    dimensions: Mapping[str, Mapping[str, Any]]
    conflicts: tuple[str, ...]
    gaps: tuple[str, ...]
    disclaimer: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "dimensions": {name: dict(value) for name, value in self.dimensions.items()},
            "conflicts": list(self.conflicts),
            "gaps": list(self.gaps),
            "disclaimer": self.disclaimer,
        }


def build_self_check(evidence: Sequence[DimensionEvidence]) -> SelfCheckReport:
    """List evidence or gaps per dimension and preserve conflicts side by side."""
    grouped: dict[str, list[DimensionEvidence]] = {
        dimension: [] for dimension in SELF_CHECK_DIMENSIONS
    }
    for entry in evidence:
        grouped[entry.dimension].append(entry)
    dimensions: dict[str, dict[str, Any]] = {}
    conflicts: list[str] = []
    gaps: list[str] = []
    for dimension in SELF_CHECK_DIMENSIONS:
        entries = grouped[dimension]
        if not entries:
            dimensions[dimension] = {"status": "gap", "evidence": []}
            gaps.append(dimension)
            continue
        by_conclusion = {entry.conclusion for entry in entries}
        if len(by_conclusion) > 1:
            conflicts.append(dimension)
        dimensions[dimension] = {
            "status": "conflict" if len(by_conclusion) > 1 else "recorded",
            "evidence": [entry.as_dict() for entry in entries],
        }
    return SelfCheckReport(
        dimensions=dimensions,
        conflicts=tuple(conflicts),
        gaps=tuple(gaps),
        disclaimer=DISCLAIMER,
    )


# --- graded authorization and grading basis ---

GRADES = ("real_only", "synthetic_only")
GRADED_SOURCES = {"real_only": {"real"}, "synthetic_only": {"synthetic"}}


@dataclass(frozen=True)
class AccessAudit:
    actor: str
    dataset_id: str
    source: str
    grade: str
    allowed: bool
    at: str
    reason: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "actor": self.actor,
            "dataset_id": self.dataset_id,
            "source": self.source,
            "grade": self.grade,
            "allowed": self.allowed,
            "at": self.at,
            "reason": self.reason,
        }


def authorize_graded_access(
    *,
    grade: str,
    dataset_source: str,
    actor: str,
    dataset_id: str,
    at: str,
    path_sandbox_allows: bool,
) -> AccessAudit:
    """Real-only/synthetic-only grades add to existing ACL/path-sandbox checks."""
    if grade not in GRADES:
        raise DeliveryComplianceError(f"grade must be one of {GRADES}")
    normalized = dataset_source if dataset_source in SOURCES else UNCLASSIFIED
    allowed = path_sandbox_allows and normalized in GRADED_SOURCES[grade]
    reason = (
        "access permitted under graded authorization and path sandbox"
        if allowed
        else (
            f"source {normalized} is outside grade {grade}"
            if normalized not in GRADED_SOURCES[grade]
            else "path sandbox denied access"
        )
    )
    return AccessAudit(
        actor=_nonempty_text(actor, "actor"),
        dataset_id=_nonempty_text(dataset_id, "dataset_id"),
        source=normalized,
        grade=grade,
        allowed=allowed,
        at=_nonempty_text(at, "at"),
        reason=reason,
    )


@dataclass(frozen=True)
class GradingBasis:
    source: str
    fidelity_status: str
    fidelity_value: float | None
    fidelity_reason: str | None
    evidence_refs: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "fidelity_status": self.fidelity_status,
            "fidelity_value": self.fidelity_value,
            "fidelity_reason": self.fidelity_reason,
            "evidence_refs": list(self.evidence_refs),
            "pricing": PRICING_OUT_OF_SCOPE,
        }


def grading_basis_for(row: Mapping[str, Any]) -> GradingBasis:
    """Expose provenance/fidelity basis; never emit a price."""
    read = read_governed_row(row)
    refs = tuple(
        str(read[key]) for key in ("provenance_ref", "provenance_hash") if read.get(key)
    )
    return GradingBasis(
        source=read["source"],
        fidelity_status=read["fidelity_status"],
        fidelity_value=read.get("fidelity_value"),
        fidelity_reason=read.get("fidelity_reason"),
        evidence_refs=refs,
    )


def pricing_response() -> dict[str, str]:
    return {"status": "out_of_scope", "reason": PRICING_OUT_OF_SCOPE}


# --- customer delivery package ---

@dataclass(frozen=True)
class DeliveryPackage:
    dataset_id: str
    members: Mapping[str, str]
    manifest_digest: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "dataset_id": self.dataset_id,
            "members": dict(self.members),
            "manifest_digest": self.manifest_digest,
        }


def assemble_delivery_package(
    *,
    dataset_id: str,
    members: Mapping[str, str],
) -> DeliveryPackage:
    """Block packaging when a required member is missing or unresolvable."""
    missing = [
        name
        for name in REQUIRED_PACKAGE_MEMBERS
        if not isinstance(members.get(name), str) or not members[name].strip()
    ]
    if missing:
        raise PackageError("missing delivery members: " + ", ".join(missing))
    digest = hashlib_digest(
        {"dataset_id": dataset_id, "members": dict(members)}
    )
    return DeliveryPackage(
        dataset_id=_nonempty_text(dataset_id, "dataset_id"),
        members={name: members[name] for name in REQUIRED_PACKAGE_MEMBERS},
        manifest_digest=digest,
    )


def hashlib_digest(payload: Mapping[str, Any]) -> str:
    import hashlib

    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


# --- monitoring ---

@dataclass(frozen=True)
class MonitoringThresholds:
    provenance_coverage_min: float
    isolation_rate_min: float
    task_failure_max: float

    def as_dict(self) -> dict[str, Any]:
        return {
            "provenance_coverage_min": self.provenance_coverage_min,
            "isolation_rate_min": self.isolation_rate_min,
            "task_failure_max": self.task_failure_max,
        }


def compute_monitoring_metrics(
    *,
    rows: Sequence[Mapping[str, Any]],
    task_outcomes: Sequence[str],
) -> dict[str, dict[str, Any]]:
    """Unavailable metrics carry a reason instead of a fabricated zero."""
    governed = [read_governed_row(row) for row in rows]
    total = len(governed)
    if total == 0:
        provenance = {
            "value": None,
            "status": "unavailable",
            "reason": "no episodes were supplied",
        }
        isolation = {
            "value": None,
            "status": "unavailable",
            "reason": "no episodes were supplied",
        }
    else:
        with_provenance = sum(
            1 for row in governed if row.get("provenance_ref") and row.get("provenance_hash")
        )
        classified = sum(1 for row in governed if row["source"] in {"real", "synthetic"})
        provenance = {
            "value": round(with_provenance / total, 8),
            "status": "computed",
            "reason": None,
        }
        isolation = {
            "value": round(classified / total, 8),
            "status": "computed",
            "reason": None,
        }
    if not task_outcomes:
        failure = {
            "value": None,
            "status": "unavailable",
            "reason": "no task outcomes were supplied",
        }
    else:
        failure = {
            "value": round(
                sum(1 for outcome in task_outcomes if outcome == "failed")
                / len(task_outcomes),
                8,
            ),
            "status": "computed",
            "reason": None,
        }
    return {
        "provenance_coverage": provenance,
        "isolation_rate": isolation,
        "task_failure_rate": failure,
    }


def evaluate_monitoring_alerts(
    metrics: Mapping[str, Mapping[str, Any]],
    thresholds: MonitoringThresholds | None,
) -> dict[str, dict[str, Any]]:
    """Emit explicit alerts; missing thresholds never evaluate to a pass."""
    if thresholds is None:
        return {
            name: {
                "status": "unavailable",
                "reason": "monitoring thresholds are not configured",
            }
            for name in MONITORED_METRICS
        }
    limits = {
        "provenance_coverage": ("min", thresholds.provenance_coverage_min),
        "isolation_rate": ("min", thresholds.isolation_rate_min),
        "task_failure_rate": ("max", thresholds.task_failure_max),
    }
    alerts: dict[str, dict[str, Any]] = {}
    for name in MONITORED_METRICS:
        metric = metrics.get(name, {})
        if metric.get("status") != "computed" or metric.get("value") is None:
            alerts[name] = {
                "status": "unavailable",
                "reason": metric.get("reason") or "metric could not be computed",
            }
            continue
        direction, limit = limits[name]
        value = float(metric["value"])
        breached = value < limit if direction == "min" else value > limit
        alerts[name] = {
            "status": "alert" if breached else "ok",
            "value": value,
            "threshold": limit,
            "direction": direction,
            "reason": None,
        }
    return alerts
