from __future__ import annotations

from robot_data_studio.labeling.generator import (
    MistakeObservation,
    StageNameProposal,
    annotate_mistakes,
    apply_stage_names,
    derive_stage_anchors,
    derive_subgoals,
    stages_from_anchors,
)
from robot_data_studio.labeling.instructions import (
    InstructionDeclaration,
    SemanticVerdict,
    StubVerifier,
    UnavailableVerifier,
    decision_unchanged,
    resolve_event_links,
    verify_instructions,
)
from robot_data_studio.labeling.models import EvidenceRef, ProducerDeclaration


def _producer(kind: str = "model") -> ProducerDeclaration:
    model = "vlm-test" if kind == "model" else None
    version = "v1" if kind == "model" else None
    prompt = "p1" if kind == "model" else None
    return ProducerDeclaration(
        name="semantic-producer",
        kind=kind,
        inputs=("frame",),
        output="instruction_verdict",
        confidence_semantics="model confidence",
        source="tests",
        model=model,
        model_version=version,
        prompt_version=prompt,
    )


class _MappingVerifier:
    def __init__(self) -> None:
        self.declarations: list[InstructionDeclaration] = []

    def verify(self, declaration: InstructionDeclaration) -> SemanticVerdict:
        self.declarations.append(declaration)
        outcomes = {
            "one": ("match", 0.95),
            "two": ("partial_match", 0.7),
            "three": ("mismatch", 0.8),
        }
        verdict, confidence = outcomes[declaration.reference]
        return SemanticVerdict(verdict, "checked against frames", confidence, EvidenceRef(frame=1))


def test_three_state_verdicts_and_declared_metadata() -> None:
    verifier = _MappingVerifier()
    declarations = [
        InstructionDeclaration("one", "把杯子放到碗里", "zh", "pick_and_place"),
        InstructionDeclaration("two", "reach the cup", "en", "reach"),
        InstructionDeclaration("three", "place the cup", "en", "place"),
    ]
    results = verify_instructions(declarations, verifier, _producer())
    assert [item.verdict for item in results] == ["match", "partial_match", "mismatch"]
    assert [item.confidence for item in results] == [0.95, 0.7, 0.8]
    assert [item.declared_language for item in results] == ["zh", "en", "en"]
    assert [item.declared_task_type for item in results] == [
        "pick_and_place",
        "reach",
        "place",
    ]
    assert all(verifier.declarations[index] == declaration for index, declaration in enumerate(declarations))


def test_mismatch_is_evidence_only() -> None:
    decision = {"status": "passed"}
    before = dict(decision)
    results = verify_instructions(
        [InstructionDeclaration("three", "place the cup", "en", "place")],
        _MappingVerifier(),
        _producer(),
    )
    assert results[0].verdict == "mismatch"
    assert "evidence only" in results[0].limitation
    assert decision_unchanged(before, decision)


def test_unconfigured_and_unavailable_providers_are_indeterminate() -> None:
    for verifier in (None, UnavailableVerifier("timed out")):
        results = verify_instructions(
            [InstructionDeclaration("one", text="reach", declared_language="en")],
            verifier,
            _producer(),
        )
        assert results[0].verdict == "indeterminate"
        assert results[0].confidence is None
        assert "indeterminate" in results[0].limitation


def test_stub_and_unparseable_results_are_not_produced() -> None:
    stub = verify_instructions(
        [InstructionDeclaration("one")], StubVerifier(), _producer()
    )[0]
    assert stub.verdict == "indeterminate"
    assert "stub" in stub.limitation

    class BadVerifier:
        def verify(self, declaration: InstructionDeclaration) -> SemanticVerdict:
            return SemanticVerdict("unknown", "bad", 1.0)

    bad = verify_instructions([InstructionDeclaration("one")], BadVerifier(), _producer())[0]
    assert bad.verdict == "indeterminate"
    assert "unparseable" in bad.limitation


def test_event_links_split_by_dataset_context() -> None:
    resolved, unresolved = resolve_event_links(
        ["evt-1", "evt-unknown", "evt-2"], {"evt-1", "evt-2"}
    )
    assert resolved == ("evt-1", "evt-2")
    assert unresolved == ("evt-unknown",)


def test_all_semantic_field_kinds_have_explicit_unavailable_state() -> None:
    producer = _producer()
    anchors = derive_stage_anchors([], gripper_index=6)
    stages = stages_from_anchors(anchors, producer)
    assert all(stage.name == "indeterminate" and stage.confidence is None for stage in stages)

    subgoals = derive_subgoals(anchors, [], producer)
    assert all(subgoal.status == "indeterminate" for subgoal in subgoals)

    mistake = annotate_mistakes(
        [MistakeObservation("unknown", 0, 1, 0.0, 0.1, EvidenceRef())], producer
    )[0]
    assert mistake.type == "indeterminate"

    named = apply_stage_names(
        stages,
        anchors,
        [StageNameProposal(0, 0, "approach", 0.5, "stub", stub=True)],
        producer,
    )
    assert all(item.name == "indeterminate" for item in named)
