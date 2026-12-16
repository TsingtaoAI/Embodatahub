from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from robot_data_studio.labeling.store import TimelinePackageStore
from robot_data_studio.projects import service as service_module
from robot_data_studio.projects.labeling_service import LabelingBoundaryService

from apps.api.main import create_app
from tests.lerobot.test_reader import write_agibot_v2_episode_fixture


def _filter_payload() -> dict:
    return {
        "episodes": [
            {
                "episode_index": 0,
                "critical_findings": [
                    {
                        "code": "state_action_alignment",
                        "severity": "warn",
                        "message": "state and action drifted",
                        "episode_id": "ep-0",
                        "stage_id": "state_action_alignment",
                        "created_at": "2026-01-01T00:00:00Z",
                        "confidence": 0.9,
                        "producer": {
                            "kind": "vlm",
                            "name": "vlm-checker",
                            "version": "2.0",
                            "model_name": "gpt-4o-mini",
                            "model_version": "2026-01",
                            "prompt_version": "prompt-v3",
                        },
                        "evidence": [
                            {
                                "kind": "interval",
                                "start_seconds": 1.0,
                                "end_seconds": 2.5,
                                "signal": "observation.state",
                            }
                        ],
                    },
                    {
                        "type": "mystery_legacy_type",
                        "episode_index": 0,
                        "message": "legacy finding",
                    },
                ],
            }
        ]
    }


def _publish_timeline(root: Path, project_id: str) -> None:
    store = TimelinePackageStore(root)
    episode_id = LabelingBoundaryService.episode_id(project_id, 0)
    declaration = {
        "name": "timeline-vlm",
        "kind": "model",
        "inputs": ["observation.state"],
        "output": "stage/subgoal/outcome",
        "confidence_semantics": "model",
        "provenance": {
            "source": "labeling",
            "model": "gpt-4o",
            "model_version": "2026-02",
            "prompt_version": "tl-prompt",
            "taxonomy_version": "label-timeline-v1",
        },
    }
    store.publish(
        {"episode_id": episode_id},
        producer_identity="timeline-vlm",
        producer_versions={
            "kind": "model",
            "version": "tl-v1",
            "declaration": declaration,
            "model": "gpt-4o",
            "model_version": "2026-02",
            "prompt_version": "tl-prompt",
            "taxonomy_version": "label-timeline-v1",
        },
        canonical_inputs=[],
        set_current=True,
    )


def _seed_filter_summary(root: Path, project_id: str) -> None:
    path = root / "projects" / project_id / "filter_summary.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_filter_payload()), encoding="utf-8")


def test_decision_api_merges_events_traces_citations_and_skips_unregistered_sync(
    tmp_path: Path,
) -> None:
    root = tmp_path / "artifacts"
    sample = write_agibot_v2_episode_fixture(tmp_path / "one-episode")
    client = TestClient(create_app(artifact_root=root))
    project = client.post(
        "/api/projects", json={"path": str(sample), "format_hint": "lerobot_v2_1"}
    ).json()
    project_id = project["id"]
    _seed_filter_summary(root, project_id)
    _publish_timeline(root, project_id)

    normalized = client.get(
        f"/api/projects/{project_id}/episodes/0/normalized-events"
    )
    assert normalized.status_code == 200
    entries = normalized.json()
    v1_entries = [item for item in entries if item["event"].get("view") != "legacy"]
    legacy_entries = [item for item in entries if item["event"].get("view") == "legacy"]
    assert len(v1_entries) == 1
    assert len(legacy_entries) == 1
    event_id = v1_entries[0]["event"]["event_id"]

    invalid = client.patch(
        f"/api/projects/{project_id}/episodes/0/decision",
        json={"action": "verify", "basis_event_ids": ["legacy-or-unknown"]},
    )
    assert invalid.status_code == 400
    unchanged = client.get(f"/api/projects/{project_id}/cleaning").json()["results"][0]
    assert unchanged["review"] is None

    decision = client.patch(
        f"/api/projects/{project_id}/episodes/0/decision",
        json={
            "action": "verify",
            "note": "checked",
            "basis_event_ids": [event_id],
        },
    )
    assert decision.status_code == 200
    body = decision.json()
    assert body["review_sync"]["status"] == "skipped"
    assert body["review_sync"]["reason"]
    verification = body["review"]["verification"]
    assert verification["basis_event_ids"] == [event_id]
    assert verification["basis_events"][0]["event_id"] == event_id
    assert verification["basis_events"][0]["producer"]["model_version"] == "2026-01"
    assert verification["basis_events"][0]["producer"]["prompt_version"] == "prompt-v3"
    assert verification["effective_status"] == "unscored"
    snapshots = verification["producer_snapshots"]
    assert any(snapshot["source"] == "audit_event" for snapshot in snapshots)
    timeline_snapshot = next(
        snapshot for snapshot in snapshots if snapshot["source"] == "label_timeline"
    )
    assert timeline_snapshot["name"] == "timeline-vlm"
    assert timeline_snapshot["version"] == "tl-v1"
    assert timeline_snapshot["model_name"] == "gpt-4o"
    assert timeline_snapshot["model_version"] == "2026-02"
    assert timeline_snapshot["prompt_version"] == "tl-prompt"


def test_rejected_citation_does_not_trigger_main_site_sync(
    tmp_path: Path, monkeypatch: Any
) -> None:
    root = tmp_path / "artifacts"
    sample = write_agibot_v2_episode_fixture(tmp_path / "one-episode")
    client = TestClient(create_app(artifact_root=root))
    project = client.post(
        "/api/projects", json={"path": str(sample), "format_hint": "lerobot_v2_1"}
    ).json()

    sent: list[dict[str, Any]] = []
    monkeypatch.setattr(
        service_module,
        "save_structured_results",
        lambda **kwargs: sent.append(kwargs) or {},
    )

    response = client.patch(
        f"/api/projects/{project['id']}/episodes/0/decision",
        json={"action": "verify", "basis_event_ids": ["unknown-event"]},
    )

    assert response.status_code == 400
    assert sent == []


def test_normalized_episode_events_route_404_for_unknown_episode(tmp_path: Path) -> None:
    root = tmp_path / "artifacts"
    sample = write_agibot_v2_episode_fixture(tmp_path / "one-episode")
    client = TestClient(create_app(artifact_root=root))
    project = client.post(
        "/api/projects", json={"path": str(sample), "format_hint": "lerobot_v2_1"}
    ).json()
    response = client.get(f"/api/projects/{project['id']}/episodes/99/normalized-events")
    assert response.status_code == 404
