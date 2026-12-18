# Signal fidelity, reference-only scores and annotator training

Fidelity is a separate, exportable dimension. Recorded signals expose a recorded basis;
estimated or distilled signals need holdout error **and** OOD evidence before a fidelity
value is reported. Missing evidence is `unavailable` with the missing items named, never a
default high score.

```python
from robot_data_studio.quality import (
    ScoredFactor,
    SignalDerivation,
    build_fidelity_dimension,
    downgrade_reference_scores,
    pass_uses_only_recorded_factors,
)

recorded_signals = (
    SignalDerivation("action", "recorded"),
    SignalDerivation("wrench", "recorded"),
)
fidelity = build_fidelity_dimension(
    recorded_signals, holdout_error=None, ood_summary=None
)
assert fidelity.status == "recorded"
assert fidelity.basis == "recorded_signals"

distilled = build_fidelity_dimension(
    (SignalDerivation("action", "distilled"),),
    holdout_error=None,
    ood_summary=None,
)
assert distilled.status == "unavailable"
assert "holdout error for derived signals" in distilled.unavailable_reasons

factors = (
    ScoredFactor("consistency", 0.95, "action"),
    ScoredFactor("kinematics", 0.90, "wrench"),
)
estimated = downgrade_reference_scores(
    factors, (SignalDerivation("action", "estimated"),)
)
assert all(item.reference_only for item in estimated)
assert pass_uses_only_recorded_factors(estimated) is False
assert pass_uses_only_recorded_factors(
    downgrade_reference_scores(factors, recorded_signals)
) is True
```

`EpisodeQualityScorer` carries this dimension into each quality result. Signal derivations
come from provenance declarations, never from inference; without declared signals the
result is `unavailable` rather than a high score. Explicit `estimated`/`distilled` action
signals downgrade consistency and kinematic scores to reference-only, and a reference-only
result cannot stay `passed`. The dimension and downgrade reasons are exported with the
episode quality result in the archive report.

```text
from robot_data_studio.quality import EpisodeQualityScorer

result = EpisodeQualityScorer().score_episode(
    reader,
    episode_index,
    duration_seconds,
    nominal_duration,
    config,
    filter_episode,
    signal_derivations={"action": "estimated"},
)
assert result.fidelity is not None
assert result.fidelity.status == "unavailable"
assert all(item.reference_only for item in result.reference_only_factors)
assert result.status != "passed"
```

## Reproducible training on a frozen paired corpus

Training records the corpus version, configuration, seed, split, teacher data, calibration
reference and dependency versions. The holdout set never enters the training input. The same
inputs and configuration produce the same traceable spec digest.

```python
from robot_data_studio.quality import (
    TrainingSpec,
    build_fidelity_round_report,
    evaluate_fidelity_release,
    plan_training_run,
)

corpus = {
    "status": "frozen",
    "purpose": "paired_training",
    "split_version": "split-v1",
    "split": {"train": ["ep-1", "ep-2"], "holdout": ["ep-3"]},
    "content_digest": "a" * 64,
}
spec = TrainingSpec(
    corpus_id="paired",
    corpus_version="v1",
    config={"model_version": "annotator-m1"},
    seed=42,
    split_version="split-v1",
    teacher_refs=("teacher-v1",),
    calibration_ref="cal-v1",
    dependency_versions={"torch": "2.0"},
)
run = plan_training_run(corpus, spec, run_id="run-1")
assert run.input_episode_ids == ("ep-1", "ep-2")
assert "ep-3" not in run.input_episode_ids
assert run.holdout_episode_ids == ("ep-3",)

metrics = {
    "position_error": 0.01,
    "contact_f1": 0.92,
    "task_buckets": {"pick": 0.9},
    "ood_summary": {"rate": 0.01},
}
report = build_fidelity_round_report(run, spec, **metrics)
assert report.status == "computed"
without_calibration = build_fidelity_round_report(
    run,
    TrainingSpec(**{**spec.as_dict(), "calibration_ref": ""}),
    **metrics,
)
assert without_calibration.status == "unavailable"
```

## Versioned thresholds and release gates

Thresholds come from versioned configuration. Missing configuration or a report with
missing evidence returns `unavailable`; a failing version is `blocked` with the failed
checks recorded. No hardcoded default threshold is used.

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from robot_data_studio.quality import (
    FidelityThresholds,
    FidelityThresholdStore,
    evaluate_fidelity_release,
)

thresholds = FidelityThresholds(
    version="f1", position_error_max=0.05, contact_f1_min=0.85, ood_limit=0.02
)
assert evaluate_fidelity_release(report, thresholds).status == "passed"
assert evaluate_fidelity_release(report, None).status == "unavailable"
assert evaluate_fidelity_release(without_calibration, thresholds).status == "unavailable"

with TemporaryDirectory() as directory:
    store = FidelityThresholdStore(Path(directory))
    store.create(
        "annotator-1",
        thresholds=thresholds,
        actor="alice",
        at="2026-01-01T00:00:00Z",
        reason="initial",
    )
    assert store.current("annotator-1").version == "f1"
    restored = store.rollback(
        "annotator-1",
        version="f1",
        actor="bob",
        at="2026-01-02T00:00:00Z",
        reason="restore",
    )
    assert restored.version == "f1"
```

Fixture runs validate the pipeline only. Without a frozen recorded-action plus video corpus
and real calibration, no production fidelity or accuracy claim is emitted.
