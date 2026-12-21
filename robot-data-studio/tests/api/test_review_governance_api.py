from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from robot_data_studio.governance.storage import GovernanceJsonStore
from robot_data_studio.projects.service import ProjectService

from apps.api.main import create_app

SAMPLE = Path("data/samples/lerobot-pusht").resolve()
ACTOR_NAME = "测试管理员"


def _client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(artifact_root=tmp_path / "artifacts"))


def _create_project(client: TestClient) -> str:
    response = client.post("/api/projects", json={"path": str(SAMPLE)})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _review(reviewer: str, conclusion: str) -> dict[str, Any]:
    return {
        "reviewer": reviewer,
        "conclusion": conclusion,
        "basis_event_ids": [f"event-{reviewer}"],
        "at": "2026-01-01T00:00:00Z",
        "note": f"{reviewer} says {conclusion}",
    }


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
    confirmation = _confirmation(action, target)
    if estimated is not None:
        confirmation["accepted_estimate"] = estimated
    payload: dict[str, Any] = {
        "reason": reason,
        "confirmation": confirmation,
        **(extra or {}),
    }
    return client.post(url, json=payload)


# ── arbitration ─────────────────────────────────────────────────────────
def test_conflicting_reviews_open_pending_arbitration_and_conclude(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    base = f"/api/projects/{project_id}/episodes/0/arbitration"
    target = f"{project_id}/episodes/0/arbitration"

    opened = _write(
        client,
        base,
        action="open_arbitration",
        target=target,
        reason="two reviewers disagree",
        extra={"reviews": [_review("alice", "approve"), _review("bob", "reject")]},
    )
    assert opened.status_code == 201, opened.text
    body = opened.json()
    assert body["status"] == "pending"
    assert body["slot"]["status"] == "pending"
    assert [item["reviewer"] for item in body["arbitration"]["reviews"]] == [
        "alice",
        "bob",
    ]
    assert body["arbitration"]["reviews"][0]["basis_event_ids"] == ["event-alice"]
    assert body["effective_review_state"] == "arbitrating"
    assert body["sync"]["status"] == "skipped"
    assert len(body["audits"]) == 1
    open_audit = body["audits"][0]
    assert open_audit["action"] == "open_arbitration"
    assert open_audit["actor"] == ACTOR_NAME
    assert open_audit["at"].endswith("Z")
    assert open_audit["reason"] == "two reviewers disagree"
    assert open_audit["before"] is None
    assert open_audit["after"]["status"] == "pending"

    pending = client.get(base)
    assert pending.status_code == 200
    assert pending.json()["status"] == "pending"
    assert pending.json()["effective_review_state"] == "arbitrating"
    assert pending.json()["effective_review_state"] not in {"approve", "reject"}

    concluded = _write(
        client,
        f"{base}/conclude",
        action="conclude_arbitration",
        target=target,
        reason="basis events show unresolved contact",
        extra={"final_conclusion": "reject"},
    )
    assert concluded.status_code == 200, concluded.text
    recorded = concluded.json()
    assert recorded["status"] == "recorded"
    assert recorded["arbitration"]["final_conclusion"] == "reject"
    assert recorded["arbitration"]["arbitrator"] == ACTOR_NAME
    assert recorded["arbitration"]["arbitrated_at"].endswith("Z")
    assert recorded["arbitration"]["reason"] == "basis events show unresolved contact"
    assert recorded["effective_review_state"] == "reject"
    assert len(recorded["audits"]) == 2
    conclude_audit = recorded["audits"][-1]
    assert conclude_audit["action"] == "conclude_arbitration"
    assert conclude_audit["before"]["status"] == "pending"
    assert conclude_audit["after"]["status"] == "recorded"


def test_non_conflicting_or_duplicate_reviews_are_rejected_without_record(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    base = f"/api/projects/{project_id}/episodes/0/arbitration"
    target = f"{project_id}/episodes/0/arbitration"

    same_conclusion = _write(
        client,
        base,
        action="open_arbitration",
        target=target,
        extra={"reviews": [_review("alice", "approve"), _review("bob", "approve")]},
    )
    assert same_conclusion.status_code == 422
    assert same_conclusion.json()["error"] == "invalid_review"

    same_reviewer = _write(
        client,
        base,
        action="open_arbitration",
        target=target,
        extra={"reviews": [_review("alice", "approve"), _review("alice", "reject")]},
    )
    assert same_reviewer.status_code == 422
    assert same_reviewer.json()["error"] == "invalid_review"

    missing_confirmation = client.post(
        base,
        json={
            "reason": "no confirm",
            "reviews": [_review("alice", "approve"), _review("bob", "reject")],
        },
    )
    assert missing_confirmation.status_code == 422
    assert missing_confirmation.json()["field"] == "confirmation"

    assert client.get(base).json()["status"] == "unrecorded"


def test_duplicate_open_conflicts_and_legacy_records_are_unrecorded(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    base = f"/api/projects/{project_id}/episodes/0/arbitration"
    target = f"{project_id}/episodes/0/arbitration"
    reviews = [_review("alice", "approve"), _review("bob", "reject")]

    legacy = GovernanceJsonStore(
        tmp_path / "artifacts" / "projects" / project_id,
        "governance/arbitration/episode-0.json",
    )
    legacy.write({"episode_index": 0, "audits": []})
    before = client.get(base)
    assert before.status_code == 200
    assert before.json()["status"] == "unrecorded"
    assert before.json()["slot"]["status"] == "unrecorded"
    assert before.json()["arbitration"] is None

    opened = _write(
        client, base, action="open_arbitration", target=target, extra={"reviews": reviews}
    )
    assert opened.status_code == 201

    again = _write(
        client, base, action="open_arbitration", target=target, extra={"reviews": reviews}
    )
    assert again.status_code == 409
    assert again.json()["error"] == "conflict"

    missing = _write(
        client,
        f"/api/projects/{project_id}/episodes/0/arbitration/conclude",
        action="conclude_arbitration",
        target=target,
        extra={"final_conclusion": "approve"},
    )
    assert missing.status_code == 200

    no_pending = _write(
        client,
        f"/api/projects/{project_id}/episodes/0/arbitration/conclude",
        action="conclude_arbitration",
        target=target,
        extra={"final_conclusion": "approve"},
    )
    assert no_pending.status_code == 409


def test_sync_failure_keeps_local_arbitration_and_synced_reports_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[str, int, dict[str, Any]]] = []

    def failed_sync(
        self: ProjectService,
        project_id: str,
        episode_index: int | None,
        slot: dict[str, object] | None,
    ) -> dict[str, object]:
        calls.append((project_id, int(episode_index or 0), dict(slot or {})))
        return {"status": "failed", "error": "network down"}

    monkeypatch.setattr(ProjectService, "sync_arbitration_slot", failed_sync)
    client = _client(tmp_path)
    project_id = _create_project(client)
    base = f"/api/projects/{project_id}/episodes/0/arbitration"
    target = f"{project_id}/episodes/0/arbitration"
    opened = _write(
        client,
        base,
        action="open_arbitration",
        target=target,
        extra={"reviews": [_review("alice", "approve"), _review("bob", "reject")]},
    )
    assert opened.status_code == 201
    assert opened.json()["sync"]["status"] == "failed"
    assert "network down" in opened.json()["sync"]["reason"]

    concluded = _write(
        client,
        f"{base}/conclude",
        action="conclude_arbitration",
        target=target,
        extra={"final_conclusion": "approve"},
    )
    assert concluded.status_code == 200
    assert concluded.json()["sync"]["status"] == "failed"
    assert concluded.json()["status"] == "recorded"
    assert calls[-1][2]["status"] == "recorded"
    assert calls[-1][2]["final_conclusion"] == "approve"
    assert calls[-1][2]["reason"] == "operator approved"

    def synced_sync(
        self: ProjectService,
        project_id: str,
        episode_index: int | None,
        slot: dict[str, object] | None,
    ) -> dict[str, object]:
        calls.append((project_id, int(episode_index or 0), dict(slot or {})))
        return {"status": "synced"}

    monkeypatch.setattr(ProjectService, "sync_arbitration_slot", synced_sync)
    other = f"/api/projects/{project_id}/episodes/1/arbitration"
    other_target = f"{project_id}/episodes/1/arbitration"
    synced = _write(
        client,
        other,
        action="open_arbitration",
        target=other_target,
        extra={"reviews": [_review("alice", "approve"), _review("bob", "reject")]},
    )
    assert synced.status_code == 201
    assert synced.json()["sync"]["status"] == "synced"
    assert calls[-1][2]["status"] == "pending"


# ── manual review queue ─────────────────────────────────────────────────
def test_review_queue_transitions_record_history_without_changing_episode(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    queue_url = f"/api/projects/{project_id}/review-queue"
    queue_target = f"{project_id}/review-queue"
    cleaning_before = client.get(f"/api/projects/{project_id}/cleaning").json()

    created = _write(
        client,
        queue_url,
        action="create_review_queue_item",
        target=queue_target,
        reason="monthly sample",
        extra={
            "item_id": "q-1",
            "episode_index": 0,
            "selection_reason": "monthly sample 20%",
            "assignee": "alice",
            "sampling_ref": "s1/2026-01",
        },
    )
    assert created.status_code == 201, created.text
    item = created.json()["item"]
    assert item["status"] == "pending"
    assert item["assignee"] == "alice"
    assert item["sampling_ref"] == "s1/2026-01"
    assert item["transitions"][0]["actor"] == ACTOR_NAME
    assert item["transitions"][0]["status"] == "pending"

    item_target = f"{project_id}/review-queue/q-1"
    in_review = _write(
        client,
        f"{queue_url}/q-1/transitions",
        action="transition_review_queue_item",
        target=item_target,
        reason="started review",
        extra={"status": "in_review"},
    )
    assert in_review.status_code == 200, in_review.text
    assert in_review.json()["item"]["status"] == "in_review"
    assert [entry["status"] for entry in in_review.json()["item"]["transitions"]] == [
        "pending",
        "in_review",
    ]

    completed = _write(
        client,
        f"{queue_url}/q-1/transitions",
        action="transition_review_queue_item",
        target=item_target,
        reason="looks bad",
        extra={"status": "completed", "conclusion": "reject"},
    )
    assert completed.status_code == 200, completed.text
    done = completed.json()["item"]
    assert done["status"] == "completed"
    assert done["conclusion"] == "reject"
    assert [entry["status"] for entry in done["transitions"]] == [
        "pending",
        "in_review",
        "completed",
    ]
    assert len(completed.json()["audits"]) == 3
    last_audit = completed.json()["audits"][-1]
    assert last_audit["action"] == "transition_review_queue_item"
    assert last_audit["before"]["status"] == "in_review"
    assert last_audit["after"]["status"] == "completed"

    # Completing a queue item does not alter the episode gate state.
    cleaning_after = client.get(f"/api/projects/{project_id}/cleaning").json()
    before_statuses = [
        (item["episode_index"], item["status"], item["review"])
        for item in cleaning_before["results"]
    ]
    after_statuses = [
        (item["episode_index"], item["status"], item["review"])
        for item in cleaning_after["results"]
    ]
    assert after_statuses == before_statuses

    listed = client.get(queue_url, params={"status": "completed", "assignee": "alice"})
    assert listed.status_code == 200
    assert [entry["item_id"] for entry in listed.json()["items"]] == ["q-1"]
    assert client.get(queue_url, params={"status": "pending"}).json()["items"] == []

    terminal = _write(
        client,
        f"{queue_url}/q-1/transitions",
        action="transition_review_queue_item",
        target=item_target,
        reason="late change",
        extra={"status": "in_review"},
    )
    assert terminal.status_code == 409
    assert client.get(queue_url).json()["items"][0]["status"] == "completed"


def test_review_queue_return_reassign_and_invalid_transitions(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    queue_url = f"/api/projects/{project_id}/review-queue"
    queue_target = f"{project_id}/review-queue"
    created = _write(
        client,
        queue_url,
        action="create_review_queue_item",
        target=queue_target,
        reason="sample",
        extra={
            "item_id": "q-2",
            "episode_index": 0,
            "selection_reason": "representative",
            "assignee": "alice",
        },
    )
    assert created.status_code == 201
    item_target = f"{project_id}/review-queue/q-2"

    illegal_jump = _write(
        client,
        f"{queue_url}/q-2/transitions",
        action="transition_review_queue_item",
        target=item_target,
        reason="skip in_review",
        extra={"status": "completed", "conclusion": "approve"},
    )
    assert illegal_jump.status_code == 409
    assert illegal_jump.json()["error"] == "invalid_transition"

    missing_confirm = client.post(
        f"{queue_url}/q-2/transitions",
        json={"reason": "x", "status": "in_review"},
    )
    assert missing_confirm.status_code == 422
    assert missing_confirm.json()["field"] == "confirmation"

    started = _write(
        client,
        f"{queue_url}/q-2/transitions",
        action="transition_review_queue_item",
        target=item_target,
        reason="start",
        extra={"status": "in_review"},
    )
    assert started.status_code == 200
    no_conclusion = _write(
        client,
        f"{queue_url}/q-2/transitions",
        action="transition_review_queue_item",
        target=item_target,
        reason="done without conclusion",
        extra={"status": "completed"},
    )
    assert no_conclusion.status_code == 422
    assert no_conclusion.json()["error"] == "invalid_review"
    returned = _write(
        client,
        f"{queue_url}/q-2/transitions",
        action="transition_review_queue_item",
        target=item_target,
        reason="needs another reviewer",
        extra={"status": "returned", "assignee": "bob"},
    )
    assert returned.status_code == 200
    assert returned.json()["item"]["status"] == "returned"
    assert returned.json()["item"]["assignee"] == "bob"
    assert [entry["status"] for entry in returned.json()["item"]["transitions"]] == [
        "pending",
        "in_review",
        "returned",
    ]

    reassigned = _write(
        client,
        f"{queue_url}/q-2/transitions",
        action="transition_review_queue_item",
        target=item_target,
        reason="reassigned review",
        extra={"status": "in_review"},
    )
    assert reassigned.status_code == 200
    assert reassigned.json()["item"]["assignee"] == "bob"
    assert reassigned.json()["item"]["status"] == "in_review"
    assert len(reassigned.json()["item"]["transitions"]) == 4

    duplicate = _write(
        client,
        queue_url,
        action="create_review_queue_item",
        target=queue_target,
        reason="duplicate",
        extra={
            "item_id": "q-2",
            "episode_index": 0,
            "selection_reason": "again",
            "assignee": "alice",
        },
    )
    assert duplicate.status_code == 409


# ── sampling configuration and reports ───────────────────────────────────
def test_sampling_config_versions_rollback_and_audit(tmp_path: Path) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    config_url = f"/api/projects/{project_id}/review-sampling/config"
    versions_url = f"{config_url}/versions"
    rollback_url = f"{config_url}/rollback"
    target = f"{project_id}/review-sampling/config"

    empty = client.get(config_url)
    assert empty.status_code == 200
    assert empty.json()["status"] == "not_recorded"
    assert empty.json()["current"] is None
    assert empty.json()["history"] == []
    assert "ratio" not in empty.json()

    missing_confirm = client.post(
        versions_url,
        json={"version": "s1", "ratio": 0.2, "minimum_sample": 2, "month_boundary_day": 1},
    )
    assert missing_confirm.status_code == 422
    assert missing_confirm.json()["field"] == "confirmation"

    invalid_cases = (
        ({"version": "s1", "ratio": 0.0, "minimum_sample": 2, "month_boundary_day": 1}, "ratio"),
        ({"version": "s1", "ratio": 1.5, "minimum_sample": 2, "month_boundary_day": 1}, "ratio"),
        (
            {"version": "s1", "ratio": 0.2, "minimum_sample": 0, "month_boundary_day": 1},
            "minimum_sample",
        ),
        (
            {"version": "s1", "ratio": 0.2, "minimum_sample": 2, "month_boundary_day": 29},
            "month_boundary_day",
        ),
    )
    for extra, field in invalid_cases:
        rejected = _write(
            client,
            versions_url,
            action="create_sampling_version",
            target=target,
            reason="set sampling",
            extra=extra,
        )
        assert rejected.status_code == 422, rejected.text
        assert rejected.json()["field"] == field
    assert client.get(config_url).json()["status"] == "not_recorded"

    first = _write(
        client,
        versions_url,
        action="create_sampling_version",
        target=target,
        reason="initial sampling",
        extra={"version": "s1", "ratio": 0.2, "minimum_sample": 2, "month_boundary_day": 1},
    )
    assert first.status_code == 201, first.text
    assert first.json()["current"]["version"] == "s1"
    assert len(first.json()["history"]) == 1
    assert first.json()["audits"][0]["action"] == "create"
    assert first.json()["audits"][0]["actor"] == ACTOR_NAME
    assert first.json()["audits"][0]["before"] is None

    second = _write(
        client,
        versions_url,
        action="create_sampling_version",
        target=target,
        reason="increase coverage",
        extra={"version": "s2", "ratio": 0.5, "minimum_sample": 3, "month_boundary_day": 5},
    )
    assert second.status_code == 201
    assert second.json()["current"]["version"] == "s2"
    assert [entry["version"] for entry in second.json()["history"]] == ["s1", "s2"]
    version_audit = second.json()["audits"][-1]
    assert version_audit["action"] == "version"
    assert version_audit["before"]["version"] == "s1"
    assert version_audit["after"]["version"] == "s2"
    assert version_audit["reason"] == "increase coverage"

    duplicate = _write(
        client,
        versions_url,
        action="create_sampling_version",
        target=target,
        reason="duplicate",
        extra={"version": "s2", "ratio": 0.3, "minimum_sample": 2, "month_boundary_day": 1},
    )
    assert duplicate.status_code == 409
    assert client.get(config_url).json()["current"]["version"] == "s2"

    rolled = _write(
        client,
        rollback_url,
        action="rollback_sampling_config",
        target=target,
        reason="revert to s1",
        extra={"version": "s1"},
    )
    assert rolled.status_code == 200, rolled.text
    assert rolled.json()["current"]["version"] == "s1"
    assert [entry["version"] for entry in rolled.json()["history"]] == ["s1", "s2"]
    rollback_audit = rolled.json()["audits"][-1]
    assert rollback_audit["action"] == "rollback"
    assert rollback_audit["before"]["version"] == "s2"
    assert rollback_audit["after"]["version"] == "s1"
    assert rollback_audit["reason"] == "revert to s1"

    missing_version = _write(
        client,
        rollback_url,
        action="rollback_sampling_config",
        target=target,
        reason="missing",
        extra={"version": "s9"},
    )
    assert missing_version.status_code == 409

    current = client.get(config_url).json()
    assert current["status"] == "recorded"
    assert current["current"]["version"] == "s1"
    assert len(current["audits"]) == 3


def test_sampling_report_states_and_historical_config_version(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    config_url = f"/api/projects/{project_id}/review-sampling/config"
    report_url = f"/api/projects/{project_id}/review-sampling/report"
    target = f"{project_id}/review-sampling/config"

    missing = client.get(report_url, params={"month": "2026-01"})
    assert missing.status_code == 200
    assert missing.json()["status"] == "unavailable"
    assert missing.json()["agreement"] is None
    assert "sampling configuration" in missing.json()["reason"]

    invalid = client.get(report_url, params={"month": "2026-13"})
    assert invalid.status_code == 422
    assert invalid.json()["field"] == "month"

    _write(
        client,
        f"{config_url}/versions",
        action="create_sampling_version",
        target=target,
        reason="initial",
        extra={"version": "s1", "ratio": 0.2, "minimum_sample": 2, "month_boundary_day": 1},
    )
    samples = GovernanceJsonStore(
        tmp_path / "artifacts" / "projects" / project_id,
        "governance/review-sampling/samples.json",
    )
    samples.write(
        {
            "samples": [
                {
                    "episode_id": "ep-1",
                    "human_conclusion": "approve",
                    "model_conclusion": "approve",
                    "model_version": "m1",
                    "prompt_version": "p1",
                    "month": "2026-01",
                },
                {
                    "episode_id": "ep-2",
                    "human_conclusion": "reject",
                    "model_conclusion": "approve",
                    "model_version": "m1",
                    "prompt_version": "p1",
                    "month": "2026-01",
                },
                {
                    "episode_id": "ep-3",
                    "human_conclusion": "approve",
                    "model_conclusion": "approve",
                    "model_version": "m1",
                    "prompt_version": "p1",
                    "month": "2026-02",
                },
                {
                    "episode_id": "ep-4",
                    "human_conclusion": "reject",
                    "model_conclusion": "reject",
                    "model_version": "m2",
                    "prompt_version": "p2",
                    "at": "2026-03-05T00:00:00Z",
                },
            ]
        }
    )

    small = client.get(report_url, params={"month": "2026-02"})
    assert small.status_code == 200
    assert small.json()["status"] == "insufficient"
    assert small.json()["sample_count"] == 1
    assert small.json()["agreement"] is None
    assert small.json()["config_version"] == "s1"

    computed = client.get(report_url, params={"month": "2026-01"})
    assert computed.status_code == 200
    body = computed.json()
    assert body["status"] == "computed"
    assert body["config_version"] == "s1"
    assert body["ratio"] == 0.2
    assert body["sample_count"] == 2
    assert body["agreeing_count"] == 1
    assert body["agreement"] == 0.5
    assert body["disagreements"] == ["ep-2"]
    assert body["model_versions"] == ["m1"]
    assert body["prompt_versions"] == ["p1"]

    # A later config version must not rewrite the report generated for that month.
    _write(
        client,
        f"{config_url}/versions",
        action="create_sampling_version",
        target=target,
        reason="new config",
        extra={"version": "s2", "ratio": 0.5, "minimum_sample": 5, "month_boundary_day": 1},
    )
    historical = client.get(report_url, params={"month": "2026-01"}).json()
    assert historical["config_version"] == "s1"
    assert historical["ratio"] == 0.2
    assert historical["agreement"] == 0.5

    historical_small = client.get(report_url, params={"month": "2026-02"}).json()
    assert historical_small["config_version"] == "s1"

    new_month = client.get(report_url, params={"month": "2026-03"}).json()
    assert new_month["status"] == "insufficient"
    assert new_month["config_version"] == "s2"
    assert new_month["sample_count"] == 1
    assert new_month["agreement"] is None
