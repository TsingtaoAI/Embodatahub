"""Mock MotionCore adapter boundary for task, pipeline and artifact contracts.

This module validates contracts and models state transitions. It never invokes a real
MotionCore deployment and never promotes mock output to production acceptance.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

MOCK_MARKER = "mock_non_production"
TASK_STATES = ("queued", "running", "completed", "failed", "cancelled")
PIPELINE_STAGES = ("detection_tracking", "hand_pose", "slam", "subtask", "vlm")
ARTIFACT_DISPOSITIONS = ("consumed", "discarded_after_cancel", "isolated")
IMPORT_STATUSES = ("accepted", "rejected", "isolated")


class MotionCoreContractError(ValueError):
    """Base error for MotionCore mock contract violations."""


class UnboundTaskError(MotionCoreContractError):
    """A task lacks the required project/episode/operator/model bindings."""


class TaskStateError(MotionCoreContractError):
    """A task transition is not allowed from the current state."""


class ArtifactLineageError(MotionCoreContractError):
    """A derived artifact is missing lineage evidence."""


def _nonempty_text(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise MotionCoreContractError(f"{label} must be a non-empty string")
    return value.strip()


def _canonical_json(payload: Mapping[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


@dataclass(frozen=True)
class TaskBinding:
    project_id: str
    episode_ids: tuple[str, ...]
    operator_version: str
    model_version: str

    def __post_init__(self) -> None:
        _nonempty_text(self.project_id, "project_id")
        _nonempty_text(self.operator_version, "operator_version")
        _nonempty_text(self.model_version, "model_version")
        if isinstance(self.episode_ids, str) or not isinstance(
            self.episode_ids, tuple
        ):
            raise UnboundTaskError("episode_ids must be a tuple of episode identifiers")
        if not self.episode_ids or not all(
            isinstance(item, str) and item.strip() for item in self.episode_ids
        ):
            raise UnboundTaskError("task requires an explicit, non-empty episode input list")
        if len(set(self.episode_ids)) != len(self.episode_ids):
            raise UnboundTaskError("task episode ids must be unique")

    def as_dict(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "episode_ids": list(self.episode_ids),
            "operator_version": self.operator_version,
            "model_version": self.model_version,
        }


@dataclass(frozen=True)
class SubmittedTask:
    task_id: str
    binding: TaskBinding
    stages: tuple[str, ...]
    state: str = "queued"
    reason: str | None = None
    marker: str = MOCK_MARKER
    mode: str = "mock"

    def as_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "binding": self.binding.as_dict(),
            "stages": list(self.stages),
            "state": self.state,
            "reason": self.reason,
            "marker": self.marker,
            "mode": self.mode,
        }


class MockMotionCoreAdapter:
    """Mock submission and pipeline adapter with explicit stage availability."""

    def __init__(
        self,
        *,
        available_stages: Sequence[str] = PIPELINE_STAGES,
        unavailable: Mapping[str, str] | None = None,
    ) -> None:
        unknown = [stage for stage in available_stages if stage not in PIPELINE_STAGES]
        if unknown:
            raise MotionCoreContractError(f"unknown pipeline stages: {unknown}")
        self._available = frozenset(available_stages)
        self._unavailable = dict(unavailable or {})
        for stage in self._unavailable:
            if stage not in PIPELINE_STAGES:
                raise MotionCoreContractError(f"unknown pipeline stage {stage!r}")

    def submit(
        self,
        binding: TaskBinding,
        *,
        task_id: str,
        stages: Sequence[str],
    ) -> SubmittedTask:
        if not stages:
            raise MotionCoreContractError("a task must declare at least one pipeline stage")
        unknown = [stage for stage in stages if stage not in PIPELINE_STAGES]
        if unknown:
            raise MotionCoreContractError(f"unknown pipeline stages: {unknown}")
        return SubmittedTask(
            task_id=_nonempty_text(task_id, "task_id"),
            binding=binding,
            stages=tuple(stages),
        )

    def process_dataset(
        self,
        *,
        dataset_id: str,
        stages: Sequence[str],
        task_id: str,
    ) -> tuple[SubmittedTask, dict[str, dict[str, Any]]]:
        """One command processes one dataset, with per-stage results and no fakes."""
        dataset = _nonempty_text(dataset_id, "dataset_id")
        binding = TaskBinding(
            project_id=dataset,
            episode_ids=(f"{dataset}:all",),
            operator_version="mock-operator@1",
            model_version="mock-model@1",
        )
        task = self.submit(binding, task_id=task_id, stages=stages)
        results: dict[str, dict[str, Any]] = {}
        for stage in task.stages:
            reason = self._unavailable.get(stage)
            if stage not in self._available or reason is not None:
                results[stage] = {
                    "status": "unavailable",
                    "reason": reason or f"stage {stage} is not available in this deployment",
                    "artifact": None,
                }
                continue
            results[stage] = {
                "status": "completed",
                "reason": None,
                "artifact": {
                    "mock_artifact": stage,
                    "dataset_id": dataset,
                    "mode": "mock",
                },
            }
        return task, results


def transition_task(
    task: SubmittedTask,
    *,
    state: str,
    reason: str | None = None,
) -> SubmittedTask:
    """Propagate task state and keep failure reasons visible."""
    if state not in TASK_STATES:
        raise TaskStateError(f"unknown task state {state!r}")
    allowed = {
        "queued": {"running", "cancelled"},
        "running": {"completed", "failed", "cancelled"},
        "completed": set(),
        "failed": set(),
        "cancelled": set(),
    }
    if state not in allowed[task.state] and state != task.state:
        raise TaskStateError(
            f"cannot transition task from {task.state!r} to {state!r}"
        )
    if state in {"failed", "cancelled"} and not reason:
        raise TaskStateError(f"a {state} task requires a reason")
    return SubmittedTask(
        task_id=task.task_id,
        binding=task.binding,
        stages=task.stages,
        state=state,
        reason=reason,
        marker=task.marker,
        mode=task.mode,
    )


@dataclass(frozen=True)
class InFlightArtifact:
    task_id: str
    stage: str
    artifact: Mapping[str, Any]
    arrival_state: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "stage": self.stage,
            "artifact": dict(self.artifact),
            "arrival_state": self.arrival_state,
            "mode": "mock",
            "disposition": (
                "discarded_after_cancel"
                if self.arrival_state == "cancelled"
                else "consumed"
            ),
        }


def dispose_in_flight_artifact(
    task: SubmittedTask,
    *,
    stage: str,
    artifact: Mapping[str, Any],
) -> InFlightArtifact:
    """Record a late artifact without merging it into a cancelled dataset."""
    if stage not in task.stages:
        raise MotionCoreContractError(f"stage {stage!r} was not part of the task")
    return InFlightArtifact(task.task_id, stage, dict(artifact), task.state)


@dataclass(frozen=True)
class DerivedSignal:
    name: str
    derivation: str
    teacher_ref: str | None = None
    calibration_ref: str | None = None

    def __post_init__(self) -> None:
        if not self.name.startswith("mc."):
            raise ArtifactLineageError("derived signal names must use the 'mc.' prefix")
        if self.derivation not in {"recorded", "distilled", "estimated"}:
            raise ArtifactLineageError(f"unknown derivation {self.derivation!r}")

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "derivation": self.derivation,
            "teacher_ref": self.teacher_ref,
            "calibration_ref": self.calibration_ref,
        }


@dataclass(frozen=True)
class ArtifactLineage:
    provenance_ref: str
    provenance_hash: str
    ood_summary: Mapping[str, Any]
    review_status: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "provenance_ref": self.provenance_ref,
            "provenance_hash": self.provenance_hash,
            "ood_summary": dict(self.ood_summary),
            "review_status": self.review_status,
        }


@dataclass(frozen=True)
class ImportDecision:
    status: str
    reasons: tuple[str, ...]
    signals: tuple[DerivedSignal, ...]
    lineage: ArtifactLineage | None
    marker: str

    def __post_init__(self) -> None:
        if self.status not in IMPORT_STATUSES:
            raise ArtifactLineageError(f"unknown import status {self.status!r}")

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "reasons": list(self.reasons),
            "signals": [signal.as_dict() for signal in self.signals],
            "lineage": self.lineage.as_dict() if self.lineage else None,
            "marker": self.marker,
            "mode": "mock",
        }


def import_derived_artifact(
    *,
    signals: Sequence[DerivedSignal],
    lineage: ArtifactLineage | None,
    marker: str = MOCK_MARKER,
) -> ImportDecision:
    """Reject or isolate lineage-less signals; never treat them as recorded truth."""
    entries = tuple(signals)
    if not entries:
        return ImportDecision("rejected", ("no derived signals were declared",), (), lineage, marker)
    missing: list[str] = []
    if lineage is None:
        missing.append("provenance reference and hash")
    else:
        if not lineage.provenance_ref or not lineage.provenance_hash:
            missing.append("complete provenance reference and hash")
        if not isinstance(lineage.ood_summary, Mapping) or not lineage.ood_summary:
            missing.append("OOD summary")
        if not lineage.review_status:
            missing.append("human review status")
    for signal in entries:
        if signal.derivation in {"distilled", "estimated"}:
            if not signal.teacher_ref:
                missing.append(f"teacher data for {signal.name}")
            if not signal.calibration_ref:
                missing.append(f"calibration reference for {signal.name}")
    if missing:
        status = "isolated" if lineage is not None else "rejected"
        return ImportDecision(status, tuple(missing), entries, lineage, marker)
    return ImportDecision("accepted", (), entries, lineage, marker)


@dataclass(frozen=True)
class AugmentPackage:
    dataset_id: str
    signals: tuple[DerivedSignal, ...]
    lineage: ArtifactLineage
    marker: str = MOCK_MARKER

    def as_dict(self) -> dict[str, Any]:
        return {
            "dataset_id": self.dataset_id,
            "mc_signals": [signal.as_dict() for signal in self.signals],
            "provenance_ref": self.lineage.provenance_ref,
            "provenance_hash": self.lineage.provenance_hash,
            "ood_summary": dict(self.lineage.ood_summary),
            "review_status": self.lineage.review_status,
            "marker": self.marker,
            "mode": "mock",
        }


def build_augment_package(
    *,
    dataset_id: str,
    decision: ImportDecision,
) -> AugmentPackage:
    """Build a LeRobot augment package only from a complete import decision."""
    if decision.status != "accepted" or decision.lineage is None:
        raise ArtifactLineageError(
            "cannot build an augment package from incomplete lineage: "
            + ", ".join(decision.reasons)
        )
    return AugmentPackage(
        dataset_id=_nonempty_text(dataset_id, "dataset_id"),
        signals=decision.signals,
        lineage=decision.lineage,
        marker=decision.marker,
    )


def import_augment_package(raw: Mapping[str, Any]) -> ImportDecision:
    """Round-trip augment metadata; report missing fields explicitly."""
    if not isinstance(raw, Mapping):
        raise ArtifactLineageError("augment package must be an object")
    missing: list[str] = []
    for key in ("dataset_id", "mc_signals", "provenance_ref", "provenance_hash", "ood_summary"):
        if key not in raw or raw[key] in (None, "", [], {}):
            missing.append(key)
    raw_signals = raw.get("mc_signals")
    signals: list[DerivedSignal] = []
    if isinstance(raw_signals, list):
        for item in raw_signals:
            if isinstance(item, Mapping) and str(item.get("name", "")).startswith("mc."):
                signals.append(
                    DerivedSignal(
                        name=str(item["name"]),
                        derivation=str(item.get("derivation", "estimated")),
                        teacher_ref=item.get("teacher_ref"),
                        calibration_ref=item.get("calibration_ref"),
                    )
                )
    if missing:
        return ImportDecision(
            "rejected", tuple(missing), tuple(signals), None, str(raw.get("marker", MOCK_MARKER))
        )
    lineage = ArtifactLineage(
        provenance_ref=str(raw["provenance_ref"]),
        provenance_hash=str(raw["provenance_hash"]),
        ood_summary=dict(raw["ood_summary"]),
        review_status=str(raw.get("review_status", "")),
    )
    return import_derived_artifact(
        signals=signals,
        lineage=lineage,
        marker=str(raw.get("marker", MOCK_MARKER)),
    )


def require_admitted_gpu(
    task: SubmittedTask,
    *,
    policy: Any,
    requested_card: str | None,
    available_cards: Mapping[str, float],
) -> dict[str, Any]:
    """Route MotionCore execution through the shared RDS GPU admission policy."""
    if not hasattr(policy, "resolve") or not callable(policy.resolve):
        raise MotionCoreContractError("GPU policy must provide a resolve method")
    selected, status, rationale = policy.resolve(
        requested_card=requested_card,
        available_cards=dict(available_cards),
    )
    if status == "rejected":
        raise MotionCoreContractError(f"GPU admission rejected: {rationale}")
    return {
        "task_id": task.task_id,
        "selected_card": selected,
        "status": status,
        "rationale": rationale,
    }


def digest_metadata(payload: Mapping[str, Any]) -> str:
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def is_mock_result(payload: Mapping[str, Any]) -> bool:
    """Mock results carry a persistent non-production marker."""
    return isinstance(payload, Mapping) and payload.get("marker") == MOCK_MARKER
