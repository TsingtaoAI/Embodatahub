"""Subgoal-level completion and execution-quality aggregation.

The report preserves each subgoal's completion status, evidence, confidence,
limitation and audit-event links from the validated ``LabelTimeline v1``
document. Execution-quality results are supplied explicitly per subgoal; a
subgoal without a result is reported as ``not_evaluated`` and is never filled
from the episode-level outcome or execution score.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from copy import deepcopy
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from robot_data_studio.labeling.validator import validate_document

EvaluationStatus = Literal["available", "not_evaluated"]
DenseValidationStatus = Literal["valid", "incomplete", "unavailable"]


class SubgoalReportError(ValueError):
    """Raised when subgoal report inputs are structurally invalid."""


class SubgoalQualityResult(BaseModel):
    """Explicit per-subgoal execution-quality result."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    execution_quality: float = Field(ge=0, le=1)
    completion: float | None = Field(default=None, ge=0, le=1)
    audit_event_ids: list[str] = Field(default_factory=list)
    limitation: str = ""

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("subgoal result name must not be empty")
        return cleaned

    @field_validator("execution_quality", "completion")
    @classmethod
    def _finite(cls, value: float | None) -> float | None:
        if value is not None and not math.isfinite(value):
            raise ValueError("subgoal scores must be finite")
        return value

    @field_validator("audit_event_ids")
    @classmethod
    def _audit_events(cls, value: list[str]) -> list[str]:
        cleaned = [item.strip() for item in value]
        if any(not item for item in cleaned):
            raise ValueError("audit event ids must not be empty")
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("audit event ids must not contain duplicates")
        return cleaned


class SubgoalQualityEntry(BaseModel):
    """Per-subgoal coverage, validation, confidence and optional evaluator result."""

    model_config = ConfigDict(extra="forbid")

    name: str
    completion_status: str
    evaluated: bool
    coverage: float
    validation_status: DenseValidationStatus
    execution_quality_status: EvaluationStatus
    execution_quality: float | None = None
    completion: float | None = None
    evidence: dict[str, Any] | None = None
    confidence: float | None = None
    limitation: str = ""
    evaluation_limitation: str | None = None
    producer: dict[str, Any] | None = None
    audit_event_ids: list[str] = Field(default_factory=list)
    reason: str | None = None


class SubgoalAggregationReport(BaseModel):
    """Episode-level metrics computed from stored subgoal annotations and provenance."""

    model_config = ConfigDict(extra="forbid")

    episode_id: str
    total_subgoals: int
    evaluated_subgoals: int
    aggregate_coverage: float | None = None
    aggregate_validation_rate: float | None = None
    aggregate_confidence: float | None = None
    unevaluated_subgoals: list[str] = Field(default_factory=list)
    completion_status_counts: dict[str, int] = Field(default_factory=dict)
    aggregate_execution_quality: float | None = None
    aggregate_execution_quality_limitation: str | None = None
    aggregate_completion: float | None = None
    aggregate_completion_limitation: str | None = None
    subgoals: list[SubgoalQualityEntry] = Field(default_factory=list)


