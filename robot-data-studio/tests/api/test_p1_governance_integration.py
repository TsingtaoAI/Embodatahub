from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from robot_data_studio.projects.service import ProjectService
from robot_data_studio.quality.golden_corpus import GoldenCorpusStore

from apps.api.main import create_app
from tests.conftest import ADMIN_ACTOR, MEMBER_ACTOR

SAMPLE = Path("data/samples/lerobot-pusht").resolve()
ACTOR_NAME = "测试管理员"


def _root(tmp_path: Path) -> Path:
    return tmp_path / "artifacts"


def _client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(artifact_root=_root(tmp_path)))


def _create_project(client: TestClient) -> str:
    response = client.post("/api/projects", json={"path": str(SAMPLE)})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _project_dir(tmp_path: Path, project_id: str) -> Path:
    return _root(tmp_path) / "projects" / project_id


def _confirmation(action: str, target: str, **extra: Any) -> dict[str, Any]:
    return {"action": action, "target": target, "acknowledged": True, **extra}


def _write(
    client: TestClient,
    url: str,
    *,
    action: str,
    target: str,
    reason: str = "operator approved",
    extra: dict[str, Any] | None = None,
) -> Any:
    return client.post(
        url,
        json={
            "reason": reason,
            "confirmation": _confirmation(action, target),
            **(extra or {}),
        },
    )


def _bind_real_provenance(tmp_path: Path) -> None:
    ProjectService(_root(tmp_path)).bind_upload_provenance(
        str(SAMPLE),
        "real",
        signals_json='{"observation.state": "recorded", "action": "recorded"}',
        asset_id=SAMPLE.name,
    )


def _freeze_and_bind_golden(project_dir: Path) -> None:
    store = GoldenCorpusStore(project_dir)
    store.create_version(
        "golden",
        "v1",
        purpose="quality_labels",
        episodes=[{"episode_id": "ep-1", "outcome": {"status": "success"}}],
        annotators=["annotator-a"],
        annotated_at="2026-12-18T10:00:00Z",
        source="human_annotation",
        minimum_sample_size=1,
    )
    store.freeze("golden", "v1", frozen_at="2026-12-18T12:00:00Z")
    path = project_dir / "governance" / "bindings.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"schema_version": 1, "golden": {"corpus_id": "golden", "version": "v1"}}),
        encoding="utf-8",
    )


def _seed_model_run(project_dir: Path) -> None:
    path = project_dir / "governance" / "model-governance" / "runs.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    run = {
        "run_id": "run-gate",
        "package_id": "pkg-run-gate",
        "binding": {
            "kind": "model",
            "model": "vlm-a",
            "model_version": "m2",
            "prompt_version": "p1",
            "taxonomy_version": "t1",
            "batch_version": "b1",
        },
        "episode_ids": ["ep-1"],
        "cost": 1.0,
        "items": {"sub-1": {"status": "success", "evidence": {"artifact_ref": "ev-1"}}},
        "metrics": {"subgoal_agreement": 0.9},
    }
    path.write_text(
        json.dumps({"schema_version": 1, "runs": {run["run_id"]: run}}),
        encoding="utf-8",
    )


