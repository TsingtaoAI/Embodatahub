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


def _publish_timeline(
    root: Path, project_id: str, *, timeline_fields: dict[str, Any] | None = None
) -> None:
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
        {"episode_id": episode_id, **(timeline_fields or {})},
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
    refusal_files = list((root / "review-refusals").glob("*.json"))
    assert len(refusal_files) == 1
    refusal = json.loads(refusal_files[0].read_text(encoding="utf-8"))
    assert refusal["attempted_action"] == "verify"
    assert "basis event" in refusal["reason"]
    assert refusal["actor"]["uuid"] == "test-admin-uuid"


def test_review_type_item_blocks_until_its_current_identity_is_cited(tmp_path: Path) -> None:
    from robot_data_studio.quality.model_governance import GateConfigStore

    root = tmp_path / "artifacts"
    sample = write_agibot_v2_episode_fixture(tmp_path / "one-episode")
    client = TestClient(create_app(artifact_root=root))
    project = client.post(
        "/api/projects", json={"path": str(sample), "format_hint": "lerobot_v2_1"}
    ).json()
    _seed_filter_summary(root, project["id"])
    GateConfigStore(root / "projects" / project["id"]).create(
        project["id"],
        version="gate-v1",
        thresholds={"mistake_recall": 0.9},
        review_types=["event:state_action_alignment"],
        actor="test-actor",
        at="2026-01-01T00:00:00Z",
        reason="test review selector",
    )

    blocked = client.patch(
        f"/api/projects/{project['id']}/episodes/0/decision",
        json={"status": "passed"},
    )
    assert blocked.status_code == 200
    reasons = blocked.json()["review"]["manual"]["gate_denial_reasons"]
    item_reason = next(reason for reason in reasons if reason.startswith("review item "))
    item_id = item_reason.removeprefix("review item ").split(" requires ", 1)[0]
    refusals = [
        json.loads(path.read_text(encoding="utf-8"))
        for path in (root / "review-refusals").glob("*.json")
    ]
    assert len(refusals) == 1
    assert refusals[0]["attempted_action"] == "passed"
    assert item_reason in refusals[0]["reason"]
    assert refusals[0]["actor"]["uuid"] == "test-admin-uuid"

    resolved = client.patch(
        f"/api/projects/{project['id']}/episodes/0/decision",
        json={"status": "passed", "resolution_refs": [item_id]},
    )
    assert resolved.status_code == 200
    resolved_reasons = resolved.json()["review"]["manual"]["gate_denial_reasons"]
    assert not any(reason.startswith("review item ") for reason in resolved_reasons)
    assert len(list((root / "review-refusals").glob("*.json"))) == 1


def test_normalized_episode_events_route_404_for_unknown_episode(tmp_path: Path) -> None:
    root = tmp_path / "artifacts"
    sample = write_agibot_v2_episode_fixture(tmp_path / "one-episode")
    client = TestClient(create_app(artifact_root=root))
    project = client.post(
        "/api/projects", json={"path": str(sample), "format_hint": "lerobot_v2_1"}
    ).json()
    response = client.get(f"/api/projects/{project['id']}/episodes/99/normalized-events")
    assert response.status_code == 404


def test_anonymous_decision_is_refused_audited_and_does_not_change_review(
    tmp_path: Path, monkeypatch: Any
) -> None:
    from robot_data_studio import identity
    from robot_data_studio.identity import Unauthenticated

    root = tmp_path / "artifacts"
    sample = write_agibot_v2_episode_fixture(tmp_path / "one-episode")
    client = TestClient(create_app(artifact_root=root))
    created = client.post(
        "/api/projects", json={"path": str(sample), "format_hint": "lerobot_v2_1"}
    )
    assert created.status_code == 201
    project = created.json()
    baseline = client.patch(
        f"/api/projects/{project['id']}/episodes/0/decision",
        json={"action": "verify"},
    )
    assert baseline.status_code == 200
    state_path = root / "projects" / project["id"] / "cleaning_state.json"
    before = state_path.read_text(encoding="utf-8")

    def reject(cookies: object):
        raise Unauthenticated("缺少 authtoken cookie")

    monkeypatch.setattr(identity, "require_actor", reject)

    response = client.patch(
        f"/api/projects/{project['id']}/episodes/0/decision",
        json={"action": "approve"},
    )

    assert response.status_code == 401
    assert state_path.read_text(encoding="utf-8") == before
    refusal_files = list((root / "review-refusals").glob("*.json"))
    assert len(refusal_files) == 1
    refusal = json.loads(refusal_files[0].read_text(encoding="utf-8"))
    assert refusal["dataset_id"] == project["id"]
    assert refusal["episode_index"] == 0
    assert refusal["attempted_action"] == "approve"
    assert "authtoken" in refusal["reason"]

    monkeypatch.setattr(
        identity,
        "require_actor",
        lambda cookies: identity.Actor(uuid="reader", name="Reader", anonymous=False),
    )
    audit = client.get(
        f"/api/projects/{project['id']}/review-refusals?episode_index=0"
    )
    assert audit.status_code == 200
    assert audit.json()["total"] == 1
    assert audit.json()["items"][0]["attempted_action"] == "approve"

    alerts = client.get(
        f"/api/projects/{project['id']}/review-alerts?episode_index=0"
    )
    assert alerts.status_code == 200
    assert alerts.json()["total"] == 1
    alert = alerts.json()["items"][0]
    assert alert["alert_type"] == "unauthenticated_review_write"
    assert alert["dataset_id"] == project["id"]
    assert alert["episode_index"] == 0
    assert alert["attempted_action"] == "approve"
    assert state_path.read_text(encoding="utf-8") == before


