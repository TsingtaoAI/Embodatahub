from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from robot_data_studio.quality import (
    EXECUTOR_STATES,
    BatchState,
    BudgetAcceptance,
    EpisodeProcessingRecord,
    EpisodeStateError,
    GpuAdmissionError,
    GpuAdmissionPolicy,
    InvalidBatchLimitError,
    MissingScopeError,
    MockExecutor,
    MockOutcome,
    accept_budget,
    apply_gpu_decision,
    cancel_batch,
    create_batch_job,
    executor_state,
    pause_for_budget,
    preflight_budget,
    resume_batch,
)


def _job(**overrides: Any) -> Any:
    parameters: dict[str, Any] = {
        "job_id": "batch-1",
        "project_id": "project-1",
        "episode_ids": ("ep-1", "ep-2"),
        "config_version": "config-v1",
        "execution_target": "cleaning",
        "target_version": "clean-v2",
        "priority": 50,
        "concurrency_limit": 2,
    }
    parameters.update(overrides)
    return create_batch_job(**parameters)


def _state(**overrides: Any) -> BatchState:
    parameters: dict[str, Any] = {"job": _job()}
    parameters.update(overrides)
    return BatchState(**parameters)


def _completed(episode_id: str, cost: float = 1.0) -> EpisodeProcessingRecord:
    return EpisodeProcessingRecord(
        episode_id=episode_id,
        attempt=1,
        status="completed",
        result_version="v1",
        cost_entry={"cost": cost, "episode_index": episode_id},
        billed=True,
        executor_mode="production",
        target_version="clean-v2",
        job_id="batch-1",
    )


def test_batch_requires_scope_and_records_queue_limits() -> None:
    running = _job()
    assert running.status == "running"
    queued = _job(active_count=2)
    assert queued.status == "queued"
    assert "concurrency limit" in (queued.reason or "")
    with pytest.raises(MissingScopeError, match="unique episode ids"):
        _job(episode_ids=())
    with pytest.raises(MissingScopeError, match="unique episode ids"):
        _job(episode_ids=("ep-1", "ep-1"))
    with pytest.raises(InvalidBatchLimitError, match="concurrency_limit"):
        _job(concurrency_limit=0)


def test_preflight_excludes_completed_and_pauses_before_calls() -> None:
    decision = preflight_budget(
        pending_estimates={"ep-2": 2.0},
        budget=3.0,
    )
    assert decision.status == "ready"
    assert decision.estimate == 2.0
    blocked = preflight_budget(
        pending_estimates={"ep-1": 1.0, "ep-2": 3.0},
        budget=3.0,
    )
    assert blocked.status == "paused"
    assert blocked.reason is not None
    paused = pause_for_budget(_state(), blocked)
    assert paused.job.status == "paused"
    assert paused.job.reason == blocked.reason
    assert paused.records == ()
    accepted = accept_budget(
        paused,
        BudgetAcceptance("batch-1", 4.0, "alice", "2026-01-01T00:00:00Z"),
    )
    assert accepted.job.status == "running"
    assert accepted.budget_acceptances[0].actor == "alice"
    assert accepted.budget_acceptances[0].estimate == 4.0
    covered = preflight_budget(
        pending_estimates={"ep-1": 1.0, "ep-2": 3.0},
        budget=3.0,
        accepted_estimate=4.0,
    )
    assert covered.status == "ready"


def test_resume_skips_completed_records_and_cost() -> None:
    state = _state(records=(_completed("ep-1", 1.5),))
    executor = MockExecutor(
        {
            "ep-2": MockOutcome(
                episode_id="ep-2",
                status="completed",
                result_version="v2",
                cost_entry={"cost": 2.0, "episode_index": "ep-2"},
            )
        }
    )
    result = resume_batch(state, executor=executor, max_attempts=2)
    assert result.skipped_completed == ("ep-1",)
    assert result.submitted == ("ep-2",)
    assert sum(1 for record in result.state.records if record.episode_id == "ep-1") == 1
    assert result.state.cost_total() == 3.5
    assert result.state.job.status == "running"
    assert result.state.production_completed() == frozenset({"ep-1"})

    second = resume_batch(result.state, executor=executor, max_attempts=2)
    assert second.skipped_completed == ("ep-1", "ep-2")
    assert second.submitted == ()
    assert second.state.cost_total() == 3.5


