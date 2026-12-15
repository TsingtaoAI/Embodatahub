"""Convert legacy quality findings into normalized v1 audit events.

This adapter uses only the standard library and the isolated audit domain.
Source objects are duck-typed through ``model_dump`` or attributes, so this
module can be imported and tested without pydantic or producer packages.
"""

from __future__ import annotations

import math
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any

from robot_data_studio.audit import events, taxonomy

_EVENT_NAMESPACE = uuid.UUID("5f2b0d3e-9a41-4c7b-8d0e-6f1a2b3c4d5e")
_VIDEO_CAMERA = "video"
_NO_CONFIDENCE_LIMITATION = "legacy finding has no recorded confidence"

_VISUAL_INCIDENT_CODES = frozenset(
    {"bad_frame", "freeze", "blur", "dark", "bright", "low_contrast"}
)

STAGE_LOCATION_RULES: dict[str, str] = {
    "visual_quality": "camera with representative frame or timestamp interval",
    "sudden_change": "affected signal and change interval",
    "state_action_alignment": "state/action signal and anomaly interval",
    "extreme_value": "signal with offending frame or interval",
    "kinematic_consistency": "kinematic signal and anomaly interval",
    "orientation_alignment": "orientation signal and anomaly interval",
    "metadata_completeness": "episode position and field, or metadata detail field",
    "multimodal_alignment": "modality signal and anomaly interval",
}

STAGE_SIGNAL_KEYS: dict[str, tuple[str, ...]] = {
    "visual_quality": ("signal", "field"),
    "sudden_change": ("signal", "field"),
    "state_action_alignment": ("signal", "field"),
    "extreme_value": ("signal", "field"),
    "kinematic_consistency": ("signal", "field"),
    "orientation_alignment": ("signal", "field"),
    "metadata_completeness": ("signal", "field", "field_name"),
    "multimodal_alignment": ("signal", "sensor", "field"),
}

_PRODUCER_KEYS = ("kind", "name", "version", "model_name", "model_version", "prompt_version")

_EVIDENCE_KINDS = {
    events.FrameEvidence: "frame",
    events.ArtifactEvidence: "artifact",
    events.IntervalEvidence: "interval",
    events.MeasurementEvidence: "measurement",
}


@dataclass(frozen=True)
class EventContext:
    project_id: str
    run_id: str
    dataset_id: str
    stage_id: str
    episode_id: str | None = None
    episode_index: int | str | None = None
    dataset_level: bool = False


@dataclass(frozen=True)
class ConvertedFinding:
    event: events.AuditEvent | events.LegacyView
    original: dict[str, Any]
    notes: tuple[str, ...] = ()


