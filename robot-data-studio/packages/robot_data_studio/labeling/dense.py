"""Optional dense annotation fields for LabelTimeline v1.

Object state transitions, first/final target frames and multimodal evidence
references are additive optional fields. Documents that omit them remain valid
v1 timelines and are read with an explicit ``not_recorded`` state rather than
fabricated empty annotations.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from copy import deepcopy
from typing import Any

NOT_RECORDED = "not_recorded"
RECORDED = "recorded"
DENSE_FIELD_NAMES = ("object_states", "target_frames", "multimodal_evidence")
OBJECT_CATEGORIES = ("grasp_target", "placement_location", "operated_object")
TRANSITION_STATUSES = ("confirmed", "indeterminate")
TARGET_FRAME_KINDS = ("first_target", "final_result")
TARGET_FRAME_STATUSES = ("recorded", "unavailable")
MULTIMODAL_MODALITIES = ("depth", "tactile", "force_torque")
MULTIMODAL_REFERENCE_KINDS = ("frame", "time_interval", "signal_segment")


def read_dense_fields(document: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Read optional dense fields, reporting missing/empty fields explicitly."""
    if not isinstance(document, Mapping):
        raise TypeError("timeline document must be an object")
    result: dict[str, dict[str, Any]] = {}
    for field_name in DENSE_FIELD_NAMES:
        if field_name not in document:
            result[field_name] = {"status": NOT_RECORDED, "items": []}
            continue
        raw = document[field_name]
        if not isinstance(raw, list):
            raise TypeError(f"timeline.{field_name} must be an array")
        result[field_name] = {
            "status": RECORDED if raw else NOT_RECORDED,
            "items": deepcopy(raw),
        }
    return result


def _mapping(value: Any, label: str) -> dict[str, Any]:
    if hasattr(value, "as_dict"):
        value = value.as_dict()
    if not isinstance(value, Mapping):
        raise TypeError(f"{label} must be an object")
    return deepcopy(dict(value))


def _nonempty(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be non-empty text")
    return value.strip()


def _interval(
    *,
    start_frame: int,
    end_frame: int,
    start_seconds: float,
    end_seconds: float,
    label: str,
) -> None:
    if (
        isinstance(start_frame, bool)
        or isinstance(end_frame, bool)
        or not isinstance(start_frame, int)
        or not isinstance(end_frame, int)
        or start_frame < 0
        or end_frame < 0
    ):
        raise ValueError(f"{label} frames must be non-negative integers")
    if start_frame > end_frame:
        raise ValueError(f"{label} start_frame must not exceed end_frame")
    for name, value in (
        ("start_seconds", start_seconds),
        ("end_seconds", end_seconds),
    ):
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(float(value))
            or value < 0
        ):
            raise ValueError(f"{label} {name} must be a non-negative finite number")
    if start_seconds > end_seconds:
        raise ValueError(f"{label} start_seconds must not exceed end_seconds")


def _evidence_state(
    evidence: Mapping[str, Any],
    *,
    unresolved_reason_required: bool,
) -> None:
    resolved = evidence.get("resolved")
    if not isinstance(resolved, bool):
        raise TypeError("evidence.resolved must be a boolean")
    references = evidence.get("unresolved_references")
    if not isinstance(references, list):
        raise TypeError("evidence.unresolved_references must be an array")
    if resolved is False and unresolved_reason_required and not references:
        raise ValueError("unresolved evidence requires unresolved_references")


def build_object_state_transition(
    *,
    from_state: str | None,
    to_state: str | None,
    status: str,
    start_frame: int,
    end_frame: int,
    start_seconds: float,
    end_seconds: float,
    producer: Any,
    evidence: Any,
    confidence: float | None = None,
    limitation: str = "",
) -> dict[str, Any]:
    """Build one explicit object state transition record."""
    if status not in TRANSITION_STATUSES:
        raise ValueError(f"transition status must be one of {TRANSITION_STATUSES}")
    _interval(
        start_frame=start_frame,
        end_frame=end_frame,
        start_seconds=start_seconds,
        end_seconds=end_seconds,
        label="object state transition",
    )
    producer_map = _mapping(producer, "producer")
    evidence_map = _mapping(evidence, "evidence")
    _evidence_state(evidence_map, unresolved_reason_required=True)
    if confidence is None and not limitation.strip():
        raise ValueError("limitation must explain a transition without confidence")
    if status == "confirmed":
        from_value = _nonempty(from_state, "confirmed from_state")
        to_value = _nonempty(to_state, "confirmed to_state")
        if from_value == to_value:
            raise ValueError("confirmed transition states must differ")
        if evidence_map.get("resolved") is not True:
            raise ValueError("confirmed transition requires resolved evidence")
        if producer_map.get("kind") not in {"deterministic", "human"}:
            raise ValueError(
                "confirmed transition requires a deterministic or human producer"
            )
    else:
        for label, value in (("from_state", from_state), ("to_state", to_state)):
            if value is not None:
                _nonempty(value, f"indeterminate {label}")
        if (
            isinstance(from_state, str)
            and isinstance(to_state, str)
            and from_state.strip() == to_state.strip()
        ):
            raise ValueError("transition states must differ when both are recorded")
        if not limitation.strip():
            raise ValueError("indeterminate transition requires a limitation")
    return {
        "confidence": confidence,
        "limitation": limitation,
        "producer": producer_map,
        "evidence": evidence_map,
        "status": status,
        "from_state": from_state,
        "to_state": to_state,
        "start_frame": start_frame,
        "end_frame": end_frame,
        "start_seconds": start_seconds,
        "end_seconds": end_seconds,
    }


