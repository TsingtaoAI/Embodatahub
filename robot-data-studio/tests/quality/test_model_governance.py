from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from robot_data_studio.quality import (
    NOT_APPLICABLE,
    BatchMismatchError,
    DeprecatedVersionError,
    GateConfigStore,
    GateConfigurationError,
    InvalidVersionBindingError,
    ModelGovernanceError,
    ModelLifecycle,
    ModelResult,
    UnresolvedVersionError,
    VersionRegistry,
    bind_versions,
    build_rerun_plan,
    compare_models_on_batch,
    diff_annotation_versions,
    evaluate_regression_gate,
)


def _model_binding(**overrides: Any) -> Any:
    declaration = {
        "kind": "model",
        "model": "vlm-a",
        "model_version": "m1",
        "prompt_version": "p1",
        "taxonomy_version": "t1",
        "batch_version": "b1",
    }
    declaration.update(overrides)
    return bind_versions(declaration)


def _result(binding: Any, *, items: dict[str, dict[str, Any]], cost: float) -> ModelResult:
    return ModelResult(
        binding=binding,
        episode_ids=("ep-1", "ep-2"),
        items=items,
        cost=cost,
    )


def test_model_binding_requires_complete_versions() -> None:
    binding = _model_binding()
    assert binding.as_dict() == {
        "kind": "model",
        "model": "vlm-a",
        "model_version": "m1",
        "prompt_version": "p1",
        "taxonomy_version": "t1",
        "batch_version": "b1",
    }
    assert len(binding.version_fingerprint()) == 64
    incomplete = {
        "kind": "model",
        "model": "vlm-a",
        "prompt_version": "p1",
        "taxonomy_version": "t1",
        "batch_version": "b1",
    }
    with pytest.raises(InvalidVersionBindingError, match="model_version"):
        bind_versions(incomplete)


def test_deterministic_binding_records_not_applicable() -> None:
    binding = bind_versions(
        {
            "kind": "deterministic",
            "taxonomy_version": "t1",
            "batch_version": "b1",
        }
    )
    assert binding.model == NOT_APPLICABLE
    assert binding.model_version == NOT_APPLICABLE
    assert binding.prompt_version == NOT_APPLICABLE
    assert binding.taxonomy_version == "t1"
    with pytest.raises(InvalidVersionBindingError, match="must not declare model"):
        bind_versions(
            {
                "kind": "deterministic",
                "model": "vlm-a",
                "taxonomy_version": "t1",
                "batch_version": "b1",
            }
        )


def test_unavailable_version_is_rejected_without_default() -> None:
    registry = VersionRegistry(
        model_versions={"vlm-a": frozenset({"m1"})},
        prompt_versions=frozenset({"p1"}),
        taxonomy_versions=frozenset({"t1"}),
        batch_versions=frozenset({"b1"}),
    )
    binding = _model_binding(model_version="retired")
    assert any("vlm-a@retired" in item for item in registry.unresolved(binding))
    with pytest.raises(UnresolvedVersionError, match="vlm-a@retired"):
        registry.require_resolved(binding)
    registry.require_resolved(_model_binding())


def test_batch_comparison_reports_agreement_and_differences() -> None:
    first = _result(
        _model_binding(model="vlm-a"),
        items={
            "sub-1": {
                "status": "success",
                "evidence": {"artifact_ref": "a"},
            }
        },
        cost=3.0,
    )
    second = _result(
        _model_binding(model="vlm-b"),
        items={
            "sub-1": {
                "status": "failure",
                "evidence": {"artifact_ref": "b"},
            }
        },
        cost=4.0,
    )
    report = compare_models_on_batch([first, second])
    assert report.episode_ids == ("ep-1", "ep-2")
    assert report.compared_items == 1
    assert report.agreeing_items == 0
    assert report.agreement == 0
    assert len(report.differences) == 2
    status_change = next(item for item in report.differences if item.field == "status")
    assert status_change.item_id == "sub-1"
    assert status_change.before == "success"
    assert status_change.after == "failure"
    evidence_change = next(
        item for item in report.differences if item.field == "evidence"
    )
    assert evidence_change.before_evidence == {"artifact_ref": "a"}
    assert evidence_change.after_evidence == {"artifact_ref": "b"}
    assert report.costs == {"vlm-a@m1": 3.0, "vlm-b@m1": 4.0}
    assert report.as_dict()["bindings"]["vlm-a@m1"]["model"] == "vlm-a"


