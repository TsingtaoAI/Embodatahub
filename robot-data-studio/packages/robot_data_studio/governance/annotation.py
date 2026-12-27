"""Read-only dense annotation, long-episode window and subgoal status views."""

from __future__ import annotations

import itertools
import math
from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path
from typing import Any

from robot_data_studio.labeling.dense import (
    DENSE_FIELD_NAMES,
    OBJECT_CATEGORIES,
    TARGET_FRAME_KINDS,
    read_dense_fields,
)
from robot_data_studio.labeling.store import TimelinePackageError
from robot_data_studio.labeling.windows import (
    EpisodeWindow,
    WindowPlanError,
    WindowProcessingLedger,
    WindowProcessingRecord,
    split_episode_windows,
)
from robot_data_studio.projects.labeling_service import LabelingBoundaryService
from robot_data_studio.quality.subgoal_report import (
    SubgoalReportError,
    aggregate_subgoal_quality,
)

from .common import (
    GovernanceNotFoundError,
    GovernanceValidationError,
)
from .storage import read_json_artifact

DEFAULT_WINDOW_SECONDS = 120.0
DEFAULT_OVERLAP_SECONDS = 0.0
WINDOW_LEDGER_PATHS = (
    "governance/dense-annotation/window-ledger.json",
    "governance/dense-annotation/window-ledger/episode-{episode}.json",
)
SUBGOAL_RESULTS_PATHS = (
    "governance/dense-annotation/subgoal-results.json",
    "governance/dense-annotation/subgoal-results/episode-{episode}.json",
)
_CONFIRMED_PRODUCER_KINDS = {"deterministic", "human"}
_TRANSITION_STATUSES = {"confirmed", "indeterminate"}
_TARGET_FRAME_STATUSES = {"recorded", "unavailable"}


def _append_limitation(item: dict[str, Any], reason: str) -> None:
    existing = item.get("limitation")
    if not isinstance(existing, str) or not existing.strip():
        item["limitation"] = reason
        return
    stripped = existing.strip()
    if reason in stripped:
        return
    item["limitation"] = f"{stripped}; {reason}"


def _normalize_transition(raw: Mapping[str, Any]) -> dict[str, Any]:
    transition = deepcopy(dict(raw))
    status = transition.get("status")
    evidence = transition.get("evidence")
    producer = transition.get("producer")
    reason: str | None = None
    if status not in _TRANSITION_STATUSES:
        reason = (
            f"transition status {status!r} is not recognized; reported as indeterminate"
        )
    elif status == "confirmed":
        if not isinstance(evidence, Mapping) or evidence.get("resolved") is not True:
            reason = (
                "confirmed transition has unresolved evidence; reported as indeterminate"
            )
        elif not isinstance(producer, Mapping) or producer.get("kind") not in (
            _CONFIRMED_PRODUCER_KINDS
        ):
            reason = (
                "confirmed transition lacks a deterministic or human producer; "
                "reported as indeterminate"
            )
    if reason is not None:
        transition["status"] = "indeterminate"
        transition["confidence"] = None
        transition["indeterminate_reason"] = reason
        _append_limitation(transition, reason)
    return transition


def _normalize_target_frame(raw: Mapping[str, Any]) -> dict[str, Any]:
    item = deepcopy(dict(raw))
    status = item.get("status")
    frame = item.get("frame")
    evidence = item.get("evidence")
    reason: str | None = None
    if status not in _TARGET_FRAME_STATUSES:
        reason = (
            f"target frame status {status!r} is not recognized; reported as unavailable"
        )
    elif status == "recorded":
        if isinstance(frame, bool) or not isinstance(frame, int) or frame < 0:
            reason = (
                "recorded target frame has no valid frame reference; "
                "reported as unavailable"
            )
        elif not isinstance(evidence, Mapping) or evidence.get("resolved") is not True:
            reason = (
                "recorded target frame has unresolved evidence; reported as unavailable"
            )
    if reason is not None:
        item["status"] = "unavailable"
        item["frame"] = None
        item["reason"] = reason
        _append_limitation(item, reason)
    elif item.get("status") == "unavailable" and not item.get("reason"):
        limitation = item.get("limitation")
        item["reason"] = (
            limitation.strip()
            if isinstance(limitation, str) and limitation.strip()
            else "target frame is unavailable"
        )
    return item