def test_cross_capability_records_are_isolated_by_project(tmp_path: Path) -> None:
    client = _client(tmp_path)
    first = _create_project(client)
    second = _create_project(client)

    sampling_target = f"{first}/review-sampling/config"
    sampling = _write(
        client,
        f"/api/projects/{first}/review-sampling/config/versions",
        action="create_sampling_version",
        target=sampling_target,
        reason="initial sampling",
        extra={"version": "s1", "ratio": 0.2, "minimum_sample": 2, "month_boundary_day": 1},
    )
    assert sampling.status_code == 201, sampling.text

    gate_target = f"{first}/model-governance/gate-config"
    gate_config = _write(
        client,
        f"/api/projects/{first}/model-governance/gate-config/versions",
        action="gate_config_update",
        target=gate_target,
        reason="initial thresholds",
        extra={
            "version": "g1",
            "thresholds": {"subgoal_agreement": 0.1},
            "review_types": ["subgoal_review"],
        },
    )
    assert gate_config.status_code == 201, gate_config.text

    queue_target = f"{first}/review-queue"
    item = _write(
        client,
        f"/api/projects/{first}/review-queue",
        action="create_review_queue_item",
        target=queue_target,
        reason="sample item",
        extra={
            "item_id": "q-1",
            "episode_index": 0,
            "selection_reason": "monthly sample",
            "assignee": "alice",
        },
    )
    assert item.status_code == 201, item.text

    assert (
        client.get(f"/api/projects/{first}/review-sampling/config").json()["current"]["version"]
        == "s1"
    )
    assert client.get(f"/api/projects/{first}/model-governance/gate-config").json()[
        "version"
    ] == "g1"
    assert [
        entry["item_id"]
        for entry in client.get(f"/api/projects/{first}/review-queue").json()["items"]
    ] == ["q-1"]

    second_sampling = client.get(f"/api/projects/{second}/review-sampling/config").json()
    assert second_sampling["status"] == "not_recorded"
    assert second_sampling["current"] is None
    assert second_sampling["history"] == []

    second_gate = client.get(f"/api/projects/{second}/model-governance/gate-config").json()
    assert second_gate["status"] == "not_recorded"
    assert second_gate["current"] is None
    assert second_gate["history"] == []

    second_queue = client.get(f"/api/projects/{second}/review-queue").json()
    assert second_queue["items"] == []

    # Reading the isolated project does not change the first project's records.
    assert (
        client.get(f"/api/projects/{first}/review-sampling/config").json()["current"]["version"]
        == "s1"
    )
    assert client.get(f"/api/projects/{first}/model-governance/gate-config").json()[
        "version"
    ] == "g1"

    auth_target = f"{first}/delivery/authorization"
    authorization = client.put(
        f"/api/projects/{first}/delivery/authorization",
        json={
            "grade": "synthetic_only",
            "reason": "restrict to synthetic",
            "confirmation": _confirmation("change_delivery_authorization", auth_target),
        },
    )
    assert authorization.status_code == 200, authorization.text
    assert (
        client.get(f"/api/projects/{first}/delivery/authorization").json()["grade"]
        == "synthetic_only"
    )
    second_auth = client.get(f"/api/projects/{second}/delivery/authorization").json()
    assert second_auth["status"] == "not_recorded"
    assert second_auth["grade"] is None
    assert second_auth["audits"] == []


def test_explicit_unavailable_is_not_reported_as_pass(tmp_path: Path) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)

    golden = client.get(f"/api/projects/{project_id}/golden")
    assert golden.status_code == 200, golden.text
    golden_body = golden.json()
    assert golden_body["status"] == "unavailable"
    assert golden_body["verification"] == "unverified"
    assert "no golden corpus binding" in golden_body["reason"]
    assert all(item["value"] is None for item in golden_body["metrics"])
    assert all(item["status"] == "unavailable" for item in golden_body["metrics"])

    dictionary = client.get(f"/api/projects/{project_id}/field-dictionary")
    assert dictionary.status_code == 200, dictionary.text
    assert dictionary.json()["status"] == "unavailable"
    assert dictionary.json()["reason"]

    consistency = client.get(f"/api/projects/{project_id}/field-consistency")
    assert consistency.status_code == 200, consistency.text
    assert consistency.json()["status"] == "unavailable"
    assert consistency.json()["mismatches"] == []

    evidence = client.get(
        f"/api/projects/{project_id}/episodes/0/multimodal-evidence"
    )
    assert evidence.status_code == 200, evidence.text
    evidence_body = evidence.json()
    assert evidence_body["status"] == "unavailable"
    assert evidence_body["contact"]["status"] == "indeterminate"
    assert evidence_body["contact"]["decision"] is None
    assert evidence_body["slip"]["decision"] is None

    gate = _write(
        client,
        f"/api/projects/{project_id}/model-governance/gate",
        action="evaluate_regression_gate",
        target=f"{project_id}/model-governance/gate",
        reason="check without golden",
        extra={
            "baseline_metrics": {"subgoal_agreement": 0.9},
            "candidate_metrics": {"subgoal_agreement": 0.9},
            "thresholds": {"subgoal_agreement": 0.1},
        },
    )
    assert gate.status_code == 200, gate.text
    gate_body = gate.json()
    assert gate_body["status"] == "unavailable"
    assert gate_body["gate_status"] == "unavailable"
    assert gate_body["golden_corpus"]["status"] == "unavailable"
    assert "release_permits" not in gate_body


