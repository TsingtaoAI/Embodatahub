"""Long-episode window splitting, annotation stitching and window cost ledger.

Long episodes can be annotated in bounded, contiguous windows and stitched back
into one episode-level annotation set. Stage, subgoal and mistake annotations
keep their identity across windows: fragments sharing the same identity merge
into one record covering the full interval while all per-window evidence
references are retained. Window processing records are immutable once completed
and carry at most one cost entry per window, so retrying a failed window never
duplicates already-billed costs.
"""

from __future__ import annotations

import json
import math
import os
from collections.abc import Callable, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

WindowStatus = Literal["completed", "failed"]
_ANNOTATION_KINDS = ("stages", "subgoals", "mistakes")
_INTERVAL_FRAME_KEYS = ("start_frame", "end_frame")
_INTERVAL_SECOND_KEYS = ("start_seconds", "end_seconds")
_EVIDENCE_FRAME_KEYS = ("frame", "start_frame", "end_frame")
_EVIDENCE_SECOND_KEYS = ("start_seconds", "end_seconds")
_MERGED_SKIP_KEYS = {
    "evidence",
    "evidence_refs",
    "recovery",
    *_INTERVAL_FRAME_KEYS,
    *_INTERVAL_SECOND_KEYS,
}


class WindowPlanError(ValueError):
    """Raised when a long episode cannot be split with the given parameters."""


class WindowStitchingError(ValueError):
    """Raised when window annotation results cannot be stitched safely."""


class WindowProcessingError(ValueError):
    """Raised when a window processing record transition is invalid."""


class WindowRequestError(RuntimeError):
    """Raised when a configured model client cannot complete one window request."""


@dataclass(frozen=True)
class EpisodeWindow:
    episode_id: str
    index: int
    start_frame: int
    end_frame: int
    start_seconds: float
    end_seconds: float

    @property
    def window_id(self) -> str:
        return f"{self.episode_id}:window:{self.index}"

    @property
    def frame_count(self) -> int:
        return self.end_frame - self.start_frame + 1

    def as_dict(self) -> dict[str, Any]:
        return {
            "window_id": self.window_id,
            "episode_id": self.episode_id,
            "index": self.index,
            "start_frame": self.start_frame,
            "end_frame": self.end_frame,
            "start_seconds": self.start_seconds,
            "end_seconds": self.end_seconds,
        }


@dataclass(frozen=True)
class WindowAnnotations:
    window_id: str
    stages: tuple[Mapping[str, Any], ...] = ()
    subgoals: tuple[Mapping[str, Any], ...] = ()
    mistakes: tuple[Mapping[str, Any], ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "window_id": self.window_id,
            "stages": [deepcopy(dict(item)) for item in self.stages],
            "subgoals": [deepcopy(dict(item)) for item in self.subgoals],
            "mistakes": [deepcopy(dict(item)) for item in self.mistakes],
        }


