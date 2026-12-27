from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient
from robot_data_studio.audit import events

from apps.api.main import create_app

SAMPLE = Path("data/samples/lerobot-pusht").resolve()


def _write_check_run(
    artifact_root: Path,
    project_id: str,
    run_id: str,
    episode_id: str,
) -> None:
    event = events.new_event(
        event_id=f"event-{run_id}",
        dataset_id=project_id,
        scope="episode",
        code="action_jump",
        summary="Unexpected action jump",
        detail_target=events.DetailTarget(
            project_id=project_id,
            run_id=run_id,
            stage_id="sudden_change",
            episode_id=episode_id,
        ),
        evidence=(events.MeasurementEvidence(name="delta", value=1.0),),
        confidence=0.8,
        limitation="sampled frames only",
        producer=events.EventProducer(kind="deterministic", name="checks", version="1"),
        created_at="2026-12-27T00:00:00Z",
        episode_id=episode_id,
    )
    path = artifact_root / "projects" / project_id / "filters" / "runs" / run_id / "checks.json"
    path.parent.mkdir(parents=True)
    path.write_text(
        events_document(run_id, event),
        encoding="utf-8",
    )


def events_document(run_id: str, event: events.AuditEvent) -> str:
    return json.dumps(
        {
            "run_id": run_id,
            "checks": [
                {
                    "check_id": "signal_integrity",
                    "status": "finding",
                    "scope": "dataset",
                    "reason": "one episode has a finding",
                    "limitations": ["sampled frames only"],
                    "event_ids": [event.event_id],
                }
            ],
            "events": [events.event_to_document(event)],
        }
    )


def _create_project(client: TestClient) -> str:
    response = client.post("/api/projects", json={"path": str(SAMPLE)})
    assert response.status_code == 201
    return response.json()["id"]


def test_check_run_list_is_paginated_and_episode_scoped(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project_id = _create_project(client)
    _write_check_run(tmp_path, project_id, "run-0", "0")
    _write_check_run(tmp_path, project_id, "run-1", "ep-1")

    first_page = client.get(
        f"/api/projects/{project_id}/check-runs",
        params={"limit": 1, "offset": 0},
    )
    second_page = client.get(
        f"/api/projects/{project_id}/check-runs",
        params={"limit": 1, "offset": 1},
    )
    episode_runs = client.get(
        f"/api/projects/{project_id}/check-runs",
        params={"episode_index": 0},
    )
    episode_detail = client.get(
        f"/api/projects/{project_id}/episodes/0/check-runs"
    )

    assert first_page.status_code == second_page.status_code == 200
    assert first_page.json()["total"] == second_page.json()["total"] == 2
    assert first_page.json()["runs"][0]["run_id"] != second_page.json()["runs"][0]["run_id"]
    assert episode_runs.json()["total"] == 1
    assert episode_runs.json()["runs"][0]["events"][0]["episode_id"] == "0"
    detail = episode_detail.json()
    assert detail["episode_index"] == 0
    assert detail["episode_id"] == f"{project_id}/ep-0"
    assert detail["runs"][0]["checks"][0]["status"] == "finding"
    assert detail["runs"][0]["checks"][0]["limitations"] == ["sampled frames only"]
    assert detail["runs"][0]["events"][0]["confidence"] == 0.8


def test_check_run_api_reports_foreign_artifact_unavailable_and_rejects_bad_episode(
    tmp_path: Path,
) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project_id = _create_project(client)
    foreign_dir = tmp_path / "projects" / project_id / "filters" / "runs" / "run-foreign"
    foreign_dir.mkdir(parents=True)
    foreign_event = events.new_event(
        event_id="foreign-event",
        dataset_id="foreign-project",
        scope="episode",
        code="action_jump",
        summary="Foreign event",
        detail_target=events.DetailTarget(
            project_id="foreign-project",
            run_id="run-foreign",
            stage_id="sudden_change",
            episode_id="ep-0",
        ),
        evidence=(events.MeasurementEvidence(name="delta", value=1.0),),
        confidence=0.5,
        limitation="not provided",
        producer=events.EventProducer(kind="deterministic", name="checks", version="1"),
        created_at="2026-12-27T00:00:00Z",
        episode_id="ep-0",
    )
    (foreign_dir / "checks.json").write_text(
        events_document("run-foreign", foreign_event),
        encoding="utf-8",
    )

    response = client.get(f"/api/projects/{project_id}/check-runs")
    bad_episode = client.get(f"/api/projects/{project_id}/episodes/99999/check-runs")

    unavailable = next(run for run in response.json()["runs"] if run["run_id"] == "run-foreign")
    assert unavailable["status"] == "unavailable"
    assert "another project" in unavailable["reason"]
    assert unavailable["events"] == []
    assert bad_episode.status_code == 404
