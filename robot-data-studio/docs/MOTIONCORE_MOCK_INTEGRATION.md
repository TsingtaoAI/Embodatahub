# MotionCore mock integration boundary

This integration validates contracts through a **mock adapter only**. It does not claim a
real MotionCore end-to-end deployment. Every submitted task, pipeline result and imported
artifact carries `mock_non_production`, and mock output is never counted as production
acceptance.

## Submit a scoped, version-bound task

Tasks must bind project, episode list, operator version and model version. An unbound task
is rejected before any call.

```python
from robot_data_studio.quality import (
    MOCK_MARKER,
    MockMotionCoreAdapter,
    TaskBinding,
    UnboundTaskError,
    is_mock_result,
)

binding = TaskBinding(
    project_id="project-1",
    episode_ids=("ep-1", "ep-2"),
    operator_version="op-1",
    model_version="model-1",
)
adapter = MockMotionCoreAdapter()
task = adapter.submit(binding, task_id="task-1", stages=("slam", "vlm"))
assert task.state == "queued"
assert task.marker == MOCK_MARKER
assert is_mock_result(task.as_dict()) is True
try:
    TaskBinding(
        project_id="project-1",
        episode_ids=(),
        operator_version="op-1",
        model_version="model-1",
    )
except UnboundTaskError:
    unbound_rejected = True
else:
    raise AssertionError("unbound task was accepted")
assert unbound_rejected
```

## Reusable pipeline, task states and late artifacts

One dataset command runs the declared stages. An unavailable stage returns an explicit
status with a reason and no fabricated artifact. Cancellation stops consumption; a late
artifact is recorded as `discarded_after_cancel` and not merged into a completed dataset.

```python
from robot_data_studio.quality import (
    PIPELINE_STAGES,
    dispose_in_flight_artifact,
    transition_task,
)

pipeline, stages = adapter.process_dataset(
    dataset_id="dataset-1",
    stages=PIPELINE_STAGES,
    task_id="task-2",
)
runner = transition_task(pipeline, state="running")
cancelled = transition_task(runner, state="cancelled", reason="operator stop")
late = dispose_in_flight_artifact(
    cancelled, stage="vlm", artifact={"frame": 42}
)
assert late.as_dict()["disposition"] == "discarded_after_cancel"
assert stages["vlm"]["status"] == "completed"
assert stages["slam"]["status"] == "completed"
```

## Lineage-preserving artifact import and LeRobot augment round-trip

`mc.*` signals, provenance reference/hash, OOD summary and review status survive import and
augment round-trip. Distilled signals without teacher data or calibration are isolated or
rejected; they are never treated as recorded truth.

```python
from robot_data_studio.quality import (
    ArtifactLineage,
    DerivedSignal,
    build_augment_package,
    import_augment_package,
    import_derived_artifact,
)

lineage = ArtifactLineage(
    provenance_ref="prov-1",
    provenance_hash="c" * 64,
    ood_summary={"rate": 0.01},
    review_status="approved",
)
decision = import_derived_artifact(
    signals=[
        DerivedSignal(
            "mc.action",
            "distilled",
            teacher_ref="teacher-1",
            calibration_ref="cal-1",
        )
    ],
    lineage=lineage,
)
assert decision.status == "accepted"
package = build_augment_package(dataset_id="dataset-1", decision=decision)
restored = import_augment_package(package.as_dict())
assert restored.status == "accepted"
assert restored.signals[0].name == "mc.action"
assert restored.lineage is not None
assert restored.lineage.provenance_hash == "c" * 64
assert restored.lineage.ood_summary == {"rate": 0.01}

incomplete = import_derived_artifact(
    signals=[DerivedSignal("mc.action", "distilled")], lineage=lineage
)
assert incomplete.status == "isolated"
assert any("teacher data" in reason for reason in incomplete.reasons)
```

## Shared GPU admission

MotionCore tasks use the same GPU admission policy as annotation batches. A disallowed card
is rejected at request time; when nothing qualifies the task waits with a stated reason.

```python
from robot_data_studio.quality import GpuAdmissionPolicy, MotionCoreContractError, require_admitted_gpu

policy = GpuAdmissionPolicy(
    allowed_cards={"gpu-a": 16.0}, rejected_cards=("gpu-x",)
)
admitted = require_admitted_gpu(
    task,
    policy=policy,
    requested_card=None,
    available_cards={"gpu-a": 32.0},
)
assert admitted["selected_card"] == "gpu-a"
try:
    require_admitted_gpu(
        task,
        policy=policy,
        requested_card="gpu-x",
        available_cards={"gpu-x": 99.0},
    )
except MotionCoreContractError:
    disallowed_gpu_rejected = True
else:
    raise AssertionError("disallowed GPU was admitted")
assert disallowed_gpu_rejected
```

A real end-to-end MotionCore claim requires deployment shape, interface documentation and
real artifact samples. None of those are present here, so this boundary reports mock
contract validation only.