def test_resume_scopes_completion_and_cost_to_target_version() -> None:
    old_target = EpisodeProcessingRecord(
        episode_id="ep-1",
        attempt=1,
        status="completed",
        result_version="clean-v1",
        cost_entry={"cost": 1.0},
        billed=True,
        executor_mode="production",
        target_version="clean-v1",
        job_id="batch-1",
    )
    state = _state(records=(old_target,))
    executor = MockExecutor(
        {
            episode_id: MockOutcome(
                episode_id=episode_id,
                status="completed",
                result_version="clean-v2",
                cost_entry={"cost": 2.0},
            )
            for episode_id in ("ep-1", "ep-2")
        }
    )

    result = resume_batch(state, executor=executor, max_attempts=2)

    assert result.skipped_completed == ()
    assert result.submitted == ("ep-1", "ep-2")
    ep1_records = [record for record in result.state.records if record.episode_id == "ep-1"]
    assert [record.target_version for record in ep1_records] == ["clean-v1", "clean-v2"]
    assert ep1_records[-1].idempotency_key == ("batch-1", "ep-1", "clean-v2", 1)
    assert result.state.cost_total() == 5.0

    repeated = resume_batch(result.state, executor=executor, max_attempts=2)
    assert repeated.skipped_completed == ("ep-1", "ep-2")
    assert repeated.submitted == ()
    assert repeated.state.cost_total() == 5.0


def test_resume_retries_failure_once_and_keeps_failure_context_queryable() -> None:
    failed = EpisodeProcessingRecord(
        episode_id="ep-1",
        attempt=1,
        status="failed",
        error="operator unavailable",
        executor_mode="production",
        target_version="clean-v2",
        failure_stage="labeling",
        error_context={"provider": "local-operator"},
        job_id="batch-1",
    )
    result = resume_batch(
        _state(records=(failed,)),
        executor=MockExecutor(
            {
                "ep-1": MockOutcome(
                    episode_id="ep-1",
                    status="completed",
                    result_version="clean-v2",
                    cost_entry={"cost": 1.25},
                )
            }
        ),
        max_attempts=2,
    )
    retried = [record for record in result.state.records if record.episode_id == "ep-1"]
    assert [record.attempt for record in retried] == [1, 2]
    assert retried[-1].idempotency_key == ("batch-1", "ep-1", "clean-v2", 2)
    assert retried[-1].cost_entry == {"cost": 1.25}
    assert result.state.cost_total() == 1.25
    assert result.state.as_dict()["records"][0]["failure_stage"] == "labeling"
    assert result.state.as_dict()["records"][0]["error_context"] == {
        "provider": "local-operator"
    }


def test_batch_rejects_duplicate_idempotency_keys() -> None:
    record = _completed("ep-1")
    with pytest.raises(EpisodeStateError, match="duplicate episode processing idempotency key"):
        _state(records=(record, record))


def test_resume_enforces_retry_limit_without_billing_failures() -> None:
    failed = EpisodeProcessingRecord(
        episode_id="ep-2",
        attempt=1,
        status="failed",
        error="provider error",
        target_version="clean-v2",
        job_id="batch-1",
    )
    state = _state(records=(failed,))
    result = resume_batch(
        state,
        executor=MockExecutor({}),
        max_attempts=1,
    )
    assert "ep-2" in result.exhausted
    assert result.state.job.status == "running"
    failed_records = [
        record
        for record in result.state.records
        if record.episode_id == "ep-2" and record.status == "failed"
    ]
    assert failed_records[-1].error == "provider error"
    assert all(not record.billed for record in failed_records)