def _missing_target_frame(object_id: str, kind: str) -> dict[str, Any]:
    label = kind.replace("_", " ")
    reason = f"no {label} frame is recorded for object {object_id!r}"
    return {
        "object_id": object_id,
        "kind": kind,
        "status": "unavailable",
        "frame": None,
        "confidence": None,
        "limitation": reason,
        "reason": reason,
        "producer": None,
        "evidence": None,
    }


def build_dense_fields_view(timeline: Mapping[str, Any]) -> dict[str, Any]:
    """Build an explicit read view over optional dense annotation fields."""
    fields = read_dense_fields(timeline)
    object_state_field = fields["object_states"]
    target_frame_field = fields["target_frames"]

    normalized_records: list[dict[str, Any]] = []
    for raw in object_state_field["items"]:
        if not isinstance(raw, Mapping):
            continue
        record = deepcopy(dict(raw))
        transitions = record.get("transitions")
        if isinstance(transitions, list):
            record["transitions"] = [
                _normalize_transition(item)
                for item in transitions
                if isinstance(item, Mapping)
            ]
        else:
            record["transitions"] = []
        normalized_records.append(record)

    target_items = [
        _normalize_target_frame(item)
        for item in target_frame_field["items"]
        if isinstance(item, Mapping)
    ]
    by_target: dict[tuple[str, str], dict[str, Any]] = {}
    for item in target_items:
        object_id = item.get("object_id")
        kind = item.get("kind")
        if isinstance(object_id, str) and isinstance(kind, str):
            by_target.setdefault((object_id, kind), item)

    objects: list[dict[str, Any]] = []
    for record in normalized_records:
        object_id = record.get("object_id")
        if not isinstance(object_id, str) or not object_id:
            continue
        for kind in TARGET_FRAME_KINDS:
            if (object_id, kind) not in by_target:
                missing = _missing_target_frame(object_id, kind)
                target_items.append(missing)
                by_target[(object_id, kind)] = missing
        objects.append(
            {
                "object_id": object_id,
                "category": record.get("category"),
                "transitions": deepcopy(record.get("transitions", [])),
                "first_target_frame": deepcopy(by_target.get((object_id, "first_target"))),
                "final_result_frame": deepcopy(
                    by_target.get((object_id, "final_result"))
                ),
            }
        )

    categories: dict[str, list[str]] = {
        category: [] for category in OBJECT_CATEGORIES
    }
    for record in normalized_records:
        object_id = record.get("object_id")
        category = record.get("category")
        if (
            isinstance(object_id, str)
            and isinstance(category, str)
            and category in categories
        ):
            categories[category].append(object_id)

    field_statuses = {
        name: deepcopy(fields[name]["status"]) for name in DENSE_FIELD_NAMES
    }
    return {
        "status": (
            "recorded"
            if any(status == "recorded" for status in field_statuses.values())
            else "not_recorded"
        ),
        "object_states": {
            "status": field_statuses["object_states"],
            "items": normalized_records,
            "categories": categories,
        },
        "target_frames": {
            "status": field_statuses["target_frames"],
            "items": target_items,
        },
        "multimodal_evidence": deepcopy(fields["multimodal_evidence"]),
        "objects": objects,
        "statuses": field_statuses,
    }


