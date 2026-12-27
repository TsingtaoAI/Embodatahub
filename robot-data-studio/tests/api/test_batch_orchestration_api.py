from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from robot_data_studio.quality.batch_orchestration import (
    BatchJob,
    BatchState,
    BatchStore,
    EpisodeProcessingRecord,
    create_batch_job,
)

from apps.api.main import create_app

SAMPLE = Path("data/samples/lerobot-pusht").resolve()
ACTOR_NAME = "测试管理员"


def _client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(artifact_root=tmp_path / "artifacts"))


def _create_project(client: TestClient) -> str:
    response = client.post("/api/projects", json={"path": str(SAMPLE)})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _project_dir(tmp_path: Path, project_id: str) -> Path:
    return tmp_path / "artifacts" / "projects" / project_id


def _confirmation(action: str, target: str, **extra: Any) -> dict[str, Any]:
    return {
        "action": action,
        "target": target,
        "acknowledged": True,
        **extra,
    }


def _write(
    client: TestClient,
    url: str,
    *,
    action: str,
    target: str,
    reason: str = "operator approved",
    extra: dict[str, Any] | None = None,
    estimated: float | None = None,
) -> Any:
    if url.endswith("/batch-jobs"):
        extra = {
            "execution_target": "cleaning",
            "target_version": "clean-v1",
            **(extra or {}),
        }
    confirmation = _confirmation(action, target)
    if estimated is not None:
        confirmation["accepted_estimate"] = estimated
    return client.post(
        url,
        json={
            "reason": reason,
            "confirmation": confirmation,
            **(extra or {}),
        },
    )


def _seed_job(
    tmp_path: Path,
    project_id: str,
    job_id: str,
    *,
    status: str = "running",
    reason: str | None = None,
    episodes: tuple[str, ...] = ("ep-1", "ep-2"),
    records: tuple[EpisodeProcessingRecord, ...] = (),
    budget_pause: dict[str, Any] | None = None,
) -> None:
    project_dir = _project_dir(tmp_path, project_id)
    job = create_batch_job(
        job_id=job_id,
        project_id=project_id,
        episode_ids=episodes,
        config_version="config-v1",
        priority=50,
        concurrency_limit=2,
    )
    job = BatchJob(
        **{
            **job.as_dict(),
            "status": status,
            "reason": reason,
        }
    )
    state = BatchState(
        job=job,
        records=records,
        budget_pause=budget_pause,
    )
    BatchStore(project_dir).save(state)


def _write_batch_config(
    tmp_path: Path, project_id: str, config: dict[str, Any]
) -> None:
    path = _project_dir(tmp_path, project_id) / "governance" / "batch" / "config.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"schema_version": 1, **config}), encoding="utf-8"
    )


