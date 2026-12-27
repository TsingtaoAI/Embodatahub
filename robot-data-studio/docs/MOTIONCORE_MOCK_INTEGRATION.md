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
assert task.as_dict()["mode"] == "mock"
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

## Runtime mode resolution

Mock and production modes are resolved separately. Mock outputs carry both
`mode: mock` and the `mock_non_production` marker. Production returns
`unavailable` with `not_configured` when the endpoint or credential is missing;
with configuration present, it returns `unavailable` with
`protocol_unconfirmed` until written provider confirmation is recorded. The
resolver does not fall back from production to mock.

```python
from robot_data_studio.quality import resolve_motioncore_mode

runtime = resolve_motioncore_mode(
    "production",
    endpoint="https://motioncore.example",
    credential="configured-secret",
    protocol_confirmed=False,
)
assert runtime.status == "unavailable"
assert runtime.reason == "protocol_unconfirmed"
assert runtime.mode == "production"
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

## Production HTTP contract and confirmation gate

The production adapter implements the proposed v1 endpoints from
`contracts/motioncore/v1/CONTRACT.md`: submit a scoped task, query state, cancel
with an actor and reason, and fetch an artifact with SHA-256. Submission sends
`Authorization: Bearer` and `Idempotency-Key: client_task_id`, and retries on
timeout or 5xx only with that same key, up to three attempts with bounded
backoff. After an ambiguous submission outcome it queries
`GET /v1/tasks?client_task_id=...` before resubmitting: an existing task is
returned, a 404 allows a retry with the same key, and a failed lookup is
reported as `ambiguous_submission` without resubmitting, so no duplicate
task or cost is created. GET, cancel and artifact requests also retry only for
timeouts and 5xx, with at most three attempts and bounded backoff. 4xx
responses are returned as explicit HTTP failures without retry. Unknown states
and malformed responses are `protocol_error`; artifact hash mismatches are
`artifact_hash_mismatch`.

Task and artifact results record `mode: production`. Cancellation records the
requesting actor and reason and sends both upstream. Downloaded artifacts
include the remote task and artifact IDs, SHA-256 and lineage. A valid artifact
that arrives after confirmed cancellation is marked `discarded_after_cancel`.
Credentials are kept in the Authorization header and are not copied into
response objects, lineage or error messages.

The provider has not confirmed the proposed contract in writing. Therefore
production remains unavailable even when a URL and credential are configured;
the adapter refuses construction until confirmation is recorded. No production
request falls back to mock. The two unavailable cases are distinct:

RDS resolves the configured runtime from `RDS_MOTIONCORE_MODE` (default
`production`), `RDS_MOTIONCORE_ENDPOINT`, `RDS_MOTIONCORE_CREDENTIAL` and the
written confirmation file (`RDS_MOTIONCORE_CONFIRMATION`, defaulting to
`contracts/motioncore/v1/confirmation.json`). `GET
/api/projects/{project_id}/motioncore/runtime` reports the resolved mode,
reason, endpoint/credential/protocol availability and recorded task states.
`POST /api/projects/{project_id}/motioncore/tasks` and the task poll, cancel and
artifact endpoints are gated by that resolution: while production is
unavailable they return `unavailable` with the reason and submit nothing, and
mock mode accepts no production task submission.

```python
from robot_data_studio.quality import resolve_motioncore_mode

not_configured = resolve_motioncore_mode(
    "production", endpoint=None, credential=None, protocol_confirmed=False
)
protocol_pending = resolve_motioncore_mode(
    "production",
    endpoint="https://motioncore.example",
    credential="configured-secret",
    protocol_confirmed=False,
)
assert not_configured.status == "unavailable"
assert not_configured.reason == "not_configured"
assert protocol_pending.status == "unavailable"
assert protocol_pending.reason == "protocol_unconfirmed"
assert protocol_pending.mode == "production"
```
