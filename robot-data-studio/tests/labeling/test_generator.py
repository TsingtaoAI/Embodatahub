from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace

from robot_data_studio.labeling.generator import (
    MistakeObservation,
    StageNameProposal,
    annotate_mistakes,
    apply_stage_names,
    build_execution_score,
    derive_outcome,
    derive_stage_anchors,
    derive_subgoals,
    resolve_stage_signal_config,
    stages_from_anchors,
    StageSignalConfig,
)
from robot_data_studio.labeling.models import (
    EvidenceRef,
    FieldDeclarationRef,
    FieldDictionaryBasis,
    ProducerDeclaration,
    Recovery,
)


def _producer(kind: str = "deterministic") -> ProducerDeclaration:
    model = "vlm-test" if kind == "model" else None
    version = "v1" if kind == "model" else None
    prompt = "p1" if kind == "model" else None
    return ProducerDeclaration(
        name="stage-producer",
        kind=kind,
        inputs=("observation.state",),
        output="stage",
        confidence_semantics="deterministic anchor strength",
        source="tests",
        model=model,
        model_version=version,
        prompt_version=prompt,
    )


def _frame(index: int, position: float, gripper: float = 1.0):
    from robot_data_studio.labeling.generator import TrajectoryFrame

    return TrajectoryFrame(
        frame_index=index,
        timestamp=index / 10,
        state=(position, 0.0, 0.0, 0.0, 0.0, 0.0, gripper),
        signals={"robot.pose": (position, 0.0, 0.0), "robot.grip": (gripper,)},
    )


def _frames():
    return [
        _frame(0, 0.0, 1.0),
        _frame(1, 0.0, 1.0),
        _frame(2, 0.1, 0.0),
        _frame(3, 0.2, 0.0),
        _frame(4, 0.3, 0.0),
        _frame(5, 0.3, 1.0),
        _frame(6, 0.3, 1.0),
    ]


def _config() -> StageSignalConfig:
    return StageSignalConfig("robot.pose", (0, 1, 2), 0.02, "robot.grip", 0, 0.5)


def test_gripper_events_anchor_stage_boundaries() -> None:
    anchors = derive_stage_anchors(_frames(), signal_config=_config())
    assert [(a.name, a.start_frame, a.end_frame) for a in anchors] == [
        ("approach", 0, 2),
        ("grasp", 2, 3),
        ("transport", 3, 5),
        ("release", 5, 6),
        ("retreat", 6, 6),
    ]
    assert all(anchor.supported for anchor in anchors)


def test_no_frame_does_not_fabricate_boundaries() -> None:
    anchors = derive_stage_anchors([])
    assert len(anchors) == 1
    assert anchors[0].name == "indeterminate"
    assert not anchors[0].supported


def test_unsupported_vlm_boundary_is_discarded() -> None:
    anchors = derive_stage_anchors(_frames(), signal_config=_config())
    stages = stages_from_anchors(anchors, _producer())
    proposals = [
        StageNameProposal(99, 100, "invented", 0.99, "no evidence"),
        StageNameProposal(2, 3, "grasp", 0.8, "confirmed"),
    ]
    named = apply_stage_names(stages, anchors, proposals, _producer("model"))
    assert named[1].name == "grasp"
    assert named[0].name == "approach"
    assert any("unsupported boundary" in item.limitation for item in named)


def test_stub_proposal_is_not_accepted_as_produced() -> None:
    anchors = derive_stage_anchors(_frames(), signal_config=_config())
    stages = stages_from_anchors(anchors, _producer())
    proposals = [StageNameProposal(0, 2, "approach", 0.5, "stub", stub=True)]
    named = apply_stage_names(stages, anchors, proposals, _producer("model"))
    assert named[0].name == "approach"
    assert named[0].confidence == 0.9


def test_subgoals_status_and_outcome_follow_supported_stages() -> None:
    anchors = derive_stage_anchors(_frames(), signal_config=_config())
    subgoals = derive_subgoals(anchors, _frames(), _producer(), signal_config=_config())
    assert [subgoal.status for subgoal in subgoals] == ["achieved", "achieved", "achieved"]
    outcome = derive_outcome(subgoals, _producer())
    assert outcome.status == "success"
    assert outcome.progress == 1.0


