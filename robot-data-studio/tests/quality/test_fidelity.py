from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from robot_data_studio.quality import (
    FidelityThresholds,
    FidelityThresholdStore,
    ScoredFactor,
    SignalDerivation,
    TrainingPlanError,
    TrainingSpec,
    build_fidelity_dimension,
    build_fidelity_round_report,
    downgrade_reference_scores,
    evaluate_fidelity_release,
    pass_uses_only_recorded_factors,
    plan_training_run,
)


def _signals(derivation: str) -> tuple[SignalDerivation, ...]:
    return (
        SignalDerivation("action", derivation),
        SignalDerivation("wrench", derivation),
    )


def _spec(**overrides: Any) -> TrainingSpec:
    parameters: dict[str, Any] = {
        "corpus_id": "paired",
        "corpus_version": "v1",
        "config": {"model_version": "m1", "lr": 0.01},
        "seed": 42,
        "split_version": "split-v1",
        "teacher_refs": ("teacher-v1",),
        "calibration_ref": "cal-v1",
        "dependency_versions": {"torch": "2.0"},
    }
    parameters.update(overrides)
    return TrainingSpec(**parameters)


def _corpus(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "status": "frozen",
        "purpose": "paired_training",
        "split_version": "split-v1",
        "split": {"train": ["ep-1", "ep-2"], "holdout": ["ep-3"]},
        "episodes": [{"episode_id": f"ep-{n}"} for n in range(1, 4)],
        "content_digest": "a" * 64,
    }
    data.update(overrides)
    return data


def test_recorded_fidelity_uses_real_basis_and_derived_needs_evidence() -> None:
    recorded = build_fidelity_dimension(
        _signals("recorded"), holdout_error=None, ood_summary=None
    )
    assert recorded.status == "recorded"
    assert recorded.basis == "recorded_signals"
    assert len(recorded.evidence_digest or "") == 64

    distilled = build_fidelity_dimension(
        _signals("distilled"), holdout_error=None, ood_summary=None
    )
    assert distilled.status == "unavailable"
    assert set(distilled.unavailable_reasons) == {
        "holdout error for derived signals",
        "OOD evidence for derived signals",
    }
    complete = build_fidelity_dimension(
        _signals("distilled"), holdout_error=0.02, ood_summary={"rate": 0.01}
    )
    assert complete.status == "recorded"
    assert complete.basis == "holdout_and_ood_evidence"
    assert complete.value == 0.02


def test_estimated_actions_downgrade_to_reference_only() -> None:
    factors = [
        ScoredFactor("consistency", 0.95, "action"),
        ScoredFactor("kinematics", 0.90, "wrench"),
    ]
    recorded = downgrade_reference_scores(factors, _signals("recorded"))
    assert pass_uses_only_recorded_factors(recorded) is True
    assert all(not factor.reference_only for factor in recorded)

    estimated = downgrade_reference_scores(factors, _signals("estimated"))
    assert all(factor.reference_only for factor in estimated)
    assert pass_uses_only_recorded_factors(estimated) is False
    assert all("estimated" in (factor.reason or "") for factor in estimated)


def test_training_plan_is_reproducible_and_excludes_holdout() -> None:
    run = plan_training_run(_corpus(), _spec(), run_id="run-1")
    again = plan_training_run(_corpus(), _spec(), run_id="run-2")
    assert run.spec_digest == again.spec_digest
    assert run.corpus_digest == "a" * 64
    assert run.input_episode_ids == ("ep-1", "ep-2")
    assert run.holdout_episode_ids == ("ep-3",)
    assert not set(run.input_episode_ids) & set(run.holdout_episode_ids)
    assert run.as_dict()["artifacts"] == []

    with pytest.raises(TrainingPlanError, match="frozen"):
        plan_training_run(_corpus(status="draft"), _spec(), run_id="bad")
    with pytest.raises(TrainingPlanError, match="split version"):
        plan_training_run(_corpus(split_version="other"), _spec(), run_id="bad")
    with pytest.raises(TrainingPlanError, match="teacher data"):
        plan_training_run(_corpus(), _spec(teacher_refs=()), run_id="bad")


def test_round_report_refuses_pass_claim_without_calibration() -> None:
    run = plan_training_run(_corpus(), _spec(), run_id="run-1")
    metrics = {
        "position_error": 0.01,
        "contact_f1": 0.92,
        "task_buckets": {"pick": 0.9},
        "ood_summary": {"rate": 0.01},
    }
    complete = build_fidelity_round_report(run, _spec(), **metrics)
    assert complete.status == "computed"
    missing_cal = build_fidelity_round_report(
        run, _spec(calibration_ref=""), **metrics
    )
    assert missing_cal.status == "unavailable"
    assert "calibration reference" in missing_cal.unavailable_reasons
    thresholds = FidelityThresholds("f1", 0.05, 0.85, 0.02)
    assert evaluate_fidelity_release(missing_cal, thresholds).status == "unavailable"
    assert evaluate_fidelity_release(complete, thresholds).status == "passed"


def test_threshold_config_blocks_release_and_rolls_back(tmp_path: Path) -> None:
    store = FidelityThresholdStore(tmp_path)
    initial = FidelityThresholds("f1", 0.05, 0.85, 0.02)
    store.create(
        "annotator-1",
        thresholds=initial,
        actor="alice",
        at="2026-01-01T00:00:00Z",
        reason="initial",
    )
    assert store.current("annotator-1") == initial
    run = plan_training_run(_corpus(), _spec(), run_id="run-1")
    report = build_fidelity_round_report(
        run,
        _spec(),
        position_error=0.2,
        contact_f1=0.7,
        task_buckets={"pick": 0.9},
        ood_summary={"rate": 0.5},
    )
    blocked = evaluate_fidelity_release(report, store.current("annotator-1"))
    assert blocked.status == "blocked"
    assert set(blocked.failed_checks) == {"position_error", "contact_f1", "ood_limit"}
    no_config = evaluate_fidelity_release(report, None)
    assert no_config.status == "unavailable"
    assert no_config.config_version is None

    restored = store.rollback(
        "annotator-1",
        version="f1",
        actor="bob",
        at="2026-01-02T00:00:00Z",
        reason="restore",
    )
    assert restored.version == "f1"
