"""Standard-library data model for the LabelTimeline v1 contract.

Nothing in this package imports FastAPI, Pydantic, storage or network clients.
Boundary adapters convert these records to and from JSON at the service edge.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class EvidenceRef:
    frame: int | None = None
    start_frame: int | None = None
    end_frame: int | None = None
    start_seconds: float | None = None
    end_seconds: float | None = None
    artifact_ref: str | None = None
    resolved: bool = True
    unresolved_references: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "frame": self.frame,
            "start_frame": self.start_frame,
            "end_frame": self.end_frame,
            "start_seconds": self.start_seconds,
            "end_seconds": self.end_seconds,
            "artifact_ref": self.artifact_ref,
            "resolved": self.resolved,
            "unresolved_references": list(self.unresolved_references),
        }


@dataclass(frozen=True)
class ProducerDeclaration:
    name: str
    kind: str
    inputs: tuple[str, ...]
    output: str
    confidence_semantics: str
    source: str
    model: str | None = None
    model_version: str | None = None
    prompt_version: str | None = None
    taxonomy_version: str = "label-timeline-v1"

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind,
            "inputs": list(self.inputs),
            "output": self.output,
            "confidence_semantics": self.confidence_semantics,
            "provenance": {
                "source": self.source,
                "model": self.model,
                "model_version": self.model_version,
                "prompt_version": self.prompt_version,
                "taxonomy_version": self.taxonomy_version,
            },
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> ProducerDeclaration:
        """Restore a declared producer from a stored package envelope."""
        provenance = raw.get("provenance") or {}
        return cls(
            name=str(raw["name"]),
            kind=str(raw["kind"]),
            inputs=tuple(str(item) for item in raw["inputs"]),
            output=str(raw["output"]),
            confidence_semantics=str(raw["confidence_semantics"]),
            source=str(provenance.get("source", "unknown")),
            model=provenance.get("model"),
            model_version=provenance.get("model_version"),
            prompt_version=provenance.get("prompt_version"),
            taxonomy_version=str(provenance.get("taxonomy_version", "label-timeline-v1")),
        )


@dataclass(frozen=True)
class AnnotationItem:
    confidence: float | None
    limitation: str
    producer: ProducerDeclaration
    evidence: EvidenceRef

    def base_dict(self) -> dict[str, Any]:
        return {
            "confidence": self.confidence,
            "limitation": self.limitation,
            "producer": self.producer.as_dict(),
            "evidence": self.evidence.as_dict(),
        }


@dataclass(frozen=True)
class Stage(AnnotationItem):
    name: str = "indeterminate"
    start_frame: int = 0
    end_frame: int = 0
    start_seconds: float = 0.0
    end_seconds: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        return {
            **self.base_dict(),
            "name": self.name,
            "start_frame": self.start_frame,
            "end_frame": self.end_frame,
            "start_seconds": self.start_seconds,
            "end_seconds": self.end_seconds,
        }


@dataclass(frozen=True)
class Subgoal(AnnotationItem):
    name: str = ""
    status: str = "indeterminate"
    start_frame: int = 0
    end_frame: int = 0
    start_seconds: float = 0.0
    end_seconds: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        return {
            **self.base_dict(),
            "name": self.name,
            "status": self.status,
            "start_frame": self.start_frame,
            "end_frame": self.end_frame,
            "start_seconds": self.start_seconds,
            "end_seconds": self.end_seconds,
        }


@dataclass(frozen=True)
class Recovery:
    start_frame: int
    end_frame: int
    start_seconds: float
    end_seconds: float
    evidence: EvidenceRef

    def as_dict(self) -> dict[str, Any]:
        return {
            "start_frame": self.start_frame,
            "end_frame": self.end_frame,
            "start_seconds": self.start_seconds,
            "end_seconds": self.end_seconds,
            "evidence": self.evidence.as_dict(),
        }


@dataclass(frozen=True)
class Mistake(AnnotationItem):
    type: str = "indeterminate"
    start_frame: int = 0
    end_frame: int = 0
    start_seconds: float = 0.0
    end_seconds: float = 0.0
    recovery: Recovery | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            **self.base_dict(),
            "type": self.type,
            "start_frame": self.start_frame,
            "end_frame": self.end_frame,
            "start_seconds": self.start_seconds,
            "end_seconds": self.end_seconds,
            "recovery": self.recovery.as_dict() if self.recovery else None,
        }


@dataclass(frozen=True)
class InstructionVerification(AnnotationItem):
    reference: str = ""
    verdict: str = "indeterminate"
    reason: str = ""
    declared_language: str | None = None
    declared_task_type: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            **self.base_dict(),
            "reference": self.reference,
            "verdict": self.verdict,
            "reason": self.reason,
            "declared_language": self.declared_language,
            "declared_task_type": self.declared_task_type,
        }


@dataclass(frozen=True)
class Outcome(AnnotationItem):
    status: str = "indeterminate"
    progress: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        return {**self.base_dict(), "status": self.status, "progress": self.progress}


@dataclass(frozen=True)
class ExecutionScore:
    value: float | None = None
    producer_name: str | None = None
    limitation: str = "no execution score producer was recorded"

    def as_dict(self) -> dict[str, Any]:
        return {
            "value": self.value,
            "producer_name": self.producer_name,
            "limitation": self.limitation,
        }


@dataclass(frozen=True)
class FieldDeclarationRef:
    """Dictionary declaration basis consumed by annotation production."""

    path: str
    unit: str
    axis: str
    sampling_rate_hz: float
    action_target: bool

    def as_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "unit": self.unit,
            "axis": self.axis,
            "sampling_rate_hz": self.sampling_rate_hz,
            "action_target": self.action_target,
        }


@dataclass(frozen=True)
class FieldDictionaryBasis:
    """Optional additive dictionary reference recorded on produced timelines."""

    dictionary_id: str | None
    dictionary_version: str | None
    dictionary_digest: str | None
    status: str
    limitation: str = ""
    declarations: tuple[FieldDeclarationRef, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "dictionary_id": self.dictionary_id,
            "dictionary_version": self.dictionary_version,
            "dictionary_digest": self.dictionary_digest,
            "status": self.status,
            "limitation": self.limitation,
            "declarations": [item.as_dict() for item in self.declarations],
        }

    def declaration_for(self, path: str) -> FieldDeclarationRef | None:
        for declaration in self.declarations:
            if declaration.path == path:
                return declaration
        return None


@dataclass(frozen=True)
class ObjectStateTransition(AnnotationItem):
    """One evidence-backed object state transition."""

    status: str = "indeterminate"
    from_state: str | None = None
    to_state: str | None = None
    start_frame: int = 0
    end_frame: int = 0
    start_seconds: float = 0.0
    end_seconds: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        return {
            **self.base_dict(),
            "status": self.status,
            "from_state": self.from_state,
            "to_state": self.to_state,
            "start_frame": self.start_frame,
            "end_frame": self.end_frame,
            "start_seconds": self.start_seconds,
            "end_seconds": self.end_seconds,
        }


@dataclass(frozen=True)
class ObjectStateRecord:
    object_id: str
    category: str
    transitions: tuple[ObjectStateTransition, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "object_id": self.object_id,
            "category": self.category,
            "transitions": [item.as_dict() for item in self.transitions],
        }


@dataclass(frozen=True)
class TargetFrameRecord(AnnotationItem):
    object_id: str = ""
    kind: str = "first_target"
    status: str = "unavailable"
    frame: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            **self.base_dict(),
            "object_id": self.object_id,
            "kind": self.kind,
            "status": self.status,
            "frame": self.frame,
        }


@dataclass(frozen=True)
class MultimodalEvidenceRecord:
    evidence_id: str
    modality: str
    sensor_id: str
    reference_kind: str
    evidence: EvidenceRef
    signal_path: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "modality": self.modality,
            "sensor_id": self.sensor_id,
            "reference_kind": self.reference_kind,
            "signal_path": self.signal_path,
            "evidence": self.evidence.as_dict(),
        }


@dataclass(frozen=True)
class LabelTimeline:
    episode_id: str
    label_version: str
    artifact_ref: str
    producer_identity: str
    canonical_inputs: tuple[str, ...]
    stages: tuple[Stage, ...] = ()
    subgoals: tuple[Subgoal, ...] = ()
    mistakes: tuple[Mistake, ...] = ()
    outcome: Outcome | None = None
    execution_score: ExecutionScore = field(default_factory=ExecutionScore)
    linked_event_ids: tuple[str, ...] = ()
    instruction_verifications: tuple[InstructionVerification, ...] = ()
    field_dictionary: FieldDictionaryBasis | None = None
    object_states: tuple[ObjectStateRecord, ...] | None = None
    target_frames: tuple[TargetFrameRecord, ...] | None = None
    multimodal_evidence: tuple[MultimodalEvidenceRecord, ...] | None = None

    def as_dict(self) -> dict[str, Any]:
        document: dict[str, Any] = {
            "view": "v1",
            "episode_id": self.episode_id,
            "label_version": self.label_version,
            "artifact_ref": self.artifact_ref,
            "producer_identity": self.producer_identity,
            "canonical_inputs": list(self.canonical_inputs),
            "stages": [item.as_dict() for item in self.stages],
            "subgoals": [item.as_dict() for item in self.subgoals],
            "mistakes": [item.as_dict() for item in self.mistakes],
            "outcome": self.outcome.as_dict() if self.outcome else {
                "confidence": None,
                "limitation": "no outcome evidence was recorded",
                "producer": ProducerDeclaration(
                    name="deterministic-outcome",
                    kind="deterministic",
                    inputs=("subgoals",),
                    output="outcome",
                    confidence_semantics="derived from subgoal statuses",
                    source="label-timeline-service",
                ).as_dict(),
                "evidence": EvidenceRef().as_dict(),
                "status": "indeterminate",
                "progress": 0.0,
            },
            "execution_score": self.execution_score.as_dict(),
            "linked_event_ids": list(self.linked_event_ids),
            "instruction_verifications": [item.as_dict() for item in self.instruction_verifications],
        }
        if self.field_dictionary is not None:
            document["field_dictionary"] = self.field_dictionary.as_dict()
        if self.object_states is not None:
            document["object_states"] = [item.as_dict() for item in self.object_states]
        if self.target_frames is not None:
            document["target_frames"] = [item.as_dict() for item in self.target_frames]
        if self.multimodal_evidence is not None:
            document["multimodal_evidence"] = [
                item.as_dict() for item in self.multimodal_evidence
            ]
        return document


def legacy_view(episode_id: str, subtasks: list[dict[str, Any]], missing: tuple[str, ...]) -> dict[str, Any]:
    """Build a read-only legacy view that never mutates stored subtasks."""
    return {
        "view": "legacy",
        "episode_id": episode_id,
        "subtasks": subtasks,
        "missing_v1_fields": list(missing),
    }