def test_missing_evidence_yields_indeterminate_outcome() -> None:
    frames = [_frame(0, 0.0, 1.0), _frame(1, 0.0, 1.0)]
    anchors = derive_stage_anchors(frames, signal_config=StageSignalConfig("robot.pose", (0,), 0.02, "robot.grip", 20, 0.5))
    subgoals = derive_subgoals(anchors, frames, _producer(), signal_config=_config())
    assert [subgoal.name for subgoal in subgoals] == ["grasp", "transport", "release"]
    assert all(subgoal.status == "indeterminate" for subgoal in subgoals)
    assert all(subgoal.confidence is None for subgoal in subgoals)
    outcome = derive_outcome(subgoals, _producer())
    assert outcome.status == "indeterminate"
    assert 0.0 <= outcome.progress <= 1.0


def test_mistake_types_recovery_and_evidence_only() -> None:
    evidence = EvidenceRef(start_frame=2, end_frame=3)
    recovery_evidence = EvidenceRef(start_frame=3, end_frame=4)
    observations = [
        MistakeObservation("drop", 2, 3, 0.2, 0.3, evidence, recovery=None),
        MistakeObservation(
            "slip",
            2,
            3,
            0.2,
            0.3,
            evidence,
            recovery=Recovery(3, 4, 0.3, 0.4, recovery_evidence),
        ),
        MistakeObservation("unknown_type", 2, 3, 0.2, 0.3, evidence),
    ]
    decision = {"status": "review"}
    before = deepcopy(decision)
    mistakes = annotate_mistakes(observations, _producer())
    assert [mistake.type for mistake in mistakes] == ["drop", "slip", "indeterminate"]
    assert mistakes[0].recovery is None
    assert "recovery could not be located" in mistakes[0].limitation
    assert mistakes[1].recovery is not None
    assert mistakes[2].confidence is None
    assert decision == before


def test_execution_score_is_null_without_producer() -> None:
    assert build_execution_score(None, None).value is None
    assert "no execution score producer" in build_execution_score(None, None).limitation
    assert build_execution_score(8.1, "scorer-v1").value == 8.1
    assert build_execution_score(8.1, "scorer-v1").producer_name == "scorer-v1"


def _basis(*, status: str = "resolved") -> FieldDictionaryBasis:
    return FieldDictionaryBasis(
        dictionary_id="rds-canonical-fields",
        dictionary_version="1.0.0",
        dictionary_digest="a" * 64,
        status=status,
        limitation="" if status == "resolved" else "missing observation.state declaration",
        declarations=(
            FieldDeclarationRef("robot.pose", "m", "xyz", 10.0, False),
            FieldDeclarationRef("robot.grip", "ratio", "gripper", 10.0, False),
        ),
    )


def test_resolved_dictionary_basis_keeps_deterministic_anchors() -> None:
    rules = (
        SimpleNamespace(semantics="pose", path="robot.pose", indices=[0, 1, 2], step_threshold=0.02),
        SimpleNamespace(semantics="gripper", path="robot.grip", indices=[0], closed_threshold=0.5),
    )
    config, error = resolve_stage_signal_config(rules, _basis())
    assert error is None
    anchors = derive_stage_anchors(_frames(), signal_config=config)
    assert [anchor.name for anchor in anchors] == [
        "approach",
        "grasp",
        "transport",
        "release",
        "retreat",
    ]
    subgoals = derive_subgoals(anchors, _frames(), _producer(), signal_config=config)
    assert [subgoal.status for subgoal in subgoals] == ["achieved"] * 3


def test_missing_dictionary_declaration_yields_indeterminate_relations() -> None:
    basis = _basis(status="missing_declaration")
    config, error = resolve_stage_signal_config((), basis)
    assert config is None
    anchors = derive_stage_anchors(_frames(), signal_config=config, configuration_error=error)
    assert len(anchors) == 1
    assert anchors[0].name == "indeterminate"
    assert not anchors[0].supported
    assert "missing observation.state declaration" in anchors[0].limitation
    subgoals = derive_subgoals(anchors, _frames(), _producer(), signal_config=config, configuration_error=error)
    assert all(subgoal.status == "indeterminate" for subgoal in subgoals)
    assert all("missing observation.state declaration" in subgoal.limitation for subgoal in subgoals)
    outcome = derive_outcome(subgoals, _producer())
    assert outcome.status == "indeterminate"