def _unique(values: Iterable[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return tuple(result)


def _text(value: object) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        return value.strip() or None
    return str(value)


def _payload(source: object) -> dict[str, Any]:
    if source is None:
        return {}
    dump = getattr(source, "model_dump", None)
    if callable(dump):
        try:
            dumped = dump()
        except TypeError:
            dumped = None
        if isinstance(dumped, Mapping):
            return dict(dumped)
    if isinstance(source, Mapping):
        return dict(source)
    attributes = getattr(source, "__dict__", None)
    if isinstance(attributes, Mapping):
        return dict(attributes)
    return {}


def _first_present(payload: Mapping[str, Any], *keys: str) -> object:
    for key in keys:
        if key in payload and payload[key] is not None:
            return payload[key]
    return None


def _member(source: object, key: str) -> object:
    if isinstance(source, Mapping):
        return source.get(key)
    return getattr(source, key, None)


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _nonnegative(value: object) -> float | None:
    number = _number(value)
    return number if number is not None and number >= 0 else None


def _frame(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _producer_payload(producer: object) -> dict[str, Any] | None:
    if producer is None:
        return None
    if isinstance(producer, events.EventProducer):
        return {key: value for key, value in producer.__dict__.items() if value is not None}
    raw = _payload(producer)
    if not raw:
        raw = {
            key: getattr(producer, key)
            for key in _PRODUCER_KEYS
            if getattr(producer, key, None) is not None
        }
    cleaned = {
        key: value for key, value in raw.items() if key in _PRODUCER_KEYS and value is not None
    }
    return cleaned or None


def _evidence_items(evidence: object, scope: str) -> tuple[tuple[events.AuditEvidence, ...], tuple[str, ...]]:
    typed = tuple(_EVIDENCE_KINDS)
    if evidence is None:
        items: Iterable[object] = ()
    elif isinstance(evidence, typed) or isinstance(evidence, Mapping):
        items = (evidence,)
    else:
        try:
            items = list(evidence)
        except TypeError:
            items = ()

    normalized: list[events.AuditEvidence] = []
    problems: list[str] = []
    for index, item in enumerate(items):
        if isinstance(item, typed):
            raw = {key: value for key, value in item.__dict__.items() if value is not None}
            raw["kind"] = _EVIDENCE_KINDS[type(item)]
        elif isinstance(item, Mapping):
            raw = dict(item)
        else:
            problems.append(f"evidence[{index}] is not a typed evidence item")
            continue
        try:
            normalized.append(events.validate_evidence_item(raw, scope))
        except ValueError as error:
            problems.append(f"evidence[{index}] is invalid: {error}")
    return tuple(normalized), tuple(problems)


def _created_at(payload: Mapping[str, Any], override: object) -> str:
    candidate = override if override is not None else _first_present(payload, "created_at", "updated_at")
    if isinstance(candidate, datetime):
        aware = candidate if candidate.tzinfo is not None else candidate.replace(tzinfo=timezone.utc)
        return aware.isoformat().replace("+00:00", "Z")
    if isinstance(candidate, str) and candidate.strip():
        return candidate
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _context_fields(context: EventContext) -> tuple[tuple[str, ...], str | None]:
    missing: list[str] = []
    if not _text(getattr(context, "project_id", None)):
        missing.append("detail_target.project_id")
    if not _text(getattr(context, "run_id", None)):
        missing.append("detail_target.run_id")
    if not _text(getattr(context, "dataset_id", None)):
        missing.append("dataset_id")
    if not _text(getattr(context, "stage_id", None)):
        missing.append("detail_target.stage_id")

    episode_id: str | None = None
    if not getattr(context, "dataset_level", False):
        episode_id = _text(getattr(context, "episode_id", None)) or _text(
            getattr(context, "episode_index", None)
        )
        if episode_id is None:
            missing.append("episode_id")
    return tuple(missing), episode_id


def _episode_mismatch(
    original: Mapping[str, Any], context: EventContext, episode_id: str | None
) -> bool:
    if getattr(context, "dataset_level", False) or episode_id is None:
        return False
    source_episode = _text(original.get("episode_id"))
    if source_episode is not None and source_episode != episode_id:
        return True
    source_index = original.get("episode_index")
    context_index = getattr(context, "episode_index", None)
    if source_index is not None and context_index is not None:
        return _text(source_index) != _text(context_index)
    return False


def _event_id(
    original: Mapping[str, Any], context: EventContext, code: str, episode_id: str | None
) -> str:
    parts = (
        _text(getattr(context, "project_id", "")),
        _text(getattr(context, "run_id", "")),
        _text(getattr(context, "dataset_id", "")),
        _text(getattr(context, "stage_id", "")),
        episode_id or "dataset",
        code,
        _text(original.get("id")) or "",
        _text(_first_present(original, "message", "summary", "reason")) or "",
    )
    return str(uuid.uuid5(_EVENT_NAMESPACE, "|".join(str(part) for part in parts)))


def _legacy(
    original: Mapping[str, Any],
    resolution: taxonomy.CodeResolution | None,
    missing: Iterable[str],
    notes: Iterable[str],
    *,
    status: taxonomy.TaxonomyStatus | None = None,
) -> ConvertedFinding:
    taxonomy_status = status
    if taxonomy_status is None:
        taxonomy_status = (
            resolution.taxonomy_status
            if resolution is not None
            else taxonomy.TaxonomyStatus.LEGACY_UNCLASSIFIED
        )
    view = events.validate_legacy_view(
        {
            "view": "legacy",
            "original": dict(original),
            "taxonomy_status": taxonomy_status.value,
            "missing_fields": list(_unique(missing)),
        }
    )
    return ConvertedFinding(event=view, original=dict(original), notes=_unique(notes))


def _convert_finding(
    *,
    original: dict[str, Any],
    code: str,
    context: EventContext,
    evidence: object,
    producer: object,
    confidence: float | None,
    limitation: str | None,
    start_seconds: float | None,
    end_seconds: float | None,
    created_at: object,
    summary: str | None = None,
    notes: Iterable[str] = (),
) -> ConvertedFinding:
    all_notes = list(notes)
    resolution = taxonomy.classify_code(code)

    if resolution.kind is taxonomy.CodeKind.STATUS_ONLY:
        all_notes.append(f"status-only code {code!r} is operation status, not a published event")
        return _legacy(original, resolution, (), all_notes)

    if resolution.kind is taxonomy.CodeKind.CATEGORY_ALIAS:
        all_notes.append(f"{code!r} is a category alias and never an event code")
        return _legacy(original, resolution, ("code",), all_notes)

    if resolution.kind is taxonomy.CodeKind.UNKNOWN:
        try:
            taxonomy.canonical_code_for(code)
        except ValueError as error:
            all_notes.append(str(error))
        all_notes.append(f"unmapped code {code!r} preserved as legacy-unclassified")

    if resolution.kind is taxonomy.CodeKind.LEGACY_ALIAS:
        canonical = resolution.canonical_code
        if canonical is None:
            all_notes.append(f"legacy value {code!r} has no canonical event code")
            return _legacy(original, resolution, ("code",), all_notes)
        all_notes.append(f"mapped legacy alias {code!r} to canonical {canonical!r}")
    else:
        canonical = code

    try:
        taxonomy.canonical_code_for(canonical)
    except ValueError as error:
        all_notes.append(str(error))
        return _legacy(original, resolution, ("code",), all_notes)

    scope = "dataset" if getattr(context, "dataset_level", False) else "episode"
    missing_context, episode_id = _context_fields(context)
    missing = list(missing_context)

    if _episode_mismatch(original, context, episode_id):
        missing.append("detail_target.episode_id")
        all_notes.append("detail_target.episode_id does not match the episode scope")

    producer_raw = _producer_payload(producer)
    producer_value: events.EventProducer | None = None
    if producer_raw is None:
        missing.append("producer")
        all_notes.append("producer metadata is required for a v1 event")
    else:
        try:
            producer_value = events.validate_producer(producer_raw)
        except ValueError as error:
            missing.append("producer")
            all_notes.append(f"producer metadata is invalid: {error}")

    evidence_items, evidence_problems = _evidence_items(evidence, scope)
    all_notes.extend(evidence_problems)
    if not evidence_items:
        missing.append("evidence")
        all_notes.append("no frame or signal location or other evidence is available for this finding")

    has_start = start_seconds is not None
    has_end = end_seconds is not None
    start = _nonnegative(start_seconds) if has_start else None
    end = _nonnegative(end_seconds) if has_end else None
    if has_start != has_end:
        missing.extend(("start_seconds", "end_seconds"))
        all_notes.append("temporal bounds must be provided as a pair")
    elif has_start:
        if start is None:
            missing.append("start_seconds")
        if end is None:
            missing.append("end_seconds")
        if start is not None and end is not None and start > end:
            missing.append("end_seconds")
            all_notes.append("end_seconds must not precede start_seconds")
        if scope == "dataset":
            missing.extend(("start_seconds", "end_seconds"))
            all_notes.append("dataset-scoped events must not carry episode-relative time bounds")

    confidence_value: float | None = None
    if confidence is not None:
        number = _number(confidence)
        if number is None or not 0 <= number <= 1:
            missing.append("confidence")
            all_notes.append("confidence must be finite and in [0, 1]")
        else:
            confidence_value = number

    missing = list(_unique(missing))
    if missing:
        all_notes.append("finding retained as a legacy view because required v1 fields are missing")
        return _legacy(original, resolution, missing, all_notes)

    assert producer_value is not None
    target = events.DetailTarget(
        project_id=_text(context.project_id) or "",
        run_id=_text(context.run_id) or "",
        stage_id=_text(context.stage_id) or "",
        episode_id=episode_id if scope == "episode" else None,
    )
    summary_text = (
        summary
        if isinstance(summary, str) and summary.strip()
        else _text(_first_present(original, "message", "summary", "reason")) or canonical
    )
    limitation_value = (
        _NO_CONFIDENCE_LIMITATION
        if confidence_value is None
        else limitation
        if isinstance(limitation, str) and limitation.strip()
        else "none"
    )

    try:
        event = events.new_event(
            event_id=_event_id(original, context, canonical, episode_id),
            dataset_id=_text(context.dataset_id) or "",
            scope=scope,
            code=canonical,
            summary=summary_text,
            detail_target=target,
            evidence=list(evidence_items),
            confidence=confidence_value,
            limitation=limitation_value,
            producer=producer_value,
            created_at=_created_at(original, created_at),
            episode_id=episode_id if scope == "episode" else None,
            start_seconds=start if scope == "episode" else None,
            end_seconds=end if scope == "episode" else None,
        )
    except ValueError as error:
        message = str(error)
        field = next(
            (
                name
                for name in (
                    "created_at",
                    "confidence",
                    "evidence",
                    "producer",
                    "detail_target",
                    "episode_id",
                    "code",
                    "summary",
                )
                if name in message
            ),
            "event",
        )
        all_notes.append(f"event validation failed: {message}")
        return _legacy(original, resolution, (field,), all_notes)

    return ConvertedFinding(event=event, original=dict(original), notes=_unique(all_notes))


def finding_to_event(
    source: object,
    context: EventContext,
    *,
    evidence: object = (),
    producer: object = None,
    confidence: float | None = None,
    limitation: str | None = None,
    start_seconds: float | None = None,
    end_seconds: float | None = None,
    created_at: object = None,
) -> ConvertedFinding:
    """Convert a ``FilterFinding`` or ``QualityFinding`` shaped object."""
    original = _payload(source)
    code = _text(_first_present(original, "code", "type"))
    if code is None:
        return _legacy(original, None, ("code",), ["finding has no event code"])
    return _convert_finding(
        original=original,
        code=code,
        context=context,
        evidence=evidence,
        producer=producer,
        confidence=confidence,
        limitation=limitation,
        start_seconds=start_seconds,
        end_seconds=end_seconds,
        created_at=created_at,
    )


def incident_to_events(
    incident: object, context: EventContext, *, producer: object = None
) -> tuple[ConvertedFinding, ...]:
    """Convert one visual-quality incident into its specific canonical event."""
    original = _payload(incident)
    issue = _text(_first_present(original, "issue", "code"))
    if issue is None:
        return (_legacy(original, None, ("code",), ["visual incident has no issue code"]),)

    resolution = taxonomy.classify_code(issue)
    notes: list[str] = []
    if resolution.kind is taxonomy.CodeKind.LEGACY_ALIAS:
        canonical = resolution.canonical_code
        if canonical in _VISUAL_INCIDENT_CODES:
            notes.append(f"mapped legacy alias {issue!r} to canonical {canonical!r}")
        else:
            notes.append(f"visual incident issue {issue!r} has no canonical visual event code")
            return (_legacy(original, resolution, ("code",), notes),)
    elif resolution.kind is taxonomy.CodeKind.CANONICAL and issue in _VISUAL_INCIDENT_CODES:
        canonical = issue
    else:
        notes.append(f"visual incident issue {issue!r} has no canonical visual event code")
        missing = ("code",) if resolution.kind is taxonomy.CodeKind.UNKNOWN else ()
        return (_legacy(original, resolution, missing, notes),)

    camera = _text(original.get("camera"))
    frame = _frame(_first_present(original, "start_frame", "frame"))
    timestamp = _nonnegative(_first_present(original, "timestamp", "start_timestamp"))
    end_timestamp = _nonnegative(original.get("end_timestamp"))

    evidence: list[events.AuditEvidence] = []
    if camera is not None and frame is not None:
        evidence.append(
            events.FrameEvidence(camera=camera, frame=frame, timestamp_seconds=timestamp)
        )

    bounds: tuple[float, float] | None = None
    if timestamp is not None and end_timestamp is not None:
        if timestamp <= end_timestamp:
            evidence.append(
                events.IntervalEvidence(
                    start_seconds=timestamp, end_seconds=end_timestamp, camera=camera
                )
            )
            bounds = (timestamp, end_timestamp)
        else:
            notes.append("incident end timestamp precedes start timestamp; interval omitted")
    elif timestamp is not None or end_timestamp is not None:
        notes.append("incident has only one time bound; interval evidence omitted")

    worst = _number(original.get("worst_value"))
    threshold = _number(original.get("threshold"))
    if worst is not None:
        evidence.append(
            events.MeasurementEvidence(
                name=f"{canonical}_worst_value",
                value=worst,
                threshold=threshold,
                camera=camera,
            )
        )

    if not evidence:
        notes.append("visual incident has no camera/frame or interval location")

    summary = f"{canonical} detected"
    if camera is not None:
        summary += f" on camera {camera}"
    if frame is not None:
        summary += f" near frame {frame}"

    return (
        _convert_finding(
            original=original,
            code=canonical,
            context=context,
            evidence=evidence,
            producer=producer,
            confidence=None,
            limitation=None,
            start_seconds=bounds[0] if bounds is not None else None,
            end_seconds=bounds[1] if bounds is not None else None,
            created_at=None,
            summary=summary,
            notes=notes,
        ),
    )


def video_finding_to_event(
    finding: object, context: EventContext, *, producer: object = None
) -> ConvertedFinding:
    """Convert a ``VideoQualityFinding``, using the producer's legacy camera value."""
    original = _payload(finding)
    code = _text(_first_present(original, "code", "issue"))
    if code is None:
        return _legacy(original, None, ("code",), ["video finding has no event code"])

    notes: list[str] = []
    evidence: list[events.AuditEvidence] = []
    frame = _frame(original.get("frame"))
    if frame is not None:
        evidence.append(events.FrameEvidence(camera=_VIDEO_CAMERA, frame=frame))

    start = _nonnegative(original.get("start_seconds"))
    end = _nonnegative(original.get("end_seconds"))
    bounds: tuple[float, float] | None = None
    if start is not None and end is not None:
        if start <= end:
            evidence.append(
                events.IntervalEvidence(
                    start_seconds=start, end_seconds=end, camera=_VIDEO_CAMERA
                )
            )
            bounds = (start, end)
        else:
            notes.append("video finding has reversed time bounds; interval evidence omitted")
    elif start is not None or end is not None:
        notes.append("video finding has only one time bound; interval evidence omitted")

    if not evidence:
        notes.append("video finding has no frame or interval location")

    return _convert_finding(
        original=original,
        code=code,
        context=context,
        evidence=evidence,
        producer=producer,
        confidence=None,
        limitation=None,
        start_seconds=bounds[0] if bounds is not None else None,
        end_seconds=bounds[1] if bounds is not None else None,
        created_at=None,
        summary=_text(original.get("message")) or f"video finding {code}",
        notes=notes,
    )


_CAMERA_STREAM_PRODUCER = events.EventProducer(
    kind="deterministic", name="camera_stream_check", version="1.0"
)
_CAMERA_STREAM_LIMITATION = (
    "Camera stream findings are measured on downsampled grayscale sampled frames; "
    "camera semantics beyond the configured identity references are not inferred."
)


def camera_stream_finding_to_event(
    finding: object,
    context: EventContext,
    *,
    producer: object = None,
    created_at: object = None,
) -> ConvertedFinding:
    """Convert a deterministic camera stream finding into a visual-quality event.

    The fixed stage mapping puts camera swap and duplicate events on
    ``visual_quality``. A malformed finding raises ``ValueError`` so the caller can
    report the check as unavailable instead of publishing unsupported evidence.
    """
    original = _payload(finding)
    code = _text(original.get("code"))
    if code not in {"camera_stream_swap", "camera_stream_duplicate"}:
        raise ValueError(f"unsupported camera stream finding code {code!r}")
    if getattr(context, "dataset_level", False):
        raise ValueError("camera stream findings require an episode-scoped context")
    episode_id = _text(getattr(context, "episode_id", None)) or _text(
        getattr(context, "episode_index", None)
    )
    if episode_id is None:
        raise ValueError("camera stream findings require an episode identifier")
    for attribute in ("project_id", "run_id", "dataset_id"):
        if _text(getattr(context, attribute, None)) is None:
            raise ValueError(f"camera stream findings require {attribute}")

    raw_frames = original.get("frames")
    if not isinstance(raw_frames, (list, tuple)) or len(raw_frames) != 2:
        raise ValueError("camera stream findings require exactly two frame references")
    evidence: list[events.AuditEvidence] = []
    frame_cameras: list[str] = []
    for item in raw_frames:
        camera = _text(_member(item, "camera"))
        frame = _frame(_member(item, "frame"))
        timestamp = _nonnegative(_member(item, "timestamp"))
        if camera is None or frame is None or timestamp is None:
            raise ValueError("camera stream frame evidence requires camera, frame and timestamp")
        frame_cameras.append(camera)
        evidence.append(
            events.FrameEvidence(camera=camera, frame=frame, timestamp_seconds=timestamp)
        )
    if len(set(frame_cameras)) != 2:
        raise ValueError("camera stream findings require two distinct cameras")

    interval = original.get("interval")
    if not isinstance(interval, (list, tuple)) or len(interval) != 2:
        raise ValueError("camera stream findings require an affected interval")
    start = _nonnegative(interval[0])
    end = _nonnegative(interval[1])
    if start is None or end is None or start > end:
        raise ValueError("camera stream finding interval must be ordered and non-negative")
    evidence.append(events.IntervalEvidence(start_seconds=start, end_seconds=end))

    raw_measurements = original.get("measurements")
    if not isinstance(raw_measurements, (list, tuple)) or not raw_measurements:
        raise ValueError("camera stream findings require at least one measurement")
    for item in raw_measurements:
        name = _text(_member(item, "name"))
        value = _number(_member(item, "value"))
        threshold = _member(item, "threshold")
        camera = _text(_member(item, "camera"))
        if name is None or value is None:
            raise ValueError("camera stream measurements require a name and finite value")
        if threshold is None:
            threshold_value = None
        else:
            threshold_value = _number(threshold)
            if threshold_value is None:
                raise ValueError("camera stream measurement threshold must be finite")
        evidence.append(
            events.MeasurementEvidence(
                name=name,
                value=value,
                threshold=threshold_value,
                camera=camera,
            )
        )

    if producer is None:
        event_producer = _CAMERA_STREAM_PRODUCER
    else:
        producer_payload = _producer_payload(producer)
        if producer_payload is None:
            raise ValueError("camera stream finding producer is not a valid producer")
        event_producer = events.validate_producer(producer_payload)

    summary = _text(original.get("summary")) or f"Camera stream finding {code}"
    limitation = _text(original.get("limitation")) or _CAMERA_STREAM_LIMITATION
    confidence = _number(original.get("confidence"))
    notes: list[str] = []
    if _text(getattr(context, "stage_id", None)) != "visual_quality":
        notes.append("camera stream finding was published to the visual_quality stage")

    event_id = str(
        uuid.uuid5(
            _EVENT_NAMESPACE,
            "|".join(
                (
                    _text(getattr(context, "project_id", "")) or "",
                    _text(getattr(context, "run_id", "")) or "",
                    _text(getattr(context, "dataset_id", "")) or "",
                    "visual_quality",
                    episode_id,
                    code,
                    frame_cameras[0],
                    frame_cameras[1],
                    f"{start:.6f}",
                    f"{end:.6f}",
                )
            ),
        )
    )
    event = events.new_event(
        event_id=event_id,
        dataset_id=_text(getattr(context, "dataset_id", "")) or "",
        scope="episode",
        code=code,
        summary=summary,
        detail_target=events.DetailTarget(
            project_id=_text(getattr(context, "project_id", "")) or "",
            run_id=_text(getattr(context, "run_id", "")) or "",
            stage_id="visual_quality",
            episode_id=episode_id,
        ),
        evidence=tuple(evidence),
        confidence=confidence,
        limitation=limitation,
        producer=event_producer,
        created_at=_created_at({}, created_at),
        episode_id=episode_id,
        start_seconds=start,
        end_seconds=end,
    )
    return ConvertedFinding(event=event, original=original, notes=tuple(notes))


def _episode_event_context(context: object, label: str) -> str:
    if getattr(context, "dataset_level", False):
        raise ValueError(f"{label} require an episode-scoped context")
    episode_id = _text(getattr(context, "episode_id", None)) or _text(
        getattr(context, "episode_index", None)
    )
    if episode_id is None:
        raise ValueError(f"{label} require an episode identifier")
    for attribute in ("project_id", "run_id", "dataset_id"):
        if _text(getattr(context, attribute, None)) is None:
            raise ValueError(f"{label} require {attribute}")
    return episode_id


def _declared_indices(value: object, label: str) -> tuple[int, ...] | None:
    if value is None:
        return None
    if not isinstance(value, (list, tuple)) or not value:
        raise TypeError(f"{label} indices must be a non-empty array")
    result: list[int] = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, int) or item < 0:
            raise ValueError(f"{label} indices must be non-negative integers")
        result.append(item)
    if len(set(result)) != len(result):
        raise ValueError(f"{label} indices must not repeat")
    return tuple(result)


def _ordered_interval(value: object, label: str) -> tuple[float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise TypeError(f"{label} require an affected interval")
    start = _nonnegative(value[0])
    end = _nonnegative(value[1])
    if start is None or end is None or start > end:
        raise ValueError(f"{label} interval must be ordered and non-negative")
    return start, end


def _finding_measurements(
    raw: object, label: str, *, required: bool
) -> list[events.MeasurementEvidence]:
    if not isinstance(raw, (list, tuple)):
        raise TypeError(f"{label} measurements must be an array")
    if required and not raw:
        raise ValueError(f"{label} require at least one measurement")
    evidence: list[events.MeasurementEvidence] = []
    for item in raw:
        name = _text(_member(item, "name"))
        value = _number(_member(item, "value"))
        threshold = _member(item, "threshold")
        signal = _text(_member(item, "signal"))
        camera = _text(_member(item, "camera"))
        if name is None or value is None:
            raise ValueError(f"{label} measurements require a name and finite value")
        if threshold is None:
            threshold_value = None
        else:
            threshold_value = _number(threshold)
            if threshold_value is None:
                raise ValueError(f"{label} measurement threshold must be finite")
        evidence.append(
            events.MeasurementEvidence(
                name=name,
                value=value,
                threshold=threshold_value,
                signal=signal,
                camera=camera,
            )
        )
    return evidence


_VIDEO_TIMING_PRODUCER = events.EventProducer(
    kind="deterministic", name="video_timing_check", version="1.0"
)
_VIDEO_TIMING_STAGES = {
    "video_speed_change": "state_action_alignment",
    "video_dropped_frames": "state_action_alignment",
    "video_repeated_frames": "visual_quality",
}


def video_timing_finding_to_event(
    finding: object,
    context: EventContext,
    *,
    producer: object = None,
    created_at: object = None,
) -> ConvertedFinding:
    """Convert a deterministic video timing finding to its fixed stage."""
    original = _payload(finding)
    code = _text(original.get("code"))
    if code not in _VIDEO_TIMING_STAGES:
        raise ValueError(f"unsupported video timing finding code {code!r}")
    episode_id = _episode_event_context(context, "video timing findings")
    camera = _text(original.get("camera"))
    if camera is None:
        raise ValueError("video timing findings require a camera")
    start, end = _ordered_interval(original.get("interval"), "video timing findings")

    evidence: list[events.AuditEvidence] = []
    raw_frames = original.get("frames")
    if not isinstance(raw_frames, (list, tuple)) or len(raw_frames) > 2:
        raise TypeError("video timing findings carry at most two frame references")
    for item in raw_frames:
        frame = _frame(_member(item, "frame"))
        timestamp = _nonnegative(_member(item, "timestamp"))
        item_camera = _text(_member(item, "camera"))
        if frame is None or timestamp is None or item_camera != camera:
            raise ValueError(
                "video timing frame evidence requires the finding camera, frame and timestamp"
            )
        evidence.append(
            events.FrameEvidence(camera=camera, frame=frame, timestamp_seconds=timestamp)
        )
    evidence.append(
        events.IntervalEvidence(start_seconds=start, end_seconds=end, camera=camera)
    )
    evidence.extend(
        _finding_measurements(
            original.get("measurements"), "video timing findings", required=True
        )
    )

    if producer is None:
        event_producer = _VIDEO_TIMING_PRODUCER
    else:
        producer_payload = _producer_payload(producer)
        if producer_payload is None:
            raise ValueError("video timing finding producer is not a valid producer")
        event_producer = events.validate_producer(producer_payload)

    stage_id = _VIDEO_TIMING_STAGES[code]
    summary = _text(original.get("summary")) or f"Video timing finding {code}"
    limitation = _text(original.get("limitation")) or (
        "Video timing uses sampled frames and source timestamps; it does not use "
        "dense optical flow."
    )
    confidence = _number(original.get("confidence"))
    notes: list[str] = []
    if _text(getattr(context, "stage_id", None)) != stage_id:
        notes.append(f"video timing finding was published to the {stage_id} stage")
    event_id = str(
        uuid.uuid5(
            _EVENT_NAMESPACE,
            "|".join(
                (
                    _text(getattr(context, "project_id", "")) or "",
                    _text(getattr(context, "run_id", "")) or "",
                    _text(getattr(context, "dataset_id", "")) or "",
                    stage_id,
                    episode_id,
                    code,
                    camera,
                    f"{start:.6f}",
                    f"{end:.6f}",
                )
            ),
        )
    )
    event = events.new_event(
        event_id=event_id,
        dataset_id=_text(getattr(context, "dataset_id", "")) or "",
        scope="episode",
        code=code,
        summary=summary,
        detail_target=events.DetailTarget(
            project_id=_text(getattr(context, "project_id", "")) or "",
            run_id=_text(getattr(context, "run_id", "")) or "",
            stage_id=stage_id,
            episode_id=episode_id,
        ),
        evidence=tuple(evidence),
        confidence=confidence,
        limitation=limitation,
        producer=event_producer,
        created_at=_created_at({}, created_at),
        episode_id=episode_id,
        start_seconds=start,
        end_seconds=end,
    )
    return ConvertedFinding(event=event, original=original, notes=tuple(notes))


_SIGNAL_INTEGRITY_PRODUCER = events.EventProducer(
    kind="deterministic", name="signal_integrity_check", version="1.0"
)
_SIGNAL_INTEGRITY_STAGE = "sudden_change"


def signal_integrity_finding_to_event(
    finding: object,
    context: EventContext,
    *,
    producer: object = None,
    created_at: object = None,
) -> ConvertedFinding:
    """Convert a pose-jump or frozen-gripper finding into a sudden-change event."""
    original = _payload(finding)
    code = _text(original.get("code"))
    if code not in {"action_jump", "gripper_frozen"}:
        raise ValueError(f"unsupported signal integrity finding code {code!r}")
    episode_id = _episode_event_context(context, "signal integrity findings")
    path = _text(original.get("path"))
    if path is None:
        raise ValueError("signal integrity findings require a field path")
    indices = _declared_indices(original.get("indices"), "signal integrity finding")
    start, end = _ordered_interval(original.get("interval"), "signal integrity findings")
    command_path = _text(original.get("command_path"))
    if code == "gripper_frozen" and command_path is None:
        raise ValueError("frozen-gripper findings require a command reference")
    if code == "action_jump" and command_path is not None:
        raise ValueError("pose-jump findings have no command reference")

    evidence: list[events.AuditEvidence] = [
        events.IntervalEvidence(start_seconds=start, end_seconds=end, signal=path)
    ]
    evidence.extend(
        _finding_measurements(
            original.get("measurements"), "signal integrity findings", required=True
        )
    )
    if producer is None:
        event_producer = _SIGNAL_INTEGRITY_PRODUCER
    else:
        producer_payload = _producer_payload(producer)
        if producer_payload is None:
            raise ValueError("signal integrity finding producer is not a valid producer")
        event_producer = events.validate_producer(producer_payload)

    summary = _text(original.get("summary")) or f"Signal integrity finding {code}"
    limitation = _text(original.get("limitation")) or (
        "Signal findings are measured on the configured path and explicit indices."
    )
    confidence = _number(original.get("confidence"))
    notes: list[str] = []
    if _text(getattr(context, "stage_id", None)) != _SIGNAL_INTEGRITY_STAGE:
        notes.append("signal integrity finding was published to the sudden_change stage")
    event_id = str(
        uuid.uuid5(
            _EVENT_NAMESPACE,
            "|".join(
                (
                    _text(getattr(context, "project_id", "")) or "",
                    _text(getattr(context, "run_id", "")) or "",
                    _text(getattr(context, "dataset_id", "")) or "",
                    _SIGNAL_INTEGRITY_STAGE,
                    episode_id,
                    code,
                    path,
                    "" if indices is None else ",".join(str(index) for index in indices),
                    command_path or "",
                    f"{start:.6f}",
                    f"{end:.6f}",
                )
            ),
        )
    )
    event = events.new_event(
        event_id=event_id,
        dataset_id=_text(getattr(context, "dataset_id", "")) or "",
        scope="episode",
        code=code,
        summary=summary,
        detail_target=events.DetailTarget(
            project_id=_text(getattr(context, "project_id", "")) or "",
            run_id=_text(getattr(context, "run_id", "")) or "",
            stage_id=_SIGNAL_INTEGRITY_STAGE,
            episode_id=episode_id,
        ),
        evidence=tuple(evidence),
        confidence=confidence,
        limitation=limitation,
        producer=event_producer,
        created_at=_created_at({}, created_at),
        episode_id=episode_id,
        start_seconds=start,
        end_seconds=end,
    )
    return ConvertedFinding(event=event, original=original, notes=tuple(notes))


_FIELD_METADATA_PRODUCER = events.EventProducer(
    kind="deterministic", name="field_metadata_check", version="1.0"
)
_FIELD_METADATA_STAGES = {
    "field_unit_mismatch": "metadata_completeness",
    "field_axis_mismatch": "metadata_completeness",
    "extrinsic_mismatch": "metadata_completeness",
    "field_metadata_missing": "metadata_completeness",
    "extreme_value": "extreme_value",
}


def field_metadata_finding_to_event(
    finding: object,
    context: EventContext,
    *,
    producer: object = None,
    created_at: object = None,
) -> ConvertedFinding:
    """Convert a declared-metadata finding, citing its declaration snapshot."""
    original = _payload(finding)
    code = _text(original.get("code"))
    if code not in _FIELD_METADATA_STAGES:
        raise ValueError(f"unsupported field metadata finding code {code!r}")
    episode_id = _episode_event_context(context, "field metadata findings")
    path = _text(original.get("path"))
    if path is None:
        raise ValueError("field metadata findings require a field path")
    indices = _declared_indices(original.get("indices"), "field metadata finding")
    artifact_ref = _text(original.get("artifact_ref"))
    if artifact_ref is None:
        raise ValueError("field metadata findings require a declaration snapshot reference")

    evidence: list[events.AuditEvidence] = [
        events.ArtifactEvidence(artifact_ref=artifact_ref)
    ]
    interval = original.get("interval")
    if interval is not None:
        start, end = _ordered_interval(interval, "field metadata findings")
        evidence.append(
            events.IntervalEvidence(start_seconds=start, end_seconds=end, signal=path)
        )
    else:
        start = end = None
    evidence.extend(
        _finding_measurements(
            original.get("measurements"), "field metadata findings", required=False
        )
    )
    if producer is None:
        event_producer = _FIELD_METADATA_PRODUCER
    else:
        producer_payload = _producer_payload(producer)
        if producer_payload is None:
            raise ValueError("field metadata finding producer is not a valid producer")
        event_producer = events.validate_producer(producer_payload)

    stage_id = _FIELD_METADATA_STAGES[code]
    summary = _text(original.get("summary")) or f"Field metadata finding {code}"
    limitation = _text(original.get("limitation")) or (
        "Declared metadata findings cite a content-addressed declaration snapshot."
    )
    confidence = _number(original.get("confidence"))
    notes: list[str] = []
    if _text(getattr(context, "stage_id", None)) != stage_id:
        notes.append(f"field metadata finding was published to the {stage_id} stage")
    event_id = str(
        uuid.uuid5(
            _EVENT_NAMESPACE,
            "|".join(
                (
                    _text(getattr(context, "project_id", "")) or "",
                    _text(getattr(context, "run_id", "")) or "",
                    _text(getattr(context, "dataset_id", "")) or "",
                    stage_id,
                    episode_id,
                    code,
                    path,
                    "" if indices is None else ",".join(str(index) for index in indices),
                    artifact_ref,
                    "" if start is None or end is None else f"{start:.6f}-{end:.6f}",
                )
            ),
        )
    )
    event = events.new_event(
        event_id=event_id,
        dataset_id=_text(getattr(context, "dataset_id", "")) or "",
        scope="episode",
        code=code,
        summary=summary,
        detail_target=events.DetailTarget(
            project_id=_text(getattr(context, "project_id", "")) or "",
            run_id=_text(getattr(context, "run_id", "")) or "",
            stage_id=stage_id,
            episode_id=episode_id,
        ),
        evidence=tuple(evidence),
        confidence=confidence,
        limitation=limitation,
        producer=event_producer,
        created_at=_created_at({}, created_at),
        episode_id=episode_id,
        start_seconds=start,
        end_seconds=end,
    )
    return ConvertedFinding(event=event, original=original, notes=tuple(notes))


_INSTRUCTION_PRODUCER = events.EventProducer(
    kind="deterministic", name="instruction_consistency_check", version="1.0"
)
_INSTRUCTION_STAGE = "metadata_completeness"


def instruction_consistency_finding_to_event(
    finding: object,
    context: EventContext,
    *,
    producer: object = None,
    created_at: object = None,
) -> ConvertedFinding:
    """Convert an instruction finding, citing its declaration snapshot."""
    original = _payload(finding)
    code = _text(original.get("code"))
    if code not in {
        "instruction_language_mismatch",
        "instruction_task_mismatch",
        "instruction_conflict",
    }:
        raise ValueError(f"unsupported instruction finding code {code!r}")
    episode_id = _episode_event_context(context, "instruction findings")
    artifact_ref = _text(original.get("artifact_ref"))
    if artifact_ref is None:
        raise ValueError("instruction findings require a declaration snapshot reference")
    raw_references = original.get("references")
    if not isinstance(raw_references, (list, tuple)) or not raw_references:
        raise TypeError("instruction findings require at least one instruction reference")
    references: list[str] = []
    for item in raw_references:
        reference = _text(item)
        if reference is None:
            raise ValueError("instruction references must not be empty")
        references.append(reference)
    if code == "instruction_conflict" and len(references) < 2:
        raise ValueError("instruction conflict events require two instruction references")

    evidence: list[events.AuditEvidence] = [
        events.ArtifactEvidence(artifact_ref=artifact_ref)
    ]
    if producer is None:
        event_producer = _INSTRUCTION_PRODUCER
    else:
        producer_payload = _producer_payload(producer)
        if producer_payload is None:
            raise ValueError("instruction finding producer is not a valid producer")
        event_producer = events.validate_producer(producer_payload)

    summary = _text(original.get("summary")) or f"Instruction finding {code}"
    limitation = _text(original.get("limitation")) or (
        "Instruction findings cite a content-addressed declaration snapshot and use "
        "declared metadata only."
    )
    confidence = _number(original.get("confidence"))
    notes: list[str] = []
    if _text(getattr(context, "stage_id", None)) != _INSTRUCTION_STAGE:
        notes.append("instruction finding was published to the metadata_completeness stage")
    event_id = str(
        uuid.uuid5(
            _EVENT_NAMESPACE,
            "|".join(
                (
                    _text(getattr(context, "project_id", "")) or "",
                    _text(getattr(context, "run_id", "")) or "",
                    _text(getattr(context, "dataset_id", "")) or "",
                    _INSTRUCTION_STAGE,
                    episode_id,
                    code,
                    artifact_ref,
                    ",".join(references),
                )
            ),
        )
    )
    event = events.new_event(
        event_id=event_id,
        dataset_id=_text(getattr(context, "dataset_id", "")) or "",
        scope="episode",
        code=code,
        summary=summary,
        detail_target=events.DetailTarget(
            project_id=_text(getattr(context, "project_id", "")) or "",
            run_id=_text(getattr(context, "run_id", "")) or "",
            stage_id=_INSTRUCTION_STAGE,
            episode_id=episode_id,
        ),
        evidence=tuple(evidence),
        confidence=confidence,
        limitation=limitation,
        producer=event_producer,
        created_at=_created_at({}, created_at),
        episode_id=episode_id,
    )
    return ConvertedFinding(event=event, original=original, notes=tuple(notes))


def _row_evidence(
    row: Mapping[str, Any], stage_id: str, context: EventContext
) -> tuple[tuple[events.AuditEvidence, ...], tuple[float, float] | None, tuple[str, ...]]:
    notes: list[str] = []
    evidence: list[events.AuditEvidence] = []
    camera = _text(row.get("camera"))
    frame = _frame(row.get("frame"))
    timestamp = _nonnegative(_first_present(row, "timestamp", "timestamp_seconds"))
    signal = _text(_first_present(row, *STAGE_SIGNAL_KEYS.get(stage_id, ("signal", "field"))))
    start = _nonnegative(_first_present(row, "start", "start_seconds", "start_timestamp"))
    end = _nonnegative(_first_present(row, "end", "end_seconds", "end_timestamp"))

    if camera is not None and frame is not None:
        evidence.append(
            events.FrameEvidence(camera=camera, frame=frame, timestamp_seconds=timestamp)
        )

    bounds: tuple[float, float] | None = None
    if start is not None and end is not None:
        if start <= end:
            evidence.append(
                events.IntervalEvidence(
                    start_seconds=start, end_seconds=end, camera=camera, signal=signal
                )
            )
            bounds = (start, end)
        else:
            notes.append(f"{stage_id} row has reversed interval bounds; interval omitted")
    elif start is not None or end is not None:
        notes.append(f"{stage_id} row has only one time bound; interval evidence omitted")

    if not evidence:
        rule = STAGE_LOCATION_RULES.get(stage_id, "a camera/frame or signal interval")
        notes.append(f"{stage_id} row has no usable {rule}; no frame or signal location is available")
    return tuple(evidence), bounds, tuple(notes)


_DOCX_PRODUCER_KINDS = frozenset({"deterministic", "vlm"})


def _docx_category(finding: Mapping[str, Any]) -> taxonomy.EventCategory | None:
    """Resolve the DOCX ``type`` as a category; it is never an event code."""
    value = _first_present(finding, "type")
    if value is None:
        return None
    try:
        return taxonomy.resolve_category(str(value))
    except ValueError:
        return None


def _docx_producer(
    finding: Mapping[str, Any], model_version: str | None
) -> tuple[events.EventProducer | None, str | None]:
    """Map DOCX ``source``/``model``/``prompt_version`` to a v1 producer.

    ``model_version`` is supplied by the caller: the DOCX example does not
    carry it and the contract forbids inventing it.
    """
    kind = _text(_first_present(finding, "source"))
    if kind not in _DOCX_PRODUCER_KINDS:
        return None, f"docx source {kind!r} is not a valid producer kind"
    name = _text(_first_present(finding, "producer_name", "checker"))
    version = _text(_first_present(finding, "producer_version", "version"))
    if not name or not version:
        return None, "docx producer requires producer_name/checker and producer_version/version"
    if kind == "vlm":
        model_name = _text(_first_present(finding, "model"))
        prompt_version = _text(finding.get("prompt_version"))
        if not model_name or not prompt_version or not model_version:
            return None, (
                "vlm producer requires model, prompt_version and an injected model_version"
            )
        return (
            events.EventProducer(
                kind="vlm",
                name=name,
                version=version,
                model_name=model_name,
                model_version=model_version,
                prompt_version=prompt_version,
            ),
            None,
        )
    return events.EventProducer(kind="deterministic", name=name, version=version), None


def _docx_evidence(finding: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Translate DOCX 3.1 evidence items into v1 evidence payloads."""
    raw_items = finding.get("evidence", ())
    if isinstance(raw_items, Mapping):
        raw_items = (raw_items,)
    try:
        items = list(raw_items)
    except TypeError:
        items = []

    translated: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, Mapping):
            continue
        kind = _text(item.get("kind"))
        if kind == "frame":
            payload: dict[str, Any] = {
                "kind": "artifact",
                "artifact_ref": _text(item.get("uri")),
                "timestamp_seconds": _nonnegative(item.get("ts")),
            }
            camera = _text(item.get("camera"))
            frame = _frame(item.get("frame"))
            if camera is not None and frame is not None:
                payload["kind"] = "frame"
                payload["camera"] = camera
                payload["frame"] = frame
            translated.append({key: value for key, value in payload.items() if value is not None})
        elif kind == "signal":
            signal = _text(item.get("field"))
            bounds = item.get("range")
            start = end = None
            if isinstance(bounds, (list, tuple)) and len(bounds) == 2:
                start = _nonnegative(bounds[0])
                end = _nonnegative(bounds[1])
            payload = {
                "kind": "interval",
                "signal": signal,
                "start_seconds": start,
                "end_seconds": end,
            }
            translated.append({key: value for key, value in payload.items() if value is not None})
    return translated


def docx_finding_to_event(
    source: object,
    context: EventContext,
    *,
    model_version: str | None = None,
) -> ConvertedFinding:
    """Convert a DOCX 3.1 legacy finding into a normalized v1 event.

    The DOCX ``type`` names a category and is not an event code; the canonical
    code comes from ``code``/``check``. Records without a canonical code, a
    usable producer, or mandatory evidence stay structured legacy views.
    """
    original = _payload(source)
    code = _text(_first_present(original, "code", "check"))
    if code is None:
        return _legacy(original, None, ("code",), ["docx finding has no canonical event code"])

    notes: list[str] = []
    category = _docx_category(original)
    if category is not None:
        try:
            registry_category = taxonomy.entry_for(code).category
        except ValueError:
            registry_category = None
        if registry_category is not None and category is not registry_category:
            notes.append(
                f"docx type declares category {category.value!r} but {code!r} is "
                f"{registry_category.value!r}; refusing to publish a conflicting event"
            )
            return _legacy(original, taxonomy.classify_code(code), ("type",), notes)

    producer, producer_error = _docx_producer(original, model_version)
    if producer_error is not None:
        notes.append(producer_error)
    start = _nonnegative(_first_present(original, "start_seconds", "start_ts"))
    end = _nonnegative(_first_present(original, "end_seconds", "end_ts"))
    return _convert_finding(
        original=original,
        code=code,
        context=context,
        evidence=_docx_evidence(original),
        producer=producer,
        confidence=_number(original.get("confidence")),
        limitation=_text(original.get("limitation")),
        start_seconds=start,
        end_seconds=end,
        created_at=original.get("created_at"),
        summary=_text(_first_present(original, "message", "summary", "reason")),
        notes=notes,
    )


def converted_finding_to_dict(finding: ConvertedFinding) -> dict[str, Any]:
    """Serialize a converted finding for transport without losing the original."""
    if isinstance(finding.event, events.LegacyView):
        document = events.legacy_view_to_document(finding.event)
    else:
        document = events.event_to_document(finding.event)
    return {
        "event": document,
        "original": dict(finding.original),
        "notes": list(finding.notes),
    }


def filter_detail_to_events(
    detail: object, context: EventContext, *, producer: object = None
) -> tuple[ConvertedFinding, ...]:
    """Convert incidents, located table rows, and findings from one filter detail."""
    original_detail = _payload(detail)
    stage_id = _text(original_detail.get("stage_id")) or _text(context.stage_id) or ""
    detail_context = replace(context, stage_id=stage_id)
    detail_episode_index = original_detail.get("episode_index")
    if (
        getattr(detail_context, "episode_id", None) is None
        and getattr(detail_context, "episode_index", None) is None
        and detail_episode_index is not None
    ):
        detail_context = replace(detail_context, episode_index=detail_episode_index)

    results: list[ConvertedFinding] = []
    emitted_codes: set[str] = set()

    visual = original_detail.get("visual_quality")
    incidents_have_events = False
    if visual is not None:
        visual_payload = _payload(visual)
        for incident in visual_payload.get("incidents") or ():
            converted = incident_to_events(incident, detail_context, producer=producer)
            results.extend(converted)
            for item in converted:
                if isinstance(item.event, events.AuditEvent):
                    emitted_codes.add(item.event.code)
                    incidents_have_events = True

    row_evidence_by_code: dict[str, list[events.AuditEvidence]] = {}
    for row in original_detail.get("table_rows") or ():
        row_payload = dict(row) if isinstance(row, Mapping) else _payload(row)
        code = _text(_first_present(row_payload, "issue", "code"))
        if code is None:
            continue
        canonical = taxonomy.classify_code(code).canonical_code or code
        if stage_id == "visual_quality" and incidents_have_events:
            continue
        row_evidence, bounds, notes = _row_evidence(row_payload, stage_id, detail_context)
        row_evidence_by_code.setdefault(canonical, []).extend(row_evidence)
        converted = _convert_finding(
            original=row_payload,
            code=code,
            context=detail_context,
            evidence=row_evidence,
            producer=producer,
            confidence=None,
            limitation=None,
            start_seconds=bounds[0] if bounds is not None else None,
            end_seconds=bounds[1] if bounds is not None else None,
            created_at=None,
            summary=_text(row_payload.get("message")) or None,
            notes=notes,
        )
        results.append(converted)
        if isinstance(converted.event, events.AuditEvent):
            emitted_codes.add(converted.event.code)

    for finding in original_detail.get("findings") or ():
        finding_payload = _payload(finding)
        code = _text(_first_present(finding_payload, "code", "type"))
        if code is None:
            continue
        canonical = taxonomy.classify_code(code).canonical_code or code
        if stage_id == "visual_quality" and canonical == "visual_quality" and emitted_codes:
            continue
        if canonical in emitted_codes:
            continue
        evidence = tuple(row_evidence_by_code.get(canonical, ()))
        notes = ()
        if not evidence:
            notes = (f"{stage_id} finding has no frame or signal location from detail rows",)
        converted = _convert_finding(
            original=finding_payload,
            code=code,
            context=detail_context,
            evidence=evidence,
            producer=producer,
            confidence=None,
            limitation=None,
            start_seconds=None,
            end_seconds=None,
            created_at=None,
            notes=notes,
        )
        results.append(converted)
        if isinstance(converted.event, events.AuditEvent):
            emitted_codes.add(converted.event.code)

    return tuple(results)


__all__ = [
    "STAGE_LOCATION_RULES",
    "ConvertedFinding",
    "EventContext",
    "camera_stream_finding_to_event",
    "converted_finding_to_dict",
    "docx_finding_to_event",
    "field_metadata_finding_to_event",
    "filter_detail_to_events",
    "finding_to_event",
    "incident_to_events",
    "instruction_consistency_finding_to_event",
    "signal_integrity_finding_to_event",
    "video_finding_to_event",
    "video_timing_finding_to_event",
]