def test_resume_requires_explicit_budget_acceptance_and_preflights_before_calls() -> None:
    estimates = {"ep-1": 2.0, "ep-2": 2.0}
    executor = MockExecutor(
        {
            "ep-1": MockOutcome(
                episode_id="ep-1",
                status="completed",
                result_version="v2",
                cost_entry={"cost": 2.0},
            ),
            "ep-2": MockOutcome(
                episode_id="ep-2",
                status="completed",
                result_version="v2",
                cost_entry={"cost": 2.0},
            ),
        }
    )
    paused = pause_for_budget(
        _state(),
        preflight_budget(pending_estimates=estimates, budget=3.0),
    )
    with pytest.raises(EpisodeStateError, match="explicit budget acceptance"):
        resume_batch(paused, executor=executor)
    assert paused.records == ()

    blocked = resume_batch(
        _state(),
        executor=executor,
        pending_estimates=estimates,
        budget=3.0,
    )
    assert blocked.submitted == ()
    assert blocked.state.job.status == "paused"
    assert blocked.state.records == ()
    assert blocked.state.job.reason is not None

    accepted = accept_budget(
        blocked.state,
        BudgetAcceptance("batch-1", 4.0, "alice", "2026-01-01T00:00:00Z"),
    )
    resumed = resume_batch(
        accepted,
        executor=executor,
        pending_estimates=estimates,
        budget=3.0,
    )
    assert resumed.submitted == ("ep-1", "ep-2")
    assert resumed.state.job.status == "running"
    assert resumed.state.production_completed() == frozenset()


def test_resume_does_not_duplicate_exhausted_marker() -> None:
    state = _state(
        records=(
            _completed("ep-1"),
            EpisodeProcessingRecord(
                episode_id="ep-2",
                attempt=1,
                status="failed",
                error="provider error",
                target_version="clean-v2",
                job_id="batch-1",
            ),
        )
    )
    first = resume_batch(state, executor=MockExecutor({}), max_attempts=1)
    assert first.exhausted == ("ep-2",)
    second = resume_batch(first.state, executor=MockExecutor({}), max_attempts=1)
    assert second.exhausted == ("ep-2",)
    markers = [
        record
        for record in second.state.records
        if record.episode_id == "ep-2"
        and record.status == "failed"
    ]
    assert len(markers) == 1
    assert second.exhausted == ("ep-2",)


def test_cancellation_records_in_flight_outcome_honestly() -> None:
    state = _state(records=(_completed("ep-1"),))
    cancelled = cancel_batch(
        state,
        actor="alice",
        at="2026-01-01T00:00:00Z",
        reason="operator stop",
        in_flight={
            "ep-2": MockOutcome(
                episode_id="ep-2",
                status="completed",
                result_version="v2",
                cost_entry={"cost": 2.0},
            )
        },
    )
    assert cancelled.job.status == "cancelled"
    assert cancelled.cancellation is not None
    assert cancelled.cancellation["actor"] == "alice"
    ep2 = [record for record in cancelled.records if record.episode_id == "ep-2"]
    assert len(ep2) == 1
    assert ep2[0].status == "completed"
    assert ep2[0].billed is True
    assert cancelled.cost_total() == 3.0

    no_flight = cancel_batch(
        _state(),
        actor="bob",
        at="2026-01-02T00:00:00Z",
        reason="stop",
    )
    assert all(record.status == "cancelled" for record in no_flight.records)
    assert all(not record.billed for record in no_flight.records)


def test_cancellation_uses_actual_attempt_numbers() -> None:
    state = _state(
        records=(
                EpisodeProcessingRecord(
                    "ep-1", 1, "failed", error="provider error", target_version="clean-v2",
                    job_id="batch-1",
                ),
                EpisodeProcessingRecord(
                    "ep-1", 2, "submitted", target_version="clean-v2", job_id="batch-1"
                ),
                EpisodeProcessingRecord(
                    "ep-2", 1, "failed", error="provider error", target_version="clean-v2",
                    job_id="batch-1",
                ),
        )
    )
    cancelled = cancel_batch(
        state,
        actor="alice",
        at="2026-01-01T00:00:00Z",
        reason="operator stop",
        in_flight={
            "ep-1": MockOutcome(
                episode_id="ep-1",
                status="completed",
                result_version="v3",
                cost_entry={"cost": 1.0},
            )
        },
    )
    ep1 = [record for record in cancelled.records if record.episode_id == "ep-1"]
    assert ep1[-1].attempt == 2
    assert ep1[-1].status == "completed"
    ep2 = [record for record in cancelled.records if record.episode_id == "ep-2"]
    assert ep2[-1].attempt == 2
    assert ep2[-1].status == "cancelled"


