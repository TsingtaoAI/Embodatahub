"""Deterministic annotation generation from state trajectories.

VLM output is accepted only as evidence or naming for boundaries that already
have deterministic support. No generated annotation changes a cleaning decision.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from .models import (
    EvidenceRef,
    ExecutionScore,
    FieldDictionaryBasis,
    Mistake,
    Outcome,
    ProducerDeclaration,
    Recovery,
    Stage,
    Subgoal,
)


@dataclass(frozen=True)
class TrajectoryFrame:
    frame_index: int
    timestamp: float
    state: tuple[float, ...]
    action: tuple[float, ...] = ()


@dataclass(frozen=True)
class StageAnchor:
    name: str
    start_frame: int
    end_frame: int
    start_seconds: float
    end_seconds: float
    supported: bool
    limitation: str
    evidence_override: EvidenceRef | None = None

    @property
    def evidence(self) -> EvidenceRef:
        if self.evidence_override is not None:
            return self.evidence_override
        return EvidenceRef(
            start_frame=self.start_frame,
            end_frame=self.end_frame,
            start_seconds=self.start_seconds,
            end_seconds=self.end_seconds,
        )


@dataclass(frozen=True)
class StageNameProposal:
    start_frame: int
    end_frame: int
    name: str
    confidence: float | None
    reason: str
    stub: bool = False


class StageNamingAdapter(Protocol):
    def name_stages(
        self,
        anchors: Sequence[StageAnchor],
        frames: Sequence[TrajectoryFrame],
    ) -> Sequence[StageNameProposal]: ...


def _position(frame: TrajectoryFrame) -> tuple[float, float, float]:
    values = frame.state[:3]
    if len(values) < 3:
        return (0.0, 0.0, 0.0)
    return (values[0], values[1], values[2])


def _displacement(first: TrajectoryFrame, second: TrajectoryFrame) -> float:
    left = _position(first)
    right = _position(second)
    return math.sqrt(sum((right[index] - left[index]) ** 2 for index in range(3)))


def _gripper_value(frame: TrajectoryFrame, gripper_index: int) -> float | None:
    if len(frame.state) <= gripper_index:
        return None
    return float(frame.state[gripper_index])


def field_dictionary_limitation(basis: FieldDictionaryBasis | None) -> str | None:
    """Return why a dictionary cannot support annotation, or None when usable."""
    if basis is None:
        return None
    if basis.status != "resolved":
        return basis.limitation or f"field dictionary status is {basis.status}"
    if basis.declaration_for("observation.state") is None:
        return (
            f"field dictionary {basis.dictionary_id}@{basis.dictionary_version} "
            "has no observation.state declaration"
        )
    if not any(
        declaration.action_target for declaration in basis.declarations
    ):
        return (
            f"field dictionary {basis.dictionary_id}@{basis.dictionary_version} "
            "declares no action_target field"
        )
    return None


def derive_stage_anchors(
    frames: Sequence[TrajectoryFrame],
    *,
    gripper_index: int = 6,
    movement_threshold: float = 0.02,
    field_basis: FieldDictionaryBasis | None = None,
) -> tuple[StageAnchor, ...]:
    """Derive stage intervals from gripper transitions and displacement changes."""
    if not frames:
        return (
            StageAnchor(
                "indeterminate",
                0,
                0,
                0.0,
                0.0,
                False,
                "no trajectory frames were supplied",
                EvidenceRef(),
            ),
        )

    first_frame = frames[0].frame_index
    last_frame = frames[-1].frame_index
    first_time = frames[0].timestamp
    last_time = frames[-1].timestamp
    dictionary_limitation = field_dictionary_limitation(field_basis)
    if dictionary_limitation is not None:
        return (
            StageAnchor(
                "indeterminate",
                first_frame,
                last_frame,
                first_time,
                last_time,
                False,
                dictionary_limitation,
                EvidenceRef(),
            ),
        )

    close_frame: int | None = None
    open_frame: int | None = None
    previous_gripper: float | None = None
    for frame in frames:
        value = _gripper_value(frame, gripper_index)
        if value is None or previous_gripper is None:
            previous_gripper = value
            continue
        if close_frame is None and value <= 0.5 < previous_gripper:
            close_frame = frame.frame_index
        if close_frame is not None and open_frame is None and previous_gripper <= 0.5 < value:
            open_frame = frame.frame_index
        previous_gripper = value

    moving_frames = [
        frames[index].frame_index
        for index in range(1, len(frames))
        if _displacement(frames[index - 1], frames[index]) > movement_threshold
    ]
    move_start = moving_frames[0] if moving_frames else None
    move_end = moving_frames[-1] + 1 if moving_frames else None

    if close_frame is None and open_frame is None and not moving_frames:
        return (
            StageAnchor(
                "indeterminate",
                first_frame,
                last_frame,
                first_time,
                last_time,
                False,
                "no gripper or displacement evidence supports stage boundaries",
                EvidenceRef(),
            ),
        )

    approach_end = close_frame if close_frame is not None else move_start
    approach_supported = approach_end is not None and approach_end > first_frame
    grasp_end = close_frame + 1 if close_frame is not None else approach_end
    grasp_supported = close_frame is not None
    transport_start = grasp_end if grasp_end is not None else first_frame
    transport_end = open_frame if open_frame is not None else move_end
    transport_supported = transport_end is not None and transport_end > transport_start
    release_end = open_frame + 1 if open_frame is not None else transport_end
    release_supported = open_frame is not None
    retreat_start = release_end if release_end is not None else last_frame
    retreat_supported = release_supported and retreat_start <= last_frame

    def seconds(frame_index: int) -> float:
        matches = [frame.timestamp for frame in frames if frame.frame_index == frame_index]
        return matches[0] if matches else last_time

    def anchor(
        name: str,
        start: int | None,
        end: int | None,
        supported: bool,
        limitation: str,
    ) -> StageAnchor:
        start_frame = first_frame if start is None else start
        end_frame = last_frame if end is None else end
        end_frame = max(end_frame, start_frame)
        return StageAnchor(
            name if supported else "indeterminate",
            start_frame,
            end_frame,
            seconds(start_frame),
            seconds(end_frame),
            supported,
            "" if supported else limitation,
            None if supported else EvidenceRef(),
        )

    return (
        anchor("approach", first_frame, approach_end, approach_supported, "no gripper or displacement anchor"),
        anchor("grasp", approach_end, grasp_end, grasp_supported, "no gripper close event"),
        anchor("transport", transport_start, transport_end, transport_supported, "no movement or gripper open event"),
        anchor("release", transport_end, release_end, release_supported, "no gripper open event"),
        anchor("retreat", retreat_start, last_frame, retreat_supported, "no release anchor for the retreat segment"),
    )


def stages_from_anchors(
    anchors: Sequence[StageAnchor],
    producer: ProducerDeclaration,
    *,
    confidence: float = 0.9,
) -> tuple[Stage, ...]:
    return tuple(
        Stage(
            confidence=confidence if anchor.supported else None,
            limitation=anchor.limitation or "deterministic signal anchor",
            producer=producer,
            evidence=anchor.evidence,
            name=anchor.name,
            start_frame=anchor.start_frame,
            end_frame=anchor.end_frame,
            start_seconds=anchor.start_seconds,
            end_seconds=anchor.end_seconds,
        )
        for anchor in anchors
    )


def apply_stage_names(
    stages: Sequence[Stage],
    anchors: Sequence[StageAnchor],
    proposals: Sequence[StageNameProposal],
    producer: ProducerDeclaration,
) -> tuple[Stage, ...]:
    """Apply only proposals whose interval matches a supported deterministic anchor."""
    named: list[Stage] = []
    for stage, anchor in zip(stages, anchors):
        accepted = [
            proposal
            for proposal in proposals
            if proposal.start_frame == anchor.start_frame
            and proposal.end_frame == anchor.end_frame
            and not proposal.stub
        ]
        unsupported = [
            proposal
            for proposal in proposals
            if proposal.start_frame != anchor.start_frame or proposal.end_frame != anchor.end_frame
        ]
        if accepted and anchor.supported:
            limitation = "named by model; boundary confirmed by deterministic anchor"
        elif not anchor.supported:
            limitation = anchor.limitation
        elif unsupported:
            limitation = "model proposed an unsupported boundary; deterministic name kept"
        else:
            limitation = stage.limitation
        named.append(
            Stage(
                confidence=accepted[0].confidence if accepted and anchor.supported else stage.confidence,
                limitation=limitation,
                producer=producer,
                evidence=stage.evidence,
                name=accepted[0].name if accepted and anchor.supported else stage.name,
                start_frame=stage.start_frame,
                end_frame=stage.end_frame,
                start_seconds=stage.start_seconds,
                end_seconds=stage.end_seconds,
            )
        )
    return tuple(named)


def derive_subgoals(
    anchors: Sequence[StageAnchor],
    frames: Sequence[TrajectoryFrame],
    producer: ProducerDeclaration,
    *,
    field_basis: FieldDictionaryBasis | None = None,
) -> tuple[Subgoal, ...]:
    """Record every required subgoal, using indeterminate when evidence is absent."""
    dictionary_limitation = field_dictionary_limitation(field_basis)
    if dictionary_limitation is not None:
        return tuple(
            Subgoal(
                confidence=None,
                limitation=dictionary_limitation,
                producer=producer,
                evidence=EvidenceRef(),
                name=name,
                status="indeterminate",
            )
            for name in ("grasp", "transport", "release")
        )
    by_name = {
        anchor.name: anchor
        for anchor in anchors
        if anchor.supported and anchor.name != "indeterminate"
    }
    moving = any(
        index > 0 and _displacement(frames[index - 1], frames[index]) > 0.02
        for index in range(1, len(frames))
    )
    expectations = (
        ("grasp", "achieved" if moving else "partial"),
        ("transport", "achieved" if moving else "indeterminate"),
        ("release", "achieved"),
    )
    subgoals: list[Subgoal] = []
    for name, supported_status in expectations:
        anchor = by_name.get(name)
        if anchor is None:
            subgoals.append(
                Subgoal(
                    confidence=None,
                    limitation=f"no deterministic evidence supports subgoal {name!r}",
                    producer=producer,
                    evidence=EvidenceRef(),
                    name=name,
                    status="indeterminate",
                )
            )
            continue
        subgoals.append(
            Subgoal(
                confidence=0.9,
                limitation="deterministic stage support",
                producer=producer,
                evidence=anchor.evidence,
                name=name,
                status=supported_status,
                start_frame=anchor.start_frame,
                end_frame=anchor.end_frame,
                start_seconds=anchor.start_seconds,
                end_seconds=anchor.end_seconds,
            )
        )
    return tuple(subgoals)


def derive_outcome(subgoals: Sequence[Subgoal], producer: ProducerDeclaration) -> Outcome:
    """Derive overall result and progress from recorded subgoal statuses."""
    statuses = [subgoal.status for subgoal in subgoals]
    if not statuses:
        return Outcome(
            confidence=None,
            limitation="no subgoal outcomes were recorded",
            producer=producer,
            evidence=EvidenceRef(),
            status="indeterminate",
            progress=0.0,
        )
    achieved = statuses.count("achieved")
    partial = statuses.count("partial")
    failed = statuses.count("failed")
    indeterminate = statuses.count("indeterminate")
    progress = (achieved + 0.5 * partial) / len(statuses)
    if failed:
        status = "failure"
        limitation = "at least one required subgoal failed"
    elif indeterminate:
        status = "indeterminate"
        limitation = "at least one required subgoal is indeterminate"
    elif partial:
        status = "partial"
        limitation = "all subgoals established with partial outcomes"
    else:
        status = "success"
        limitation = "all subgoals achieved"
    return Outcome(
        confidence=0.9 if not indeterminate else None,
        limitation=limitation,
        producer=producer,
        evidence=EvidenceRef(),
        status=status,
        progress=min(1.0, max(0.0, progress)),
    )


@dataclass(frozen=True)
class MistakeObservation:
    type: str
    start_frame: int
    end_frame: int
    start_seconds: float
    end_seconds: float
    evidence: EvidenceRef
    confidence: float | None = 0.9
    limitation: str = "constructed mistake observation"
    recovery: Recovery | None = None


_SUPPORTED_MISTAKE_TYPES = {
    "drop",
    "slip",
    "missed_grasp",
    "ineffective_attempt",
    "repeated_attempt",
    "collision",
}


def annotate_mistakes(
    observations: Sequence[MistakeObservation],
    producer: ProducerDeclaration,
) -> tuple[Mistake, ...]:
    """Annotate evidence-backed mistakes; unsupported types are indeterminate."""
    mistakes: list[Mistake] = []
    for observation in observations:
        supported = observation.type in _SUPPORTED_MISTAKE_TYPES
        limitation = observation.limitation if supported else "mistake type has no deterministic evidence"
        if not supported:
            limitation += f"; unsupported type {observation.type!r}"
        if observation.recovery is None:
            limitation += "; recovery could not be located"
        mistakes.append(
            Mistake(
                confidence=observation.confidence if supported else None,
                limitation=limitation.strip("; "),
                producer=producer,
                evidence=observation.evidence,
                type=observation.type if supported else "indeterminate",
                start_frame=observation.start_frame,
                end_frame=observation.end_frame,
                start_seconds=observation.start_seconds,
                end_seconds=observation.end_seconds,
                recovery=observation.recovery,
            )
        )
    return tuple(mistakes)


def build_execution_score(
    value: float | None,
    producer_name: str | None,
    limitation: str = "no execution score producer was recorded",
) -> ExecutionScore:
    """Carry a score only when a producer actually emitted it."""
    if value is None or not producer_name:
        return ExecutionScore(None, None, limitation)
    return ExecutionScore(value, producer_name, "")


def timeline_inputs(episode_id: str, frames: Sequence[TrajectoryFrame]) -> tuple[str, ...]:
    """Canonical input references recorded on every timeline package."""
    return (
        f"dataset://{episode_id}/frames:{len(frames)}",
        f"dataset://{episode_id}/state",
    )


def as_mapping(value: Mapping[str, Any] | Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}