class AnnotationGovernanceService:
    """Expose recorded dense annotation state without writing any annotation state."""

    def __init__(self, projects: Any, *, labeling: Any | None = None) -> None:
        self.projects = projects
        self._labeling = labeling or LabelingBoundaryService(
            projects, Path(projects.artifact_root)
        )

    def _project_dir(self, project_id: str) -> Path:
        return self.projects.project_artifact_dir(project_id)

    def read_timeline(self, project_id: str, episode_index: int) -> dict[str, Any]:
        timeline = self._labeling.read(project_id, episode_index)
        view = deepcopy(dict(timeline))
        view["dense_fields"] = build_dense_fields_view(timeline)
        return view

    # ── long-episode window plan ───────────────────────────────────────
    @staticmethod
    def _episode_id(project_id: str, episode_index: int) -> str:
        return f"{project_id}/ep-{episode_index}"

    def _load_window_records(
        self, project_id: str, episode_index: int, episode_id: str
    ) -> tuple[dict[str, WindowProcessingRecord] | None, str, str | None]:
        project_dir = self._project_dir(project_id)
        found: list[tuple[str, dict[str, Any]]] = []
        for pattern in WINDOW_LEDGER_PATHS:
            relative = pattern.format(episode=episode_index)
            result = read_json_artifact(project_dir / relative, schema_version=1)
            if result.status == "unavailable":
                return (
                    None,
                    "unavailable",
                    f"window processing ledger is unavailable: {result.reason}",
                )
            if result.status == "recorded":
                found.append((relative, result.data))
        if len(found) > 1:
            return (
                None,
                "unavailable",
                "multiple window processing ledger artifacts are recorded; "
                "selection is ambiguous: " + ", ".join(path for path, _ in found),
            )
        if not found:
            return (
                None,
                "not_recorded",
                "no window processing ledger is recorded for this episode",
            )
        relative, document = found[0]
        raw_records = document.get("records")
        if not isinstance(raw_records, list):
            return (
                None,
                "unavailable",
                f"window processing ledger {relative} must contain a records array",
            )
        records_by_window: dict[str, WindowProcessingRecord] = {}
        seen: set[tuple[str, str]] = set()
        for index, raw in enumerate(raw_records):
            try:
                record = WindowProcessingRecord.from_dict(raw)
            except ValueError as error:
                return (
                    None,
                    "unavailable",
                    f"window processing ledger {relative} record {index} is invalid: {error}",
                )
            key = (record.episode_id, record.window_id)
            if key in seen:
                return (
                    None,
                    "unavailable",
                    (
                        f"window processing ledger {relative} has duplicate window "
                        f"{record.window_id!r}"
                    ),
                )
            seen.add(key)
            if record.episode_id == episode_id:
                records_by_window[record.window_id] = record
        return records_by_window, "recorded", None

    @staticmethod
    def _overlap_details(
        window: EpisodeWindow,
        other: EpisodeWindow,
        direction: str,
    ) -> dict[str, Any] | None:
        start = max(window.start_frame, other.start_frame)
        end = min(window.end_frame, other.end_frame)
        if end < start:
            return None
        return {
            "window_id": other.window_id,
            "direction": direction,
            "start_frame": start,
            "end_frame": end,
            "frame_count": end - start + 1,
        }

    @staticmethod
    def _processing_entry(
        window: EpisodeWindow,
        record: WindowProcessingRecord | None,
        ledger_status: str,
        ledger_reason: str | None,
    ) -> dict[str, Any]:
        if ledger_status == "unavailable":
            return {
                "status": "unavailable",
                "reason": ledger_reason or "window processing ledger is unavailable",
                "attempt": None,
                "cost": None,
                "cost_status": "unavailable",
                "failure_reason": None,
                "annotation_recorded": False,
            }
        if ledger_status == "not_recorded":
            return {
                "status": "not_recorded",
                "reason": ledger_reason
                or "no window processing ledger is recorded for this episode",
                "attempt": None,
                "cost": None,
                "cost_status": "not_recorded",
                "failure_reason": None,
                "annotation_recorded": False,
            }
        if record is None:
            return {
                "status": "pending",
                "reason": "no processing record is recorded for this window",
                "attempt": 0,
                "cost": None,
                "cost_status": "not_recorded",
                "failure_reason": None,
                "annotation_recorded": False,
            }
        if record.status == "completed":
            return {
                "status": "completed",
                "reason": None,
                "attempt": record.attempt,
                "cost": record.cost,
                "cost_status": "recorded" if record.cost is not None else "not_recorded",
                "failure_reason": None,
                "annotation_recorded": record.annotation is not None,
                "coverage": record.annotation.get("coverage")
                if record.annotation is not None
                else None,
                "annotation_counts": record.annotation.get("annotation_counts")
                if record.annotation is not None
                else None,
                "window_id": record.window_id,
            }
        return {
            "status": "failed",
            "reason": record.reason,
            "attempt": record.attempt,
            "cost": None,
            "cost_status": "not_recorded",
            "failure_reason": record.reason,
            "annotation_recorded": False,
            "coverage": None,
            "annotation_counts": None,
            "window_id": record.window_id,
        }

    @staticmethod
    def _stitching_summary(
        windows: tuple[EpisodeWindow, ...], frame_count: int
    ) -> dict[str, Any]:
        gaps: list[dict[str, Any]] = []
        overlaps: list[dict[str, Any]] = []
        for previous, current in itertools.pairwise(windows):
            if current.start_frame > previous.end_frame + 1:
                gaps.append(
                    {
                        "after_window_id": previous.window_id,
                        "before_window_id": current.window_id,
                        "start_frame": previous.end_frame + 1,
                        "end_frame": current.start_frame - 1,
                        "frame_count": current.start_frame - previous.end_frame - 1,
                    }
                )
            elif current.start_frame <= previous.end_frame:
                overlaps.append(
                    {
                        "previous_window_id": previous.window_id,
                        "next_window_id": current.window_id,
                        "start_frame": current.start_frame,
                        "end_frame": min(previous.end_frame, current.end_frame),
                        "frame_count": (
                            min(previous.end_frame, current.end_frame)
                            - current.start_frame
                            + 1
                        ),
                    }
                )
        contiguous = (
            bool(windows)
            and windows[0].start_frame == 0
            and windows[-1].end_frame == frame_count - 1
            and not gaps
        )
        return {
            "status": "available",
            "contiguous": contiguous,
            "window_count": len(windows),
            "episode_frame_count": frame_count,
            "first_start_frame": windows[0].start_frame if windows else None,
            "last_end_frame": windows[-1].end_frame if windows else None,
            "gaps": gaps,
            "overlaps": overlaps,
        }

    def _unavailable_windows(
        self,
        *,
        episode_index: int,
        episode_id: str,
        reason: str,
        window_seconds: float | None,
        overlap_seconds: float | None,
    ) -> dict[str, Any]:
        return {
            "status": "unavailable",
            "episode_index": episode_index,
            "episode_id": episode_id,
            "reason": reason,
            "fps": None,
            "frame_count": None,
            "duration_seconds": None,
            "window_seconds": window_seconds,
            "overlap_seconds": overlap_seconds,
            "planned_windows": 0,
            "windows": [],
            "ledger": {
                "status": "not_recorded",
                "reason": "window plan is unavailable",
                "records": [],
            },
            "cost_records": {
                "status": "not_recorded",
                "reason": "window plan is unavailable",
                "total": 0.0,
                "records": [],
            },
            "stitching": {
                "status": "unavailable",
                "reason": reason,
                "contiguous": False,
                "window_count": 0,
                "episode_frame_count": None,
                "gaps": [],
                "overlaps": [],
            },
        }

    def label_windows(
        self,
        project_id: str,
        episode_index: int,
        *,
        window_seconds: float | None = None,
        overlap_seconds: float | None = None,
    ) -> dict[str, Any]:
        window_value = (
            DEFAULT_WINDOW_SECONDS if window_seconds is None else float(window_seconds)
        )
        overlap_value = (
            DEFAULT_OVERLAP_SECONDS if overlap_seconds is None else float(overlap_seconds)
        )
        if not math.isfinite(window_value) or window_value <= 0:
            raise GovernanceValidationError(
                "window_seconds must be a positive finite number",
                field="window_seconds",
            )
        if not math.isfinite(overlap_value) or overlap_value < 0:
            raise GovernanceValidationError(
                "overlap_seconds must be a non-negative finite number",
                field="overlap_seconds",
            )
        try:
            reader = self.projects.reader(project_id)
        except KeyError as error:
            raise GovernanceNotFoundError(
                str(error) or f"project {project_id} not found"
            ) from error
        try:
            episode = reader.episode(episode_index)
        except KeyError as error:
            raise GovernanceNotFoundError(
                str(error) or f"episode {episode_index} not found"
            ) from error
        episode_id = self._episode_id(project_id, episode_index)
        try:
            metadata = reader.metadata()
        except Exception as error:  # noqa: BLE001 - adapter failures are unavailable
            return self._unavailable_windows(
                episode_index=episode_index,
                episode_id=episode_id,
                reason=f"episode metadata is unavailable: {error}",
                window_seconds=window_value,
                overlap_seconds=overlap_value,
            )
        fps = getattr(metadata, "fps", None)
        frame_count = getattr(episode, "length", None)
        duration = getattr(episode, "duration_seconds", None)
        if (
            isinstance(fps, bool)
            or not isinstance(fps, (int, float))
            or not math.isfinite(float(fps))
            or float(fps) <= 0
        ):
            return self._unavailable_windows(
                episode_index=episode_index,
                episode_id=episode_id,
                reason="dataset frame rate is unavailable or invalid",
                window_seconds=window_value,
                overlap_seconds=overlap_value,
            )
        if (
            isinstance(frame_count, bool)
            or not isinstance(frame_count, int)
            or frame_count <= 0
        ):
            return self._unavailable_windows(
                episode_index=episode_index,
                episode_id=episode_id,
                reason="episode frame count is unavailable or invalid",
                window_seconds=window_value,
                overlap_seconds=overlap_value,
            )
        if (
            isinstance(duration, bool)
            or not isinstance(duration, (int, float))
            or not math.isfinite(float(duration))
            or float(duration) < 0
        ):
            return self._unavailable_windows(
                episode_index=episode_index,
                episode_id=episode_id,
                reason="episode duration is unavailable or invalid",
                window_seconds=window_value,
                overlap_seconds=overlap_value,
            )
        try:
            windows = split_episode_windows(
                episode_id,
                frame_count=int(frame_count),
                fps=float(fps),
                window_seconds=window_value,
                overlap_seconds=overlap_value,
            )
        except WindowPlanError as error:
            raise GovernanceValidationError(str(error)) from error
        records, ledger_status, ledger_reason = self._load_window_records(
            project_id, episode_index, episode_id
        )
        windows_payload: list[dict[str, Any]] = []
        for position, window in enumerate(windows):
            payload = window.as_dict()
            payload["frame_count"] = window.frame_count
            previous = windows[position - 1] if position > 0 else None
            following = windows[position + 1] if position + 1 < len(windows) else None
            payload["overlap"] = {
                "previous": (
                    self._overlap_details(window, previous, "previous")
                    if previous is not None
                    else None
                ),
                "next": (
                    self._overlap_details(window, following, "next")
                    if following is not None
                    else None
                ),
            }
            record = records.get(window.window_id) if records is not None else None
            payload["processing"] = self._processing_entry(
                window, record, ledger_status, ledger_reason
            )
            windows_payload.append(payload)
        completed = (
            [
                record
                for record in records.values()
                if record.status == "completed" and record.cost is not None
            ]
            if records is not None
            else []
        )
        completed.sort(key=lambda item: item.window_id)
        cost_records = [
            {
                "window_id": record.window_id,
                "attempt": record.attempt,
                "cost": record.cost,
                "annotation_recorded": record.annotation is not None,
            }
            for record in completed
        ]
        if ledger_status == "unavailable":
            cost_status = "unavailable"
            cost_reason = ledger_reason
            total_cost = 0.0
        elif cost_records:
            cost_status = "recorded"
            cost_reason = None
            total_cost = round(sum(record.cost or 0.0 for record in completed), 8)
        else:
            cost_status = "not_recorded"
            cost_reason = ledger_reason or "no completed window cost is recorded"
            total_cost = 0.0
        return {
            "status": "recorded",
            "episode_index": episode_index,
            "episode_id": episode_id,
            "reason": None,
            "fps": float(fps),
            "frame_count": int(frame_count),
            "duration_seconds": float(duration),
            "window_seconds": window_value,
            "overlap_seconds": overlap_value,
            "planned_windows": len(windows),
            "windows": windows_payload,
            "ledger": {
                "status": ledger_status,
                "reason": ledger_reason,
                "records": (
                    [record.as_dict() for record in records.values()]
                    if records is not None
                    else []
                ),
            },
            "cost_records": {
                "status": cost_status,
                "reason": cost_reason,
                "total": total_cost,
                "records": cost_records,
            },
            "stitching": self._stitching_summary(windows, int(frame_count)),
        }

    def execute_label_windows(
        self,
        project_id: str,
        episode_index: int,
        *,
        window_seconds: float | None = None,
        overlap_seconds: float | None = None,
    ) -> dict[str, Any]:
        """Run planned windows through the configured VLM and record each result."""
        plan = self.label_windows(
            project_id,
            episode_index,
            window_seconds=window_seconds,
            overlap_seconds=overlap_seconds,
        )
        if plan["status"] != "recorded":
            return {**plan, "execution": {"status": "unavailable", "windows": [], "stitched": None}}
        windows = tuple(
            EpisodeWindow(
                episode_id=plan["episode_id"],
                index=item["index"],
                start_frame=item["start_frame"],
                end_frame=item["end_frame"],
                start_seconds=item["start_seconds"],
                end_seconds=item["end_seconds"],
            )
            for item in plan["windows"]
        )
        ledger_path = (
            self._project_dir(project_id)
            / "governance"
            / "dense-annotation"
            / "window-ledger.json"
        )
        ledger = WindowProcessingLedger(ledger_path)
        execution = self._labeling.execute_window_annotations(
            project_id,
            episode_index,
            windows,
            completed_annotations=ledger.completed_annotations(plan["episode_id"]),
        )
        windows_by_id = {window.window_id: window for window in windows}
        for result in execution["windows"]:
            if result.get("reused"):
                continue
            window = windows_by_id[result["window_id"]]
            if result["status"] == "completed":
                ledger.record_completed(
                    window,
                    annotation={
                        "coverage": result["coverage"],
                        "annotation_counts": result["annotation_counts"],
                        "window_id": window.window_id,
                        "annotation": result["annotation"],
                    },
                )
            elif result["status"] == "failed":
                ledger.record_failed(window, reason=result["failure_reason"])
        recorded_plan = self.label_windows(
            project_id,
            episode_index,
            window_seconds=window_seconds,
            overlap_seconds=overlap_seconds,
        )
        return {**recorded_plan, "execution": execution}

    # ── subgoal report ─────────────────────────────────────────────────
    @staticmethod
    def _parse_results_entry(
        entry: Any, label: str
    ) -> tuple[dict[str, Any] | None, str | None]:
        if isinstance(entry, list):
            return {"results": deepcopy(entry), "expected_subgoals": []}, None
        if not isinstance(entry, Mapping):
            return None, f"{label} must be a list or object"
        results = entry.get("results", [])
        if results is None:
            results = []
        if not isinstance(results, list):
            return None, f"{label}.results must be an array"
        expected = entry.get("expected_subgoals", [])
        if expected is None:
            expected = []
        if not isinstance(expected, list):
            return None, f"{label}.expected_subgoals must be an array"
        return {
            "results": deepcopy(results),
            "expected_subgoals": deepcopy(expected),
        }, None

    def _load_subgoal_results(
        self, project_id: str, episode_index: int, episode_id: str
    ) -> tuple[dict[str, Any] | None, str, str | None]:
        project_dir = self._project_dir(project_id)
        found: list[tuple[str, dict[str, Any]]] = []
        for pattern in SUBGOAL_RESULTS_PATHS:
            relative = pattern.format(episode=episode_index)
            result = read_json_artifact(project_dir / relative, schema_version=1)
            if result.status == "unavailable":
                return (
                    None,
                    "unavailable",
                    f"subgoal results are unavailable: {result.reason}",
                )
            if result.status == "recorded":
                found.append((relative, result.data))
        if len(found) > 1:
            return (
                None,
                "unavailable",
                "multiple subgoal result artifacts are recorded; selection is ambiguous: "
                + ", ".join(path for path, _ in found),
            )
        if not found:
            return (
                {"results": [], "expected_subgoals": []},
                "not_recorded",
                "no subgoal results are recorded for this episode",
            )
        relative, document = found[0]
        declared_episode = document.get("episode_id")
        if declared_episode is not None and declared_episode != episode_id:
            return (
                None,
                "unavailable",
                f"subgoal results in {relative} belong to another episode",
            )
        declared_index = document.get("episode_index")
        if declared_index is not None and str(declared_index) != str(episode_index):
            return (
                None,
                "unavailable",
                f"subgoal results in {relative} belong to another episode index",
            )
        if "episodes" in document:
            episodes = document.get("episodes")
            if not isinstance(episodes, Mapping):
                return (
                    None,
                    "unavailable",
                    f"subgoal results in {relative} has a non-object episodes map",
                )
            entry: Any = None
            for key in (str(episode_index), f"ep-{episode_index}", episode_id):
                if key in episodes:
                    entry = episodes[key]
                    break
            if entry is None:
                return (
                    {"results": [], "expected_subgoals": []},
                    "not_recorded",
                    (
                        "no subgoal results are recorded for this episode in "
                        f"{relative}"
                    ),
                )
            parsed, error = self._parse_results_entry(
                entry, f"{relative}.episodes[{episode_index}]"
            )
            if parsed is None:
                return None, "unavailable", error or "subgoal results are invalid"
            return parsed, "recorded", None
        if "results" in document or "expected_subgoals" in document:
            parsed, error = self._parse_results_entry(document, relative)
            if parsed is None:
                return None, "unavailable", error or "subgoal results are invalid"
            return parsed, "recorded", None
        parsed, error = self._parse_results_entry(document, relative)
        if parsed is None:
            return None, "unavailable", error or "subgoal results are invalid"
        return parsed, "recorded", None

    @staticmethod
    def _unavailable_subgoal_report(
        *,
        project_id: str,
        episode_index: int,
        episode_id: str,
        reason: str,
        results_status: str | None = None,
        results_reason: str | None = None,
    ) -> dict[str, Any]:
        return {
            "status": "unavailable",
            "episode_index": episode_index,
            "episode_id": episode_id,
            "reason": reason,
            "total_subgoals": 0,
            "evaluated_subgoals": 0,
            "aggregate_coverage": None,
            "aggregate_validation_rate": None,
            "aggregate_confidence": None,
            "unevaluated_subgoals": [],
            "completion_status_counts": {},
            "aggregate_execution_quality": None,
            "aggregate_execution_quality_limitation": reason,
            "aggregate_completion": None,
            "aggregate_completion_limitation": reason,
            "subgoals": [],
            "results_status": results_status or "not_evaluated",
            "results_reason": results_reason,
        }

    def subgoal_report(
        self, project_id: str, episode_index: int
    ) -> dict[str, Any]:
        episode_id = self._episode_id(project_id, episode_index)
        try:
            reader = self.projects.reader(project_id)
            reader.episode(episode_index)
        except KeyError as error:
            raise GovernanceNotFoundError(
                str(error) or f"episode {episode_index} not found"
            ) from error
        try:
            timeline = self._labeling.read(project_id, episode_index)
        except KeyError as error:
            return self._unavailable_subgoal_report(
                project_id=project_id,
                episode_index=episode_index,
                episode_id=episode_id,
                reason=(
                    "no label timeline is recorded for this episode: "
                    f"{error or 'missing current timeline'}"
                ),
            )
        except (TimelinePackageError, ValueError, TypeError) as error:
            return self._unavailable_subgoal_report(
                project_id=project_id,
                episode_index=episode_index,
                episode_id=episode_id,
                reason=f"label timeline is unavailable: {error}",
            )
        if not timeline.get("subgoals"):
            return self._unavailable_subgoal_report(
                project_id=project_id,
                episode_index=episode_index,
                episode_id=episode_id,
                reason="no stored dense subgoal output is recorded for this episode",
            )
        loaded, results_status, results_reason = self._load_subgoal_results(
            project_id, episode_index, episode_id
        )
        if loaded is None:
            return self._unavailable_subgoal_report(
                project_id=project_id,
                episode_index=episode_index,
                episode_id=episode_id,
                reason=results_reason or "subgoal results are unavailable",
                results_status=results_status,
                results_reason=results_reason,
            )
        try:
            report = aggregate_subgoal_quality(
                timeline,
                loaded["results"],
                expected_subgoals=loaded["expected_subgoals"],
            )
        except SubgoalReportError as error:
            return self._unavailable_subgoal_report(
                project_id=project_id,
                episode_index=episode_index,
                episode_id=episode_id,
                reason=f"subgoal report could not be computed: {error}",
                results_status=results_status,
                results_reason=results_reason,
            )
        return {
            **report.model_dump(),
            "status": "recorded",
            "episode_index": episode_index,
            "episode_id": episode_id,
            "reason": None,
            "timeline_label_version": timeline.get("label_version"),
            "timeline_artifact_ref": timeline.get("artifact_ref"),
            "results_status": results_status,
            "results_reason": results_reason,
        }


__all__ = [
    "DEFAULT_OVERLAP_SECONDS",
    "DEFAULT_WINDOW_SECONDS",
    "SUBGOAL_RESULTS_PATHS",
    "WINDOW_LEDGER_PATHS",
    "AnnotationGovernanceService",
    "build_dense_fields_view",
]