def test_gpu_admission_selects_rejects_and_waits() -> None:
    policy = GpuAdmissionPolicy(
        allowed_cards={"gpu-a": 16.0, "gpu-b": 8.0},
        rejected_cards=("gpu-x",),
    )
    selected, status, rationale = policy.resolve(
        requested_card=None, available_cards={"gpu-b": 12.0}
    )
    assert selected == "gpu-b"
    assert status == "admitted"
    assert "threshold" in rationale

    with pytest.raises(GpuAdmissionError, match="rejected set"):
        apply_gpu_decision(
            _state(),
            policy.resolve(requested_card="gpu-x", available_cards={"gpu-x": 99.0}),
        )
    outside = policy.resolve(
        requested_card="gpu-z", available_cards={"gpu-z": 99.0}
    )
    assert outside[1] == "rejected"
    waiting = policy.resolve(
        requested_card="gpu-a", available_cards={"gpu-a": 4.0}
    )
    assert waiting[1] == "waiting"
    waiting_state = apply_gpu_decision(_state(), waiting)
    assert waiting_state.job.status == "waiting_gpu"
    assert waiting_state.gpu_decision is not None
    assert waiting_state.gpu_decision["selected_card"] is None
    admitted_state = apply_gpu_decision(
        waiting_state,
        policy.resolve(requested_card=None, available_cards={"gpu-a": 32.0}),
    )
    assert admitted_state.job.status == "running"
    assert admitted_state.gpu_decision["selected_card"] == "gpu-a"


def test_mock_executor_states_are_explicit() -> None:
    assert set(EXECUTOR_STATES) == {
        "queued",
        "running",
        "failed",
        "cancelled",
        "resumed",
        "completed",
    }
    state = _state()
    assert executor_state(state) == "queued"
    state = _state(budget_acceptances=(BudgetAcceptance("batch-1", 1.0, "a", "t"),))
    assert executor_state(state) == "resumed"
    state = _state(records=(EpisodeProcessingRecord("ep-1", 1, "submitted"),))
    assert executor_state(state) == "running"
    assert executor_state(cancel_batch(state, actor="a", at="t", reason="r")) == "cancelled"


def test_batch_store_round_trips_additive_state(tmp_path: Path) -> None:
    from robot_data_studio.quality import BatchStore

    store = BatchStore(tmp_path)
    state = _state(records=(_completed("ep-1", 1.5),))
    store.save(state)
    loaded = store.load("batch-1")
    assert loaded.job.status == state.job.status
    assert loaded.records[0].cost_entry == {"cost": 1.5, "episode_index": "ep-1"}
    assert loaded.records[0].idempotency_key == ("batch-1", "ep-1", "clean-v2", 1)
    result = resume_batch(
        loaded,
        executor=MockExecutor(
            {
                "ep-2": MockOutcome(
                    episode_id="ep-2",
                    status="completed",
                    result_version="v2",
                    cost_entry={"cost": 2.0},
                )
            }
        ),
        max_attempts=2,
    )
    store.save(result.state)
    again = store.load("batch-1")
    assert again.cost_total() == 3.5
    assert again.job.status == "running"
    assert again.production_completed() == frozenset({"ep-1"})

    failed = EpisodeProcessingRecord(
        episode_id="ep-2",
        attempt=1,
        status="failed",
        error="operator unavailable",
        executor_mode="production",
        target_version="clean-v2",
        failure_stage="labeling",
        error_context={"provider": "local-operator"},
        job_id="batch-1",
    )
    store.save(_state(records=(failed,)))
    persisted_failure = store.load("batch-1").records[0]
    assert persisted_failure.failure_stage == "labeling"
    assert persisted_failure.error_context == {"provider": "local-operator"}
    assert persisted_failure.idempotency_key == ("batch-1", "ep-2", "clean-v2", 1)
