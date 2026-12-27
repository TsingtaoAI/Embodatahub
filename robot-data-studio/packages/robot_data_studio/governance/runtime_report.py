"""Compute acceptance metrics from retained runtime evidence without filling gaps."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from robot_data_studio.audit import events


def _items(raw: object) -> list[Mapping[str, Any]]:
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, Mapping)]


def _valid_number(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
        and float(value) >= 0
    )


def _metric(
    *,
    status: str,
    numerator: int | float | None = None,
    denominator: int | float | None = None,
    value: float | None = None,
    threshold: str | None = None,
    reasons: Sequence[str] = (),
    failures: Sequence[Mapping[str, Any]] = (),
    evidence_refs: Sequence[str] = (),
) -> dict[str, Any]:
    return {
        "status": status,
        "numerator": numerator,
        "denominator": denominator,
        "value": value,
        "threshold": threshold,
        "reasons": list(reasons),
        "failures": [dict(failure) for failure in failures],
        "evidence_refs": list(evidence_refs),
    }


def _ratio_metric(
    numerator: int,
    denominator: int,
    *,
    threshold: float,
    label: str,
    reasons: Sequence[str] = (),
    failures: Sequence[Mapping[str, Any]] = (),
    evidence_refs: Sequence[str] = (),
) -> dict[str, Any]:
    if denominator == 0:
        return _metric(
            status="unavailable",
            numerator=numerator,
            denominator=denominator,
            threshold=f"{label} >= {threshold:.0%}",
            reasons=[*reasons, "evidence denominator is zero"],
            failures=failures,
            evidence_refs=evidence_refs,
        )
    value = numerator / denominator
    return _metric(
        status="met" if value >= threshold else "not_met",
        numerator=numerator,
        denominator=denominator,
        value=value,
        threshold=f"{label} >= {threshold:.0%}",
        reasons=reasons,
        failures=failures,
        evidence_refs=evidence_refs,
    )


def _scoped_events(
    evidence: Mapping[str, Any], episode_scope: set[str]
) -> tuple[dict[str, dict[str, Any]], int, list[str]]:
    documents: list[object] = []
    for run in _items(evidence.get("checks_runs")):
        raw_events = run.get("events", [])
        if isinstance(raw_events, list):
            documents.extend(raw_events)
    normalized = evidence.get("normalized_events", [])
    if isinstance(normalized, list):
        documents.extend(normalized)

    unique: dict[str, dict[str, Any]] = {}
    legacy_count = len(_items(evidence.get("legacy_events")))
    errors: list[str] = []
    for position, raw in enumerate(documents):
        try:
            parsed = events.parse_event_document(raw)
        except (TypeError, ValueError) as error:
            errors.append(f"event document {position} is invalid: {error}")
            continue
        if isinstance(parsed, events.LegacyView):
            legacy_count += 1
            continue
        episode_id = parsed.episode_id
        if parsed.scope != "episode" or episode_id not in episode_scope:
            continue
        previous = unique.get(parsed.event_id)
        document = dict(raw)
        if previous is not None and previous != document:
            errors.append(f"event_id {parsed.event_id} has conflicting duplicate documents")
            continue
        unique[parsed.event_id] = document
    return unique, legacy_count, errors


def build_runtime_report(acceptance_id: str, evidence: Mapping[str, Any]) -> dict[str, Any]:
    """Build the 11.5 report from explicit episode-scoped source evidence.

    Missing source collections remain unavailable. Values are never inferred from
    fixtures, estimates without provenance, or absent records.
    """
    if not isinstance(evidence, Mapping):
        raise ValueError("runtime evidence must be an object")
    raw_scope = evidence.get("episode_scope")
    episode_scope = (
        {item for item in raw_scope if isinstance(item, str) and item}
        if isinstance(raw_scope, list)
        else set()
    )
    source_refs = evidence.get("source_refs", [])
    refs = (
        [item for item in source_refs if isinstance(item, str) and item]
        if isinstance(source_refs, list)
        else []
    )

    metrics: dict[str, dict[str, Any]] = {}
    scope_reason = [] if episode_scope else ["episode_scope is missing or empty"]

    cost_rows = _items(evidence.get("cost_entries"))
    costs: dict[str, list[Mapping[str, Any]]] = {}
    for row in cost_rows:
        episode_id = row.get("episode_id")
        if isinstance(episode_id, str) and episode_id in episode_scope:
            costs.setdefault(episode_id, []).append(row)
    accounted: list[str] = []
    cost_failures: list[dict[str, Any]] = []
    for episode_id in sorted(episode_scope):
        matches = costs.get(episode_id, [])
        if (
            len(matches) == 1
            and _valid_number(matches[0].get("cost"))
            and matches[0].get("source") in {"measured", "estimated"}
        ):
            accounted.append(episode_id)
        else:
            reason = (
                "missing or duplicate cost entry"
                if not matches or len(matches) > 1
                else "invalid cost entry"
            )
            cost_failures.append({"episode_id": episode_id, "reason": reason})
    metrics["cost_accounting"] = _ratio_metric(
        len(accounted),
        len(episode_scope),
        threshold=1.0,
        label="cost accounting",
        reasons=scope_reason,
        failures=cost_failures,
        evidence_refs=refs,
    )
    if scope_reason or "cost_entries" not in evidence:
        metrics["cost_accounting"]["status"] = "unavailable"
        metrics["cost_accounting"]["value"] = None
        metrics["cost_accounting"]["reasons"].append("cost entry evidence is missing")

    v1_events, legacy_count, event_errors = _scoped_events(evidence, episode_scope)
    navigation = {
        item.get("event_id"): item
        for item in _items(evidence.get("event_navigation"))
        if isinstance(item.get("event_id"), str)
    }
    navigated = 0
    event_failures: list[dict[str, Any]] = []
    for event_id, document in sorted(v1_events.items()):
        observation = navigation.get(event_id)
        if observation is None:
            event_failures.append(
                {"event_id": event_id, "reason": "browser navigation evidence missing"}
            )
            continue
        if (
            observation.get("click_count") == 1
            and observation.get("target_match") is True
            and observation.get("context_loaded") is True
        ):
            navigated += 1
        else:
            event_failures.append(
                {
                    "event_id": event_id,
                    "reason": observation.get("failure_reason")
                    or "single-click target/context verification failed",
                }
            )
    metrics["event_jumpability"] = _ratio_metric(
        navigated,
        len(v1_events),
        threshold=1.0,
        label="event jumpability",
        reasons=event_errors,
        failures=event_failures,
        evidence_refs=refs,
    )
    if event_errors:
        metrics["event_jumpability"]["status"] = "unavailable"
        metrics["event_jumpability"]["value"] = None
    metrics["legacy_events"] = _metric(
        status="recorded"
        if "legacy_events" in evidence
        or "checks_runs" in evidence
        or "normalized_events" in evidence
        else "unavailable",
        numerator=legacy_count,
        denominator=legacy_count,
        value=None,
        reasons=(),
        evidence_refs=refs,
    )

    budget = evidence.get("budget")
    observations = _items(budget.get("observations")) if isinstance(budget, Mapping) else []
    errors: list[float] = []
    budget_reasons: list[str] = []
    if (
        not isinstance(budget, Mapping)
        or budget.get("status") != "calibrated"
        or not isinstance(budget.get("calibration_version"), str)
        or not budget.get("calibration_version")
    ):
        budget_reasons.append("calibrated budget evidence/version is missing")
    else:
        for row in observations:
            predicted, actual = row.get("predicted_cost"), row.get("actual_cost")
            if _valid_number(predicted) and _valid_number(actual) and float(actual) > 0:
                errors.append(abs(float(predicted) - float(actual)) / float(actual))
            else:
                budget_reasons.append("budget observation has invalid or zero actual cost")
    if not errors or budget_reasons:
        metrics["budget_error"] = _metric(
            status="unavailable",
            numerator=len(errors),
            denominator=len(observations),
            threshold="mean absolute relative error < 20%",
            reasons=budget_reasons or ["no budget observations"],
            evidence_refs=refs,
        )
    else:
        value = sum(errors) / len(errors)
        metrics["budget_error"] = _metric(
            status="met" if value < 0.20 else "not_met",
            numerator=len(errors),
            denominator=len(observations),
            value=value,
            threshold="mean absolute relative error < 20%",
            evidence_refs=refs,
        )

    origins = {
        row.get("episode_id"): row.get("origin")
        for row in _items(evidence.get("episode_provenance"))
        if isinstance(row.get("episode_id"), str) and row.get("episode_id") in episode_scope
    }
    unknown_origins = sorted(
        episode_id
        for episode_id in episode_scope
        if origins.get(episode_id) not in {"real", "synthetic", "mixed"}
    )
    synthetic_ids = sorted(
        episode_id for episode_id, origin in origins.items() if origin in {"synthetic", "mixed"}
    )
    metrics["synthetic_contamination"] = _metric(
        status="unavailable"
        if not episode_scope or unknown_origins
        else ("met" if not synthetic_ids else "not_met"),
        numerator=len(synthetic_ids),
        denominator=len(episode_scope),
        value=(len(synthetic_ids) / len(episode_scope)) if episode_scope else None,
        threshold="0 synthetic or mixed episodes",
        reasons=[f"origin missing or unclassified: {', '.join(unknown_origins)}"]
        if unknown_origins
        else [],
        failures=[
            {"episode_id": episode_id, "origin": origins[episode_id]}
            for episode_id in synthetic_ids
        ],
        evidence_refs=refs,
    )
    if unknown_origins:
        metrics["synthetic_contamination"]["value"] = None

    exports = _items(evidence.get("exports"))
    valid_exports = sum(1 for item in exports if item.get("schema_valid") is True)
    export_failures = [
        {
            "artifact_ref": item.get("artifact_ref"),
            "reason": item.get("reason") or "export schema validation failed",
        }
        for item in exports
        if item.get("schema_valid") is not True
    ]
    metrics["export_schema"] = _ratio_metric(
        valid_exports,
        len(exports),
        threshold=1.0,
        label="export schema validity",
        reasons=["export evidence is missing"] if not exports else [],
        failures=export_failures,
        evidence_refs=refs,
    )

    archive_rows = {
        row.get("episode_id"): row
        for row in _items(evidence.get("archive_entries"))
        if isinstance(row.get("episode_id"), str) and row.get("episode_id") in episode_scope
    }
    complete_archive = sum(
        1
        for episode_id in episode_scope
        if (row := archive_rows.get(episode_id)) is not None
        and row.get("status") == "archived"
        and row.get("bundle_status") == "complete"
    )
    archive_failures = [
        {"episode_id": episode_id, "reason": "archive missing or incomplete"}
        for episode_id in sorted(episode_scope)
        if episode_id not in archive_rows
        or archive_rows[episode_id].get("status") != "archived"
        or archive_rows[episode_id].get("bundle_status") != "complete"
    ]
    metrics["archive_completeness"] = _ratio_metric(
        complete_archive,
        len(episode_scope),
        threshold=1.0,
        label="archive completeness",
        reasons=scope_reason,
        failures=archive_failures,
        evidence_refs=refs,
    )
    if scope_reason or "archive_entries" not in evidence:
        metrics["archive_completeness"]["status"] = "unavailable"
        metrics["archive_completeness"]["value"] = None
        metrics["archive_completeness"]["reasons"].append("archive evidence is missing")

    reviews = _items(evidence.get("review_events"))
    anonymous = sum(
        1
        for row in reviews
        if row.get("actor_authenticated") is False
        or not (row.get("actor_uuid") or row.get("actor_email"))
    )
    metrics["anonymous_review_ratio"] = _metric(
        status="recorded" if reviews else "unavailable",
        numerator=anonymous,
        denominator=len(reviews),
        value=anonymous / len(reviews) if reviews else None,
        reasons=[] if reviews else ["review event evidence is missing"],
        evidence_refs=refs,
    )

    signal = evidence.get("signal_provenance")
    if (
        isinstance(signal, Mapping)
        and isinstance(signal.get("signal_count"), int)
        and not isinstance(signal.get("signal_count"), bool)
        and signal["signal_count"] >= 0
    ):
        signal_count = signal["signal_count"]
        covered = signal.get("with_provenance")
        if (
            isinstance(covered, int)
            and not isinstance(covered, bool)
            and 0 <= covered <= signal_count
        ):
            metrics["signal_provenance_coverage"] = _ratio_metric(
                covered,
                signal_count,
                threshold=0.90,
                label="signal provenance coverage",
                evidence_refs=refs,
            )
        else:
            metrics["signal_provenance_coverage"] = _metric(
                status="unavailable",
                reasons=["signal provenance numerator is missing or invalid"],
                evidence_refs=refs,
            )
    else:
        metrics["signal_provenance_coverage"] = _metric(
            status="unavailable",
            reasons=["signal provenance inventory is missing"],
            evidence_refs=refs,
        )

    samples = _items(evidence.get("human_model_samples"))
    agreements = sum(
        1
        for row in samples
        if row.get("human_conclusion") == row.get("model_conclusion")
        and row.get("human_conclusion") is not None
    )
    metrics["model_human_agreement"] = _ratio_metric(
        agreements,
        len(samples),
        threshold=0.85,
        label="model-human agreement",
        reasons=["human/model sample evidence is missing"] if not samples else [],
        evidence_refs=refs,
    )

    evidence_kind = evidence.get("evidence_kind", "unverified")
    for metric in metrics.values():
        if evidence_kind != "runtime" or not refs:
            metric["status"] = "unavailable"
            metric["value"] = None
            reasons = metric["reasons"]
            if evidence_kind != "runtime":
                reasons.append("evidence is not declared as a real runtime record")
            if not refs:
                reasons.append("source references are missing")

    statuses = {metric["status"] for metric in metrics.values()}
    overall_status = (
        "not_met"
        if "not_met" in statuses
        else "unavailable"
        if "unavailable" in statuses
        else "met"
    )
    limitations = evidence.get("limitations", [])
    recorded_limitations = (
        [item for item in limitations if isinstance(item, str) and item]
        if isinstance(limitations, list)
        else []
    )
    return {
        "report_version": "1",
        "acceptance_id": acceptance_id,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "evidence_kind": evidence_kind,
        "overall_status": overall_status,
        "episode_scope": sorted(episode_scope),
        "metrics": metrics,
        "limitations": [
            *recorded_limitations,
            "Metrics reflect only the supplied retained evidence and episode scope.",
            "A metric with missing source evidence is unavailable and is not a pass.",
        ],
    }
