from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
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
from robot_data_studio.quality.model_governance import resolve_review_type_selectors
from robot_data_studio.governance.model import ModelGovernanceService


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


class _RerunProjects:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.executions: list[tuple[int, str]] = []

    def project_artifact_dir(self, project_id: str) -> Path:
        return self.root / "projects" / project_id

    def produce_label_timeline(
        self,
        project_id: str,
        episode_index: int,
        *,
        execution_binding: dict[str, Any],
        publish_current: bool,
    ) -> Any:
        model = execution_binding["model"]
        self.executions.append((episode_index, model))
        if model == "vlm-fail":
            raise ValueError("provider rejected model")
        timeline = {"outcome": {"status": "success"}, "subgoals": [{"id": "s1"}]}
        return SimpleNamespace(
            timeline=timeline,
            reference=f"labels/ep-{episode_index}.json",
            label_version=f"label-v{episode_index}",
            artifact={"producer_versions": {"operator": {"manifest_version": "2.0.0"}}},
            cost_entry={"cost": 0.25, "cost_source": "measured"},
        )

    def episode_cost_entry(self, project_id: str, episode_index: int) -> dict[str, Any]:
        return {"cost": 0.25, "cost_source": "measured"}


def _write_governance_runs(root: Path, project_id: str, runs: list[dict[str, Any]]) -> None:
    path = root / "projects" / project_id / "governance" / "model-governance" / "runs.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"runs": {run["run_id"]: run for run in runs}}), encoding="utf-8")
    path.with_name("gates.json").write_text(
        json.dumps(
            {
                "gates": [
                    {
                        "gate_id": f"gate-{run['run_id']}",
                        "candidate_run_id": run["run_id"],
                        "status": "passed",
                        "corpus_status": "available",
                        "config_version": "gate-v1",
                    }
                    for run in runs
                ]
            }
        ),
        encoding="utf-8",
    )


def test_model_rerun_executes_each_episode_and_records_lineage_cost_and_errors(
    tmp_path: Path,
) -> None:
    projects = _RerunProjects(tmp_path)
    service = ModelGovernanceService(projects)
    source_runs = [
        {
            "run_id": "source-ok",
            "package_id": "pkg-ok",
            "binding": _model_binding().as_dict(),
            "episode_ids": ["ep-1", "ep-2"],
            "items": {},
            "metrics": {},
            "cost": 1.0,
            "producer_versions": {"operator": {"manifest_version": "1.0.0"}},
        }
    ]
    _write_governance_runs(tmp_path, "project-a", source_runs)
    result = service.rerun(
        "project-a",
        {
            "confirmation": {
                "action": "rerun_model_version",
                "target": "project-a/model-governance/reruns",
                "acknowledged": True,
            },
            "reason": "verify real rerun",
            "source_run_id": "source-ok",
        },
        "tester",
    )

    run = result["run"]
    assert projects.executions == [(1, "vlm-a"), (2, "vlm-a")]
    assert run["items"]["ep-1"]["timeline_ref"] == "labels/ep-1.json"
    assert run["metrics"]["completed_episode_rate"] == 1.0
    assert run["cost"] == 0.5
    assert run["executor_mode"] == "production"
    assert run["parent_run_id"] == "source-ok"
    assert run["rerun"]["input_episode_ids"] == ["ep-1", "ep-2"]


