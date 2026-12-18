# Model governance: versions, comparison, rerun, diff, lifecycle and gates

Model-driven annotation runs bind a concrete version set before execution. Deterministic
producers bind only taxonomy and batch versions and record `model` and `prompt` as
`not_applicable`. An unavailable version is rejected; the current default is never used
as a silent substitute. Historical results are never rewritten.

## Bind versions and reject unavailable ones

```python
from robot_data_studio.quality import (
    NOT_APPLICABLE,
    UnresolvedVersionError,
    VersionRegistry,
    bind_versions,
)

model_binding = bind_versions(
    {
        "kind": "model",
        "model": "vlm-a",
        "model_version": "m1",
        "prompt_version": "p1",
        "taxonomy_version": "t1",
        "batch_version": "b1",
    }
)
deterministic_binding = bind_versions(
    {"kind": "deterministic", "taxonomy_version": "t1", "batch_version": "b1"}
)
assert deterministic_binding.model == NOT_APPLICABLE
assert deterministic_binding.prompt_version == NOT_APPLICABLE

registry = VersionRegistry(
    model_versions={"vlm-a": frozenset({"m1"})},
    prompt_versions=frozenset({"p1"}),
    taxonomy_versions=frozenset({"t1"}),
    batch_versions=frozenset({"b1"}),
)
registry.require_resolved(model_binding)
try:
    retired = bind_versions(
        {
            "kind": "model",
            "model": "vlm-a",
            "model_version": "retired",
            "prompt_version": "p1",
            "taxonomy_version": "t1",
            "batch_version": "b1",
        }
    )
    registry.require_resolved(retired)
except UnresolvedVersionError as error:
    unavailable_version = str(error)
else:
    raise AssertionError("unavailable version was accepted")

assert "vlm-a@retired" in unavailable_version
```

## Compare models on the same batch and rerun recorded versions

```python
from robot_data_studio.quality import (
    BatchMismatchError,
    ModelResult,
    build_rerun_plan,
    compare_models_on_batch,
)

first = ModelResult(
    binding=model_binding,
    episode_ids=("ep-1", "ep-2"),
    items={"sub-1": {"status": "success", "evidence": {"ref": "a"}}},
    cost=3.0,
)
second = ModelResult(
    binding=bind_versions({**model_binding.as_dict(), "model": "vlm-b"}),
    episode_ids=("ep-1", "ep-2"),
    items={"sub-1": {"status": "failure", "evidence": {"ref": "b"}}},
    cost=4.0,
)
comparison = compare_models_on_batch([first, second])
assert comparison.compared_items == 1
assert comparison.agreement == 0
assert {entry.field for entry in comparison.differences} == {"status", "evidence"}
assert comparison.costs == {"vlm-a@m1": 3.0, "vlm-b@m1": 4.0}

different_batch = ModelResult(
    binding=bind_versions({**model_binding.as_dict(), "model": "vlm-c"}),
    episode_ids=("ep-9",),
    items={},
    cost=1.0,
)
try:
    compare_models_on_batch([first, different_batch])
except BatchMismatchError:
    cross_batch_rejected = True
else:
    raise AssertionError("different episode sets were compared as one batch")
assert cross_batch_rejected

rerun = build_rerun_plan(model_binding, registry=registry, package_id="package-v2")
assert rerun.available is True
assert rerun.binding == model_binding
assert rerun.package_id != "package-v1"
```

## Diff annotations, manage lifecycle and gate releases

```python
from robot_data_studio.quality import (
    GateConfigStore,
    ModelLifecycle,
    diff_annotation_versions,
    evaluate_regression_gate,
)

changed = diff_annotation_versions(
    {"sub-1": {"status": "success", "evidence": {"ref": "old"}}},
    {"sub-1": {"status": "failure", "evidence": {"ref": "new"}}, "sub-2": {}},
    before_binding=model_binding,
    after_binding=second.binding,
)
assert changed.added == ("sub-2",)
assert changed.removed == ()
assert {entry.field for entry in changed.changed} == {"status", "evidence"}

lifecycle = ModelLifecycle.empty().register(
    "vlm-a", "m1", actor="alice", at="2026-01-01T00:00:00Z", reason="baseline"
)
lifecycle = lifecycle.deprecate(
    "vlm-a", "m1", actor="bob", at="2026-01-02T00:00:00Z", reason="regression"
)
assert lifecycle.active_version("vlm-a") is None
assert lifecycle.audits[-1].action == "deprecate"

frozen = {"corpus_id": "golden", "version": "v1", "frozen": True}
regression = evaluate_regression_gate(
    corpus=frozen,
    baseline={"mistake_recall": 0.9},
    candidate={"mistake_recall": 0.8},
    thresholds={"mistake_recall": 0.05},
    baseline_version="v1",
    candidate_version="v2",
)
assert regression.status == "blocked"
assert regression.degraded_metrics == ("mistake_recall",)

no_golden = evaluate_regression_gate(
    corpus=None,
    baseline={"mistake_recall": 0.9},
    candidate={"mistake_recall": 0.8},
    thresholds={"mistake_recall": 0.05},
    baseline_version="v1",
    candidate_version="v2",
)
assert no_golden.status == "unavailable"
assert no_golden.as_dict()["degraded_metrics"] == []
```

Gate thresholds are versioned configuration, stored with actor, time and reason. Rollback
restores a retained version and appends an audit record without rewriting past decisions.
The 50-episode golden corpus is not yet available, so a regression gate without a frozen
corpus stays `unavailable`/`blocked` and never emits a release permission.

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from robot_data_studio.quality import GateConfigurationError, GateConfigStore

with TemporaryDirectory() as directory:
    store = GateConfigStore(Path(directory))
    store.create(
        "project-1",
        version="g1",
        thresholds={"mistake_recall": 0.90},
        review_types=["contact"],
        actor="alice",
        at="2026-01-01T00:00:00Z",
        reason="initial",
    )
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
    assert [audit.action for audit in store.audits("project-1")] == [
        "create",
        "update",
        "rollback",
    ]
    try:
        store.rollback(
            "project-1",
            version="missing",
            actor="carol",
            at="2026-01-03T00:00:00Z",
            reason="invalid",
        )
    except GateConfigurationError:
        missing_config_rejected = True
    else:
        raise AssertionError("missing gate config version was accepted")
    assert missing_config_rejected
```