def test_legacy_anonymous_review_remains_readable_without_rewrite(tmp_path: Path) -> None:
    root = tmp_path / "artifacts"
    sample = write_agibot_v2_episode_fixture(tmp_path / "one-episode")
    client = TestClient(create_app(artifact_root=root))
    created = client.post(
        "/api/projects", json={"path": str(sample), "format_hint": "lerobot_v2_1"}
    )
    assert created.status_code == 201
    project = created.json()
    decision = client.patch(
        f"/api/projects/{project['id']}/episodes/0/decision",
        json={"action": "verify"},
    )
    assert decision.status_code == 200
    path = root / "projects" / project["id"] / "cleaning_state.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    document["results"][0]["review"] = {
        "manual": {
            "action": "approve",
            "actor": {"anonymous": True},
            "at": "2026-01-01T00:00:00Z",
            "basis_event_ids": [],
            "basis_events": [],
            "producer_snapshots": [],
            "gate_denial_reasons": [],
        }
    }
    path.write_text(json.dumps(document), encoding="utf-8")
    original = path.read_text(encoding="utf-8")

    response = client.get(f"/api/projects/{project['id']}/cleaning")

    assert response.status_code == 200
    assert response.json()["results"][0]["review"]["manual"]["actor"]["anonymous"] is True
    assert path.read_text(encoding="utf-8") == original


def test_mistake_review_selector_uses_stable_index_item_identity(tmp_path: Path) -> None:
    from robot_data_studio.quality.model_governance import GateConfigStore

    root = tmp_path / "artifacts"
    sample = write_agibot_v2_episode_fixture(tmp_path / "one-episode")
    client = TestClient(create_app(artifact_root=root))
    project = client.post(
        "/api/projects", json={"path": str(sample), "format_hint": "lerobot_v2_1"}
    ).json()
    _seed_filter_summary(root, project["id"])
    _publish_timeline(
        root,
        project["id"],
        timeline_fields={
            "mistakes": [
                {
                    "type": "slip",
                    "start_frame": 0,
                    "end_frame": 1,
                    "start_seconds": 0.0,
                    "end_seconds": 0.1,
                }
            ]
        },
    )
    GateConfigStore(root / "projects" / project["id"]).create(
        project["id"],
        version="gate-mistake",
        thresholds={"mistake_recall": 0.9},
        review_types=["mistake:slip"],
        actor="test-actor",
        at="2026-01-01T00:00:00Z",
        reason="test mistake selector",
    )

    blocked = client.patch(
        f"/api/projects/{project['id']}/episodes/0/decision",
        json={"status": "passed"},
    )
    assert blocked.status_code == 200
    reasons = blocked.json()["review"]["manual"]["gate_denial_reasons"]
    item_reason = next(reason for reason in reasons if reason.startswith("review item "))
    assert item_reason.startswith("review item mistake:")
    assert item_reason.endswith(":0 requires a cited human resolution")
    refusal = json.loads(
        next((root / "review-refusals").glob("*.json")).read_text(encoding="utf-8")
    )
    assert refusal["attempted_action"] == "passed"
    assert item_reason in refusal["reason"]


def test_identity_unavailable_decision_returns_401_audits_and_alerts(
    tmp_path: Path, monkeypatch: Any
) -> None:
    from robot_data_studio import identity

    root = tmp_path / "artifacts"
    sample = write_agibot_v2_episode_fixture(tmp_path / "one-episode")
    client = TestClient(create_app(artifact_root=root))
    project = client.post(
        "/api/projects", json={"path": str(sample), "format_hint": "lerobot_v2_1"}
    ).json()
    baseline = client.patch(
        f"/api/projects/{project['id']}/episodes/0/decision",
        json={"action": "verify"},
    )
    assert baseline.status_code == 200
    state_path = root / "projects" / project["id"] / "cleaning_state.json"
    before = state_path.read_text(encoding="utf-8")

    def unavailable(cookies: object) -> identity.Actor:
        raise identity.IdentityUnavailable("认证服务不可用")

    monkeypatch.setattr(identity, "require_actor", unavailable)
    response = client.patch(
        f"/api/projects/{project['id']}/episodes/0/decision",
        json={"action": "approve"},
    )

    assert response.status_code == 401
    assert state_path.read_text(encoding="utf-8") == before
    refusals = list((root / "review-refusals").glob("*.json"))
    alerts = list((root / "review-alerts").glob("*.json"))
    assert len(refusals) == 1
    assert len(alerts) == 1
    refusal = json.loads(refusals[0].read_text(encoding="utf-8"))
    alert = json.loads(alerts[0].read_text(encoding="utf-8"))
    assert refusal["attempted_action"] == "approve"
    assert "认证服务不可用" in refusal["reason"]
    assert alert["alert_type"] == "unauthenticated_review_write"
    assert alert["dataset_id"] == project["id"]
    assert alert["episode_index"] == 0
