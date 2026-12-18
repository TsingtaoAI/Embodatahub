"""Stdlib-only structural and cross-field validation for LabelTimeline v1.

The validator never reads datasets, artifact stores, network or configuration.
Callers that need external context pass lookup functions or known ID sets in,
so the same rules can be exercised by Python and TypeScript fixtures.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from typing import Any

_DIGEST = re.compile(r"^[0-9a-f]{64}$")
_KINDS = {"deterministic", "model", "human"}
_SUBGOAL_STATUSES = {"achieved", "partial", "failed", "indeterminate"}
_MISTAKE_TYPES = {
    "drop",
    "slip",
    "missed_grasp",
    "ineffective_attempt",
    "repeated_attempt",
    "collision",
    "indeterminate",
}
_VERDICTS = {"match", "partial_match", "mismatch", "indeterminate"}
_OUTCOMES = {"success", "partial", "failure", "indeterminate"}
_OBJECT_CATEGORIES = {"grasp_target", "placement_location", "operated_object"}
_TRANSITION_STATUSES = {"confirmed", "indeterminate"}
_TARGET_FRAME_KINDS = {"first_target", "final_result"}
_TARGET_FRAME_STATUSES = {"recorded", "unavailable"}
_MULTIMODAL_MODALITIES = {"depth", "tactile", "force_torque"}
_MULTIMODAL_REFERENCE_KINDS = {"frame", "time_interval", "signal_segment"}

TimelineDocument = Mapping[str, Any]
ArtifactCheck = Callable[[str], bool]


@dataclass(frozen=True)
class ValidationResult:
    valid: bool
    errors: tuple[str, ...] = ()

    @property
    def first_error(self) -> str:
        return self.errors[0] if self.errors else ""


def _as_mapping(value: Any, path: str, errors: list[str]) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        errors.append(f"{path} must be an object")
        return {}
    return dict(value)


def _require_keys(value: Mapping[str, Any], keys: Collection[str], path: str, errors: list[str]) -> None:
    for key in keys:
        if key not in value:
            errors.append(f"{path}.{key} is required")


def _check_string(value: Any, path: str, errors: list[str], *, allow_empty: bool = False) -> None:
    if not isinstance(value, str):
        errors.append(f"{path} must be a string")
    elif not allow_empty and not value.strip():
        errors.append(f"{path} must not be empty")


def _check_number(value: Any, path: str, errors: list[str]) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        errors.append(f"{path} must be a number")
    elif not math.isfinite(float(value)):
        errors.append(f"{path} must be finite")


def _check_integer(value: Any, path: str, errors: list[str]) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        errors.append(f"{path} must be an integer")


def _check_confidence(value: Any, path: str, errors: list[str]) -> None:
    if value is None:
        return
    _check_number(value, path, errors)
    if (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and not 0 <= float(value) <= 1
    ):
        errors.append(f"{path} must be between 0 and 1")


def _check_producer(raw: Any, path: str, errors: list[str]) -> None:
    producer = _as_mapping(raw, path, errors)
    _require_keys(
        producer,
        ("name", "kind", "inputs", "output", "confidence_semantics", "provenance"),
        path,
        errors,
    )
    _check_string(producer.get("name"), f"{path}.name", errors)
    kind = producer.get("kind")
    if kind not in _KINDS:
        errors.append(f"{path}.kind must be one of {sorted(_KINDS)}")
    inputs = producer.get("inputs")
    if not isinstance(inputs, list) or not inputs:
        errors.append(f"{path}.inputs must be a non-empty array")
    else:
        for index, item in enumerate(inputs):
            _check_string(item, f"{path}.inputs[{index}]", errors)
    _check_string(producer.get("output"), f"{path}.output", errors)
    _check_string(producer.get("confidence_semantics"), f"{path}.confidence_semantics", errors)

    provenance = _as_mapping(producer.get("provenance"), f"{path}.provenance", errors)
    _require_keys(
        provenance,
        ("source", "model", "model_version", "prompt_version", "taxonomy_version"),
        f"{path}.provenance",
        errors,
    )
    _check_string(provenance.get("source"), f"{path}.provenance.source", errors)
    _check_string(provenance.get("taxonomy_version"), f"{path}.provenance.taxonomy_version", errors)
    version_keys = ("model", "model_version", "prompt_version")
    if kind == "model":
        for key in version_keys:
            _check_string(provenance.get(key), f"{path}.provenance.{key}", errors)
    elif kind in {"deterministic", "human"}:
        for key in version_keys:
            if provenance.get(key) is not None:
                errors.append(f"{path}.provenance.{key} must be null for a {kind} producer")


def _check_evidence(
    raw: Any,
    path: str,
    errors: list[str],
    *,
    artifact_exists: ArtifactCheck | None,
    frame_count: int | None,
) -> None:
    evidence = _as_mapping(raw, path, errors)
    _require_keys(
        evidence,
        (
            "frame",
            "start_frame",
            "end_frame",
            "start_seconds",
            "end_seconds",
            "artifact_ref",
            "resolved",
            "unresolved_references",
        ),
        path,
        errors,
    )
    frames = []
    for key in ("frame", "start_frame", "end_frame"):
        value = evidence.get(key)
        if value is not None:
            _check_integer(value, f"{path}.{key}", errors)
            if isinstance(value, int) and value < 0:
                errors.append(f"{path}.{key} must be non-negative")
            frames.append(value)
    if frame_count is not None:
        for value in frames:
            if isinstance(value, int) and value >= frame_count:
                errors.append(f"{path} frame {value} is outside the episode's {frame_count} frames")
    seconds = []
    for key in ("start_seconds", "end_seconds"):
        value = evidence.get(key)
        if value is not None:
            _check_number(value, f"{path}.{key}", errors)
            if isinstance(value, (int, float)) and value < 0:
                errors.append(f"{path}.{key} must be non-negative")
            seconds.append(value)
    start_frame = evidence.get("start_frame")
    end_frame = evidence.get("end_frame")
    if isinstance(start_frame, int) and isinstance(end_frame, int) and start_frame > end_frame:
        errors.append(f"{path}.start_frame must not exceed end_frame")
    start_seconds = evidence.get("start_seconds")
    end_seconds = evidence.get("end_seconds")
    if (
        isinstance(start_seconds, (int, float))
        and isinstance(end_seconds, (int, float))
        and start_seconds > end_seconds
    ):
        errors.append(f"{path}.start_seconds must not exceed end_seconds")
    artifact_ref = evidence.get("artifact_ref")
    if artifact_ref is not None:
        _check_string(artifact_ref, f"{path}.artifact_ref", errors)
        if artifact_exists is not None and isinstance(artifact_ref, str) and not artifact_exists(artifact_ref):
            errors.append(f"{path}.artifact_ref does not resolve: {artifact_ref}")
    if not isinstance(evidence.get("resolved"), bool):
        errors.append(f"{path}.resolved must be a boolean")
    references = evidence.get("unresolved_references")
    if not isinstance(references, list):
        errors.append(f"{path}.unresolved_references must be an array")
    else:
        for index, item in enumerate(references):
            _check_string(item, f"{path}.unresolved_references[{index}]", errors)
        if evidence.get("resolved") is False and not references:
            errors.append(f"{path}.unresolved_references must explain an unresolved reference")


def _check_interval(item: Mapping[str, Any], path: str, errors: list[str]) -> None:
    for key in ("start_frame", "end_frame"):
        value = item.get(key)
        _check_integer(value, f"{path}.{key}", errors)
        if isinstance(value, int) and value < 0:
            errors.append(f"{path}.{key} must be non-negative")
    for key in ("start_seconds", "end_seconds"):
        value = item.get(key)
        _check_number(value, f"{path}.{key}", errors)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value < 0:
            errors.append(f"{path}.{key} must be non-negative")
    start_frame = item.get("start_frame")
    end_frame = item.get("end_frame")
    if isinstance(start_frame, int) and isinstance(end_frame, int) and start_frame > end_frame:
        errors.append(f"{path}.start_frame must not exceed end_frame")
    start_seconds = item.get("start_seconds")
    end_seconds = item.get("end_seconds")
    if (
        isinstance(start_seconds, (int, float))
        and isinstance(end_seconds, (int, float))
        and start_seconds > end_seconds
    ):
        errors.append(f"{path}.start_seconds must not exceed end_seconds")


def _check_annotation(
    raw: Any,
    path: str,
    errors: list[str],
    *,
    artifact_exists: ArtifactCheck | None,
    frame_count: int | None,
) -> dict[str, Any]:
    item = _as_mapping(raw, path, errors)
    _require_keys(item, ("confidence", "limitation", "producer", "evidence"), path, errors)
    _check_confidence(item.get("confidence"), f"{path}.confidence", errors)
    limitation = item.get("limitation")
    if not isinstance(limitation, str):
        errors.append(f"{path}.limitation must be a string")
    elif item.get("confidence") is None and not limitation.strip():
        errors.append(f"{path}.limitation must explain why confidence is null")
    _check_producer(item.get("producer"), f"{path}.producer", errors)
    _check_evidence(
        item.get("evidence"),
        f"{path}.evidence",
        errors,
        artifact_exists=artifact_exists,
        frame_count=frame_count,
    )
    return item


def _check_stages(raw: Any, errors: list[str], **context: Any) -> None:
    if not isinstance(raw, list):
        errors.append("timeline.stages must be an array")
        return
    previous_seconds_end: float | None = None
    previous_frame_end: int | None = None
    for index, raw_stage in enumerate(raw):
        path = f"timeline.stages[{index}]"
        stage = _check_annotation(raw_stage, path, errors, **context)
        _check_string(stage.get("name"), f"{path}.name", errors)
        _check_interval(stage, path, errors)
        start_seconds = stage.get("start_seconds")
        end_seconds = stage.get("end_seconds")
        start_frame = stage.get("start_frame")
        end_frame = stage.get("end_frame")
        if (
            previous_seconds_end is not None
            and isinstance(start_seconds, (int, float))
            and start_seconds < previous_seconds_end
        ):
            errors.append(f"{path} overlaps the previous stage or is out of order in seconds")
        if (
            previous_frame_end is not None
            and isinstance(start_frame, int)
            and start_frame < previous_frame_end
        ):
            errors.append(f"{path} overlaps the previous stage or is out of order in frames")
        if isinstance(end_seconds, (int, float)):
            previous_seconds_end = end_seconds
        if isinstance(end_frame, int):
            previous_frame_end = end_frame


def _check_subgoals(raw: Any, errors: list[str], **context: Any) -> None:
    if not isinstance(raw, list):
        errors.append("timeline.subgoals must be an array")
        return
    for index, raw_subgoal in enumerate(raw):
        path = f"timeline.subgoals[{index}]"
        subgoal = _check_annotation(raw_subgoal, path, errors, **context)
        _check_string(subgoal.get("name"), f"{path}.name", errors)
        if subgoal.get("status") not in _SUBGOAL_STATUSES:
            errors.append(f"{path}.status is not a supported subgoal status")
        _check_interval(subgoal, path, errors)


def _check_mistakes(raw: Any, errors: list[str], **context: Any) -> None:
    if not isinstance(raw, list):
        errors.append("timeline.mistakes must be an array")
        return
    for index, raw_mistake in enumerate(raw):
        path = f"timeline.mistakes[{index}]"
        mistake = _check_annotation(raw_mistake, path, errors, **context)
        if mistake.get("type") not in _MISTAKE_TYPES:
            errors.append(f"{path}.type is not a supported mistake type")
        _check_interval(mistake, path, errors)
        recovery = mistake.get("recovery")
        if recovery is None:
            continue
        recovery_path = f"{path}.recovery"
        recovery_item = _as_mapping(recovery, recovery_path, errors)
        _require_keys(
            recovery_item,
            ("start_frame", "end_frame", "start_seconds", "end_seconds", "evidence"),
            recovery_path,
            errors,
        )
        _check_interval(recovery_item, recovery_path, errors)
        _check_evidence(
            recovery_item.get("evidence"),
            f"{recovery_path}.evidence",
            errors,
            artifact_exists=context.get("artifact_exists"),
            frame_count=context.get("frame_count"),
        )


def _check_instruction_verifications(raw: Any, errors: list[str], **context: Any) -> None:
    if not isinstance(raw, list):
        errors.append("timeline.instruction_verifications must be an array")
        return
    for index, raw_item in enumerate(raw):
        path = f"timeline.instruction_verifications[{index}]"
        item = _check_annotation(raw_item, path, errors, **context)
        _check_string(item.get("reference"), f"{path}.reference", errors)
        if item.get("verdict") not in _VERDICTS:
            errors.append(f"{path}.verdict is not a supported instruction verdict")
        if not isinstance(item.get("reason"), str):
            errors.append(f"{path}.reason must be a string")
        for key in ("declared_language", "declared_task_type"):
            value = item.get(key)
            if value is not None and not isinstance(value, str):
                errors.append(f"{path}.{key} must be a string or null")


_DICTIONARY_STATUSES = {"resolved", "missing_declaration", "unavailable"}


def _check_field_dictionary(raw: Any, path: str, errors: list[str]) -> None:
    basis = _as_mapping(raw, path, errors)
    _require_keys(
        basis,
        (
            "dictionary_id",
            "dictionary_version",
            "dictionary_digest",
            "status",
            "limitation",
            "declarations",
        ),
        path,
        errors,
    )
    identity = (
        basis.get("dictionary_id"),
        basis.get("dictionary_version"),
        basis.get("dictionary_digest"),
    )
    if any(value is not None for value in identity) and any(
        value is None for value in identity
    ):
        errors.append(
            f"{path} dictionary_id, dictionary_version and dictionary_digest "
            "must be provided together"
        )
    for key, value in zip(
        ("dictionary_id", "dictionary_version", "dictionary_digest"),
        identity,
    ):
        if value is not None:
            _check_string(value, f"{path}.{key}", errors)
    digest = basis.get("dictionary_digest")
    if (
        isinstance(digest, str)
        and digest.strip()
        and not _DIGEST.fullmatch(digest)
    ):
        errors.append(f"{path}.dictionary_digest must be a 64 character sha256 digest")
    status = basis.get("status")
    if status not in _DICTIONARY_STATUSES:
        errors.append(f"{path}.status must be one of {sorted(_DICTIONARY_STATUSES)}")
    limitation = basis.get("limitation")
    if not isinstance(limitation, str):
        errors.append(f"{path}.limitation must be a string")
    elif status != "resolved" and not limitation.strip():
        errors.append(f"{path}.limitation must explain a non-resolved dictionary")
    if status != "unavailable" and any(value is None for value in identity):
        errors.append(f"{path} status {status!r} requires a complete dictionary reference")
    declarations = basis.get("declarations")
    if not isinstance(declarations, list):
        errors.append(f"{path}.declarations must be an array")
        return
    if status == "unavailable" and declarations:
        errors.append(f"{path}.declarations must be empty when the dictionary is unavailable")
    if status == "resolved" and not declarations:
        errors.append(f"{path}.declarations must not be empty for a resolved dictionary")
    seen: set[str] = set()
    for index, raw_declaration in enumerate(declarations):
        declaration_path = f"{path}.declarations[{index}]"
        declaration = _as_mapping(raw_declaration, declaration_path, errors)
        _require_keys(
            declaration,
            ("path", "unit", "axis", "sampling_rate_hz", "action_target"),
            declaration_path,
            errors,
        )
        _check_string(declaration.get("path"), f"{declaration_path}.path", errors)
        _check_string(declaration.get("unit"), f"{declaration_path}.unit", errors)
        _check_string(declaration.get("axis"), f"{declaration_path}.axis", errors)
        rate = declaration.get("sampling_rate_hz")
        _check_number(rate, f"{declaration_path}.sampling_rate_hz", errors)
        if (
            isinstance(rate, (int, float))
            and not isinstance(rate, bool)
            and rate <= 0
        ):
            errors.append(
                f"{declaration_path}.sampling_rate_hz must be greater than zero"
            )
        if not isinstance(declaration.get("action_target"), bool):
            errors.append(f"{declaration_path}.action_target must be a boolean")
        name = declaration.get("path")
        if isinstance(name, str) and name.strip():
            if name in seen:
                errors.append(f"{declaration_path}.path duplicates {name!r}")
            seen.add(name)



def _check_object_states(raw: Any, errors: list[str], **context: Any) -> None:
    if not isinstance(raw, list):
        errors.append("timeline.object_states must be an array")
        return
    seen_objects: set[str] = set()
    for index, raw_record in enumerate(raw):
        path = f"timeline.object_states[{index}]"
        record = _as_mapping(raw_record, path, errors)
        _require_keys(record, ("object_id", "category", "transitions"), path, errors)
        object_id = record.get("object_id")
        _check_string(object_id, f"{path}.object_id", errors)
        if isinstance(object_id, str) and object_id.strip():
            normalized = object_id.strip()
            if normalized in seen_objects:
                errors.append(f"{path}.object_id duplicates {normalized!r}")
            seen_objects.add(normalized)
        if record.get("category") not in _OBJECT_CATEGORIES:
            errors.append(
                f"{path}.category must be one of {sorted(_OBJECT_CATEGORIES)}"
            )
        transitions = record.get("transitions")
        if not isinstance(transitions, list) or not transitions:
            errors.append(f"{path}.transitions must be a non-empty array")
            continue
        for transition_index, raw_transition in enumerate(transitions):
            transition_path = f"{path}.transitions[{transition_index}]"
            transition = _check_annotation(
                raw_transition, transition_path, errors, **context
            )
            _require_keys(
                transition,
                (
                    "from_state",
                    "to_state",
                    "status",
                    "start_frame",
                    "end_frame",
                    "start_seconds",
                    "end_seconds",
                ),
                transition_path,
                errors,
            )
            _check_interval(transition, transition_path, errors)
            status = transition.get("status")
            if status not in _TRANSITION_STATUSES:
                errors.append(
                    f"{transition_path}.status must be one of "
                    f"{sorted(_TRANSITION_STATUSES)}"
                )
            from_state = transition.get("from_state")
            to_state = transition.get("to_state")
            if status == "confirmed":
                for key, value in (("from_state", from_state), ("to_state", to_state)):
                    if not isinstance(value, str) or not value.strip():
                        errors.append(
                            f"{transition_path}.{key} must be a non-empty string "
                            "for a confirmed transition"
                        )
                if (
                    isinstance(from_state, str)
                    and isinstance(to_state, str)
                    and from_state.strip()
                    and from_state.strip() == to_state.strip()
                ):
                    errors.append(
                        f"{transition_path} from_state and to_state must differ"
                    )
                evidence = transition.get("evidence")
                if (
                    not isinstance(evidence, Mapping)
                    or evidence.get("resolved") is not True
                ):
                    errors.append(
                        f"{transition_path}.evidence.resolved must be true "
                        "for a confirmed transition"
                    )
                producer = transition.get("producer")
                if (
                    not isinstance(producer, Mapping)
                    or producer.get("kind") not in {"deterministic", "human"}
                ):
                    errors.append(
                        f"{transition_path}.producer.kind must be deterministic "
                        "or human for a confirmed transition"
                    )
            elif status == "indeterminate":
                for key, value in (("from_state", from_state), ("to_state", to_state)):
                    if value is not None:
                        _check_string(value, f"{transition_path}.{key}", errors)
                if (
                    isinstance(from_state, str)
                    and isinstance(to_state, str)
                    and from_state.strip()
                    and from_state.strip() == to_state.strip()
                ):
                    errors.append(
                        f"{transition_path} states must differ when both are recorded"
                    )
                limitation = transition.get("limitation")
                if not isinstance(limitation, str) or not limitation.strip():
                    errors.append(
                        f"{transition_path}.limitation must explain why the "
                        "transition is indeterminate"
                    )


def _check_target_frames(raw: Any, errors: list[str], **context: Any) -> None:
    if not isinstance(raw, list):
        errors.append("timeline.target_frames must be an array")
        return
    seen_frames: set[tuple[str, str]] = set()
    frame_count = context.get("frame_count")
    for index, raw_item in enumerate(raw):
        path = f"timeline.target_frames[{index}]"
        item = _check_annotation(raw_item, path, errors, **context)
        _require_keys(item, ("object_id", "kind", "status", "frame"), path, errors)
        object_id = item.get("object_id")
        _check_string(object_id, f"{path}.object_id", errors)
        kind = item.get("kind")
        if kind not in _TARGET_FRAME_KINDS:
            errors.append(f"{path}.kind must be one of {sorted(_TARGET_FRAME_KINDS)}")
        status = item.get("status")
        if status not in _TARGET_FRAME_STATUSES:
            errors.append(
                f"{path}.status must be one of {sorted(_TARGET_FRAME_STATUSES)}"
            )
        if isinstance(object_id, str) and object_id.strip() and isinstance(kind, str):
            pair = (object_id.strip(), kind)
            if pair in seen_frames:
                errors.append(
                    f"{path} duplicates target frame kind {kind!r} for object "
                    f"{object_id.strip()!r}"
                )
            seen_frames.add(pair)
        frame = item.get("frame")
        if frame is not None:
            _check_integer(frame, f"{path}.frame", errors)
            if isinstance(frame, int) and not isinstance(frame, bool):
                if frame < 0:
                    errors.append(f"{path}.frame must be non-negative")
                elif frame_count is not None and frame >= frame_count:
                    errors.append(
                        f"{path}.frame {frame} is outside the episode's "
                        f"{frame_count} frames"
                    )
        evidence = item.get("evidence")
        if status == "recorded":
            if not isinstance(frame, int) or isinstance(frame, bool):
                errors.append(
                    f"{path}.frame must be an integer when status is recorded"
                )
            if (
                not isinstance(evidence, Mapping)
                or evidence.get("resolved") is not True
            ):
                errors.append(
                    f"{path}.evidence.resolved must be true when status is recorded"
                )
        elif status == "unavailable":
            if frame is not None:
                errors.append(
                    f"{path}.frame must be null when status is unavailable"
                )
            limitation = item.get("limitation")
            if not isinstance(limitation, str) or not limitation.strip():
                errors.append(
                    f"{path}.limitation must explain why the target frame is unavailable"
                )


def _check_multimodal_evidence(raw: Any, errors: list[str], **context: Any) -> None:
    if not isinstance(raw, list):
        errors.append("timeline.multimodal_evidence must be an array")
        return
    seen_ids: set[str] = set()
    for index, raw_item in enumerate(raw):
        path = f"timeline.multimodal_evidence[{index}]"
        item = _as_mapping(raw_item, path, errors)
        _require_keys(
            item,
            (
                "evidence_id",
                "modality",
                "sensor_id",
                "reference_kind",
                "signal_path",
                "evidence",
            ),
            path,
            errors,
        )
        evidence_id = item.get("evidence_id")
        _check_string(evidence_id, f"{path}.evidence_id", errors)
        if isinstance(evidence_id, str) and evidence_id.strip():
            normalized_id = evidence_id.strip()
            if normalized_id in seen_ids:
                errors.append(f"{path}.evidence_id duplicates {normalized_id!r}")
            seen_ids.add(normalized_id)
        if item.get("modality") not in _MULTIMODAL_MODALITIES:
            errors.append(
                f"{path}.modality must be one of {sorted(_MULTIMODAL_MODALITIES)}"
            )
        _check_string(item.get("sensor_id"), f"{path}.sensor_id", errors)
        reference_kind = item.get("reference_kind")
        if reference_kind not in _MULTIMODAL_REFERENCE_KINDS:
            errors.append(
                f"{path}.reference_kind must be one of "
                f"{sorted(_MULTIMODAL_REFERENCE_KINDS)}"
            )
        signal_path = item.get("signal_path")
        if reference_kind == "signal_segment":
            _check_string(signal_path, f"{path}.signal_path", errors)
        elif signal_path is not None:
            errors.append(
                f"{path}.signal_path must be null unless reference_kind is "
                "signal_segment"
            )
        evidence_path = f"{path}.evidence"
        _check_evidence(
            item.get("evidence"),
            evidence_path,
            errors,
            artifact_exists=context.get("artifact_exists"),
            frame_count=context.get("frame_count"),
        )
        evidence = item.get("evidence")
        if not isinstance(evidence, Mapping):
            continue
        if evidence.get("resolved") is not True:
            errors.append(
                f"{evidence_path}.resolved must be true for multimodal evidence"
            )
        artifact_ref = evidence.get("artifact_ref")
        if not isinstance(artifact_ref, str) or not artifact_ref.strip():
            errors.append(
                f"{evidence_path}.artifact_ref is required for multimodal evidence"
            )
        start_frame = evidence.get("start_frame")
        end_frame = evidence.get("end_frame")
        if (start_frame is None) != (end_frame is None):
            errors.append(
                f"{evidence_path}.start_frame and end_frame must be provided together"
            )
        start_seconds = evidence.get("start_seconds")
        end_seconds = evidence.get("end_seconds")
        if (start_seconds is None) != (end_seconds is None):
            errors.append(
                f"{evidence_path}.start_seconds and end_seconds must be provided together"
            )
        if reference_kind == "frame":
            frame = evidence.get("frame")
            if not isinstance(frame, int) or isinstance(frame, bool):
                errors.append(
                    f"{evidence_path}.frame must be an integer for a frame reference"
                )
        elif reference_kind == "time_interval":
            has_frames = start_frame is not None and end_frame is not None
            has_seconds = start_seconds is not None and end_seconds is not None
            if not has_frames and not has_seconds:
                errors.append(
                    f"{evidence_path} must provide a complete frame or seconds "
                    "interval for a time_interval reference"
                )


def _check_timeline(
    document: Mapping[str, Any],
    errors: list[str],
    *,
    known_event_ids: Collection[str] | None,
    artifact_exists: ArtifactCheck | None,
    frame_count: int | None,
) -> None:
    _require_keys(
        document,
        (
            "view",
            "episode_id",
            "label_version",
            "artifact_ref",
            "producer_identity",
            "canonical_inputs",
            "stages",
            "subgoals",
            "mistakes",
            "outcome",
            "execution_score",
            "linked_event_ids",
            "instruction_verifications",
        ),
        "timeline",
        errors,
    )
    _check_string(document.get("episode_id"), "timeline.episode_id", errors)
    version = document.get("label_version")
    if not isinstance(version, str) or not _DIGEST.fullmatch(version):
        errors.append("timeline.label_version must be a 64 character sha256 digest")
    _check_string(document.get("artifact_ref"), "timeline.artifact_ref", errors)
    _check_string(document.get("producer_identity"), "timeline.producer_identity", errors)
    canonical = document.get("canonical_inputs")
    if not isinstance(canonical, list):
        errors.append("timeline.canonical_inputs must be an array")
    else:
        for index, item in enumerate(canonical):
            _check_string(item, f"timeline.canonical_inputs[{index}]", errors)
    if "field_dictionary" in document:
        _check_field_dictionary(
            document.get("field_dictionary"),
            "timeline.field_dictionary",
            errors,
        )

    context: dict[str, Any] = {"artifact_exists": artifact_exists, "frame_count": frame_count}
    if "object_states" in document:
        _check_object_states(document.get("object_states"), errors, **context)
    if "target_frames" in document:
        _check_target_frames(document.get("target_frames"), errors, **context)
    if "multimodal_evidence" in document:
        _check_multimodal_evidence(document.get("multimodal_evidence"), errors, **context)
    _check_stages(document.get("stages"), errors, **context)
    _check_subgoals(document.get("subgoals"), errors, **context)
    _check_mistakes(document.get("mistakes"), errors, **context)
    _check_instruction_verifications(document.get("instruction_verifications"), errors, **context)

    outcome = _check_annotation(
        document.get("outcome"),
        "timeline.outcome",
        errors,
        artifact_exists=artifact_exists,
        frame_count=frame_count,
    )
    if outcome.get("status") not in _OUTCOMES:
        errors.append("timeline.outcome.status is not a supported outcome status")
    progress = outcome.get("progress")
    _check_number(progress, "timeline.outcome.progress", errors)
    if isinstance(progress, (int, float)) and not 0 <= float(progress) <= 1:
        errors.append("timeline.outcome.progress must be between 0 and 1")

    score = _as_mapping(document.get("execution_score"), "timeline.execution_score", errors)
    _require_keys(score, ("value", "producer_name", "limitation"), "timeline.execution_score", errors)
    value = score.get("value")
    producer_name = score.get("producer_name")
    limitation = score.get("limitation")
    if value is None:
        if producer_name is not None:
            errors.append("timeline.execution_score.producer_name must be null when value is null")
        if not isinstance(limitation, str) or not limitation.strip():
            errors.append("timeline.execution_score.limitation must explain a missing score")
    else:
        _check_number(value, "timeline.execution_score.value", errors)
        _check_string(producer_name, "timeline.execution_score.producer_name", errors)

    event_ids = document.get("linked_event_ids")
    if not isinstance(event_ids, list):
        errors.append("timeline.linked_event_ids must be an array")
    else:
        seen: set[str] = set()
        for index, event_id in enumerate(event_ids):
            _check_string(event_id, f"timeline.linked_event_ids[{index}]", errors)
            if isinstance(event_id, str):
                if event_id in seen:
                    errors.append(f"timeline.linked_event_ids[{index}] is duplicated")
                seen.add(event_id)
                if known_event_ids is not None and event_id not in known_event_ids:
                    errors.append(f"timeline.linked_event_ids[{index}] does not resolve: {event_id}")


def _check_legacy(document: Mapping[str, Any], errors: list[str]) -> None:
    _require_keys(document, ("view", "episode_id", "subtasks", "missing_v1_fields"), "legacy", errors)
    _check_string(document.get("episode_id"), "legacy.episode_id", errors)
    subtasks = document.get("subtasks")
    if not isinstance(subtasks, list):
        errors.append("legacy.subtasks must be an array")
    else:
        for index, raw in enumerate(subtasks):
            path = f"legacy.subtasks[{index}]"
            item = _as_mapping(raw, path, errors)
            _require_keys(
                item,
                ("start_frame", "end_frame", "start_seconds", "end_seconds", "prompt"),
                path,
                errors,
            )
            _check_interval(item, path, errors)
            if not isinstance(item.get("prompt"), str):
                errors.append(f"{path}.prompt must be a string")
    missing = document.get("missing_v1_fields")
    if not isinstance(missing, list):
        errors.append("legacy.missing_v1_fields must be an array")
    else:
        for index, field_name in enumerate(missing):
            _check_string(field_name, f"legacy.missing_v1_fields[{index}]", errors)
        if isinstance(subtasks, list) and subtasks and not missing:
            errors.append("legacy.missing_v1_fields must list the fields absent from v1")


def validate_document(
    document: Any,
    *,
    known_event_ids: Collection[str] | None = None,
    artifact_exists: ArtifactCheck | None = None,
    frame_count: int | None = None,
) -> ValidationResult:
    """Validate a raw timeline or legacy view document, returning all field errors."""
    errors: list[str] = []
    value = _as_mapping(document, "document", errors)
    view = value.get("view")
    if view == "v1":
        _check_timeline(
            value,
            errors,
            known_event_ids=known_event_ids,
            artifact_exists=artifact_exists,
            frame_count=frame_count,
        )
    elif view == "legacy":
        _check_legacy(value, errors)
    else:
        errors.append("document.view must be 'v1' or 'legacy'")
    return ValidationResult(valid=not errors, errors=tuple(errors))
