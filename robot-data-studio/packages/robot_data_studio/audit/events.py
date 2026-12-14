"""Pure validation for the v1 audit event contract.

This module depends only on the standard library and the local taxonomy registry.
It performs no storage, API, UI, provenance, or training operations.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from .taxonomy import (
    EventCategory,
    EventSeverity,
    TaxonomyStatus,
    canonical_code_for,
    classify_code,
    entry_for,
    resolve_severity,
)

SCHEMA_VERSION = "1.0"
EVENT_SCOPES = ("dataset", "episode")
PRODUCER_KINDS = ("deterministic", "vlm")
EVIDENCE_KINDS = ("frame", "artifact", "interval", "measurement")


@dataclass(frozen=True)
class DetailTarget:
    project_id: str
    run_id: str
    stage_id: str
    episode_id: str | None = None


@dataclass(frozen=True)
class FrameEvidence:
    camera: str
    frame: int
    timestamp_seconds: float | None = None
    artifact_ref: str | None = None


@dataclass(frozen=True)
class ArtifactEvidence:
    artifact_ref: str
    camera: str | None = None
    frame: int | None = None
    timestamp_seconds: float | None = None


@dataclass(frozen=True)
class IntervalEvidence:
    start_seconds: float
    end_seconds: float
    camera: str | None = None
    signal: str | None = None


@dataclass(frozen=True)
class MeasurementEvidence:
    name: str
    value: float
    unit: str | None = None
    threshold: float | None = None
    signal: str | None = None
    camera: str | None = None


AuditEvidence = FrameEvidence | ArtifactEvidence | IntervalEvidence | MeasurementEvidence


@dataclass(frozen=True)
class EventProducer:
    kind: Literal["deterministic", "vlm"]
    name: str
    version: str
    model_name: str | None = None
    model_version: str | None = None
    prompt_version: str | None = None


@dataclass(frozen=True)
class AuditEvent:
    schema_version: str
    event_id: str
    dataset_id: str
    scope: Literal["dataset", "episode"]
    code: str
    category: EventCategory
    severity: EventSeverity
    summary: str
    detail_target: DetailTarget
    evidence: tuple[AuditEvidence, ...]
    confidence: float | None
    limitation: str
    producer: EventProducer
    created_at: str
    episode_id: str | None = None
    start_seconds: float | None = None
    end_seconds: float | None = None


@dataclass(frozen=True)
class LegacyView:
    view: Literal["legacy"]
    original: dict[str, Any]
    taxonomy_status: TaxonomyStatus
    missing_fields: tuple[str, ...]


def _nonempty(value: object, path: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{path} must be a non-empty string")
    return value


def _optional_nonempty(raw: dict[str, Any], key: str, path: str) -> str | None:
    if key not in raw:
        return None
    return _nonempty(raw[key], path)


def _number(value: object, path: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{path} must be a finite number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{path} must be a finite number")
    return number


def _nonnegative(value: object, path: str) -> float:
    number = _number(value, path)
    if number < 0:
        raise ValueError(f"{path} must be non-negative")
    return number


def _optional_nonnegative(raw: dict[str, Any], key: str, path: str) -> float | None:
    if key not in raw:
        return None
    return _nonnegative(raw[key], path)


def _integer(value: object, path: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{path} must be an integer")
    return value


def _frame_number(value: object, path: str) -> int:
    number = _integer(value, path)
    if number < 0:
        raise ValueError(f"{path} must be non-negative")
    return number


def _enum(value: object, allowed: tuple[str, ...], path: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise ValueError(f"{path} must be one of {', '.join(allowed)}")
    return value


def _const(value: object, expected: str, path: str) -> str:
    if value != expected:
        raise ValueError(f"{path} must be {expected!r}")
    return expected


def _timestamp(value: object, path: str) -> str:
    text = _nonempty(value, path)
    candidate = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    if "T" not in text.upper():
        raise ValueError(f"{path} must be an RFC 3339 timestamp with timezone")
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as error:
        raise ValueError(f"{path} must be an RFC 3339 timestamp with timezone") from error
    if parsed.tzinfo is None:
        raise ValueError(f"{path} must include a timezone")
    return text


def _no_unknown_keys(raw: dict[str, Any], allowed: tuple[str, ...], path: str) -> None:
    """Unknown optional fields are ignored for v1 forward compatibility."""


def _require_episode_scope(scope: str, path: str) -> None:
    if scope != "episode":
        raise ValueError(f"{path} is only valid for episode-scoped events")


def _validate_frame(raw: dict[str, Any], scope: str) -> FrameEvidence:
    _require_episode_scope(scope, "evidence.kind=frame")
    _no_unknown_keys(raw, ("kind", "camera", "frame", "timestamp_seconds", "artifact_ref"), "evidence")
    return FrameEvidence(
        camera=_nonempty(raw.get("camera"), "evidence.camera"),
        frame=_frame_number(raw.get("frame"), "evidence.frame"),
        timestamp_seconds=_optional_nonnegative(raw, "timestamp_seconds", "evidence.timestamp_seconds"),
        artifact_ref=_optional_nonempty(raw, "artifact_ref", "evidence.artifact_ref"),
    )


def _validate_artifact(raw: dict[str, Any]) -> ArtifactEvidence:
    _no_unknown_keys(raw, ("kind", "artifact_ref", "camera", "frame", "timestamp_seconds"), "evidence")
    return ArtifactEvidence(
        artifact_ref=_nonempty(raw.get("artifact_ref"), "evidence.artifact_ref"),
        camera=_optional_nonempty(raw, "camera", "evidence.camera"),
        frame=_frame_number(raw["frame"], "evidence.frame") if "frame" in raw else None,
        timestamp_seconds=_optional_nonnegative(raw, "timestamp_seconds", "evidence.timestamp_seconds"),
    )


def _validate_interval(raw: dict[str, Any], scope: str) -> IntervalEvidence:
    _require_episode_scope(scope, "evidence.kind=interval")
    _no_unknown_keys(raw, ("kind", "start_seconds", "end_seconds", "camera", "signal"), "evidence")
    start = _nonnegative(raw.get("start_seconds"), "evidence.start_seconds")
    end = _nonnegative(raw.get("end_seconds"), "evidence.end_seconds")
    if start > end:
        raise ValueError("evidence.start_seconds must not exceed evidence.end_seconds")
    return IntervalEvidence(
        start_seconds=start,
        end_seconds=end,
        camera=_optional_nonempty(raw, "camera", "evidence.camera"),
        signal=_optional_nonempty(raw, "signal", "evidence.signal"),
    )


def _validate_measurement(raw: dict[str, Any]) -> MeasurementEvidence:
    allowed = ("kind", "name", "value", "unit", "threshold", "signal", "camera")
    _no_unknown_keys(raw, allowed, "evidence")
    return MeasurementEvidence(
        name=_nonempty(raw.get("name"), "evidence.name"),
        value=_number(raw.get("value"), "evidence.value"),
        unit=_optional_nonempty(raw, "unit", "evidence.unit"),
        threshold=_number(raw["threshold"], "evidence.threshold") if "threshold" in raw else None,
        signal=_optional_nonempty(raw, "signal", "evidence.signal"),
        camera=_optional_nonempty(raw, "camera", "evidence.camera"),
    )


def validate_evidence_item(raw: object, scope: str) -> AuditEvidence:
    if not isinstance(raw, dict):
        raise ValueError("each evidence item must be an object")
    kind = raw.get("kind")
    if kind == "frame":
        return _validate_frame(raw, scope)
    if kind == "artifact":
        return _validate_artifact(raw)
    if kind == "interval":
        return _validate_interval(raw, scope)
    if kind == "measurement":
        return _validate_measurement(raw)
    raise ValueError(f"unknown evidence kind {kind!r}")


def validate_producer(raw: object) -> EventProducer:
    if not isinstance(raw, dict):
        raise ValueError("producer must be an object")
    allowed = ("kind", "name", "version", "model_name", "model_version", "prompt_version")
    _no_unknown_keys(raw, allowed, "producer")
    kind = _enum(raw.get("kind"), PRODUCER_KINDS, "producer.kind")
    producer = EventProducer(
        kind=kind,  # type: ignore[arg-type]
        name=_nonempty(raw.get("name"), "producer.name"),
        version=_nonempty(raw.get("version"), "producer.version"),
    )
    if kind == "vlm":
        missing = [key for key in ("model_name", "model_version", "prompt_version") if key not in raw]
        if missing:
            raise ValueError(f"vlm producer is missing: {', '.join(missing)}")
        return EventProducer(
            kind=kind,  # type: ignore[arg-type]
            name=producer.name,
            version=producer.version,
            model_name=_nonempty(raw["model_name"], "producer.model_name"),
            model_version=_nonempty(raw["model_version"], "producer.model_version"),
            prompt_version=_nonempty(raw["prompt_version"], "producer.prompt_version"),
        )
    return producer


def _time_bounds(raw: dict[str, Any], scope: str) -> tuple[float | None, float | None]:
    has_start = "start_seconds" in raw
    has_end = "end_seconds" in raw
    if has_start != has_end:
        raise ValueError("start_seconds and end_seconds must be provided together")
    if not has_start:
        return None, None
    if scope == "dataset":
        raise ValueError("dataset-scoped events must not carry episode-relative time bounds")
    start = _nonnegative(raw["start_seconds"], "start_seconds")
    end = _nonnegative(raw["end_seconds"], "end_seconds")
    if start > end:
        raise ValueError("start_seconds must not exceed end_seconds")
    return start, end


def _detail_target(raw: object, scope: str, episode_id: str | None) -> DetailTarget:
    if not isinstance(raw, dict):
        raise ValueError("detail_target must be an object")
    _no_unknown_keys(raw, ("project_id", "run_id", "stage_id", "episode_id"), "detail_target")
    target_episode = _optional_nonempty(raw, "episode_id", "detail_target.episode_id")
    if scope == "episode":
        if target_episode != episode_id:
            raise ValueError("detail_target.episode_id must equal the event episode_id")
    elif target_episode is not None:
        raise ValueError("dataset-scoped events must not carry detail_target.episode_id")
    return DetailTarget(
        project_id=_nonempty(raw.get("project_id"), "detail_target.project_id"),
        run_id=_nonempty(raw.get("run_id"), "detail_target.run_id"),
        stage_id=_nonempty(raw.get("stage_id"), "detail_target.stage_id"),
        episode_id=target_episode,
    )


def _confidence(raw: dict[str, Any]) -> float | None:
    if "confidence" not in raw:
        raise ValueError("confidence is required")
    value = raw["confidence"]
    if value is None:
        return None
    number = _number(value, "confidence")
    if not 0 <= number <= 1:
        raise ValueError("confidence must be in [0, 1]")
    return number


def _evidence_items(raw: dict[str, Any], scope: str) -> tuple[AuditEvidence, ...]:
    items = raw.get("evidence")
    if not isinstance(items, list) or not items:
        raise ValueError("evidence must contain at least one item")
    return tuple(validate_evidence_item(item, scope) for item in items)


def _classification(raw: dict[str, Any], code: str) -> tuple[EventCategory, EventSeverity]:
    entry = entry_for(code)
    if "category" in raw and EventCategory(raw["category"]) is not entry.category:
        raise ValueError(f"category conflicts with registry entry for {code!r}")
    if "severity" in raw and resolve_severity(raw["severity"]) is not entry.severity:
        raise ValueError(f"severity conflicts with registry entry for {code!r}")
    return entry.category, entry.severity


def validate_event(raw: object) -> AuditEvent:
    """Validate an external v1 event document and return a typed event."""
    if not isinstance(raw, dict):
        raise ValueError("event must be an object")
    allowed = (
        "schema_version",
        "event_id",
        "dataset_id",
        "episode_id",
        "scope",
        "code",
        "category",
        "severity",
        "summary",
        "start_seconds",
        "end_seconds",
        "detail_target",
        "evidence",
        "confidence",
        "limitation",
        "producer",
        "created_at",
    )
    _no_unknown_keys(raw, allowed, "event")
    _const(raw.get("schema_version"), SCHEMA_VERSION, "schema_version")
    scope = _enum(raw.get("scope"), EVENT_SCOPES, "scope")
    episode_id = _optional_nonempty(raw, "episode_id", "episode_id")
    if scope == "episode" and episode_id is None:
        raise ValueError("episode-scoped events require episode_id")
    if scope == "dataset" and episode_id is not None:
        raise ValueError("dataset-scoped events must omit episode_id")
    code = canonical_code_for(raw.get("code"))
    category, severity = _classification(raw, code)
    start, end = _time_bounds(raw, scope)
    confidence = _confidence(raw)
    limitation = _nonempty(raw.get("limitation"), "limitation")
    if confidence is None and limitation == "none":
        raise ValueError("null confidence requires a limitation explaining why")
    return AuditEvent(
        schema_version=SCHEMA_VERSION,
        event_id=_nonempty(raw.get("event_id"), "event_id"),
        dataset_id=_nonempty(raw.get("dataset_id"), "dataset_id"),
        scope=scope,  # type: ignore[arg-type]
        code=code,
        category=category,
        severity=severity,
        summary=_nonempty(raw.get("summary"), "summary"),
        detail_target=_detail_target(raw.get("detail_target"), scope, episode_id),
        evidence=_evidence_items(raw, scope),
        confidence=confidence,
        limitation=limitation,
        producer=validate_producer(raw.get("producer")),
        created_at=_timestamp(raw.get("created_at"), "created_at"),
        episode_id=episode_id,
        start_seconds=start,
        end_seconds=end,
    )


def _document_values(item: object) -> dict[str, Any]:
    """Drop unset optional fields so factory payloads match wire documents."""
    return {key: value for key, value in item.__dict__.items() if value is not None}


def _evidence_payload(item: AuditEvidence) -> dict[str, Any]:
    kinds = {
        FrameEvidence: "frame",
        ArtifactEvidence: "artifact",
        IntervalEvidence: "interval",
        MeasurementEvidence: "measurement",
    }
    payload = _document_values(item)
    payload["kind"] = kinds[type(item)]
    return payload


def new_event(
    *,
    event_id: str,
    dataset_id: str,
    scope: str,
    code: str,
    summary: str,
    detail_target: DetailTarget,
    evidence: tuple[AuditEvidence, ...] | list[AuditEvidence],
    confidence: float | None,
    limitation: str,
    producer: EventProducer,
    created_at: str,
    episode_id: str | None = None,
    start_seconds: float | None = None,
    end_seconds: float | None = None,
    category: EventCategory | str | None = None,
    severity: EventSeverity | str | None = None,
) -> AuditEvent:
    """Build an event, filling category and severity from the registry."""
    entry = entry_for(code)
    payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "event_id": event_id,
        "dataset_id": dataset_id,
        "scope": scope,
        "code": code,
        "category": entry.category.value,
        "severity": entry.severity.value,
        "summary": summary,
        "detail_target": _document_values(detail_target),
        "evidence": [_evidence_payload(item) for item in evidence],
        "confidence": confidence,
        "limitation": limitation,
        "producer": _document_values(producer),
        "created_at": created_at,
    }
    if episode_id is not None:
        payload["episode_id"] = episode_id
    if start_seconds is not None:
        payload["start_seconds"] = start_seconds
    if end_seconds is not None:
        payload["end_seconds"] = end_seconds
    if category is not None:
        payload["category"] = category.value if isinstance(category, EventCategory) else category
    if severity is not None:
        payload["severity"] = severity.value if isinstance(severity, EventSeverity) else severity
    return validate_event(payload)


def validate_legacy_view(raw: object) -> LegacyView:
    """Validate a read-only legacy view without rewriting the original payload."""
    if not isinstance(raw, dict):
        raise ValueError("legacy view must be an object")
    _no_unknown_keys(raw, ("view", "original", "taxonomy_status", "missing_fields"), "legacy view")
    _const(raw.get("view"), "legacy", "view")
    original = raw.get("original")
    if not isinstance(original, dict):
        raise ValueError("original must be an object")
    status = _enum(
        raw.get("taxonomy_status"),
        tuple(item.value for item in TaxonomyStatus),
        "taxonomy_status",
    )
    missing = raw.get("missing_fields")
    if not isinstance(missing, list) or any(not isinstance(item, str) or not item for item in missing):
        raise ValueError("missing_fields must be an array of non-empty strings")
    if status == TaxonomyStatus.STATUS_ONLY.value and missing:
        raise ValueError("status-only legacy views have no missing v1 fields")
    return LegacyView("legacy", original, TaxonomyStatus(status), tuple(missing))


def build_legacy_view(original: dict[str, Any], missing_fields: tuple[str, ...] = ()) -> LegacyView:
    """Build a legacy view, classifying the original code for its registry state."""
    code = original.get("code", original.get("type"))
    status = classify_code(code).taxonomy_status if isinstance(code, str) else TaxonomyStatus.LEGACY_UNCLASSIFIED
    fields = () if status is TaxonomyStatus.STATUS_ONLY else missing_fields
    return validate_legacy_view(
        {
            "view": "legacy",
            "original": original,
            "taxonomy_status": status.value,
            "missing_fields": list(fields),
        }
    )


def parse_event_document(raw: object) -> AuditEvent | LegacyView:
    """Route a stored document to the event or legacy view validator."""
    if isinstance(raw, dict) and raw.get("view") == "legacy":
        return validate_legacy_view(raw)
    return validate_event(raw)


def event_to_document(event: AuditEvent) -> dict[str, Any]:
    """Serialize an event to its v1 wire document, omitting unset optional fields."""
    payload: dict[str, Any] = {
        "schema_version": event.schema_version,
        "event_id": event.event_id,
        "dataset_id": event.dataset_id,
        "scope": event.scope,
        "code": event.code,
        "category": event.category.value,
        "severity": event.severity.value,
        "summary": event.summary,
        "detail_target": _document_values(event.detail_target),
        "evidence": [_evidence_payload(item) for item in event.evidence],
        "confidence": event.confidence,
        "limitation": event.limitation,
        "producer": _document_values(event.producer),
        "created_at": event.created_at,
    }
    if event.episode_id is not None:
        payload["episode_id"] = event.episode_id
    if event.start_seconds is not None:
        payload["start_seconds"] = event.start_seconds
    if event.end_seconds is not None:
        payload["end_seconds"] = event.end_seconds
    return payload


def legacy_view_to_document(view: LegacyView) -> dict[str, Any]:
    """Serialize a legacy view without rewriting its original payload."""
    return {
        "view": "legacy",
        "original": dict(view.original),
        "taxonomy_status": view.taxonomy_status.value,
        "missing_fields": list(view.missing_fields),
    }
