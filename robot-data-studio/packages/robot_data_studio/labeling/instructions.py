"""Three-state instruction verification with explicit unavailable semantics."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from .models import EvidenceRef, InstructionVerification, ProducerDeclaration

_VERDICTS = {"match", "partial_match", "mismatch", "indeterminate"}


@dataclass(frozen=True)
class InstructionDeclaration:
    reference: str
    text: str = ""
    declared_language: str | None = None
    declared_task_type: str | None = None


@dataclass(frozen=True)
class SemanticVerdict:
    verdict: str
    reason: str
    confidence: float | None
    evidence: EvidenceRef = field(default_factory=EvidenceRef)
    stub: bool = False
    available: bool = True
    cause: str | None = None


class SemanticVerifier(Protocol):
    def verify(self, declaration: InstructionDeclaration) -> SemanticVerdict: ...


class UnavailableVerifier:
    """Stand-in for an unconfigured, timed-out or unparseable provider."""

    def __init__(self, cause: str = "vlm provider unavailable") -> None:
        self.cause = cause

    def verify(self, declaration: InstructionDeclaration) -> SemanticVerdict:
        return SemanticVerdict(
            "indeterminate",
            "semantic instruction verification could not run",
            None,
            available=False,
            cause=self.cause,
        )


class StubVerifier:
    """Provider returning a default result that was not produced from the episode."""

    def verify(self, declaration: InstructionDeclaration) -> SemanticVerdict:
        return SemanticVerdict(
            "match",
            "default result",
            0.5,
            stub=True,
        )


def _unavailable_item(
    declaration: InstructionDeclaration,
    producer: ProducerDeclaration,
    cause: str,
) -> InstructionVerification:
    return InstructionVerification(
        confidence=None,
        limitation=f"instruction verdict is indeterminate: {cause}",
        producer=producer,
        evidence=EvidenceRef(),
        reference=declaration.reference,
        verdict="indeterminate",
        reason="semantic verification did not produce a usable result",
        declared_language=declaration.declared_language,
        declared_task_type=declaration.declared_task_type,
    )


def verify_instructions(
    declarations: Sequence[InstructionDeclaration],
    verifier: SemanticVerifier | None,
    producer: ProducerDeclaration,
) -> tuple[InstructionVerification, ...]:
    """Verify each instruction against frames and state; never infer metadata values."""
    results: list[InstructionVerification] = []
    for declaration in declarations:
        if verifier is None:
            results.append(_unavailable_item(declaration, producer, "vlm provider is not configured"))
            continue
        try:
            verdict = verifier.verify(declaration)
        except Exception as error:  # noqa: BLE001 - provider failures must be explicit
            results.append(_unavailable_item(declaration, producer, f"vlm provider failed: {error}"))
            continue
        if not verdict.available:
            cause = verdict.cause or "vlm provider unavailable"
            results.append(_unavailable_item(declaration, producer, cause))
            continue
        if verdict.stub:
            results.append(_unavailable_item(declaration, producer, "provider returned a stub result"))
            continue
        if verdict.verdict not in _VERDICTS:
            results.append(_unavailable_item(declaration, producer, "unparseable verdict"))
            continue
        limitation = (
            "semantic mismatch is evidence only and does not change the cleaning decision"
            if verdict.verdict == "mismatch"
            else "semantic verification is evidence only"
        )
        results.append(
            InstructionVerification(
                confidence=verdict.confidence,
                limitation=limitation,
                producer=producer,
                evidence=verdict.evidence,
                reference=declaration.reference,
                verdict=verdict.verdict,
                reason=verdict.reason,
                declared_language=declaration.declared_language,
                declared_task_type=declaration.declared_task_type,
            )
        )
    return tuple(results)


def resolve_event_links(
    event_ids: Sequence[str],
    known_event_ids: set[str] | frozenset[str],
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Split event links into resolved and unresolved IDs at the service boundary."""
    resolved = tuple(event_id for event_id in event_ids if event_id in known_event_ids)
    unresolved = tuple(event_id for event_id in event_ids if event_id not in known_event_ids)
    return resolved, unresolved


def decision_unchanged(before: Any, after: Any) -> bool:
    """Mismatch and mistake annotations are evidence only; decisions must be untouched."""
    return before == after