def test_different_episode_sets_cannot_be_compared() -> None:
    first = _result(_model_binding(model="vlm-a"), items={}, cost=1.0)
    second = ModelResult(
        binding=_model_binding(model="vlm-b"),
        episode_ids=("ep-3",),
        items={},
        cost=1.0,
    )
    with pytest.raises(BatchMismatchError, match="different episode sets"):
        compare_models_on_batch([first, second])


def test_rerun_reuses_recorded_versions_and_keeps_old_package() -> None:
    registry = VersionRegistry(
        model_versions={"vlm-a": frozenset({"m1"})},
        prompt_versions=frozenset({"p1"}),
        taxonomy_versions=frozenset({"t1"}),
        batch_versions=frozenset({"b1"}),
    )
    binding = _model_binding()
    plan = build_rerun_plan(binding, registry=registry, package_id="package-v2")
    assert plan.available is True
    assert plan.package_id == "package-v2"
    assert plan.binding == binding
    assert plan.as_dict()["reason"] is None

    retired = build_rerun_plan(
        _model_binding(model_version="retired"),
        registry=registry,
        package_id="package-v3",
    )
    assert retired.available is False
    assert any("vlm-a@retired" in item for item in retired.unavailable_versions)
    assert retired.binding.model_version == "retired"


def test_annotation_diff_keeps_stable_identity_and_before_after_evidence() -> None:
    before = {
        "sub-1": {"status": "success", "evidence": {"ref": "old"}},
        "sub-2": {"status": "failure"},
    }
    after = {
        "sub-1": {"status": "failure", "evidence": {"ref": "new"}},
        "sub-3": {"status": "success"},
    }
    diff = diff_annotation_versions(
        before,
        after,
        before_binding=_model_binding(model="vlm-a"),
        after_binding=_model_binding(model="vlm-b"),
    )
    assert diff.added == ("sub-3",)
    assert diff.removed == ("sub-2",)
    assert diff.unchanged == ()
    assert len(diff.changed) == 2
    status_change = next(item for item in diff.changed if item.field == "status")
    assert status_change.before == "success"
    assert status_change.after == "failure"
    assert status_change.before_binding["model"] == "vlm-a"
    assert status_change.after_binding["model"] == "vlm-b"
    evidence_change = next(item for item in diff.changed if item.field == "evidence")
    assert evidence_change.before_evidence == {"ref": "old"}
    assert evidence_change.after_evidence == {"ref": "new"}


def test_model_lifecycle_deprecates_rolls_back_and_audits() -> None:
    lifecycle = ModelLifecycle.empty().register(
        "vlm-a", "m1", actor="alice", at="2026-01-01T00:00:00Z", reason="baseline"
    )
    lifecycle = lifecycle.register(
        "vlm-a", "m2", actor="alice", at="2026-01-02T00:00:00Z", reason="candidate"
    )
    assert lifecycle.active_version("vlm-a") == "m2"
    lifecycle = lifecycle.deprecate(
        "vlm-a", "m2", actor="bob", at="2026-01-03T00:00:00Z", reason="regression"
    )
    with pytest.raises(DeprecatedVersionError, match="not usable"):
        lifecycle.require_usable("vlm-a", "m2")
    lifecycle.require_usable("vlm-a", "m1")
    rolled, target = lifecycle.rollback(
        "vlm-a", actor="bob", at="2026-01-04T00:00:00Z", reason="restore baseline"
    )
    assert target == "m1"
    assert rolled.active_version("vlm-a") == "m1"
    assert [audit.action for audit in rolled.audits] == [
        "register",
        "register",
        "deprecate",
        "rollback",
    ]
    assert [audit.model for audit in rolled.audits] == ["vlm-a"] * 4


