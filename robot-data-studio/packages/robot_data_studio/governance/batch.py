"""Project-scoped batch jobs, budget pauses, GPU admission and cancellation."""

from __future__ import annotations

import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import ConfigDict

from robot_data_studio.quality.batch_orchestration import (
    BatchError,
    BatchState,
    BatchStore,
    BudgetAcceptance,
    EpisodeProcessingRecord,
    EpisodeStateError,
    GpuAdmissionError,
    GpuAdmissionPolicy,
    InvalidBatchLimitError,
    MissingScopeError,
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

from .batch_executor import ProjectBatchExecutor

from .common import (
    GovernanceConflictError,
    GovernanceNotFoundError,
    GovernanceUnavailableError,
    GovernanceValidationError,
    GovernanceWritePayload,
    build_audit_event,
    parse_model_payload,
    utc_now,
    validate_confirmation,
)
from .storage import GovernanceJsonStore, project_lock, read_json_artifact

BATCH_DIR = "governance/batch"
CONFIG_PATH = f"{BATCH_DIR}/config.json"
AUDITS_PATH = f"{BATCH_DIR}/audits.json"
_ACTIVE_STATUSES = frozenset({"running"})


class _NoopExecutor:
    """Honest default executor boundary: records pending without fabricating results."""

    mode = "unconfigured"

    def submit(
        self,
        episode_id: str,
        *,
        attempt: int,
        project_id: str,
        execution_target: str | None,
        target_version: str | None,
        config_version: str | None = None,
    ) -> EpisodeProcessingRecord | None:
        return None


class CreateBatchJobBody(GovernanceWritePayload):
    model_config = ConfigDict(extra="ignore")

    job_id: Any = None
    execution_target: Any = None
    target_version: Any = None
    episode_ids: Any = None
    episodes: Any = None
    config_version: Any = None
    priority: Any = 50
    concurrency_limit: Any = 1
    max_attempts: Any = 3
    budget: Any = None
    pending_estimates: Any = None
    estimates: Any = None
    request_gpu: Any = None
    requested_card: Any = None
    requested_gpu: Any = None
    gpu_card: Any = None


class ResumeBatchJobBody(GovernanceWritePayload):
    model_config = ConfigDict(extra="ignore")

    max_attempts: Any = None
    budget: Any = None
    pending_estimates: Any = None
    estimates: Any = None


class ContinueBatchJobBody(GovernanceWritePayload):
    model_config = ConfigDict(extra="ignore")


class CancelBatchJobBody(GovernanceWritePayload):
    model_config = ConfigDict(extra="ignore")

    in_flight: Any = None


def _text(value: Any, field: str, *, optional: bool = False) -> str | None:
    if value is None and optional:
        return None
    if not isinstance(value, str) or not value.strip():
        raise GovernanceValidationError(f"{field} must be a non-empty string", field=field)
    return value.strip()


def _number(value: Any, field: str, *, optional: bool = True) -> float | None:
    if value is None and optional:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise GovernanceValidationError(f"{field} must be numeric", field=field)
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise GovernanceValidationError(
            f"{field} must be a non-negative finite number", field=field
        )
    return number


def _estimates(raw: Any, field: str) -> dict[str, float] | None:
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise GovernanceValidationError(f"{field} must be an object", field=field)
    cleaned: dict[str, float] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not key.strip():
            raise GovernanceValidationError(
                f"{field} keys must be non-empty episode ids", field=field
            )
        number = _number(value, f"{field}.{key}", optional=False)
        assert number is not None
        cleaned[key.strip()] = number
    return cleaned


def _summary(state: BatchState) -> dict[str, Any]:
    return {
        "job_id": state.job.job_id,
        "status": state.job.status,
        "reason": state.job.reason,
        "records": len(state.records),
        "cost_total": state.cost_total(),
        "budget_acceptances": len(state.budget_acceptances),
        "budget_pause": state.budget_pause,
        "gpu_decision": state.gpu_decision,
        "cancellation": state.cancellation,
    }


class BatchGovernanceService:
    def __init__(self, projects: Any, *, executor: Any | None = None) -> None:
        self.projects = projects
        self.executor = executor or ProjectBatchExecutor(projects)

    # ── paths and stores ───────────────────────────────────────────────
    def _project_dir(self, project_id: str) -> Path:
        return self.projects.project_artifact_dir(project_id)

    def _store(self, project_id: str) -> BatchStore:
        return BatchStore(self._project_dir(project_id))

    def _audits_store(self, project_id: str) -> GovernanceJsonStore:
        return GovernanceJsonStore(self._project_dir(project_id), AUDITS_PATH)

    def _config_store(self, project_id: str) -> GovernanceJsonStore:
        return GovernanceJsonStore(self._project_dir(project_id), CONFIG_PATH)

    def _load_config(self, project_id: str) -> dict[str, Any]:
        result = read_json_artifact(
            self._project_dir(project_id) / CONFIG_PATH,
            schema_version=1,
        )
        if result.status == "unavailable":
            raise GovernanceUnavailableError(
                f"batch configuration is unavailable: {result.reason}"
            )
        if result.status != "recorded":
            return {}
        return dict(result.data)

    @staticmethod
    def target(project_id: str, job_id: str) -> str:
        return f"{project_id}/batch-jobs/{job_id}"

    @staticmethod
    def collection_target(project_id: str) -> str:
        return f"{project_id}/batch-jobs"

    def _actor_label(self, actor: Any) -> str:
        return str(
            getattr(actor, "name", None)
            or getattr(actor, "email", None)
            or getattr(actor, "uuid", None)
            or "authenticated-user"
        )

    # ── loading jobs/audits ────────────────────────────────────────────
    def _job_ids(self, project_id: str) -> list[str]:
        directory = self._project_dir(project_id) / "batches"
        if not directory.is_dir():
            return []
        return sorted(path.stem for path in directory.glob("*.json"))

    def _load_state(self, project_id: str, job_id: str) -> BatchState:
        identifier = _text(job_id, "job_id")
        assert identifier is not None
        if identifier not in self._job_ids(project_id):
            raise GovernanceNotFoundError(f"batch job {identifier!r} not found")
        try:
            state = self._store(project_id).load(identifier)
        except BatchError as error:
            raise GovernanceUnavailableError(
                f"batch job {identifier!r} is unavailable: {error}"
            ) from error
        if state.job.project_id != project_id:
            raise GovernanceNotFoundError(f"batch job {identifier!r} not found")
        return state

    def _save_state(self, project_id: str, state: BatchState) -> BatchState:
        self._store(project_id).save(state)
        return state

    def _read_audits(self, project_id: str) -> list[dict[str, Any]]:
        store = self._audits_store(project_id)
        result = store.read()
        if result.status == "unavailable":
            raise GovernanceUnavailableError(
                f"batch audits are unavailable: {result.reason}"
            )
        if result.status != "recorded":
            return []
        raw = result.data.get("audits", [])
        if not isinstance(raw, list):
            raise GovernanceUnavailableError("batch audits are corrupt")
        return [dict(entry) for entry in raw if isinstance(entry, Mapping)]

    def _append_audit(
        self, project_id: str, job_id: str, audit: Mapping[str, Any]
    ) -> list[dict[str, Any]]:
        store = self._audits_store(project_id)
        saved: list[dict[str, Any]] = []

        def update(current: dict[str, Any] | None) -> tuple[dict[str, Any], None]:
            existing = list((current or {}).get("audits", []))
            if not isinstance(existing, list):
                raise GovernanceUnavailableError("batch audits are corrupt")
            saved.extend(dict(entry) for entry in existing if isinstance(entry, Mapping))
            entry = dict(audit)
            entry["job_id"] = job_id
            saved.append(entry)
            return {"audits": saved}, None

        store.mutate(update)
        return saved

    def _job_audits(
        self, project_id: str, job_id: str
    ) -> list[dict[str, Any]]:
        try:
            audits = self._read_audits(project_id)
        except GovernanceUnavailableError:
            return []
        return [entry for entry in audits if entry.get("job_id") == job_id]

    def _state_payload(self, project_id: str, state: BatchState) -> dict[str, Any]:
        target = self.target(project_id, state.job.job_id)
        configured = (
            state.job.execution_target in {"cleaning", "labeling"}
            and state.job.target_version is not None
        )
        executor = {
            "mode": self.executor.mode if configured else "unconfigured",
            "status": "configured" if configured else "unavailable",
            "reason": None if configured else "batch execution target is not configured",
            "target": state.job.execution_target,
            "target_version": state.job.target_version,
        }
        return {
            "status": state.job.status,
            "job_status": state.job.status,
            "job_id": state.job.job_id,
            "project_id": project_id,
            "job": state.job.as_dict(),
            "episode_ids": list(state.job.episode_ids),
            "records": [record.as_dict() for record in state.records],
            "completed_episode_ids": sorted(state.completed()),
            "production_completed_episode_ids": sorted(state.production_completed()),
            "pending_episode_ids": list(state.pending()),
            "cost_total": state.cost_total(),
            "budget_acceptances": [
                item.as_dict() for item in state.budget_acceptances
            ],
            "budget_pause": dict(state.budget_pause)
            if state.budget_pause
            else None,
            "cancellation": dict(state.cancellation)
            if state.cancellation
            else None,
            "gpu_decision": dict(state.gpu_decision)
            if state.gpu_decision
            else None,
            "executor_state": executor_state(state),
            "execution_boundary": executor,
            "audits": self._job_audits(project_id, state.job.job_id),
            "confirmation_target": target,
        }

    # ── listing/detail ─────────────────────────────────────────────────
    def list_jobs(self, project_id: str) -> dict[str, Any]:
        jobs: list[dict[str, Any]] = []
        unavailable: list[str] = []
        for job_id in self._job_ids(project_id):
            try:
                state = self._load_state(project_id, job_id)
            except GovernanceUnavailableError as error:
                unavailable.append(str(error))
                continue
            jobs.append(self._state_payload(project_id, state))
        status = "recorded" if jobs else "not_recorded"
        if unavailable and not jobs:
            status = "unavailable"
        payload: dict[str, Any] = {
            "status": status,
            "jobs": jobs,
            "count": len(jobs),
            "confirmation_target": self.collection_target(project_id),
        }
        if unavailable:
            payload["unavailable"] = unavailable
            payload["reason"] = "; ".join(unavailable)
        elif not jobs:
            payload["reason"] = "no batch jobs are recorded for this project"
        return payload

    def get_job(self, project_id: str, job_id: str) -> dict[str, Any]:
        state = self._load_state(project_id, job_id)
        return {"record_status": "recorded", **self._state_payload(project_id, state)}

    # ── create ─────────────────────────────────────────────────────────
    def _gpu_policy(
        self, config: Mapping[str, Any]
    ) -> tuple[GpuAdmissionPolicy, dict[str, float], dict[str, Any]]:
        raw = config.get("gpu", {})
        if raw is None:
            raw = {}
        if not isinstance(raw, Mapping):
            raise GovernanceUnavailableError("batch GPU configuration must be an object")
        allowed = raw.get("allowed_cards", {})
        rejected = raw.get("rejected_cards", [])
        available = raw.get("available_cards", {})
        if (
            not isinstance(allowed, Mapping)
            or not isinstance(available, Mapping)
            or not isinstance(rejected, list)
            or not all(isinstance(item, str) and item for item in rejected)
        ):
            raise GovernanceUnavailableError("batch GPU configuration is invalid")
        try:
            allowed_cards = {
                str(key): float(value)
                for key, value in allowed.items()
                if isinstance(value, (int, float)) and not isinstance(value, bool)
            }
            available_cards = {
                str(key): float(value)
                for key, value in available.items()
                if isinstance(value, (int, float)) and not isinstance(value, bool)
            }
            policy = GpuAdmissionPolicy(
                allowed_cards=allowed_cards,
                rejected_cards=tuple(rejected),
            )
        except (GpuAdmissionError, ValueError) as error:
            raise GovernanceUnavailableError(
                f"batch GPU configuration is invalid: {error}"
            ) from error
        info = {
            "allowed_cards": dict(allowed_cards),
            "rejected_cards": list(rejected),
            "available_cards": dict(available_cards),
        }
        return policy, available_cards, info

    def create_job(
        self, project_id: str, payload: object, actor: Any
    ) -> dict[str, Any]:
        body = parse_model_payload(CreateBatchJobBody, payload)
        collection_target = self.collection_target(project_id)
        # Allow confirmation target to name either collection or the concrete job id.
        raw_job_id = body.job_id
        provisional_job_id = (
            raw_job_id.strip()
            if isinstance(raw_job_id, str) and raw_job_id.strip()
            else None
        )
        allowed_targets = [collection_target]
        if provisional_job_id is not None:
            allowed_targets.append(self.target(project_id, provisional_job_id))
        decision = validate_confirmation(
            body,
            allowed_actions=("create_batch_job", "create_batch"),
            allowed_targets=tuple(allowed_targets),
            canonical_action="create_batch_job",
            require_reason=True,
        )
        target = collection_target
        episode_ids_raw = body.episode_ids if body.episode_ids is not None else body.episodes
        if not isinstance(episode_ids_raw, list):
            raise GovernanceValidationError(
                "episode_ids must be an explicit non-empty array", field="episode_ids"
            )
        config_version = _text(body.config_version, "config_version")
        assert config_version is not None
        execution_target = _text(body.execution_target, "execution_target")
        if execution_target not in {"cleaning", "labeling"}:
            raise GovernanceValidationError(
                "execution_target must be cleaning or labeling",
                field="execution_target",
            )
        target_version = _text(body.target_version, "target_version")
        assert target_version is not None
        existing_ids = self._job_ids(project_id)
        job_id = provisional_job_id or f"batch-{uuid4_hex()}"
        while job_id in existing_ids:
            if provisional_job_id is not None:
                raise GovernanceConflictError(
                    f"batch job {job_id!r} already exists", conflicts=(job_id,)
                )
            job_id = f"batch-{uuid4_hex()}"
        active_count = 0
        for existing_id in existing_ids:
            try:
                existing_state = self._load_state(project_id, existing_id)
            except GovernanceNotFoundError:
                continue
            except GovernanceUnavailableError:
                continue
            if existing_state.job.status in _ACTIVE_STATUSES:
                active_count += 1
        try:
            job = create_batch_job(
                job_id=job_id,
                project_id=project_id,
                episode_ids=episode_ids_raw,
                config_version=config_version,
                execution_target=execution_target,
                target_version=target_version,
                priority=body.priority,
                concurrency_limit=body.concurrency_limit,
                active_count=active_count,
            )
        except (MissingScopeError, InvalidBatchLimitError) as error:
            raise GovernanceValidationError(str(error)) from error
        except BatchError as error:
            raise GovernanceValidationError(str(error)) from error
        state = BatchState(job=job)
        config = self._load_config(project_id)
        budget_raw = body.budget if body.budget is not None else config.get("budget")
        budget = _number(budget_raw, "budget", optional=True)
        estimates_raw = (
            body.pending_estimates
            if body.pending_estimates is not None
            else body.estimates
        )
        if estimates_raw is None:
            estimates_raw = config.get("pending_estimates", config.get("estimates"))
        estimates = _estimates(estimates_raw, "pending_estimates")
        budget_decision = None
        if budget is not None:
            if estimates is None:
                raise GovernanceValidationError(
                    "pending_estimates are required when a budget is set",
                    field="pending_estimates",
                )
            missing_estimates = [
                episode_id
                for episode_id in job.episode_ids
                if episode_id not in estimates
            ]
            if missing_estimates:
                raise GovernanceValidationError(
                    "pending estimates are missing for episodes: "
                    + ", ".join(missing_estimates),
                    field="pending_estimates",
                    missing=missing_estimates,
                )
            scoped = {episode_id: estimates[episode_id] for episode_id in job.episode_ids}
            preflight = preflight_budget(
                pending_estimates=scoped, budget=budget
            )
            budget_decision = preflight.as_dict()
            if preflight.status == "paused":
                state = pause_for_budget(state, preflight)
        requested_card = (
            body.requested_card
            if body.requested_card is not None
            else body.requested_gpu
            if body.requested_gpu is not None
            else body.gpu_card
        )
        if requested_card is not None:
            requested_card = _text(requested_card, "requested_card")
        request_gpu = bool(body.request_gpu)
        gpu_info: dict[str, Any] | None = None
        if requested_card is not None or request_gpu:
            policy, available_cards, gpu_info = self._gpu_policy(config)
            selected, gpu_status, rationale = policy.resolve(
                requested_card=requested_card,
                available_cards=available_cards,
            )
            if gpu_status == "rejected":
                raise GovernanceValidationError(
                    reason_rationale(rationale),
                    field="requested_card",
                    conflicts=(str(requested_card),) if requested_card else (),
                )
            try:
                state = apply_gpu_decision(state, (selected, gpu_status, rationale))
            except GpuAdmissionError as error:
                raise GovernanceValidationError(str(error), field="requested_card") from error
        at = utc_now()
        audit = build_audit_event(
            action="create_batch_job",
            confirmation_action=decision.action,
            target=target,
            actor=actor,
            at=at,
            reason=decision.reason,
            before=None,
            after=_summary(state),
            details={
                "job_id": job_id,
                "episode_ids": list(state.job.episode_ids),
                "budget_decision": budget_decision,
                "gpu_policy": gpu_info,
            },
        ).as_dict()
        with project_lock(self._project_dir(project_id)):
            self._read_audits(project_id)
            self._save_state(project_id, state)
            self._append_audit(project_id, job_id, audit)
        payload_out = self._state_payload(project_id, state)
        payload_out.update(
            {
                "record_status": "created",
                "audit": audit,
                "budget_decision": budget_decision,
                "gpu_policy": gpu_info,
            }
        )
        return payload_out

    # ── resume / continue / cancel ─────────────────────────────────────
    def _budget_inputs(
        self,
        project_id: str,
        body: ResumeBatchJobBody,
        config: Mapping[str, Any],
    ) -> tuple[float | None, dict[str, float] | None]:
        budget_raw = body.budget if body.budget is not None else config.get("budget")
        budget = _number(budget_raw, "budget", optional=True)
        estimates_raw = (
            body.pending_estimates
            if body.pending_estimates is not None
            else body.estimates
        )
        if estimates_raw is None:
            estimates_raw = config.get("pending_estimates", config.get("estimates"))
        return budget, _estimates(estimates_raw, "pending_estimates")

    def resume_job(
        self, project_id: str, job_id: str, payload: object, actor: Any
    ) -> dict[str, Any]:
        identifier = _text(job_id, "job_id")
        assert identifier is not None
        body = parse_model_payload(ResumeBatchJobBody, payload)
        target = self.target(project_id, identifier)
        decision = validate_confirmation(
            body,
            allowed_actions=("resume_batch_job", "resume_batch"),
            allowed_targets=(target,),
            canonical_action="resume_batch_job",
            require_reason=True,
        )
        state = self._load_state(project_id, identifier)
        if state.job.status == "paused":
            raise GovernanceConflictError(
                "batch job is paused for budget; use the continue endpoint with an "
                "accepted estimate before resuming",
                conflicts=("paused",),
            )
        config = self._load_config(project_id)
        budget, estimates = self._budget_inputs(project_id, body, config)
        max_attempts_raw = (
            body.max_attempts
            if body.max_attempts is not None
            else config.get("max_attempts", 3)
        )
        if (
            isinstance(max_attempts_raw, bool)
            or not isinstance(max_attempts_raw, int)
            or max_attempts_raw < 1
        ):
            raise GovernanceValidationError(
                "max_attempts must be a positive integer", field="max_attempts"
            )
        if budget is not None and estimates is None:
            raise GovernanceValidationError(
                "pending_estimates are required when a budget is set",
                field="pending_estimates",
            )
        if budget is not None and estimates is not None:
            missing = [
                episode_id
                for episode_id in state.pending()
                if episode_id not in estimates
            ]
            if missing:
                raise GovernanceValidationError(
                    "pending estimates are missing for episodes: " + ", ".join(missing),
                    field="pending_estimates",
                    missing=missing,
                )
        at = utc_now()
        try:
            with project_lock(self._project_dir(project_id)):
                state = self._load_state(project_id, identifier)
                if state.job.status == "paused":
                    raise GovernanceConflictError(
                        "batch job is paused for budget; use the continue endpoint with an "
                        "accepted estimate before resuming",
                        conflicts=("paused",),
                    )
                before = _summary(state)
                result = resume_batch(
                    state,
                    executor=(
                        self.executor
                        if state.job.execution_target in {"cleaning", "labeling"}
                        and state.job.target_version is not None
                        else _NoopExecutor()
                    ),
                    max_attempts=max_attempts_raw,
                    pending_estimates=estimates if budget is not None else None,
                    budget=budget,
                )
                audit = build_audit_event(
                    action="resume_batch_job",
                    confirmation_action=decision.action,
                    target=target,
                    actor=actor,
                    at=at,
                    reason=decision.reason,
                    before=before,
                    after=_summary(result.state),
                    details={
                        "job_id": identifier,
                        "submitted": list(result.submitted),
                        "skipped_completed": list(result.skipped_completed),
                        "exhausted": list(result.exhausted),
                    },
                ).as_dict()
                self._read_audits(project_id)
                self._save_state(project_id, result.state)
                self._append_audit(project_id, identifier, audit)
        except EpisodeStateError as error:
            raise GovernanceConflictError(str(error)) from error
        except BatchError as error:
            raise GovernanceValidationError(str(error)) from error
        payload_out = self._state_payload(project_id, result.state)
        payload_out.update(
            {
                "record_status": "resumed",
                "submitted": list(result.submitted),
                "skipped_completed": list(result.skipped_completed),
                "exhausted": list(result.exhausted),
                "budget_estimate": round(
                    sum(
                        estimates[episode_id]
                        for episode_id in result.state.pending()
                        if estimates and episode_id in estimates
                    ),
                    8,
                )
                if estimates
                else None,
                "audit": audit,
            }
        )
        return payload_out

    def continue_job(
        self, project_id: str, job_id: str, payload: object, actor: Any
    ) -> dict[str, Any]:
        identifier = _text(job_id, "job_id")
        assert identifier is not None
        body = parse_model_payload(ContinueBatchJobBody, payload)
        target = self.target(project_id, identifier)
        state = self._load_state(project_id, identifier)
        if state.job.status != "paused":
            raise GovernanceConflictError(
                f"batch job is {state.job.status}, not paused for budget",
                conflicts=(state.job.status,),
            )
        paused = state.budget_pause or {}
        estimate = paused.get("estimate")
        minimum = estimate if isinstance(estimate, (int, float)) and not isinstance(estimate, bool) else None
        if minimum is None:
            raise GovernanceUnavailableError(
                "paused batch has no recorded estimate to compare against"
            )
        decision = validate_confirmation(
            body,
            allowed_actions=("continue_batch_job", "continue_batch"),
            allowed_targets=(target,),
            canonical_action="continue_batch_job",
            require_reason=True,
            require_estimate=True,
            minimum_estimate=float(minimum),
        )
        accepted = decision.accepted_estimate
        assert accepted is not None
        before = _summary(state)
        at = utc_now()
        try:
            acceptance = BudgetAcceptance(
                job_id=identifier,
                estimate=float(accepted),
                actor=self._actor_label(actor),
                accepted_at=at,
            )
            updated = accept_budget(state, acceptance)
        except EpisodeStateError as error:
            raise GovernanceConflictError(str(error)) from error
        audit = build_audit_event(
            action="continue_batch_job",
            confirmation_action=decision.action,
            target=target,
            actor=actor,
            at=at,
            reason=decision.reason,
            before=before,
            after=_summary(updated),
            accepted_estimate=float(accepted),
            details={
                "job_id": identifier,
                "paused_estimate": float(minimum),
                "accepted_estimate": float(accepted),
            },
        ).as_dict()
        with project_lock(self._project_dir(project_id)):
            self._read_audits(project_id)
            self._save_state(project_id, updated)
            self._append_audit(project_id, identifier, audit)
        payload_out = self._state_payload(project_id, updated)
        payload_out.update({"record_status": "continued", "audit": audit})
        return payload_out

    def _parse_in_flight(
        self, state: BatchState, raw: Any
    ) -> dict[str, MockOutcome]:
        if raw is None:
            return {}
        if not isinstance(raw, Mapping):
            raise GovernanceValidationError(
                "in_flight must be an object keyed by episode_id", field="in_flight"
            )
        outcomes: dict[str, MockOutcome] = {}
        allowed_ids = set(state.job.episode_ids)
        for episode_id, value in raw.items():
            if not isinstance(episode_id, str) or not episode_id.strip():
                raise GovernanceValidationError(
                    "in_flight keys must be non-empty episode ids",
                    field="in_flight",
                )
            identifier = episode_id.strip()
            if identifier not in allowed_ids:
                raise GovernanceValidationError(
                    f"in_flight episode {identifier!r} is outside the batch scope",
                    field="in_flight",
                )
            if not isinstance(value, Mapping):
                raise GovernanceValidationError(
                    f"in_flight[{identifier}] must be an object",
                    field=f"in_flight.{identifier}",
                )
            status = value.get("status")
            result_version = value.get("result_version")
            error = value.get("error")
            cost_entry = value.get("cost_entry")
            if cost_entry is not None and not isinstance(cost_entry, Mapping):
                raise GovernanceValidationError(
                    f"in_flight[{identifier}].cost_entry must be an object",
                    field=f"in_flight.{identifier}.cost_entry",
                )
            if cost_entry is not None:
                cost = cost_entry.get("cost")
                if isinstance(cost, bool) or not isinstance(cost, (int, float)):
                    raise GovernanceValidationError(
                        f"in_flight[{identifier}].cost_entry.cost must be numeric",
                        field=f"in_flight.{identifier}.cost_entry.cost",
                    )
            try:
                outcomes[identifier] = MockOutcome(
                    episode_id=identifier,
                    status=str(status),
                    result_version=str(result_version) if result_version is not None else None,
                    cost_entry=dict(cost_entry) if cost_entry is not None else None,
                    error=str(error) if error is not None else None,
                )
            except EpisodeStateError as exc:
                raise GovernanceValidationError(
                    str(exc), field=f"in_flight.{identifier}"
                ) from exc
        return outcomes

    def cancel_job(
        self, project_id: str, job_id: str, payload: object, actor: Any
    ) -> dict[str, Any]:
        identifier = _text(job_id, "job_id")
        assert identifier is not None
        body = parse_model_payload(CancelBatchJobBody, payload)
        target = self.target(project_id, identifier)
        decision = validate_confirmation(
            body,
            allowed_actions=("cancel_batch_job", "cancel_batch"),
            allowed_targets=(target,),
            canonical_action="cancel_batch_job",
            require_reason=True,
        )
        state = self._load_state(project_id, identifier)
        if state.job.status in {"cancelled", "completed", "failed"}:
            raise GovernanceConflictError(
                f"cannot cancel a batch job in terminal status {state.job.status}",
                conflicts=(state.job.status,),
            )
        in_flight = self._parse_in_flight(state, body.in_flight)
        before = _summary(state)
        at = utc_now()
        try:
            updated = cancel_batch(
                state,
                actor=self._actor_label(actor),
                at=at,
                reason=decision.reason,
                in_flight=in_flight,
            )
        except EpisodeStateError as error:
            raise GovernanceConflictError(str(error)) from error
        except BatchError as error:
            raise GovernanceValidationError(str(error)) from error
        audit = build_audit_event(
            action="cancel_batch_job",
            confirmation_action=decision.action,
            target=target,
            actor=actor,
            at=at,
            reason=decision.reason,
            before=before,
            after=_summary(updated),
            details={
                "job_id": identifier,
                "in_flight_episode_ids": sorted(in_flight),
                "in_flight_outcomes": {
                    key: value.status for key, value in sorted(in_flight.items())
                },
            },
        ).as_dict()
        with project_lock(self._project_dir(project_id)):
            self._read_audits(project_id)
            self._save_state(project_id, updated)
            self._append_audit(project_id, identifier, audit)
        payload_out = self._state_payload(project_id, updated)
        payload_out.update({"record_status": "cancelled", "audit": audit})
        return payload_out


def uuid4_hex() -> str:
    from uuid import uuid4

    return uuid4().hex[:12]


def reason_rationale(rationale: str) -> str:
    return rationale


__all__ = ["BatchGovernanceService"]