def execute_window_plan(
    windows: Sequence[EpisodeWindow],
    request: Callable[[EpisodeWindow], Mapping[str, Any]] | None,
    *,
    unavailable_reason: str | None = None,
    completed_annotations: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Request every planned window and stitch only a fully successful result set."""
    planned = tuple(windows)
    if not planned:
        raise WindowPlanError("at least one episode window is required")
    if request is None and not unavailable_reason:
        raise WindowPlanError("an unavailable model client requires a reason")

    records: list[dict[str, Any]] = []
    annotations: list[Mapping[str, Any]] = []
    saved_annotations = completed_annotations or {}
    for window in planned:
        coverage = {
            "start_frame": window.start_frame,
            "end_frame": window.end_frame,
            "frame_count": window.frame_count,
        }
        saved = saved_annotations.get(window.window_id)
        if saved is not None:
            saved_result = saved.get("annotation")
            saved_payload_source = saved_result if isinstance(saved_result, Mapping) else saved
            try:
                stitch_window_annotations(
                    window.episode_id, (window,), (saved_payload_source,)
                )
            except WindowStitchingError as error:
                records.append(
                    {
                        "window_id": window.window_id,
                        "status": "failed",
                        "coverage": coverage,
                        "annotation_counts": None,
                        "failure_reason": f"stored window annotation is invalid: {error}",
                    }
                )
                continue
            saved_payload = _result_mapping(saved_payload_source)
            saved_coverage = saved.get("coverage", coverage)
            saved_counts = saved.get("annotation_counts")
            annotations.append(saved_payload)
            records.append(
                {
                    "window_id": window.window_id,
                    "status": "completed",
                    "coverage": saved_coverage,
                    "annotation_counts": saved_counts or {
                        kind: len(saved_payload.get(kind, [])) for kind in _ANNOTATION_KINDS
                    },
                    "failure_reason": None,
                    "annotation": saved_payload,
                    "reused": True,
                }
            )
            continue
        if request is None:
            records.append(
                {
                    "window_id": window.window_id,
                    "status": "unavailable",
                    "coverage": coverage,
                    "annotation_counts": None,
                    "failure_reason": unavailable_reason,
                }
            )
            continue
        try:
            result = request(window)
            stitch_window_annotations(window.episode_id, (window,), (result,))
        except (WindowRequestError, WindowStitchingError) as error:
            records.append(
                {
                    "window_id": window.window_id,
                    "status": "failed",
                    "coverage": coverage,
                    "annotation_counts": None,
                    "failure_reason": str(error),
                }
            )
            continue
        result_payload = _result_mapping(result)
        annotations.append(result_payload)
        records.append(
            {
                "window_id": window.window_id,
                "status": "completed",
                "coverage": coverage,
                "annotation_counts": {
                    kind: len(result_payload.get(kind, [])) for kind in _ANNOTATION_KINDS
                },
                "failure_reason": None,
                "annotation": result_payload,
            }
        )

    failed = any(record["status"] == "failed" for record in records)
    unavailable = any(record["status"] == "unavailable" for record in records)
    if failed or unavailable:
        return {
            "status": "unavailable" if unavailable else "failed",
            "windows": records,
            "stitched": None,
        }
    try:
        stitched = stitch_window_annotations(planned[0].episode_id, planned, annotations)
    except WindowStitchingError as error:
        return {
            "status": "failed",
            "windows": records,
            "stitched": None,
            "failure_reason": str(error),
        }
    return {"status": "completed", "windows": records, "stitched": stitched}


def _positive_finite(value: object, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise WindowPlanError(f"{label} must be a positive finite number")
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise WindowPlanError(f"{label} must be a positive finite number")
    return number


def split_episode_windows(
    episode_id: str,
    *,
    frame_count: int,
    fps: float,
    window_seconds: float,
    overlap_seconds: float = 0.0,
) -> tuple[EpisodeWindow, ...]:
    """Split an episode into bounded windows with optional frame overlap."""
    if not isinstance(episode_id, str) or not episode_id.strip():
        raise WindowPlanError("episode_id must be non-empty text")
    if isinstance(frame_count, bool) or not isinstance(frame_count, int) or frame_count <= 0:
        raise WindowPlanError("frame_count must be a positive integer")
    frame_rate = _positive_finite(fps, "fps")
    max_seconds = _positive_finite(window_seconds, "window_seconds")
    overlap = _positive_finite(overlap_seconds, "overlap_seconds") if overlap_seconds else 0.0
    if overlap < 0:
        raise WindowPlanError("overlap_seconds must be non-negative")
    max_frames = max(1, math.floor(max_seconds * frame_rate + 1e-9))
    overlap_frames = math.floor(overlap * frame_rate + 1e-9)
    if overlap_frames >= max_frames:
        raise WindowPlanError(
            "overlap_seconds must be smaller than window_seconds"
        )
    windows: list[EpisodeWindow] = []
    index = 0
    start = 0
    while start < frame_count:
        end = min(frame_count - 1, start + max_frames - 1)
        windows.append(
            EpisodeWindow(
                episode_id=episode_id.strip(),
                index=index,
                start_frame=start,
                end_frame=end,
                start_seconds=round(start / frame_rate, 9),
                end_seconds=round(end / frame_rate, 9),
            )
        )
        index += 1
        next_start = end - overlap_frames + 1
        if end >= frame_count - 1:
            break
        if next_start <= start:
            raise WindowPlanError("window step must advance")
        start = next_start
    return tuple(windows)


def _is_number(value: object) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(float(value))
    )


def _check_local_bounds(
    container: Mapping[str, Any],
    window: EpisodeWindow,
    *,
    label: str,
) -> None:
    span = window.frame_count
    for key in _INTERVAL_FRAME_KEYS:
        value = container.get(key)
        if isinstance(value, bool) or not isinstance(value, int):
            raise WindowStitchingError(f"{label}.{key} must be an integer")
        if value < 0 or value >= span:
            raise WindowStitchingError(
                f"{label}.{key} {value} is outside window frames 0..{span - 1}"
            )
    start_frame = container["start_frame"]
    end_frame = container["end_frame"]
    if start_frame > end_frame:
        raise WindowStitchingError(f"{label}.start_frame must not exceed end_frame")
    local_duration = window.end_seconds - window.start_seconds
    max_seconds = local_duration + 1e-6
    for key in _INTERVAL_SECOND_KEYS:
        value = container.get(key)
        if not _is_number(value):
            raise WindowStitchingError(f"{label}.{key} must be a finite number")
        if float(value) < 0 or float(value) > max_seconds + 1e-6:
            raise WindowStitchingError(
                f"{label}.{key} {value} is outside the window duration"
            )
    start_seconds = float(container["start_seconds"])
    end_seconds = float(container["end_seconds"])
    if start_seconds > end_seconds:
        raise WindowStitchingError(f"{label}.start_seconds must not exceed end_seconds")


def _shift_interval(container: dict[str, Any], window: EpisodeWindow) -> None:
    for key in _INTERVAL_FRAME_KEYS:
        if key in container and container[key] is not None:
            container[key] = int(container[key]) + window.start_frame
    for key in _INTERVAL_SECOND_KEYS:
        if key in container and container[key] is not None:
            container[key] = round(float(container[key]) + window.start_seconds, 9)


def _shift_evidence(
    evidence: Mapping[str, Any],
    window: EpisodeWindow,
    *,
    label: str,
) -> dict[str, Any]:
    if not isinstance(evidence, Mapping):
        raise WindowStitchingError(f"{label} must be an object")
    shifted = deepcopy(dict(evidence))
    span = window.frame_count
    for key in _EVIDENCE_FRAME_KEYS:
        value = shifted.get(key)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, int):
            raise WindowStitchingError(f"{label}.{key} must be an integer or null")
        if value < 0 or value >= span:
            raise WindowStitchingError(
                f"{label}.{key} {value} is outside window frames 0..{span - 1}"
            )
        shifted[key] = value + window.start_frame
    max_seconds = window.end_seconds - window.start_seconds + 1e-6
    for key in _EVIDENCE_SECOND_KEYS:
        value = shifted.get(key)
        if value is None:
            continue
        if not _is_number(value):
            raise WindowStitchingError(f"{label}.{key} must be a finite number or null")
        if float(value) < 0 or float(value) > max_seconds + 1e-6:
            raise WindowStitchingError(
                f"{label}.{key} {value} is outside the window duration"
            )
        shifted[key] = round(float(value) + window.start_seconds, 9)
    return shifted


def _shift_item(
    item: Mapping[str, Any],
    window: EpisodeWindow,
    *,
    label: str,
) -> dict[str, Any]:
    if not isinstance(item, Mapping):
        raise WindowStitchingError(f"{label} must be an object")
    shifted = deepcopy(dict(item))
    _check_local_bounds(shifted, window, label=label)
    _shift_interval(shifted, window)
    if not isinstance(shifted.get("evidence"), Mapping):
        raise WindowStitchingError(f"{label}.evidence must be an object")
    shifted["evidence"] = _shift_evidence(
        shifted["evidence"], window, label=f"{label}.evidence"
    )
    recovery = shifted.get("recovery")
    if isinstance(recovery, Mapping):
        recovery_copy = deepcopy(dict(recovery))
        _check_local_bounds(recovery_copy, window, label=f"{label}.recovery")
        _shift_interval(recovery_copy, window)
        recovery_copy["evidence"] = _shift_evidence(
            recovery_copy.get("evidence"),
            window,
            label=f"{label}.recovery.evidence",
        )
        shifted["recovery"] = recovery_copy
    return shifted


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _identity(kind: str, item: Mapping[str, Any], *, label: str) -> str:
    annotation_id = item.get("annotation_id")
    if annotation_id is not None:
        if not isinstance(annotation_id, str) or not annotation_id.strip():
            raise WindowStitchingError(f"{label}.annotation_id must be non-empty text")
        return f"{kind}:{annotation_id.strip()}"
    if kind in {"stages", "subgoals"}:
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            raise WindowStitchingError(f"{label} requires a name or annotation_id")
        return f"{kind}:{name.strip()}"
    mistake_type = item.get("type")
    if not isinstance(mistake_type, str) or not mistake_type.strip():
        raise WindowStitchingError(f"{label} requires a type or annotation_id")
    return f"{kind}:{mistake_type.strip()}"


def _merge_evidence_refs(refs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    unique: list[dict[str, Any]] = []
    seen: set[str] = set()
    for ref in refs:
        key = _canonical(ref)
        if key not in seen:
            seen.add(key)
            unique.append(deepcopy(dict(ref)))

    def collect_frame(key: str) -> int | None:
        values = {
            int(ref[key])
            for ref in unique
            if isinstance(ref.get(key), int) and not isinstance(ref.get(key), bool)
        }
        return next(iter(values)) if len(values) == 1 else None

    def span(key: str) -> Any:
        values = [
            ref.get(key)
            for ref in unique
            if ref.get(key) is not None and _is_number(ref.get(key))
        ]
        if not values:
            return None
        return min(values) if key.startswith("start") else max(values)

    artifact_values = {
        ref.get("artifact_ref")
        for ref in unique
        if isinstance(ref.get("artifact_ref"), str) and ref.get("artifact_ref").strip()
    }
    unresolved: list[str] = []
    for ref in unique:
        for item in ref.get("unresolved_references") or []:
            if isinstance(item, str) and item not in unresolved:
                unresolved.append(item)
    return {
        "frame": collect_frame("frame"),
        "start_frame": span("start_frame"),
        "end_frame": span("end_frame"),
        "start_seconds": span("start_seconds"),
        "end_seconds": span("end_seconds"),
        "artifact_ref": next(iter(artifact_values)) if len(artifact_values) == 1 else None,
        "resolved": all(ref.get("resolved") is True for ref in unique),
        "unresolved_references": unresolved,
    }


def _merge_recovery(fragments: Sequence[Mapping[str, Any] | None]) -> dict[str, Any] | None:
    present = [fragment for fragment in fragments if fragment is not None]
    if not present:
        return None
    if len(present) != len(fragments):
        raise WindowStitchingError(
            "cross-window recovery fragments must either all be present or absent"
        )
    first = deepcopy(dict(present[0]))
    for fragment in present[1:]:
        for key in set(first) | set(fragment):
            if key in {
                "evidence",
                "evidence_refs",
                "recovery",
                *_INTERVAL_FRAME_KEYS,
                *_INTERVAL_SECOND_KEYS,
            }:
                continue
            if first.get(key) != fragment.get(key):
                raise WindowStitchingError(
                    f"conflicting recovery field {key!r} across windows"
                )
    for key in _INTERVAL_FRAME_KEYS:
        values = [int(fragment[key]) for fragment in present if key in fragment]
        if values:
            first[key] = min(values) if key == "start_frame" else max(values)
    for key in _INTERVAL_SECOND_KEYS:
        values = [float(fragment[key]) for fragment in present if key in fragment]
        if values:
            first[key] = min(values) if key == "start_seconds" else max(values)
    evidence_refs = [deepcopy(dict(fragment["evidence"])) for fragment in present]
    first["evidence"] = _merge_evidence_refs(evidence_refs)
    first["evidence_refs"] = evidence_refs
    return first


def _merge_fragments(
    kind: str,
    identity: str,
    fragments: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    first = deepcopy(dict(fragments[0]))
    for fragment in fragments[1:]:
        keys = (set(first) | set(fragment)) - _MERGED_SKIP_KEYS
        for key in keys:
            if first.get(key) != fragment.get(key):
                raise WindowStitchingError(
                    f"conflicting field {key!r} for {identity} across windows"
                )
    for key in _INTERVAL_FRAME_KEYS:
        values = [int(fragment[key]) for fragment in fragments]
        first[key] = min(values) if key == "start_frame" else max(values)
    for key in _INTERVAL_SECOND_KEYS:
        values = [float(fragment[key]) for fragment in fragments]
        first[key] = min(values) if key == "start_seconds" else max(values)
    evidence_refs = [
        deepcopy(dict(fragment["evidence"]))
        for fragment in fragments
        if isinstance(fragment.get("evidence"), Mapping)
    ]
    unique_refs: list[dict[str, Any]] = []
    seen_refs: set[str] = set()
    for ref in evidence_refs:
        key = _canonical(ref)
        if key not in seen_refs:
            seen_refs.add(key)
            unique_refs.append(ref)
    first["evidence"] = _merge_evidence_refs(unique_refs)
    first["evidence_refs"] = unique_refs
    recoveries = [fragment.get("recovery") for fragment in fragments]
    if any(recovery is not None for recovery in recoveries):
        first["recovery"] = _merge_recovery(recoveries)
    return first


def _result_mapping(result: Mapping[str, Any] | WindowAnnotations) -> dict[str, Any]:
    if isinstance(result, WindowAnnotations):
        return result.as_dict()
    if not isinstance(result, Mapping):
        raise WindowStitchingError("window annotation result must be an object")
    allowed = {"window_id", "stages", "subgoals", "mistakes"}
    unknown = sorted(set(result) - allowed)
    if unknown:
        raise WindowStitchingError(
            f"window annotation result has unknown fields: {', '.join(unknown)}"
        )
    return deepcopy(dict(result))


def stitch_window_annotations(
    episode_id: str,
    windows: Sequence[EpisodeWindow],
    results: Sequence[Mapping[str, Any] | WindowAnnotations],
) -> dict[str, Any]:
    """Stitch window-local annotation fragments into one episode-level document."""
    if not isinstance(episode_id, str) or not episode_id.strip():
        raise WindowStitchingError("episode_id must be non-empty text")
    normalized_episode = episode_id.strip()
    window_list = list(windows)
    if not window_list:
        raise WindowStitchingError("at least one episode window is required")
    by_id: dict[str, EpisodeWindow] = {}
    for window in window_list:
        if not isinstance(window, EpisodeWindow):
            raise WindowStitchingError("windows must be EpisodeWindow records")
        if window.episode_id != normalized_episode:
            raise WindowStitchingError(
                f"window {window.window_id} belongs to episode {window.episode_id!r}"
            )
        if window.window_id in by_id:
            raise WindowStitchingError(f"duplicate window id {window.window_id}")
        by_id[window.window_id] = window

    results_by_id: dict[str, dict[str, Any]] = {}
    for result in results:
        mapping = _result_mapping(result)
        window_id = mapping.get("window_id")
        if not isinstance(window_id, str) or window_id not in by_id:
            raise WindowStitchingError(
                f"window annotation result references unknown window {window_id!r}"
            )
        if window_id in results_by_id:
            raise WindowStitchingError(
                f"duplicate annotation result for window {window_id}"
            )
        for kind in _ANNOTATION_KINDS:
            value = mapping.get(kind, [])
            if not isinstance(value, list):
                raise WindowStitchingError(
                    f"window {window_id} {kind} must be an array"
                )
            mapping[kind] = value
        results_by_id[window_id] = mapping

    missing = [
        window.window_id for window in window_list if window.window_id not in results_by_id
    ]
    if missing:
        raise WindowStitchingError(
            "missing annotation results for windows: " + ", ".join(missing)
        )

    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    order: dict[tuple[str, str], int] = {}
    for window in window_list:
        mapping = results_by_id[window.window_id]
        for kind in _ANNOTATION_KINDS:
            seen_identities: set[str] = set()
            for index, raw_item in enumerate(mapping[kind]):
                label = f"{window.window_id}.{kind}[{index}]"
                shifted = _shift_item(raw_item, window, label=label)
                identity = _identity(kind, shifted, label=label)
                if identity in seen_identities:
                    raise WindowStitchingError(
                        f"duplicate annotation identity {identity} in window "
                        f"{window.window_id}"
                    )
                seen_identities.add(identity)
                key = (kind, identity)
                if key not in grouped:
                    grouped[key] = []
                    order[key] = len(order)
                grouped[key].append(shifted)

    stitched: dict[str, list[dict[str, Any]]] = {kind: [] for kind in _ANNOTATION_KINDS}
    entries: list[tuple[int, str, dict[str, Any]]] = []
    for (kind, identity), fragments in grouped.items():
        merged = _merge_fragments(kind, identity, fragments)
        entries.append((order[(kind, identity)], kind, merged))
    for _, kind, merged in sorted(entries, key=lambda entry: entry[0]):
        stitched[kind].append(merged)
    return {
        "episode_id": normalized_episode,
        "window_ids": [window.window_id for window in window_list],
        **stitched,
    }


@dataclass(frozen=True)
class WindowProcessingRecord:
    episode_id: str
    window_id: str
    attempt: int
    status: WindowStatus
    cost: float | None = None
    reason: str | None = None
    annotation: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "episode_id": self.episode_id,
            "window_id": self.window_id,
            "attempt": self.attempt,
            "status": self.status,
            "cost": self.cost,
            "reason": self.reason,
            "annotation": deepcopy(self.annotation),
        }

    @classmethod
    def from_dict(cls, raw: object) -> WindowProcessingRecord:
        if not isinstance(raw, Mapping):
            raise WindowProcessingError("window processing record must be an object")
        episode_id = raw.get("episode_id")
        window_id = raw.get("window_id")
        attempt = raw.get("attempt")
        status = raw.get("status")
        cost = raw.get("cost")
        reason = raw.get("reason")
        annotation = raw.get("annotation")
        if not isinstance(episode_id, str) or not episode_id.strip():
            raise WindowProcessingError("record episode_id must be non-empty text")
        if not isinstance(window_id, str) or not window_id.strip():
            raise WindowProcessingError("record window_id must be non-empty text")
        if isinstance(attempt, bool) or not isinstance(attempt, int) or attempt <= 0:
            raise WindowProcessingError("record attempt must be a positive integer")
        if status not in {"completed", "failed"}:
            raise WindowProcessingError("record status must be completed or failed")
        if cost is not None:
            if isinstance(cost, bool) or not isinstance(cost, (int, float)):
                raise WindowProcessingError("record cost must be a finite number")
            cost = float(cost)
            if not math.isfinite(cost) or cost < 0:
                raise WindowProcessingError("record cost must be non-negative")
        if reason is not None and (not isinstance(reason, str) or not reason.strip()):
            raise WindowProcessingError("record reason must be non-empty text")
        if annotation is not None and not isinstance(annotation, Mapping):
            raise WindowProcessingError("record annotation must be an object")
        if status == "failed" and cost is not None:
            raise WindowProcessingError("failed record must not carry a cost")
        if status == "failed" and (not isinstance(reason, str) or not reason.strip()):
            raise WindowProcessingError("failed record requires a reason")
        return cls(
            episode_id=episode_id.strip(),
            window_id=window_id.strip(),
            attempt=attempt,
            status=status,
            cost=cost,
            reason=reason,
            annotation=deepcopy(dict(annotation)) if annotation is not None else None,
        )


class WindowProcessingLedger:
    """Immutable per-window completion and billing ledger with optional persistence."""

    def __init__(self, path: str | Path | None = None) -> None:
        self._path = Path(path).expanduser().resolve() if path is not None else None
        self._records: dict[tuple[str, str], WindowProcessingRecord] = {}
        if self._path is not None and self._path.is_file():
            self._load()

    def _load(self) -> None:
        try:
            payload = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise WindowProcessingError(
                f"window processing ledger could not be read: {error}"
            ) from error
        if not isinstance(payload, Mapping) or not isinstance(payload.get("records"), list):
            raise WindowProcessingError("window processing ledger must contain records")
        for item in payload["records"]:
            record = WindowProcessingRecord.from_dict(item)
            key = (record.episode_id, record.window_id)
            if key in self._records:
                raise WindowProcessingError(
                    f"window processing ledger has duplicate window {record.window_id}"
                )
            self._records[key] = record

    def _save(self) -> None:
        if self._path is None:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": 1,
            "records": [
                record.as_dict()
                for record in sorted(
                    self._records.values(),
                    key=lambda item: (item.episode_id, item.window_id),
                )
            ]
        }
        temporary = self._path.with_name(f".{self._path.name}.{uuid4().hex}.tmp")
        try:
            temporary.write_text(
                json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            os.replace(temporary, self._path)
        except OSError as error:
            temporary.unlink(missing_ok=True)
            raise WindowProcessingError(
                f"window processing ledger could not be written: {error}"
            ) from error

    def record(self, episode_id: str, window_id: str) -> WindowProcessingRecord | None:
        return self._records.get((episode_id, window_id))

    def is_completed(self, window: EpisodeWindow) -> bool:
        record = self.record(window.episode_id, window.window_id)
        return record is not None and record.status == "completed"

    def pending_windows(
        self, windows: Sequence[EpisodeWindow]
    ) -> tuple[EpisodeWindow, ...]:
        return tuple(window for window in windows if not self.is_completed(window))

    def record_completed(
        self,
        window: EpisodeWindow,
        *,
        cost: float | None = None,
        annotation: Mapping[str, Any] | WindowAnnotations | None = None,
    ) -> WindowProcessingRecord:
        numeric_cost = None
        if cost is not None:
            if isinstance(cost, bool) or not isinstance(cost, (int, float)):
                raise WindowProcessingError("completed window cost must be a finite number")
            numeric_cost = float(cost)
            if not math.isfinite(numeric_cost) or numeric_cost < 0:
                raise WindowProcessingError("completed window cost must be non-negative")
        if annotation is not None:
            if isinstance(annotation, WindowAnnotations):
                if annotation.window_id != window.window_id:
                    raise WindowProcessingError(
                        "annotation window_id must match the completed window"
                    )
                annotation_payload: dict[str, Any] | None = annotation.as_dict()
            elif isinstance(annotation, Mapping):
                annotation_payload = deepcopy(dict(annotation))
                window_marker = annotation_payload.get("window_id")
                if window_marker is not None and window_marker != window.window_id:
                    raise WindowProcessingError(
                        "annotation window_id must match the completed window"
                    )
            else:
                raise WindowProcessingError("annotation must be an object")
        else:
            annotation_payload = None
        key = (window.episode_id, window.window_id)
        existing = self._records.get(key)
        if existing is not None and existing.status == "completed":
            if existing.cost != numeric_cost:
                raise WindowProcessingError(
                    f"completed window {window.window_id} cost is immutable"
                )
            if annotation_payload is not None and existing.annotation != annotation_payload:
                raise WindowProcessingError(
                    f"completed window {window.window_id} annotation is immutable"
                )
            return existing
        attempt = 1 if existing is None else existing.attempt + 1
        record = WindowProcessingRecord(
            episode_id=window.episode_id,
            window_id=window.window_id,
            attempt=attempt,
            status="completed",
            cost=numeric_cost,
            reason=None,
            annotation=annotation_payload,
        )
        self._records[key] = record
        self._save()
        return record

    def record_failed(
        self,
        window: EpisodeWindow,
        *,
        reason: str,
    ) -> WindowProcessingRecord:
        if not isinstance(reason, str) or not reason.strip():
            raise WindowProcessingError("failed window requires a reason")
        key = (window.episode_id, window.window_id)
        existing = self._records.get(key)
        if existing is not None and existing.status == "completed":
            raise WindowProcessingError(
                f"completed window {window.window_id} cannot be marked failed"
            )
        attempt = 1 if existing is None else existing.attempt + 1
        record = WindowProcessingRecord(
            episode_id=window.episode_id,
            window_id=window.window_id,
            attempt=attempt,
            status="failed",
            cost=None,
            reason=reason.strip(),
            annotation=None,
        )
        self._records[key] = record
        self._save()
        return record

    def records(self, episode_id: str | None = None) -> tuple[WindowProcessingRecord, ...]:
        values = [
            record
            for record in self._records.values()
            if episode_id is None or record.episode_id == episode_id
        ]
        values.sort(key=lambda item: (item.episode_id, item.window_id))
        return tuple(values)

    def cost_records(self, episode_id: str) -> tuple[WindowProcessingRecord, ...]:
        return tuple(
            record
            for record in self.records(episode_id)
            if record.status == "completed" and record.cost is not None
        )

    def total_cost(self, episode_id: str) -> float:
        return round(
            sum(record.cost or 0.0 for record in self.cost_records(episode_id)),
            8,
        )

    def completed_annotations(self, episode_id: str) -> dict[str, dict[str, Any]]:
        annotations: dict[str, dict[str, Any]] = {}
        for record in self.records(episode_id):
            if record.status == "completed" and record.annotation is not None:
                annotations[record.window_id] = deepcopy(record.annotation)
        return annotations