def test_confirmed_writes_audit_and_preserve_history(tmp_path: Path) -> None:
    _bind_real_provenance(tmp_path)
    client = _client(tmp_path)
    project_id = _create_project(client)
    project_dir = _project_dir(tmp_path, project_id)

    sampling_url = f"/api/projects/{project_id}/review-sampling/config"
    sampling_target = f"{project_id}/review-sampling/config"
    first_sampling = _write(
        client,
        f"{sampling_url}/versions",
        action="create_sampling_version",
        target=sampling_target,
        reason="initial sampling",
        extra={"version": "s1", "ratio": 0.2, "minimum_sample": 2, "month_boundary_day": 1},
    )
    assert first_sampling.status_code == 201, first_sampling.text
    second_sampling = _write(
        client,
        f"{sampling_url}/versions",
        action="create_sampling_version",
        target=sampling_target,
        reason="increase coverage",
        extra={"version": "s2", "ratio": 0.5, "minimum_sample": 3, "month_boundary_day": 5},
    )
    assert second_sampling.status_code == 201, second_sampling.text
    rolled_sampling = _write(
        client,
        f"{sampling_url}/rollback",
        action="rollback_sampling_config",
        target=sampling_target,
        reason="revert to s1",
        extra={"version": "s1"},
    )
    assert rolled_sampling.status_code == 200, rolled_sampling.text
    sampling_body = rolled_sampling.json()
    assert sampling_body["current"]["version"] == "s1"
    assert [entry["version"] for entry in sampling_body["history"]] == ["s1", "s2"]
    assert sampling_body["audits"][-1]["action"] == "rollback"
    assert sampling_body["audits"][-1]["actor"] == ACTOR_NAME
    assert sampling_body["audits"][-1]["reason"] == "revert to s1"

    auth_url = f"/api/projects/{project_id}/delivery/authorization"
    auth_target = f"{project_id}/delivery/authorization"
    first_auth = client.put(
        auth_url,
        json={
            "grade": "synthetic_only",
            "reason": "restrict to synthetic",
            "confirmation": _confirmation("change_delivery_authorization", auth_target),
        },
    )
    assert first_auth.status_code == 200, first_auth.text
    second_auth = client.put(
        auth_url,
        json={
            "grade": "real_only",
            "reason": "allow real only",
            "confirmation": _confirmation("change_delivery_authorization", auth_target),
        },
    )
    assert second_auth.status_code == 200, second_auth.text
    auth_body = second_auth.json()
    assert len(auth_body["audits"]) == 2
    assert auth_body["audits"][0]["action"] == "change_delivery_authorization"
    assert auth_body["audits"][0]["actor"] == ACTOR_NAME
    assert auth_body["audits"][0]["at"].endswith("Z")
    assert auth_body["audits"][0]["before"] is None
    assert auth_body["audits"][0]["after"] == {"grade": "synthetic_only"}
    assert auth_body["audits"][1]["before"] == {"grade": "synthetic_only"}
    assert auth_body["audits"][1]["after"] == {"grade": "real_only"}

    config_url = f"/api/projects/{project_id}/model-governance/gate-config"
    config_target = f"{project_id}/model-governance/gate-config"
    v1 = _write(
        client,
        f"{config_url}/versions",
        action="gate_config_update",
        target=config_target,
        reason="initial thresholds",
        extra={
            "version": "g1",
            "thresholds": {"subgoal_agreement": 0.1},
            "review_types": ["subgoal_review"],
        },
    )
    assert v1.status_code == 201, v1.text
    v2 = _write(
        client,
        f"{config_url}/versions",
        action="gate_config_update",
        target=config_target,
        reason="loosen threshold",
        extra={
            "version": "g2",
            "thresholds": {"subgoal_agreement": 0.25},
            "review_types": ["subgoal_review", "contact_review"],
        },
    )
    assert v2.status_code == 201, v2.text
    _freeze_and_bind_golden(project_dir)
    _seed_model_run(project_dir)
    gate = _write(
        client,
        f"/api/projects/{project_id}/model-governance/gate",
        action="evaluate_regression_gate",
        target=f"{project_id}/model-governance/gate",
        reason="evaluate under g2",
        extra={
            "baseline_metrics": {"subgoal_agreement": 0.9},
            "candidate_metrics": {"subgoal_agreement": 0.85},
            "candidate_run_id": "run-gate",
        },
    )
    assert gate.status_code == 200, gate.text
    gate_body = gate.json()
    assert gate_body["config_version"] == "g2"
    gate_id = gate_body["gate_id"]

    rolled_config = _write(
        client,
        f"{config_url}/rollback",
        action="gate_config_rollback",
        target=config_target,
        reason="restore g1 thresholds",
        extra={"version": "g1"},
    )
    assert rolled_config.status_code == 200, rolled_config.text
    config_body = rolled_config.json()
    assert config_body["version"] == "g1"
    assert config_body["thresholds"] == {"subgoal_agreement": 0.1}
    assert [entry["version"] for entry in config_body["history"]] == ["g1", "g2"]
    assert config_body["audit"]["action"] == "gate_config_rollback"
    assert config_body["audit"]["actor"] == ACTOR_NAME

    gates_path = project_dir / "governance" / "model-governance" / "gates.json"
    stored = json.loads(gates_path.read_text(encoding="utf-8"))
    historical = next(item for item in stored["gates"] if item["gate_id"] == gate_id)
    assert historical["config_version"] == "g2"