def _string_list(value: object, label: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise SubgoalReportError(f"{label} must be an array of strings")
    items: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise SubgoalReportError(f"{label} must contain non-empty strings")
        items.append(item.strip())
    return items


def aggregate_subgoal_quality(
    timeline: Mapping[str, Any],
    results: Sequence[Mapping[str, Any] | SubgoalQualityResult] = (),
    *,
    expected_subgoals: Sequence[str] = (),
) -> SubgoalAggregationReport:
    """Compute coverage, validation and confidence from a validated stored timeline."""
    if not isinstance(timeline, Mapping):
        raise SubgoalReportError("timeline must be an object")
    validation = validate_document(timeline)
    if not validation.valid:
        raise SubgoalReportError(
            f"timeline is not a valid LabelTimeline v1 document: {validation.first_error}"
        )
    episode_id = timeline.get("episode_id")
    if not isinstance(episode_id, str) or not episode_id.strip():
        raise SubgoalReportError("timeline episode_id must be non-empty text")

    expected: list[str] = []
    for name in expected_subgoals:
        if not isinstance(name, str) or not name.strip():
            raise SubgoalReportError("expected_subgoals must contain non-empty strings")
        cleaned_name = name.strip()
        if cleaned_name in expected:
            raise SubgoalReportError(f"duplicate expected subgoal {cleaned_name!r}")
        expected.append(cleaned_name)

    annotations: dict[str, dict[str, Any]] = {}
    annotation_order: list[str] = []
    for index, raw in enumerate(timeline.get("subgoals") or []):
        if not isinstance(raw, Mapping):
            raise SubgoalReportError(f"timeline.subgoals[{index}] must be an object")
        name = raw.get("name")
        if not isinstance(name, str) or not name.strip():
            raise SubgoalReportError(
                f"timeline.subgoals[{index}] requires a non-empty name"
            )
        cleaned_name = name.strip()
        if cleaned_name in annotations:
            raise SubgoalReportError(
                f"timeline.subgoals contains duplicate name {cleaned_name!r}"
            )
        status = raw.get("status")
        if not isinstance(status, str) or not status.strip():
            raise SubgoalReportError(
                f"timeline.subgoals[{index}] requires a non-empty status"
            )
        limitation = raw.get("limitation")
        if not isinstance(limitation, str):
            raise SubgoalReportError(
                f"timeline.subgoals[{index}].limitation must be a string"
            )
        annotations[cleaned_name] = {
            "status": status,
            "evidence": deepcopy(raw.get("evidence")),
            "confidence": raw.get("confidence"),
            "limitation": limitation,
            "producer": deepcopy(raw.get("producer")),
            "audit_event_ids": _string_list(
                raw.get("audit_event_ids"),
                f"timeline.subgoals[{index}].audit_event_ids",
            ),
        }
        annotation_order.append(cleaned_name)

    result_map: dict[str, SubgoalQualityResult] = {}
    for index, raw in enumerate(results):
        if isinstance(raw, SubgoalQualityResult):
            result = raw
        else:
            try:
                result = SubgoalQualityResult.model_validate(raw)
            except Exception as error:
                raise SubgoalReportError(
                    f"subgoal result {index} is invalid: {error}"
                ) from error
        if result.name in result_map:
            raise SubgoalReportError(
                f"duplicate subgoal result for {result.name!r}"
            )
        result_map[result.name] = result

    declared_names = set(annotation_order) | set(expected)
    unknown_results = sorted(set(result_map) - declared_names)
    if unknown_results:
        raise SubgoalReportError(
            "subgoal results reference undeclared subgoals: "
            + ", ".join(unknown_results)
        )

    ordered_names = list(annotation_order)
    for name in expected:
        if name not in ordered_names:
            ordered_names.append(name)

    entries: list[SubgoalQualityEntry] = []
    for name in ordered_names:
        annotation = annotations.get(name)
        result = result_map.get(name)
        evidence = annotation["evidence"] if annotation else None
        producer = annotation["producer"] if annotation else None
        if annotation is None:
            validation_status: DenseValidationStatus = "unavailable"
        elif (
            isinstance(evidence, Mapping)
            and evidence.get("resolved") is True
            and isinstance(producer, Mapping)
            and isinstance(producer.get("name"), str)
            and isinstance(producer.get("kind"), str)
            and isinstance(producer.get("provenance"), Mapping)
        ):
            validation_status = "valid"
        else:
            validation_status = "incomplete"
        annotation_audit = annotation["audit_event_ids"] if annotation else []
        audit_event_ids = list(annotation_audit)
        if result is not None:
            for event_id in result.audit_event_ids:
                if event_id not in audit_event_ids:
                    audit_event_ids.append(event_id)
        if result is None:
            if annotation is None:
                reason = "subgoal annotation and result are missing"
            else:
                reason = "no subgoal result was provided"
        elif annotation is None:
            reason = "subgoal annotation is missing; completion status is not available"
        else:
            reason = None
        entries.append(
            SubgoalQualityEntry(
                name=name,
                completion_status=annotation["status"] if annotation else "not_evaluated",
                evaluated=result is not None,
                coverage=1.0 if annotation is not None else 0.0,
                validation_status=validation_status,
                execution_quality_status="available" if result is not None else "not_evaluated",
                execution_quality=result.execution_quality if result is not None else None,
                completion=result.completion if result is not None else None,
                evidence=deepcopy(annotation["evidence"]) if annotation else None,
                confidence=annotation["confidence"] if annotation else None,
                limitation=annotation["limitation"] if annotation else "",
                evaluation_limitation=(
                    result.limitation
                    if result is not None and result.limitation.strip()
                    else None
                ),
                producer=deepcopy(annotation["producer"]) if annotation else None,
                audit_event_ids=audit_event_ids,
                reason=reason,
            )
        )

    evaluated_entries = [entry for entry in entries if entry.evaluated]
    unevaluated = [entry.name for entry in entries if not entry.evaluated]
    quality_values = [
        entry.execution_quality
        for entry in evaluated_entries
        if entry.execution_quality is not None
    ]
    if quality_values:
        aggregate_quality = round(sum(quality_values) / len(quality_values), 6)
        quality_limitation = None
    else:
        aggregate_quality = None
        quality_limitation = "no subgoal execution-quality results were available"
    completion_values = [
        entry.completion
        for entry in evaluated_entries
        if entry.completion is not None
    ]
    if completion_values:
        aggregate_completion = round(
            sum(completion_values) / len(completion_values), 6
        )
        completion_limitation = None
    else:
        aggregate_completion = None
        completion_limitation = "no numeric subgoal completion values were recorded"
    status_counts = Counter(entry.completion_status for entry in entries)
    aggregate_coverage = (
        round(sum(entry.coverage for entry in entries) / len(entries), 6)
        if entries
        else None
    )
    aggregate_validation_rate = (
        round(
            sum(entry.validation_status == "valid" for entry in entries) / len(entries),
            6,
        )
        if entries
        else None
    )
    confidence_values = [
        entry.confidence
        for entry in entries
        if entry.validation_status == "valid" and entry.confidence is not None
    ]
    return SubgoalAggregationReport(
        episode_id=episode_id,
        total_subgoals=len(entries),
        evaluated_subgoals=len(evaluated_entries),
        aggregate_coverage=aggregate_coverage,
        aggregate_validation_rate=aggregate_validation_rate,
        aggregate_confidence=(
            round(sum(confidence_values) / len(confidence_values), 6)
            if confidence_values
            else None
        ),
        unevaluated_subgoals=unevaluated,
        completion_status_counts=dict(sorted(status_counts.items())),
        aggregate_execution_quality=aggregate_quality,
        aggregate_execution_quality_limitation=quality_limitation,
        aggregate_completion=aggregate_completion,
        aggregate_completion_limitation=completion_limitation,
        subgoals=entries,
    )