def test_gate_config_versioning_and_rollback_preserve_history(tmp_path: Path) -> None:
    store = GateConfigStore(tmp_path)
    first = store.create(
        "project-1",
        version="g1",
        thresholds={"mistake_recall": 0.9},
        review_types=["contact"],
        actor="alice",
        at="2026-01-01T00:00:00Z",
        reason="initial",
    )
    assert first.thresholds["mistake_recall"] == 0.9
    store.update(
        "project-1",
        version="g2",
        thresholds={"mistake_recall": 0.95},
        review_types=["contact", "slip"],
        actor="bob",
        at="2026-01-02T00:00:00Z",
        reason="tighten",
    )
    assert store.current("project-1").version == "g2"
    restored = store.rollback(
        "project-1",
        version="g1",
        actor="carol",
        at="2026-01-03T00:00:00Z",
        reason="revert",
    )
    assert restored.version == "g1"
    assert restored.thresholds["mistake_recall"] == 0.9
    assert [audit.action for audit in store.audits("project-1")] == [
        "create",
        "update",
        "rollback",
    ]
    with pytest.raises(GateConfigurationError, match="not retained"):
        store.rollback(
            "project-1",
            version="missing",
            actor="carol",
            at="2026-01-03T00:00:00Z",
            reason="invalid",
        )


def test_regression_gate_blocks_degradation_and_missing_inputs() -> None:
    frozen = {"corpus_id": "golden", "version": "v1", "frozen": True}
    unavailable = evaluate_regression_gate(
        corpus=None,
        baseline={"mistake_recall": 0.9},
        candidate={"mistake_recall": 0.8},
        thresholds={"mistake_recall": 0.05},
        baseline_version="v1",
        candidate_version="v2",
    )
    assert unavailable.status == "unavailable"
    assert unavailable.as_dict()["degraded_metrics"] == []

    blocked = evaluate_regression_gate(
        corpus=frozen,
        baseline={"mistake_recall": 0.9},
        candidate={"mistake_recall": 0.8},
        thresholds={"mistake_recall": 0.05},
        baseline_version="v1",
        candidate_version="v2",
    )
    assert blocked.status == "blocked"
    assert blocked.degraded_metrics == ("mistake_recall",)
    assert blocked.corpus_ref == "v1"

    passed = evaluate_regression_gate(
        corpus=frozen,
        baseline={"mistake_recall": 0.9},
        candidate={"mistake_recall": 0.88},
        thresholds={"mistake_recall": 0.05},
        baseline_version="v1",
        candidate_version="v2",
    )
    assert passed.status == "passed"
    assert passed.as_dict()["metrics"]["mistake_recall"] == {
        "baseline": 0.9,
        "candidate": 0.88,
    }

    missing_config = evaluate_regression_gate(
        corpus=frozen,
        baseline={"mistake_recall": 0.9},
        candidate={"mistake_recall": 0.8},
        thresholds=None,
        baseline_version="v1",
        candidate_version="v2",
    )
    assert missing_config.status == "unavailable"
    assert "threshold" in missing_config.reason


def test_governance_errors_share_a_base() -> None:
    assert issubclass(BatchMismatchError, ModelGovernanceError)
    assert issubclass(UnresolvedVersionError, ModelGovernanceError)


def test_regression_gate_accepts_real_frozen_corpus(tmp_path: Path) -> None:
    from robot_data_studio.quality import GoldenCorpusStore

    store = GoldenCorpusStore(tmp_path)
    store.create_version(
        "golden",
        "v1",
        purpose="quality_labels",
        episodes=[
            {"episode_id": "ep-1", "stage_boundaries": [], "subgoals": []}
        ],
        annotators=["alice"],
        annotated_at="2026-01-01T00:00:00Z",
        source="fixture",
    )
    frozen = store.freeze("golden", "v1", frozen_at="2026-01-02T00:00:00Z")
    result = evaluate_regression_gate(
        corpus=frozen,
        baseline={"mistake_recall": 0.9},
        candidate={"mistake_recall": 0.8},
        thresholds={"mistake_recall": 0.05},
        baseline_version="v1",
        candidate_version="v2",
    )
    assert result.status == "blocked"
    assert result.corpus_ref == "v1"