# ── 3.5 create/list/detail ───────────────────────────────────────────────
def test_batch_detail_exposes_episode_execution_and_waiting_reasons(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    job = create_batch_job(
        job_id="detail-job",
        project_id=project_id,
        episode_ids=("ep-1", "ep-2"),
        config_version="config-v1",
        execution_target="labeling",
        target_version="label-v3",
        priority=50,
        concurrency_limit=1,
        active_count=1,
    )
    failed_record = EpisodeProcessingRecord(
        episode_id="ep-1",
        attempt=2,
        status="failed",
        cost_entry={"cost": 0.75, "unit": "usd"},
        billed=True,
        error="operator timed out",
        executor_mode="production",
        target_version="label-v3",
        failure_stage="labeling",
        error_context={"operator": "vlm-local"},
        job_id="detail-job",
    )
    state = BatchState(
        job=job,
        records=(failed_record,),
        gpu_decision={
            "selected_card": None,
            "status": "waiting",
            "rationale": "gpu-a is below the memory threshold",
        },
        budget_pause={
            "status": "paused",
            "estimate": 4.0,
            "remaining": 2.0,
            "reason": "estimate exceeds the remaining budget",
        },
    )
    BatchStore(_project_dir(tmp_path, project_id)).save(state)

    response = client.get(
        f"/api/projects/{project_id}/batch-jobs/detail-job"
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["job"]["execution_target"] == "labeling"
    assert body["job"]["target_version"] == "label-v3"
    assert body["job"]["reason"] == "concurrency limit reached; job is waiting for a slot"
    assert body["execution_boundary"]["mode"] == "production"
    assert body["records"] == [
        {
            "job_id": "detail-job",
            "episode_id": "ep-1",
            "attempt": 2,
            "status": "failed",
            "result_version": None,
            "cost_entry": {"cost": 0.75, "unit": "usd"},
            "billed": True,
            "error": "operator timed out",
            "executor_mode": "production",
            "production": True,
            "target_version": "label-v3",
            "failure_stage": "labeling",
            "error_context": {"operator": "vlm-local"},
            "idempotency_key": {
                "job_id": "detail-job",
                "episode_id": "ep-1",
                "target_version": "label-v3",
                "attempt": 2,
            },
        }
    ]
    assert body["gpu_decision"]["rationale"] == "gpu-a is below the memory threshold"
    assert body["budget_pause"]["reason"] == "estimate exceeds the remaining budget"


def test_create_list_and_detail_batch_jobs(tmp_path: Path) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    collection = f"/api/projects/{project_id}/batch-jobs"
    target = f"{project_id}/batch-jobs"

    empty = client.get(collection)
    assert empty.status_code == 200
    assert empty.json()["status"] == "not_recorded"
    assert empty.json()["jobs"] == []

    created = _write(
        client,
        collection,
        action="create_batch_job",
        target=target,
        reason="start annotation batch",
        extra={
            "job_id": "job-1",
            "episode_ids": ["ep-1", "ep-2"],
            "config_version": "config-v1",
            "priority": 60,
            "concurrency_limit": 1,
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["record_status"] == "created"
    assert body["status"] == "running"
    assert body["job_id"] == "job-1"
    assert body["job"]["priority"] == 60
    assert body["records"] == []
    assert body["completed_episode_ids"] == []
    assert body["pending_episode_ids"] == ["ep-1", "ep-2"]
    assert body["cost_total"] == 0.0
    assert body["executor_state"] == "queued"
    assert body["execution_boundary"]["status"] == "configured"
    assert body["execution_boundary"]["mode"] == "production"
    assert body["execution_boundary"]["target"] == "cleaning"
    assert body["audit"]["actor"] == ACTOR_NAME
    assert body["audit"]["at"].endswith("Z")
    assert body["audit"]["confirmation_action"] == "create_batch_job"
    assert body["audit"]["details"]["job_id"] == "job-1"

    second = _write(
        client,
        collection,
        action="create_batch_job",
        target=target,
        extra={
            "job_id": "job-2",
            "episode_ids": ["ep-3"],
            "config_version": "config-v1",
            "concurrency_limit": 1,
        },
    )
    assert second.status_code == 201, second.text
    assert second.json()["status"] == "queued"
    assert "concurrency limit" in (second.json()["job"]["reason"] or "")

    listed = client.get(collection)
    assert listed.status_code == 200
    listed_body = listed.json()
    assert listed_body["status"] == "recorded"
    assert listed_body["count"] == 2
    assert [item["job_id"] for item in listed_body["jobs"]] == ["job-1", "job-2"]

    detail = client.get(f"{collection}/job-1")
    assert detail.status_code == 200, detail.text
    detail_body = detail.json()
    assert detail_body["record_status"] == "recorded"
    assert detail_body["job_id"] == "job-1"
    assert detail_body["pending_episode_ids"] == ["ep-1", "ep-2"]
    assert [entry["action"] for entry in detail_body["audits"]] == [
        "create_batch_job"
    ]

    missing = client.get(f"{collection}/missing")
    assert missing.status_code == 404
    mismatched_target = _write(
        client,
        collection,
        action="create_batch_job",
        target="another-project/batch-jobs",
        extra={"episode_ids": ["ep-1"], "config_version": "config-v1"},
    )
    assert mismatched_target.status_code == 422
    assert mismatched_target.json()["field"] == "confirmation.target"


def test_create_rejects_missing_duplicate_and_invalid_limits(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    url = f"/api/projects/{project_id}/batch-jobs"
    target = f"{project_id}/batch-jobs"

    no_scope = _write(
        client,
        url,
        action="create_batch_job",
        target=target,
        extra={"config_version": "config-v1"},
    )
    assert no_scope.status_code == 422, no_scope.text
    assert no_scope.json()["field"] == "episode_ids"

    duplicate = _write(
        client,
        url,
        action="create_batch_job",
        target=target,
        extra={
            "episode_ids": ["ep-1", "ep-1"],
            "config_version": "config-v1",
        },
    )
    assert duplicate.status_code == 422, duplicate.text
    assert "unique episode ids" in duplicate.json()["message"]

    bad_priority = _write(
        client,
        url,
        action="create_batch_job",
        target=target,
        extra={
            "episode_ids": ["ep-1"],
            "config_version": "config-v1",
            "priority": 101,
        },
    )
    assert bad_priority.status_code == 422, bad_priority.text

    bad_concurrency = _write(
        client,
        url,
        action="create_batch_job",
        target=target,
        extra={
            "episode_ids": ["ep-1"],
            "config_version": "config-v1",
            "concurrency_limit": 0,
        },
    )
    assert bad_concurrency.status_code == 422, bad_concurrency.text

    no_confirmation = client.post(
        url,
        json={
            "reason": "missing confirmation",
            "episode_ids": ["ep-1"],
            "config_version": "config-v1",
        },
    )
    assert no_confirmation.status_code == 422
    assert client.get(url).json()["count"] == 0


def test_budget_pause_and_explicit_continue(tmp_path: Path) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    url = f"/api/projects/{project_id}/batch-jobs"
    target = f"{project_id}/batch-jobs"

    created = _write(
        client,
        url,
        action="create_batch_job",
        target=target,
        extra={
            "job_id": "budget-job",
            "episode_ids": ["ep-1", "ep-2"],
            "config_version": "config-v1",
            "budget": 1.0,
            "pending_estimates": {"ep-1": 0.6, "ep-2": 0.6},
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["status"] == "paused"
    assert body["budget_pause"]["estimate"] == 1.2
    assert body["budget_pause"]["reason"]
    assert body["records"] == []
    assert body["cost_total"] == 0.0
    assert body["budget_decision"]["status"] == "paused"

    job_url = f"{url}/budget-job"
    job_target = f"{project_id}/batch-jobs/budget-job"

    resume = _write(
        client,
        f"{job_url}/resume",
        action="resume_batch_job",
        target=job_target,
    )
    assert resume.status_code == 409, resume.text

    missing_estimate = _write(
        client,
        f"{job_url}/continue",
        action="continue_batch_job",
        target=job_target,
    )
    assert missing_estimate.status_code == 422, missing_estimate.text
    assert missing_estimate.json()["field"] == "confirmation.accepted_estimate"

    low_estimate = _write(
        client,
        f"{job_url}/continue",
        action="continue_batch_job",
        target=job_target,
        estimated=0.5,
    )
    assert low_estimate.status_code == 422, low_estimate.text
    assert "below the current paused estimate" in low_estimate.json()["message"]

    continued = _write(
        client,
        f"{job_url}/continue",
        action="continue_batch_job",
        target=job_target,
        reason="accept higher cost",
        estimated=1.2,
    )
    assert continued.status_code == 200, continued.text
    continued_body = continued.json()
    assert continued_body["record_status"] == "continued"
    assert continued_body["status"] == "running"
    assert continued_body["budget_pause"] is None
    assert continued_body["budget_acceptances"][0]["actor"] == ACTOR_NAME
    assert continued_body["budget_acceptances"][0]["estimate"] == 1.2
    assert continued_body["audit"]["accepted_estimate"] == 1.2
    assert continued_body["audit"]["actor"] == ACTOR_NAME
    assert continued_body["audit"]["details"]["paused_estimate"] == 1.2


def test_gpu_admission_rejects_waiting_and_selects_allowed_card(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    _write_batch_config(
        tmp_path,
        project_id,
        {
            "gpu": {
                "allowed_cards": {"a100": 80, "l40": 40},
                "rejected_cards": ["forbidden"],
                "available_cards": {"a100": 80},
            }
        },
    )
    url = f"/api/projects/{project_id}/batch-jobs"
    target = f"{project_id}/batch-jobs"

    rejected = _write(
        client,
        url,
        action="create_batch_job",
        target=target,
        extra={
            "job_id": "gpu-bad",
            "episode_ids": ["ep-1"],
            "config_version": "config-v1",
            "requested_card": "forbidden",
        },
    )
    assert rejected.status_code == 422, rejected.text
    assert "rejected set" in rejected.json()["message"]
    unknown = _write(
        client,
        url,
        action="create_batch_job",
        target=target,
        extra={
            "job_id": "gpu-unknown",
            "episode_ids": ["ep-1"],
            "config_version": "config-v1",
            "requested_card": "h100",
        },
    )
    assert unknown.status_code == 422, unknown.text
    assert "not in the allowed set" in unknown.json()["message"]
    assert client.get(url).json()["count"] == 0

    waiting = _write(
        client,
        url,
        action="create_batch_job",
        target=target,
        extra={
            "job_id": "gpu-wait",
            "episode_ids": ["ep-1"],
            "config_version": "config-v1",
            "requested_card": "l40",
        },
    )
    assert waiting.status_code == 201, waiting.text
    waiting_body = waiting.json()
    assert waiting_body["status"] == "waiting_gpu"
    assert waiting_body["gpu_decision"]["status"] == "waiting"
    assert waiting_body["gpu_decision"]["selected_card"] is None
    assert "threshold" in waiting_body["gpu_decision"]["rationale"]

    admitted = _write(
        client,
        url,
        action="create_batch_job",
        target=target,
        extra={
            "job_id": "gpu-ok",
            "episode_ids": ["ep-2"],
            "config_version": "config-v1",
            "requested_card": "a100",
        },
    )
    assert admitted.status_code == 201, admitted.text
    admitted_body = admitted.json()
    assert admitted_body["status"] == "running"
    assert admitted_body["gpu_decision"] == {
        "selected_card": "a100",
        "status": "admitted",
        "rationale": "explicit card 'a100' is allowed",
    }


# ── 3.6 resume / cancel ─────────────────────────────────────────────────
def test_resume_skips_completed_reuses_retry_limit_and_preserves_cost(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    records = (
        EpisodeProcessingRecord(
            episode_id="ep-1",
            attempt=1,
            status="completed",
            result_version="v1",
            cost_entry={"cost": 1.0, "episode_index": "ep-1"},
            billed=True,
        ),
        EpisodeProcessingRecord(
            episode_id="ep-2",
            attempt=1,
            status="failed",
            error="first failure",
        ),
        EpisodeProcessingRecord(
            episode_id="ep-2",
            attempt=2,
            status="failed",
            error="second failure",
        ),
        EpisodeProcessingRecord(
            episode_id="ep-2",
            attempt=3,
            status="failed",
            error="third failure",
        ),
    )
    _seed_job(
        tmp_path,
        project_id,
        "resume-job",
        episodes=("ep-1", "ep-2"),
        records=records,
    )
    job_url = f"/api/projects/{project_id}/batch-jobs/resume-job"
    job_target = f"{project_id}/batch-jobs/resume-job"

    resumed = _write(
        client,
        f"{job_url}/resume",
        action="resume_batch_job",
        target=job_target,
        reason="resume unfinished work",
    )
    assert resumed.status_code == 200, resumed.text
    body = resumed.json()
    assert body["record_status"] == "resumed"
    assert body["skipped_completed"] == ["ep-1"]
    assert body["exhausted"] == ["ep-2"]
    assert body["submitted"] == []
    assert body["cost_total"] == 1.0
    ep1_records = [
        record for record in body["records"] if record["episode_id"] == "ep-1"
    ]
    assert len(ep1_records) == 1
    assert ep1_records[0]["cost_entry"]["cost"] == 1.0
    assert body["audit"]["actor"] == ACTOR_NAME

    repeated = _write(
        client,
        f"{job_url}/resume",
        action="resume_batch_job",
        target=job_target,
    )
    assert repeated.status_code == 200, repeated.text
    repeated_body = repeated.json()
    assert repeated_body["skipped_completed"] == ["ep-1"]
    assert repeated_body["exhausted"] == ["ep-2"]
    assert repeated_body["submitted"] == []
    ep2_after = [
        record
        for record in repeated_body["records"]
        if record["episode_id"] == "ep-2"
    ]
    assert len(ep2_after) == 3
    assert all(record["status"] == "failed" for record in ep2_after)
    assert ep2_after[-1]["error"] == "third failure"
    ep1_after = [
        record
        for record in repeated_body["records"]
        if record["episode_id"] == "ep-1"
    ]
    assert len(ep1_after) == 1
    assert repeated_body["cost_total"] == 1.0

    detail = client.get(job_url)
    assert detail.status_code == 200
    assert detail.json()["completed_episode_ids"] == ["ep-1"]


def test_cancel_records_in_flight_outcome_and_rejects_terminal(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    _seed_job(tmp_path, project_id, "cancel-job")
    job_url = f"/api/projects/{project_id}/batch-jobs/cancel-job"
    job_target = f"{project_id}/batch-jobs/cancel-job"

    invalid_scope = _write(
        client,
        f"{job_url}/cancel",
        action="cancel_batch_job",
        target=job_target,
        extra={
            "in_flight": {
                "outside": {"status": "completed", "result_version": "v1"}
            }
        },
    )
    assert invalid_scope.status_code == 422, invalid_scope.text

    cancelled = _write(
        client,
        f"{job_url}/cancel",
        action="cancel_batch_job",
        target=job_target,
        reason="stop batch now",
        extra={
            "in_flight": {
                "ep-1": {
                    "status": "completed",
                    "result_version": "result-v1",
                    "cost_entry": {"cost": 0.75, "episode": "ep-1"},
                }
            }
        },
    )
    assert cancelled.status_code == 200, cancelled.text
    body = cancelled.json()
    assert body["record_status"] == "cancelled"
    assert body["status"] == "cancelled"
    assert body["cancellation"]["actor"] == ACTOR_NAME
    assert body["cancellation"]["reason"] == "stop batch now"
    assert body["cancellation"]["at"].endswith("Z")
    records = {(item["episode_id"], item["status"]): item for item in body["records"]}
    assert ("ep-1", "completed") in records
    in_flight = records[("ep-1", "completed")]
    assert in_flight["result_version"] == "result-v1"
    assert in_flight["cost_entry"]["cost"] == 0.75
    assert in_flight["billed"] is True
    assert ("ep-2", "cancelled") in records
    assert body["cost_total"] == 0.75
    assert body["executor_state"] == "cancelled"
    assert body["audit"]["actor"] == ACTOR_NAME
    assert body["audit"]["details"]["in_flight_outcomes"] == {
        "ep-1": "completed"
    }

    again = _write(
        client,
        f"{job_url}/cancel",
        action="cancel_batch_job",
        target=job_target,
    )
    assert again.status_code == 409, again.text

    missing_confirmation = client.post(
        f"{job_url}/resume",
        json={"reason": "no confirmation"},
    )
    assert missing_confirmation.status_code == 422