def test_multi_model_execution_shares_snapshot_and_keeps_per_model_failure(
    tmp_path: Path,
) -> None:
    projects = _RerunProjects(tmp_path)
    service = ModelGovernanceService(projects)
    first_binding = _model_binding(model="vlm-ok").as_dict()
    failed_binding = _model_binding(model="vlm-fail").as_dict()
    _write_governance_runs(
        tmp_path,
        "project-a",
        [
            {
                "run_id": "source-ok",
                "package_id": "pkg-ok",
                "binding": first_binding,
                "episode_ids": ["ep-1", "ep-2"],
                "items": {},
                "metrics": {},
                "cost": 1.0,
                "producer_versions": {"operator": {"manifest_version": "1.0.0"}},
            },
            {
                "run_id": "source-fail",
                "package_id": "pkg-fail",
                "binding": failed_binding,
                "episode_ids": ["ep-1", "ep-2"],
                "items": {},
                "metrics": {},
                "cost": 1.0,
                "producer_versions": {"operator": {"manifest_version": "1.0.0"}},
            },
        ],
    )

    result = service.run_multi_model_batch(
        "project-a",
        {
            "confirmation": {
                "action": "run_multi_model_batch",
                "target": "project-a/model-governance/multi-model-runs",
                "acknowledged": True,
            },
            "reason": "compare models",
            "source_run_ids": ["source-ok", "source-fail"],
        },
        "tester",
    )

    assert result["input_snapshot"]["episode_ids"] == ["ep-1", "ep-2"]
    assert result["input_snapshot"]["snapshot_id"]
    assert [entry["status"] for entry in result["model_results"]] == ["completed", "failed"]
    assert result["model_results"][1]["errors"][0]["error"] == "provider rejected model"
    assert projects.executions == [(1, "vlm-ok"), (2, "vlm-ok"), (1, "vlm-fail"), (2, "vlm-fail")]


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


def test_review_type_selectors_are_resolved_and_versioned(tmp_path: Path) -> None:
    selectors = resolve_review_type_selectors(
        [
            "event:action_jump",
            "category:recording_fault",
            "severity:error",
            "finding:pose_jump",
            "mistake:contact",
            "slip",
        ]
    )
    by_token = {selector["selector"]: selector for selector in selectors}
    assert by_token["event:action_jump"]["resolved"] == {
        "code": "action_jump",
        "category": "data_quality",
        "severity": "warn",
    }
    assert by_token["category:recording_fault"]["resolved"] == {
        "category": "recording_fault"
    }
    assert by_token["severity:error"]["resolved"]["matched_severities"] == [
        "error",
        "critical",
    ]
    assert by_token["finding:pose_jump"]["resolved"] == {
        "field": "finding.type",
        "equals": "pose_jump",
    }
    assert by_token["mistake:contact"]["resolved"] == {
        "field": "label.mistake_type",
        "equals": "contact",
    }
    assert by_token["slip"]["resolved"]["fields"] == [
        "finding.type",
        "event.code",
        "label.mistake_type",
    ]

    store = GateConfigStore(tmp_path)
    created = store.create(
        "project-1",
        version="g1",
        thresholds={"mistake_recall": 0.9},
        review_types=["event:action_jump", "severity:error", "slip"],
        actor="alice",
        at="2026-01-01T00:00:00Z",
        reason="initial",
    )
    assert created.as_dict()["review_selector_snapshot"] == [
        by_token["event:action_jump"],
        by_token["severity:error"],
        by_token["slip"],
    ]
    assert store.current("project-1").as_dict() == created.as_dict()


@pytest.mark.parametrize(
    "selector",
    [
        "event:unknown_code",
        "category:unknown_category",
        "severity:urgent",
        "finding:",
        "mistake:bad value",
        "unknown:value",
    ],
)
def test_invalid_review_selector_keeps_previous_gate_version(
    tmp_path: Path, selector: str
) -> None:
    store = GateConfigStore(tmp_path)
    store.create(
        "project-1",
        version="g1",
        thresholds={"mistake_recall": 0.9},
        review_types=["contact"],
        actor="alice",
        at="2026-01-01T00:00:00Z",
        reason="initial",
    )
    path = tmp_path / "gate-configs" / "project-1.json"
    original = path.read_text(encoding="utf-8")

    with pytest.raises(GateConfigurationError):
        store.update(
            "project-1",
            version="g2",
            thresholds={"mistake_recall": 0.95},
            review_types=[selector],
            actor="bob",
            at="2026-01-02T00:00:00Z",
            reason="invalid selector",
        )

    assert store.current("project-1").version == "g1"
    assert path.read_text(encoding="utf-8") == original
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
