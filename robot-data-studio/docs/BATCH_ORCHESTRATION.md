# Cleaning and annotation batch execution, budget pause and GPU admission

Annotation batches are queued with an explicit scope, priority and concurrency limit. A job
without a non-empty, unique episode set is rejected. Over-limit jobs stay `queued` with a
reason instead of implicitly running in parallel.

Each job declares `execution_target` (`cleaning` or `labeling`), a `target_version`
and a `config_version`. Resuming a configured job calls the project cleaning or
labeling pipeline once per episode. Cleaning jobs resolve `config_version` through
the project's versioned cleaning configurations; the resolved configuration is the
one passed to the cleaning pipeline. A missing or invalid version fails each episode
with `failure_stage="configuration"` and an explicit `error_context`, never falling
back to a default `CleaningConfig`. Its record stores the executor mode, target
version and actual result version. An episode error records the failed target and
error context, then the batch continues with later episodes. Only production records
count toward production completion. The mock executor is explicitly marked `mock`
and never counts as a production completion.

Cleaning configuration versions are registered immutably per project:

- `PUT /api/projects/{project_id}/cleaning/configs/{config_version}` registers a
  configuration version and returns it; reusing a version with different content
  returns 409, and an unsupported version name returns 400.
- `GET /api/projects/{project_id}/cleaning/configs/{config_version}` resolves a
  registered version and returns 404 when it is not registered.

Cost preflight reuses the existing token-based estimator and runs **before** any model call.
It prices only unfinished episodes. When the estimate exceeds the remaining budget the job
is `paused` with no call, no result and no cost entry. Continuing an over-budget job records
the actor, time and accepted estimate; none of these records rewrites a previous decision.

```python
from robot_data_studio.quality import (
    BatchState,
    BudgetAcceptance,
    create_batch_job,
    pause_for_budget,
    preflight_budget,
    accept_budget,
)

running = create_batch_job(
    job_id="batch-1",
    project_id="project-1",
    episode_ids=("ep-1", "ep-2"),
    config_version="config-v1",
    execution_target="cleaning",
    target_version="clean-v1",
    priority=50,
    concurrency_limit=2,
)
assert running.status == "running"
queued = create_batch_job(
    job_id="batch-2",
    project_id="project-1",
    episode_ids=("ep-3",),
    config_version="config-v1",
    execution_target="labeling",
    target_version="label-v1",
    priority=10,
    concurrency_limit=1,
    active_count=1,
)
assert queued.status == "queued"
assert "concurrency limit" in queued.reason

state = BatchState(job=running)
blocked = preflight_budget(
    pending_estimates={"ep-1": 1.0, "ep-2": 3.0}, budget=3.0
)
assert blocked.status == "paused"
paused = pause_for_budget(state, blocked)
assert paused.job.status == "paused"
assert paused.records == ()
continued = accept_budget(
    paused,
    BudgetAcceptance("batch-1", 4.0, "alice", "2026-01-01T00:00:00Z"),
)
assert continued.job.status == "running"
assert continued.budget_acceptances[0].actor == "alice"
resume_estimate = preflight_budget(
    pending_estimates={"ep-1": 1.0, "ep-2": 3.0},
    budget=3.0,
    accepted_estimate=4.0,
)
assert resume_estimate.status == "ready"
```

The batch creation API requires the execution target and its target version in addition
to the existing configuration version:

```json
{
  "execution_target": "labeling",
  "target_version": "label-v3",
  "config_version": "config-v1",
  "episode_ids": ["ep-0", "ep-1"]
}
```

## Idempotent resume, bounded retry and cancellation

Every submitted episode has an immutable processing record. A completed record and its cost
entry are never duplicated on resume; retries are bounded and a failed submission before the
model call is not billed. Cancelling stops new submissions but an in-flight call is recorded
with its **actual** completed or failed result, never disguised as cancelled.

```python
from robot_data_studio.quality import (
    BatchState,
    EpisodeProcessingRecord,
    MockExecutor,
    MockOutcome,
    cancel_batch,
    resume_batch,
)

completed = EpisodeProcessingRecord(
    episode_id="ep-1",
    attempt=1,
    status="completed",
    result_version="v1",
    cost_entry={"cost": 1.5},
    billed=True,
    executor_mode="production",
)
state = BatchState(job=running, records=(completed,))
ep2_result = MockOutcome(
    episode_id="ep-2",
    status="completed",
    result_version="v2",
    cost_entry={"cost": 2.0},
)
executor = MockExecutor({"ep-2": ep2_result})
result = resume_batch(state, executor=executor, max_attempts=2)
assert result.skipped_completed == ("ep-1",)
assert result.state.cost_total() == 3.5
again = resume_batch(result.state, executor=executor, max_attempts=2)
assert again.submitted == ()
assert again.state.cost_total() == 3.5

in_flight = BatchState(
    job=running,
    records=(
        completed,
        EpisodeProcessingRecord("ep-2", 1, "submitted"),
    ),
)
cancelled = cancel_batch(
    in_flight,
    actor="bob",
    at="2026-01-02T00:00:00Z",
    reason="operator stop",
    in_flight={"ep-2": ep2_result},
)
assert cancelled.job.status == "cancelled"
assert cancelled.cancellation["actor"] == "bob"
assert cancelled.cost_total() == 3.5
```

## Shared GPU admission and mock executor states

GPU selection goes through one policy with an allowed set, a rejected set and a memory
threshold. An explicitly disallowed card is rejected at creation; when no allowed card
qualifies the job waits with a stated reason. A mock executor can be injected for tests;
its records include `executor_mode: "mock"`, never invoke a training launcher, and are
excluded from `production_completed_episode_ids`.

```python
from robot_data_studio.quality import (
    GpuAdmissionError,
    GpuAdmissionPolicy,
    apply_gpu_decision,
    executor_state,
)

policy = GpuAdmissionPolicy(
    allowed_cards={"gpu-a": 16.0, "gpu-b": 8.0},
    rejected_cards=("gpu-x",),
)
waiting = policy.resolve(requested_card="gpu-a", available_cards={"gpu-a": 4.0})
assert waiting[1] == "waiting"
waiting_state = apply_gpu_decision(state, waiting)
assert waiting_state.job.status == "waiting_gpu"
assert executor_state(waiting_state) == "queued"

admitted = policy.resolve(requested_card=None, available_cards={"gpu-b": 12.0})
assert admitted[0] == "gpu-b"
admitted_state = apply_gpu_decision(waiting_state, admitted)
assert admitted_state.job.status == "running"
try:
    apply_gpu_decision(
        state,
        policy.resolve(requested_card="gpu-x", available_cards={"gpu-x": 99.0}),
    )
except GpuAdmissionError:
    disallowed_rejected = True
else:
    raise AssertionError("rejected GPU was admitted")
assert disallowed_rejected
```

The mock only reports `queued`, `running`, `failed`, `cancelled`, `resumed` and `completed`.
It produces no production acceptance result and never marks a mock run as a real end-to-end
integration.