def test_graded_authorization_denies_out_of_grade_and_non_admin_changes(
    tmp_path: Path, as_actor
) -> None:
    _bind_real_provenance(tmp_path)
    client = _client(tmp_path)
    project_id = _create_project(client)
    auth_url = f"/api/projects/{project_id}/delivery/authorization"
    target = f"{project_id}/delivery/authorization"

    configured = client.put(
        auth_url,
        json={
            "grade": "synthetic_only",
            "reason": "synthetic only",
            "confirmation": _confirmation("change_delivery_authorization", target),
        },
    )
    assert configured.status_code == 200, configured.text

    denied = client.get(f"/api/projects/{project_id}/episodes")
    assert denied.status_code == 403
    assert denied.json()["error"] == "forbidden"
    assert "outside grade" in denied.json()["message"]
    assert "episodes" not in denied.json()
    assert not isinstance(denied.json().get("detail"), list)

    as_actor(MEMBER_ACTOR)
    escalation = client.put(
        auth_url,
        json={
            "grade": "real_only",
            "reason": "not allowed",
            "confirmation": _confirmation("change_delivery_authorization", target),
        },
    )
    assert escalation.status_code == 403
    assert escalation.json()["error"] == "forbidden"

    as_actor(ADMIN_ACTOR)
    state = client.get(auth_url).json()
    assert state["grade"] == "synthetic_only"
    assert len(state["denials"]) == 1
    assert state["denials"][0]["actor"] == MEMBER_ACTOR.name
    assert state["denials"][0]["details"]["denied"] is True
    assert len(state["access_audits"]) == 1
    assert state["access_audits"][0]["allowed"] is False
    assert state["access_audits"][0]["grade"] == "synthetic_only"


def test_sync_failure_keeps_local_arbitration_without_rollback(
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
        reason="reviewers disagree",
        extra={
            "reviews": [
                {
                    "reviewer": "alice",
                    "conclusion": "approve",
                    "basis_event_ids": ["event-alice"],
                    "at": "2026-01-01T00:00:00Z",
                    "note": "alice approves",
                },
                {
                    "reviewer": "bob",
                    "conclusion": "reject",
                    "basis_event_ids": ["event-bob"],
                    "at": "2026-01-02T00:00:00Z",
                    "note": "bob rejects",
                },
            ]
        },
    )
    assert opened.status_code == 201, opened.text
    opened_body = opened.json()
    assert opened_body["status"] == "pending"
    assert opened_body["sync"]["status"] == "failed"
    assert "network down" in opened_body["sync"]["reason"]
    assert opened_body["audits"][0]["action"] == "open_arbitration"
    assert opened_body["audits"][0]["actor"] == ACTOR_NAME
    assert calls[-1][2]["status"] == "pending"

    persisted = client.get(base)
    assert persisted.status_code == 200
    assert persisted.json()["status"] == "pending"
    assert len(persisted.json()["arbitration"]["reviews"]) == 2

    concluded = _write(
        client,
        f"{base}/conclude",
        action="conclude_arbitration",
        target=target,
        reason="basis events show unresolved contact",
        extra={"final_conclusion": "reject"},
    )
    assert concluded.status_code == 200, concluded.text
    concluded_body = concluded.json()
    assert concluded_body["status"] == "recorded"
    assert concluded_body["sync"]["status"] == "failed"
    assert concluded_body["arbitration"]["final_conclusion"] == "reject"

    final_state = client.get(base).json()
    assert final_state["status"] == "recorded"
    assert final_state["arbitration"]["final_conclusion"] == "reject"
    assert [entry["action"] for entry in final_state["audits"]] == [
        "open_arbitration",
        "conclude_arbitration",
    ]


def test_delivery_package_blocks_missing_members_without_writing(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    url = f"/api/projects/{project_id}/delivery/package"
    target = f"{project_id}/delivery/package"

    status = client.get(url)
    assert status.status_code == 200, status.text
    blocked = status.json()
    assert blocked["status"] == "blocked"
    assert blocked["ready"] is False
    assert blocked["package"] is None
    assert "provenance_manifest" in blocked["missing_members"]
    assert blocked["members"]["provenance_manifest"]["available"] is False

    attempted = _write(
        client,
        url,
        action="assemble_delivery_package",
        target=target,
        reason="assemble delivery",
    )
    assert attempted.status_code == 409
    assert attempted.json()["error"] == "conflict"
    assert "provenance_manifest" in attempted.json()["missing"]

    package_file = (
        _project_dir(tmp_path, project_id) / "governance" / "delivery" / "package.json"
    )
    assert not package_file.exists()
    after = client.get(url).json()
    assert after["status"] == "blocked"
    assert after["package"] is None