def build_object_state_record(
    object_id: str,
    category: str,
    transitions: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Build an object state record containing at least one transition."""
    if category not in OBJECT_CATEGORIES:
        raise ValueError(f"object category must be one of {OBJECT_CATEGORIES}")
    identifier = _nonempty(object_id, "object_id")
    items = list(transitions)
    if not items:
        raise ValueError("object state record requires at least one transition")
    return {
        "object_id": identifier,
        "category": category,
        "transitions": [_mapping(item, "transition") for item in items],
    }


def build_target_frame(
    *,
    object_id: str,
    kind: str,
    status: str,
    frame: int | None,
    producer: Any,
    evidence: Any,
    confidence: float | None = None,
    limitation: str = "",
) -> dict[str, Any]:
    """Build a first-target or final-result target-frame annotation."""
    identifier = _nonempty(object_id, "object_id")
    if kind not in TARGET_FRAME_KINDS:
        raise ValueError(f"target frame kind must be one of {TARGET_FRAME_KINDS}")
    if status not in TARGET_FRAME_STATUSES:
        raise ValueError(
            f"target frame status must be one of {TARGET_FRAME_STATUSES}"
        )
    producer_map = _mapping(producer, "producer")
    evidence_map = _mapping(evidence, "evidence")
    _evidence_state(evidence_map, unresolved_reason_required=True)
    if confidence is None and status == "recorded" and not limitation.strip():
        raise ValueError("limitation must explain a target frame without confidence")
    if status == "recorded":
        if isinstance(frame, bool) or not isinstance(frame, int) or frame < 0:
            raise ValueError("recorded target frame requires a non-negative frame")
        if evidence_map.get("resolved") is not True:
            raise ValueError("recorded target frame requires resolved evidence")
    else:
        if frame is not None:
            raise ValueError("unavailable target frame must not carry a frame")
        if not limitation.strip():
            raise ValueError("unavailable target frame requires a limitation")
    return {
        "confidence": confidence,
        "limitation": limitation,
        "producer": producer_map,
        "evidence": evidence_map,
        "object_id": identifier,
        "kind": kind,
        "status": status,
        "frame": frame,
    }


def build_multimodal_evidence(
    *,
    evidence_id: str,
    modality: str,
    sensor_id: str,
    reference_kind: str,
    evidence: Any,
    signal_path: str | None = None,
) -> dict[str, Any]:
    """Build a multimodal evidence reference bound to a sensor and artifact."""
    identifier = _nonempty(evidence_id, "evidence_id")
    if modality not in MULTIMODAL_MODALITIES:
        raise ValueError(f"modality must be one of {MULTIMODAL_MODALITIES}")
    sensor = _nonempty(sensor_id, "sensor_id")
    if reference_kind not in MULTIMODAL_REFERENCE_KINDS:
        raise ValueError(
            f"reference_kind must be one of {MULTIMODAL_REFERENCE_KINDS}"
        )
    evidence_map = _mapping(evidence, "evidence")
    _evidence_state(evidence_map, unresolved_reason_required=True)
    if evidence_map.get("resolved") is not True:
        raise ValueError("multimodal evidence must be resolved")
    artifact_ref = evidence_map.get("artifact_ref")
    if not isinstance(artifact_ref, str) or not artifact_ref.strip():
        raise ValueError("multimodal evidence requires an artifact_ref")
    if reference_kind == "signal_segment":
        path = _nonempty(signal_path, "signal_path for a signal segment")
    else:
        if signal_path is not None:
            raise ValueError(
                "signal_path must be null unless reference_kind is signal_segment"
            )
        path = None
    start_frame = evidence_map.get("start_frame")
    end_frame = evidence_map.get("end_frame")
    if (start_frame is None) != (end_frame is None):
        raise ValueError("start_frame and end_frame must be provided together")
    start_seconds = evidence_map.get("start_seconds")
    end_seconds = evidence_map.get("end_seconds")
    if (start_seconds is None) != (end_seconds is None):
        raise ValueError("start_seconds and end_seconds must be provided together")
    if reference_kind == "frame":
        frame = evidence_map.get("frame")
        if isinstance(frame, bool) or not isinstance(frame, int) or frame < 0:
            raise ValueError("frame reference requires a non-negative evidence frame")
    elif reference_kind == "time_interval":
        has_frames = start_frame is not None and end_frame is not None
        has_seconds = start_seconds is not None and end_seconds is not None
        if not has_frames and not has_seconds:
            raise ValueError(
                "time_interval reference requires a complete frame or seconds interval"
            )
    return {
        "evidence_id": identifier,
        "modality": modality,
        "sensor_id": sensor,
        "reference_kind": reference_kind,
        "signal_path": path,
        "evidence": evidence_map,
    }
