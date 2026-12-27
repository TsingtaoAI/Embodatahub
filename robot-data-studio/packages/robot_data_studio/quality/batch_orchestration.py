"""Queued project batches with execution mode, budget pause and GPU admission.

Every state transition is explicit and additive. Completed episode processing
records and their costs are never rewritten; resume only schedules unfinished
work. Real and mock executors carry distinct mode labels.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Protocol

JOB_STATUSES = (
    "queued",
    "running",
    "paused",
    "waiting_gpu",
    "cancelled",
    "completed",
    "failed",
)
EPISODE_STATUSES = ("pending", "submitted", "completed", "failed", "cancelled")
EXECUTOR_STATES = ("queued", "running", "failed", "cancelled", "resumed", "completed")


class BatchError(ValueError):
    """Base error for batch orchestration violations."""


class MissingScopeError(BatchError):
    """A batch request did not declare an explicit, non-empty episode set."""


class InvalidBatchLimitError(BatchError):
    """Priority or concurrency settings are invalid."""


class BudgetBlockedError(BatchError):
    """A batch cannot start because the estimate exceeds the remaining budget."""


class EpisodeStateError(BatchError):
    """An episode record cannot perform the requested transition."""


class GpuAdmissionError(BatchError):
    """A GPU request is disallowed by the shared admission policy."""


def _nonempty_text(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise BatchError(f"{label} must be a non-empty string")
    return value.strip()


def _canonical_json(payload: Mapping[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


@dataclass(frozen=True)
class BatchJob:
    job_id: str
    project_id: str
    episode_ids: tuple[str, ...]
    config_version: str
    priority: int
    concurrency_limit: int
    execution_target: str | None = None
    target_version: str | None = None
    status: str = "queued"
    reason: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "project_id": self.project_id,
            "episode_ids": list(self.episode_ids),
            "config_version": self.config_version,
            "priority": self.priority,
            "concurrency_limit": self.concurrency_limit,
            "execution_target": self.execution_target,
            "target_version": self.target_version,
            "status": self.status,
            "reason": self.reason,
        }


def create_batch_job(
    *,
    job_id: str,
    project_id: str,
    episode_ids: Sequence[str],
    config_version: str,
    priority: int,
    concurrency_limit: int,
    execution_target: str | None = None,
    target_version: str | None = None,
    active_count: int = 0,
) -> BatchJob:
    """Register a batch; over-limit jobs stay queued with an explicit reason."""
    if isinstance(priority, bool) or not isinstance(priority, int) or not 0 <= priority <= 100:
        raise InvalidBatchLimitError("priority must be an integer between 0 and 100")
    if (
        isinstance(concurrency_limit, bool)
        or not isinstance(concurrency_limit, int)
        or concurrency_limit < 1
    ):
        raise InvalidBatchLimitError("concurrency_limit must be a positive integer")
    if (
        isinstance(active_count, bool)
        or not isinstance(active_count, int)
        or active_count < 0
    ):
        raise InvalidBatchLimitError("active_count must be a non-negative integer")
    identifiers = tuple(
        _nonempty_text(episode_id, "episode_id") for episode_id in episode_ids
    )
    if not identifiers or len(set(identifiers)) != len(identifiers):
        raise MissingScopeError("batch requires an explicit set of unique episode ids")
    if active_count >= concurrency_limit:
        return BatchJob(
            job_id=_nonempty_text(job_id, "job_id"),
            project_id=_nonempty_text(project_id, "project_id"),
            episode_ids=identifiers,
            config_version=_nonempty_text(config_version, "config_version"),
            priority=priority,
            concurrency_limit=concurrency_limit,
            execution_target=execution_target,
            target_version=target_version,
            status="queued",
            reason="concurrency limit reached; job is waiting for a slot",
        )
    return BatchJob(
        job_id=_nonempty_text(job_id, "job_id"),
        project_id=_nonempty_text(project_id, "project_id"),
        episode_ids=identifiers,
        config_version=_nonempty_text(config_version, "config_version"),
        priority=priority,
        concurrency_limit=concurrency_limit,
        execution_target=execution_target,
        target_version=target_version,
        status="running",
        reason=None,
    )


@dataclass(frozen=True)
class EpisodeProcessingRecord:
    """Immutable record for one episode submission attempt."""

    episode_id: str
    attempt: int
    status: str
    result_version: str | None = None
    cost_entry: Mapping[str, Any] | None = None
    billed: bool = False
    error: str | None = None
    executor_mode: str = "unconfigured"
    target_version: str | None = None
    failure_stage: str | None = None
    error_context: Mapping[str, Any] | None = None
    job_id: str | None = None

    def __post_init__(self) -> None:
        if self.status not in EPISODE_STATUSES:
            raise EpisodeStateError(f"unknown episode status {self.status!r}")
        if isinstance(self.attempt, bool) or not isinstance(self.attempt, int) or self.attempt < 1:
            raise EpisodeStateError("attempt must be a positive integer")
        if self.billed and self.cost_entry is None:
            raise EpisodeStateError("a billed record must carry a cost entry")

    @property
    def idempotency_key(self) -> tuple[str, str, str | None, int] | None:
        if self.job_id is None:
            return None
        return self.job_id, self.episode_id, self.target_version, self.attempt

    def as_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "episode_id": self.episode_id,
            "attempt": self.attempt,
            "status": self.status,
            "result_version": self.result_version,
            "cost_entry": dict(self.cost_entry) if self.cost_entry else None,
            "billed": self.billed,
            "error": self.error,
            "executor_mode": self.executor_mode,
            "production": self.executor_mode == "production",
            "target_version": self.target_version,
            "failure_stage": self.failure_stage,
            "error_context": dict(self.error_context) if self.error_context else None,
            "idempotency_key": (
                {
                    "job_id": self.job_id,
                    "episode_id": self.episode_id,
                    "target_version": self.target_version,
                    "attempt": self.attempt,
                }
                if self.job_id is not None
                else None
            ),
        }


class BatchExecutor(Protocol):
    """Execution boundary for one project-scoped episode attempt."""

    mode: str

    def submit(
        self,
        episode_id: str,
        *,
        attempt: int,
        project_id: str,
        execution_target: str | None,
        target_version: str | None,
        config_version: str | None = None,
    ) -> EpisodeProcessingRecord | None: ...


def _next_attempt(
    records: Sequence[EpisodeProcessingRecord],
    episode_id: str,
    target_version: str | None,
) -> int:
    """Return the next attempt for one episode and target version."""
    return 1 + max(
        (
            record.attempt
            for record in records
            if record.episode_id == episode_id
            and record.target_version == target_version
        ),
        default=0,
    )


@dataclass(frozen=True)
class BudgetDecision:
    status: str
    estimate: float
    remaining: float | None
    reason: str | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "estimate": self.estimate,
            "remaining": self.remaining,
            "reason": self.reason,
        }


def preflight_budget(
    *,
    pending_estimates: Mapping[str, float],
    budget: float | None,
    accepted_estimate: float | None = None,
) -> BudgetDecision:
    """Preflight only unfinished work; no call is made from this function."""
    if any(
        isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0
        for value in pending_estimates.values()
    ):
        raise BatchError("pending estimates must be non-negative numbers")
    estimate = round(sum(float(value) for value in pending_estimates.values()), 8)
    if budget is None:
        return BudgetDecision("ready", estimate, None, None)
    if isinstance(budget, bool) or not isinstance(budget, (int, float)) or budget <= 0:
        raise BatchError("budget must be a positive number when set")
    remaining = float(budget)
    if accepted_estimate is not None:
        if (
            isinstance(accepted_estimate, bool)
            or not isinstance(accepted_estimate, (int, float))
            or accepted_estimate < 0
        ):
            raise BatchError("accepted_estimate must be a non-negative number")
        remaining += float(accepted_estimate)
    if estimate > remaining:
        return BudgetDecision(
            "paused",
            estimate,
            remaining,
            "estimate exceeds the remaining budget; no model call was made",
        )
    return BudgetDecision("ready", estimate, remaining, None)


@dataclass(frozen=True)
class BudgetAcceptance:
    job_id: str
    estimate: float
    actor: str
    accepted_at: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "estimate": self.estimate,
            "actor": self.actor,
            "accepted_at": self.accepted_at,
        }


@dataclass(frozen=True)
class GpuAdmissionPolicy:
    allowed_cards: Mapping[str, float]
    rejected_cards: Sequence[str] = ()

    def __post_init__(self) -> None:
        if any(
            isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0
            for value in self.allowed_cards.values()
        ):
            raise GpuAdmissionError("GPU memory thresholds must be non-negative numbers")

    def resolve(
        self,
        *,
        requested_card: str | None,
        available_cards: Mapping[str, float],
    ) -> tuple[str | None, str, str]:
        """Return (selected_card, status, rationale) without guessing a card."""
        if requested_card is not None:
            if requested_card in self.rejected_cards:
                return (
                    None,
                    "rejected",
                    f"card {requested_card!r} is in the rejected set",
                )
            threshold = self.allowed_cards.get(requested_card)
            if threshold is None:
                return (
                    None,
                    "rejected",
                    f"card {requested_card!r} is not in the allowed set",
                )
            memory = available_cards.get(requested_card)
            if memory is None or memory < threshold:
                return (
                    None,
                    "waiting",
                    f"card {requested_card!r} does not meet the {threshold} memory threshold",
                )
            return requested_card, "admitted", f"explicit card {requested_card!r} is allowed"
        for card in sorted(self.allowed_cards):
            if card in self.rejected_cards:
                continue
            memory = available_cards.get(card)
            if memory is None or memory < self.allowed_cards[card]:
                continue
            return (
                card,
                "admitted",
                f"card {card!r} meets the {self.allowed_cards[card]} memory threshold",
            )
        return None, "waiting", "no allowed card meets the memory threshold"


@dataclass(frozen=True)
class BatchState:
    job: BatchJob
    records: tuple[EpisodeProcessingRecord, ...] = ()
    budget_acceptances: tuple[BudgetAcceptance, ...] = ()
    cancellation: Mapping[str, Any] | None = None
    gpu_decision: Mapping[str, Any] | None = None
    budget_pause: Mapping[str, Any] | None = None

    def __post_init__(self) -> None:
        keys: set[tuple[str, str, str | None, int]] = set()
        for record in self.records:
            if record.job_id is not None and record.job_id != self.job.job_id:
                raise EpisodeStateError("episode processing record belongs to another job")
            if record.job_id is None:
                continue
            key = record.idempotency_key
            assert key is not None
            if key in keys:
                raise EpisodeStateError("duplicate episode processing idempotency key")
            keys.add(key)

    def completed(self) -> frozenset[str]:
        return frozenset(
            record.episode_id
            for record in self.records
            if record.status == "completed"
            and record.target_version == self.job.target_version
        )

    def production_completed(self) -> frozenset[str]:
        return frozenset(
            record.episode_id
            for record in self.records
            if record.status == "completed" and record.executor_mode == "production"
            and record.target_version == self.job.target_version
        )

    def pending(self) -> tuple[str, ...]:
        completed = self.completed()
        return tuple(
            episode_id for episode_id in self.job.episode_ids if episode_id not in completed
        )

    def cost_total(self) -> float:
        return round(
            sum(
                float(record.cost_entry["cost"])
                for record in self.records
                if record.cost_entry is not None and "cost" in record.cost_entry
            ),
            8,
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "job": self.job.as_dict(),
            "records": [record.as_dict() for record in self.records],
            "budget_acceptances": [item.as_dict() for item in self.budget_acceptances],
            "cancellation": dict(self.cancellation) if self.cancellation else None,
            "gpu_decision": dict(self.gpu_decision) if self.gpu_decision else None,
            "budget_pause": dict(self.budget_pause) if self.budget_pause else None,
        }


def apply_gpu_decision(
    state: BatchState,
    decision: tuple[str | None, str, str],
) -> BatchState:
    card, status, rationale = decision
    gpu = {
        "selected_card": card,
        "status": status,
        "rationale": rationale,
    }
    if status == "rejected":
        raise GpuAdmissionError(rationale)
    new_status = state.job.status
    reason = state.job.reason
    if status == "waiting":
        new_status = "waiting_gpu"
        reason = rationale
    elif state.job.status in {"queued", "waiting_gpu"}:
        new_status = "running"
        reason = None
    return BatchState(
        job=BatchJob(
            **{**state.job.as_dict(), "status": new_status, "reason": reason}
        ),
        records=state.records,
        budget_acceptances=state.budget_acceptances,
        cancellation=state.cancellation,
        gpu_decision=gpu,
        budget_pause=state.budget_pause,
    )


def pause_for_budget(state: BatchState, decision: BudgetDecision) -> BatchState:
    """Pause before calls when the preflight estimate exceeds the budget."""
    if decision.status != "paused":
        return state
    return BatchState(
        job=BatchJob(
            **{
                **state.job.as_dict(),
                "status": "paused",
                "reason": decision.reason,
            }
        ),
        records=state.records,
        budget_acceptances=state.budget_acceptances,
        cancellation=state.cancellation,
        gpu_decision=state.gpu_decision,
        budget_pause=decision.as_dict(),
    )


def accept_budget(state: BatchState, acceptance: BudgetAcceptance) -> BatchState:
    """Record an explicit over-budget continuation with actor, time and estimate."""
    if state.job.status != "paused":
        raise EpisodeStateError("only a paused batch can accept an over-budget estimate")
    return BatchState(
        job=BatchJob(
            **{**state.job.as_dict(), "status": "running", "reason": None}
        ),
        records=state.records,
        budget_acceptances=(*state.budget_acceptances, acceptance),
        cancellation=state.cancellation,
        gpu_decision=state.gpu_decision,
        budget_pause=None,
    )


@dataclass(frozen=True)
class MockOutcome:
    episode_id: str
    status: str
    result_version: str | None = None
    cost_entry: Mapping[str, Any] | None = None
    error: str | None = None
    failure_stage: str | None = None
    error_context: Mapping[str, Any] | None = None

    def __post_init__(self) -> None:
        if self.status not in {"completed", "failed", "cancelled"}:
            raise EpisodeStateError(f"invalid mock outcome {self.status!r}")
        if self.status == "completed" and not self.result_version:
            raise EpisodeStateError("a completed outcome requires a result version")
        if self.status == "failed" and not self.error:
            raise EpisodeStateError("a failed outcome requires an error reason")


class MockExecutor:
    """Mock executor boundary; it never invokes a training or labeling launcher."""

    mode = "mock"

    def __init__(self, outcomes: Mapping[str, MockOutcome]) -> None:
        self._outcomes = dict(outcomes)

    def submit(
        self,
        episode_id: str,
        *,
        attempt: int,
        project_id: str = "",
        execution_target: str | None = None,
        target_version: str | None = None,
        config_version: str | None = None,
    ) -> EpisodeProcessingRecord | None:
        outcome = self._outcomes.get(episode_id)
        if outcome is None:
            return None
        billed = outcome.cost_entry is not None
        return EpisodeProcessingRecord(
            episode_id=episode_id,
            attempt=attempt,
            status=outcome.status,
            result_version=outcome.result_version,
            cost_entry=dict(outcome.cost_entry) if outcome.cost_entry else None,
            billed=billed,
            error=outcome.error,
            executor_mode=self.mode,
            target_version=target_version,
            failure_stage=outcome.failure_stage,
            error_context=outcome.error_context,
        )


@dataclass(frozen=True)
class ResumeResult:
    state: BatchState
    submitted: tuple[str, ...]
    skipped_completed: tuple[str, ...]
    exhausted: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "state": self.state.as_dict(),
            "submitted": list(self.submitted),
            "skipped_completed": list(self.skipped_completed),
            "exhausted": list(self.exhausted),
        }


def resume_batch(
    state: BatchState,
    *,
    executor: BatchExecutor,
    max_attempts: int = 3,
    pending_estimates: Mapping[str, float] | None = None,
    budget: float | None = None,
) -> ResumeResult:
    """Skip completed episodes, preflight budget and bound retries additively."""
    if state.job.status == "paused":
        raise EpisodeStateError(
            "a paused batch requires explicit budget acceptance before resume"
        )
    if state.job.status not in {"running", "queued", "waiting_gpu", "completed"}:
        raise EpisodeStateError(f"cannot resume a batch in {state.job.status}")
    if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or max_attempts < 1:
        raise BatchError("max_attempts must be a positive integer")
    completed = state.completed()
    skipped = tuple(
        episode_id for episode_id in state.job.episode_ids if episode_id in completed
    )
    if budget is not None:
        if pending_estimates is None:
            raise BatchError("pending_estimates are required when a budget is set")
        pending_ids = state.pending()
        missing = [episode_id for episode_id in pending_ids if episode_id not in pending_estimates]
        if missing:
            raise BatchError(f"missing pending estimates for: {', '.join(missing)}")
        scoped_estimates = {
            episode_id: pending_estimates[episode_id] for episode_id in pending_ids
        }
        acceptances = tuple(
            acceptance
            for acceptance in state.budget_acceptances
            if acceptance.job_id == state.job.job_id
        )
        decision = preflight_budget(
            pending_estimates=scoped_estimates,
            budget=budget,
            accepted_estimate=acceptances[-1].estimate if acceptances else None,
        )
        if decision.status == "paused":
            return ResumeResult(
                state=pause_for_budget(state, decision),
                submitted=(),
                skipped_completed=skipped,
                exhausted=(),
            )
    submitted: list[str] = []
    exhausted: list[str] = []
    records = list(state.records)
    for episode_id in state.job.episode_ids:
        if episode_id in completed:
            continue
        attempts_for_target = [
            record
            for record in state.records
            if record.episode_id == episode_id
            and record.target_version == state.job.target_version
        ]
        latest = max(attempts_for_target, key=lambda item: item.attempt, default=None)
        if latest is not None and latest.status in {"pending", "submitted", "cancelled"}:
            continue
        attempt = _next_attempt(
            state.records,
            episode_id,
            state.job.target_version,
        )
        if attempt > max_attempts:
            if latest is not None and latest.status == "failed":
                exhausted.append(episode_id)
            continue
        outcome = executor.submit(
            episode_id,
            attempt=attempt,
            project_id=state.job.project_id,
            execution_target=state.job.execution_target,
            target_version=state.job.target_version,
            config_version=state.job.config_version,
        )
        if outcome is None:
            submitted.append(episode_id)
            records.append(
                EpisodeProcessingRecord(
                    episode_id=episode_id,
                    attempt=attempt,
                    status="pending",
                    executor_mode=executor.mode,
                    target_version=state.job.target_version,
                    job_id=state.job.job_id,
                )
            )
            continue
        if outcome.episode_id != episode_id:
            raise EpisodeStateError("executor returned a result for another episode")
        if outcome.target_version not in {None, state.job.target_version}:
            raise EpisodeStateError("executor returned a result for another target version")
        outcome = replace(
            outcome,
            job_id=state.job.job_id,
            target_version=state.job.target_version,
            executor_mode=executor.mode,
        )
        records.append(outcome)
        submitted.append(episode_id)
    all_completed = all(
        any(
            record.episode_id == episode_id
            and record.status == "completed"
            and record.executor_mode == "production"
            and record.target_version == state.job.target_version
            for record in records
        )
        for episode_id in state.job.episode_ids
    )
    status = "completed" if all_completed else state.job.status
    updated_job = BatchJob(**{**state.job.as_dict(), "status": status})
    return ResumeResult(
        state=BatchState(
            job=updated_job,
            records=tuple(records),
            budget_acceptances=state.budget_acceptances,
            cancellation=state.cancellation,
            gpu_decision=state.gpu_decision,
            budget_pause=state.budget_pause,
        ),
        submitted=tuple(submitted),
        skipped_completed=skipped,
        exhausted=tuple(exhausted),
    )


def cancel_batch(
    state: BatchState,
    *,
    actor: str,
    at: str,
    reason: str,
    in_flight: Mapping[str, MockOutcome] | None = None,
) -> BatchState:
    """Stop new submissions but record in-flight outcomes honestly."""
    if state.job.status in {"cancelled", "completed", "failed"}:
        raise EpisodeStateError(f"cannot cancel a batch in {state.job.status}")
    cancellation = {
        "actor": _nonempty_text(actor, "actor"),
        "at": _nonempty_text(at, "at"),
        "reason": _nonempty_text(reason, "reason"),
    }
    records = list(state.records)
    pending = set(state.pending())
    for episode_id, outcome in (in_flight or {}).items():
        pending.discard(episode_id)
        active_attempt = next(
            (
                record
                for record in reversed(records)
                if record.episode_id == episode_id
                and record.target_version == state.job.target_version
                and record.status in {"pending", "submitted"}
            ),
            None,
        )
        outcome_record = EpisodeProcessingRecord(
            episode_id=episode_id,
            attempt=(
                active_attempt.attempt
                if active_attempt is not None
                else _next_attempt(state.records, episode_id, state.job.target_version)
            ),
            status=outcome.status,
            result_version=outcome.result_version,
            cost_entry=dict(outcome.cost_entry) if outcome.cost_entry else None,
            billed=outcome.cost_entry is not None,
            error=outcome.error,
            executor_mode="mock",
            target_version=state.job.target_version,
            failure_stage=outcome.failure_stage,
            error_context=outcome.error_context,
            job_id=state.job.job_id,
        )
        if active_attempt is None:
            records.append(outcome_record)
        else:
            records[records.index(active_attempt)] = outcome_record
    for episode_id in sorted(pending):
        records.append(
            EpisodeProcessingRecord(
                episode_id=episode_id,
                attempt=_next_attempt(state.records, episode_id, state.job.target_version),
                status="cancelled",
                error="batch cancelled before submission",
                executor_mode="unconfigured",
                target_version=state.job.target_version,
                job_id=state.job.job_id,
            )
        )
    return BatchState(
        job=BatchJob(**{**state.job.as_dict(), "status": "cancelled", "reason": reason}),
        records=tuple(records),
        budget_acceptances=state.budget_acceptances,
        cancellation=cancellation,
        gpu_decision=state.gpu_decision,
        budget_pause=state.budget_pause,
    )


class BatchStore:
    """Append-only, file-backed batch state store."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()

    def _path(self, job_id: str) -> Path:
        name = _nonempty_text(job_id, "job_id")
        if not all(char.isalnum() or char in "._-" for char in name):
            raise BatchError("job_id contains unsupported characters")
        return self.root / "batches" / f"{name}.json"

    def save(self, state: BatchState) -> BatchState:
        path = self._path(state.job.job_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_canonical_json(state.as_dict()) + "\n", encoding="utf-8")
        return state

    def load(self, job_id: str) -> BatchState:
        path = self._path(job_id)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except OSError as error:
            raise BatchError(f"batch {job_id!r} could not be read: {error}") from error
        except json.JSONDecodeError as error:
            raise BatchError(f"batch {job_id!r} is not valid JSON: {error}") from error
        if not isinstance(raw, Mapping):
            raise BatchError("batch file must contain an object")
        job_raw = raw.get("job")
        if not isinstance(job_raw, Mapping):
            raise BatchError("batch file is missing its job")
        job = BatchJob(
            job_id=str(job_raw["job_id"]),
            project_id=str(job_raw["project_id"]),
            episode_ids=tuple(str(item) for item in job_raw["episode_ids"]),
            config_version=str(job_raw["config_version"]),
            priority=int(job_raw["priority"]),
            concurrency_limit=int(job_raw["concurrency_limit"]),
            status=str(job_raw["status"]),
            reason=job_raw.get("reason"),
            execution_target=job_raw.get("execution_target"),
            target_version=job_raw.get("target_version"),
        )
        records = tuple(
            EpisodeProcessingRecord(
                episode_id=str(item["episode_id"]),
                attempt=int(item["attempt"]),
                status=str(item["status"]),
                result_version=item.get("result_version"),
                cost_entry=(
                    dict(item["cost_entry"])
                    if isinstance(item.get("cost_entry"), Mapping)
                    else None
                ),
                billed=bool(item.get("billed", False)),
                error=item.get("error"),
                executor_mode=str(item.get("executor_mode", "unconfigured")),
                target_version=item.get("target_version"),
                failure_stage=item.get("failure_stage"),
                error_context=(
                    dict(item["error_context"])
                    if isinstance(item.get("error_context"), Mapping)
                    else None
                ),
                job_id=item.get("job_id"),
            )
            for item in raw.get("records", [])
            if isinstance(item, Mapping)
        )
        acceptances = tuple(
            BudgetAcceptance(
                job_id=str(item["job_id"]),
                estimate=float(item["estimate"]),
                actor=str(item["actor"]),
                accepted_at=str(item["accepted_at"]),
            )
            for item in raw.get("budget_acceptances", [])
            if isinstance(item, Mapping)
        )
        return BatchState(
            job=job,
            records=records,
            budget_acceptances=acceptances,
            cancellation=(
                dict(raw["cancellation"]) if isinstance(raw.get("cancellation"), Mapping) else None
            ),
            gpu_decision=(
                dict(raw["gpu_decision"]) if isinstance(raw.get("gpu_decision"), Mapping) else None
            ),
            budget_pause=(
                dict(raw["budget_pause"]) if isinstance(raw.get("budget_pause"), Mapping) else None
            ),
        )


def executor_state(state: BatchState) -> str:
    """Map a batch state to the mock executor's public state vocabulary."""
    if state.job.status == "cancelled":
        return "cancelled"
    if state.job.status == "failed":
        return "failed"
    if state.job.status == "completed":
        return "completed"
    if any(record.status == "submitted" for record in state.records):
        return "running"
    if state.budget_acceptances:
        return "resumed"
    if state.job.status == "queued" or state.job.status == "waiting_gpu":
        return "queued"
    return "queued"
