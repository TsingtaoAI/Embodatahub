from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient
from robot_data_studio.governance.storage import GovernanceJsonStore
from robot_data_studio.projects.service import ProjectService
from robot_data_studio.quality.delivery_compliance import PRICING_OUT_OF_SCOPE
from robot_data_studio.quality.motioncore_signals import MotionCoreSignalStore

from apps.api.main import create_app
from tests.conftest import ADMIN_ACTOR, MEMBER_ACTOR

SAMPLE = Path("data/samples/lerobot-pusht").resolve()
ACTOR_NAME = "测试管理员"


def _root(tmp_path: Path) -> Path:
    return tmp_path / "artifacts"


def _client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(artifact_root=_root(tmp_path)))


def _bind_provenance(tmp_path: Path, origin: str = "real") -> None:
    service = ProjectService(_root(tmp_path))
    service.bind_upload_provenance(
        str(SAMPLE),
        origin,
        signals_json='{"observation.state": "recorded", "action": "recorded"}',
        asset_id=SAMPLE.name,
    )


def _create_project(client: TestClient) -> str:
    response = client.post("/api/projects", json={"path": str(SAMPLE)})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _store(tmp_path: Path, project_id: str, relative: str) -> GovernanceJsonStore:
    return GovernanceJsonStore(_root(tmp_path) / "projects" / project_id, relative)


def _write_json(
    tmp_path: Path,
    project_id: str,
    relative: str,
    payload: dict,
) -> None:
    path = _root(tmp_path) / "projects" / project_id / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _confirmation(action: str, target: str, **extra: object) -> dict:
    return {"action": action, "target": target, "acknowledged": True, **extra}


def _findings() -> list[dict]:
    return [
        {
            "scene": "kitchen",
            "task": "pick",
            "source": "real",
            "severity": "high",
            "code": "contact",
            "at": "2026-01-01T00:00:00Z",
        },
        {
            "scene": "kitchen",
            "task": "place",
            "source": "synthetic",
            "severity": "low",
            "code": "timing",
            "at": "2026-01-02T00:00:00Z",
        },
        {
            "scene": "kitchen",
            "task": "pick",
            "source": "weird",
            "severity": "high",
            "code": "slip",
            "at": "2026-01-03T00:00:00Z",
        },
        {
            "scene": "living",
            "task": "pick",
            "source": "real",
            "severity": "high",
            "code": "contact",
            "at": "2026-02-01T00:00:00Z",
        },
    ]


# ── 2.4 read-only delivery compliance views ───────────────────────────
def test_audit_dashboard_filters_unknown_sources_and_unavailable(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    url = f"/api/projects/{project_id}/delivery/audit-dashboard"

    unavailable = client.get(url)
    assert unavailable.status_code == 200
    assert unavailable.json()["status"] == "unavailable"
    assert unavailable.json()["total"] is None
    assert "no audit findings" in unavailable.json()["reason"]

    _store(tmp_path, project_id, "governance/delivery/findings.json").write(
        {"findings": _findings()}
    )
    dashboard = client.get(url)
    assert dashboard.status_code == 200
    body = dashboard.json()
    assert body["status"] == "recorded"
    assert body["total"] == 4
    assert body["by_source"] == {"real": 2, "synthetic": 1, "unclassified": 1}
    assert body["by_severity"] == {"high": 3, "low": 1}
    assert body["by_task"] == {"pick": 3, "place": 1}
    assert body["by_scene"] == {"kitchen": 3, "living": 1}
    assert body["trend"] == {
        "2026-01-01T00:00:00Z": 1,
        "2026-01-02T00:00:00Z": 1,
        "2026-01-03T00:00:00Z": 1,
        "2026-02-01T00:00:00Z": 1,
    }

    filtered = client.get(
        url,
        params={
            "source": "real",
            "task": "pick",
            "scene": "kitchen",
            "severity": "high",
        },
    )
    assert filtered.status_code == 200
    body = filtered.json()
    assert body["total"] == 1
    assert body["filters"] == {
        "dataset_id": project_id,
        "scene": "kitchen",
        "task": "pick",
        "source": "real",
        "severity": "high",
    }
    assert body["by_source"] == {"real": 1}

    unknown = client.get(url, params={"source": "unclassified"})
    assert unknown.status_code == 200
    assert unknown.json()["total"] == 1
    assert unknown.json()["by_source"] == {"unclassified": 1}

    invalid = client.get(url, params={"source": "bogus"})
    assert invalid.status_code == 422
    assert invalid.json()["field"] == "source"

    _store(tmp_path, project_id, "governance/delivery/findings.json").write(
        {"findings": []}
    )
    empty = client.get(url).json()
    assert empty["status"] == "evaluated_empty"
    assert empty["total"] == 0


def test_data_card_marks_missing_fields_unrecorded_and_unavailable(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    _store(tmp_path, project_id, "governance/delivery/findings.json").write(
        {"findings": _findings()}
    )
    _store(tmp_path, project_id, "governance/delivery/data-card.json").write(
        {
            "scenes": None,
            "tasks": None,
            "collection_conditions": None,
            "sensors": None,
        }
    )
    url = f"/api/projects/{project_id}/delivery/data-card"
    response = client.get(url)
    assert response.status_code == 200
    card = response.json()
    assert card["status"] == "recorded"
    assert card["dataset_id"] == project_id
    assert card["scale"]["total_episodes"] > 0
    assert card["scenes"] == "unrecorded"
    assert card["tasks"] == "unrecorded"
    assert card["collection_conditions"] == "unrecorded"
    assert card["sensors"] == "unrecorded"
    assert card["source_composition"] == {
        "real": 2,
        "synthetic": 1,
        "unclassified": 1,
    }
    assert card["issue_distribution"] == {"high": 3, "low": 1}
    assert card["issue_distribution_status"] == "recorded"

    corrupt = _root(tmp_path) / "projects" / project_id / "governance" / "delivery"
    corrupt.mkdir(parents=True, exist_ok=True)
    (corrupt / "data-card.json").write_text("{broken", encoding="utf-8")
    unavailable = client.get(url).json()
    assert unavailable["status"] == "unavailable"
    assert "not valid JSON" in unavailable["reason"]


def test_self_check_merges_evidence_conflicts_gaps_and_disclaimer(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    _store(tmp_path, project_id, "governance/delivery/fidelity.json").write(
        {
            "fidelity_status": "recorded",
            "fidelity_value": 0.9,
            "fidelity_reason": None,
        }
    )
    _store(tmp_path, project_id, "governance/delivery/self-check.json").write(
        {
            "evidence": [
                {
                    "dimension": "fidelity",
                    "source": "motioncore",
                    "conclusion": "unavailable",
                    "reference": "mc-fidelity-1",
                    "note": "calibration missing",
                },
                {
                    "dimension": "provenance",
                    "source": "motioncore",
                    "conclusion": "recorded",
                    "reference": "mc-prov-1",
                    "note": "independent provenance",
                },
            ]
        }
    )
    response = client.get(f"/api/projects/{project_id}/delivery/self-check")
    assert response.status_code == 200
    report = response.json()
    assert report["status"] == "recorded"
    assert report["motioncore_status"] == "recorded"
    assert "fidelity" in report["conflicts"]
    assert "annotation_quality" in report["gaps"]
    assert "fidelity" not in report["gaps"]
    fidelity = report["dimensions"]["fidelity"]
    assert fidelity["status"] == "conflict"
    assert {entry["source"] for entry in fidelity["evidence"]} == {
        "rds",
        "motioncore",
    }
    assert "not a conformity statement" in report["disclaimer"]
    assert "standard full text is not available" in report["disclaimer"]


def test_self_check_adds_production_motioncore_provenance_and_excludes_mock(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    store = MotionCoreSignalStore(_root(tmp_path) / "projects" / project_id)
    store.register("mc.speed", value_type="scalar", derivation="estimated")

    def import_signal(mode: str) -> None:
        store.import_episode(
            0,
            frame_count=161,
            signals=[{"name": "mc.speed", "values": [0.1] * 161}],
            lineage={
                "provenance_ref": "motioncore/task-1/artifact-1",
                "provenance_hash": "a" * 64,
                "remote_task_id": "task-1",
                "artifact_id": "artifact-1",
                "mode": mode,
            },
        )

    import_signal("production")
    response = client.get(f"/api/projects/{project_id}/delivery/self-check")
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["motioncore_status"] == "recorded"
    assert report["motioncore_gap"] is None
    provenance = report["dimensions"]["provenance"]
    assert provenance["status"] == "conflict"
    assert "provenance" in report["conflicts"]
    assert {item["source"] for item in provenance["evidence"]} == {"rds", "motioncore"}
    assert any(
        item["source"] == "motioncore"
        and item["reference"] == "motioncore/task-1/artifact-1"
        for item in provenance["evidence"]
    )


def test_self_check_reports_mock_only_and_missing_motioncore_as_not_recorded(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    store = MotionCoreSignalStore(_root(tmp_path) / "projects" / project_id)
    store.register("mc.speed", value_type="scalar", derivation="estimated")
    store.import_episode(
        0,
        frame_count=161,
        signals=[{"name": "mc.speed", "values": [0.1] * 161}],
        lineage={
            "provenance_ref": "motioncore/mock-task/artifact-1",
            "provenance_hash": "b" * 64,
            "remote_task_id": "mock-task",
            "artifact_id": "artifact-1",
            "mode": "mock",
        },
    )

    report = client.get(f"/api/projects/{project_id}/delivery/self-check").json()
    assert report["motioncore_status"] == "not_recorded"
    assert "only mock" in report["motioncore_gap"]
    assert all(
        item["source"] != "motioncore"
        for dimension in report["dimensions"].values()
        for item in dimension["evidence"]
    )

    empty_client = _client(tmp_path / "missing")
    empty_project = _create_project(empty_client)
    missing = empty_client.get(
        f"/api/projects/{empty_project}/delivery/self-check"
    ).json()
    assert missing["motioncore_status"] == "not_recorded"
    assert "no production MotionCore" in missing["motioncore_gap"]


def test_grading_basis_exposes_fidelity_without_pricing(tmp_path: Path) -> None:
    _bind_provenance(tmp_path, "real")
    client = _client(tmp_path)
    project_id = _create_project(client)
    url = f"/api/projects/{project_id}/delivery/grading-basis"

    initial = client.get(url)
    assert initial.status_code == 200
    basis = initial.json()
    assert basis["status"] == "recorded"
    assert basis["source"] == "real"
    assert basis["fidelity_status"] == "unrecorded"
    assert basis["fidelity_value"] is None
    assert "no fidelity" in basis["fidelity_reason"]
    assert basis["pricing"] == PRICING_OUT_OF_SCOPE
    assert basis["pricing_response"]["status"] == "out_of_scope"
    assert len(basis["evidence_refs"]) == 2
    for forbidden in ("price", "quotation", "quote", "settlement_amount"):
        assert forbidden not in basis

    _store(tmp_path, project_id, "governance/delivery/fidelity.json").write(
        {
            "fidelity_status": "unavailable",
            "fidelity_value": None,
            "fidelity_reason": "no calibration",
        }
    )
    unavailable = client.get(url).json()
    assert unavailable["status"] == "recorded"
    assert unavailable["fidelity_status"] == "unavailable"
    assert unavailable["fidelity_value"] is None
    assert unavailable["fidelity_reason"] == "no calibration"

    _store(tmp_path, project_id, "governance/delivery/fidelity.json").write(
        {
            "fidelity_status": "recorded",
            "fidelity_value": 0.92,
            "fidelity_reason": None,
        }
    )
    recorded = client.get(url).json()
    assert recorded["fidelity_status"] == "recorded"
    assert recorded["fidelity_value"] == 0.92


# ── 2.5 / 2.6 graded authorization and guarded data access ──────────────
def test_authorization_update_requires_admin_confirmation_and_audits(
    tmp_path: Path, as_actor
) -> None:
    _bind_provenance(tmp_path, "real")
    client = _client(tmp_path)
    project_id = _create_project(client)
    url = f"/api/projects/{project_id}/delivery/authorization"
    target = f"{project_id}/delivery/authorization"

    initial = client.get(url)
    assert initial.status_code == 200
    assert initial.json()["status"] == "not_recorded"
    assert initial.json()["grade"] is None
    assert initial.json()["reason"]

    as_actor(MEMBER_ACTOR)
    denied = client.put(
        url,
        json={
            "grade": "synthetic_only",
            "reason": "restrict to synthetic",
            "confirmation": _confirmation(
                "change_delivery_authorization", target
            ),
        },
    )
    assert denied.status_code == 403
    assert denied.json()["error"] == "forbidden"

    as_actor(ADMIN_ACTOR)
    after_denial = client.get(url).json()
    assert after_denial["status"] == "not_recorded"
    assert after_denial["grade"] is None
    assert len(after_denial["denials"]) == 1
    assert after_denial["denials"][0]["actor"] == MEMBER_ACTOR.name
    assert after_denial["denials"][0]["details"]["denied"] is True

    invalid = client.put(
        url,
        json={
            "grade": "unknown_grade",
            "reason": "bad grade",
            "confirmation": _confirmation(
                "change_delivery_authorization", target
            ),
        },
    )
    assert invalid.status_code == 422
    assert invalid.json()["field"] == "grade"
    assert client.get(url).json()["status"] == "not_recorded"

    missing_confirm = client.put(url, json={"grade": "synthetic_only", "reason": "x"})
    assert missing_confirm.status_code == 422
    assert missing_confirm.json()["field"] == "confirmation"

    updated = client.put(
        url,
        json={
            "grade": "synthetic_only",
            "reason": "restrict to synthetic",
            "confirmation": _confirmation(
                "change_delivery_authorization", target
            ),
        },
    )
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["status"] == "recorded"
    assert body["grade"] == "synthetic_only"
    assert body["before"] is None
    assert body["after"] == {"grade": "synthetic_only"}
    assert body["audit"]["actor"] == ACTOR_NAME
    assert body["audit"]["reason"] == "restrict to synthetic"
    assert body["audit"]["at"].endswith("Z")
    assert len(body["audits"]) == 1
    assert body["caller_access"]["allowed"] is False
    assert "outside grade" in body["caller_access"]["reason"]

    changed = client.put(
        url,
        json={
            "grade": "real_only",
            "reason": "real data only",
            "confirmation": _confirmation(
                "change_delivery_authorization", target
            ),
        },
    )
    assert changed.status_code == 200
    changed_body = changed.json()
    assert changed_body["before"] == {"grade": "synthetic_only"}
    assert changed_body["after"] == {"grade": "real_only"}
    assert len(changed_body["audits"]) == 2
    assert changed_body["audits"][-1]["before"]["grade"] == "synthetic_only"


def test_authorization_sync_failure_leaves_local_grade_unchanged(
    tmp_path: Path,
) -> None:
    import pytest
    from urllib.error import URLError

    from robot_data_studio.governance.common import GovernanceUnavailableError
    from robot_data_studio.governance.delivery import DeliveryGovernanceService

    _bind_provenance(tmp_path, "real")
    service = ProjectService(_root(tmp_path))
    project = service.create(str(SAMPLE))
    delivery = DeliveryGovernanceService(service)
    target = delivery.authorization_target(project.id)
    calls: list[str] = []

    def fail_sync(grade: str) -> None:
        calls.append(grade)
        raise URLError("main site unavailable")

    with pytest.raises(GovernanceUnavailableError, match="synchronization failed"):
        delivery.update_authorization(
            project.id,
            {
                "grade": "synthetic_only",
                "reason": "restrict to synthetic",
                "confirmation": _confirmation(
                    "change_delivery_authorization", target
                ),
            },
            ADMIN_ACTOR,
            sync_main_site=fail_sync,
        )

    assert calls == ["synthetic_only"]
    current = delivery.get_authorization(project.id, ADMIN_ACTOR)
    assert current["status"] == "not_recorded"
    assert current["grade"] is None
    assert current["audits"] == []


def test_graded_authorization_denies_and_audits_data_access(
    tmp_path: Path, as_actor
) -> None:
    _bind_provenance(tmp_path, "real")
    client = _client(tmp_path)
    project_id = _create_project(client)
    auth_url = f"/api/projects/{project_id}/delivery/authorization"
    target = f"{project_id}/delivery/authorization"
    episodes_url = f"/api/projects/{project_id}/episodes"

    # Unconfigured grade leaves the existing ACL/data path untouched.
    unconfigured = client.get(episodes_url)
    assert unconfigured.status_code == 200
    assert isinstance(unconfigured.json(), list)
    assert client.get(auth_url).json()["access_audits"] == []

    as_actor(ADMIN_ACTOR)
    configured = client.put(
        auth_url,
        json={
            "grade": "synthetic_only",
            "reason": "synthetic only",
            "confirmation": _confirmation(
                "change_delivery_authorization", target
            ),
        },
    )
    assert configured.status_code == 200

    denied = client.get(episodes_url)
    assert denied.status_code == 403
    assert denied.json()["error"] == "forbidden"
    assert "outside grade" in denied.json()["message"]
    # No dataset rows are leaked in the denial payload.
    assert "episodes" not in denied.json()
    assert not isinstance(denied.json().get("detail"), list)

    denied_export = client.post(
        f"/api/projects/{project_id}/exports",
        json={"episode_indexes": [0], "format": "lerobot"},
    )
    assert denied_export.status_code == 403

    after_denials = client.get(auth_url).json()["access_audits"]
    assert len(after_denials) == 2
    assert all(entry["allowed"] is False for entry in after_denials)
    assert all(entry["actor"] == ACTOR_NAME for entry in after_denials)
    assert all(entry["grade"] == "synthetic_only" for entry in after_denials)
    assert all(entry["source"] == "real" for entry in after_denials)

    allowed_grade = client.put(
        auth_url,
        json={
            "grade": "real_only",
            "reason": "real only",
            "confirmation": _confirmation(
                "change_delivery_authorization", target
            ),
        },
    )
    assert allowed_grade.status_code == 200
    allowed = client.get(episodes_url)
    assert allowed.status_code == 200
    assert isinstance(allowed.json(), list)
    access_audits = client.get(auth_url).json()["access_audits"]
    assert len(access_audits) == 3
    assert access_audits[-1]["allowed"] is True
    assert "permitted" in access_audits[-1]["reason"]

    # Unauthorized grade change attempts are denied and audited without changing state.
    as_actor(MEMBER_ACTOR)
    non_admin = client.put(
        auth_url,
        json={
            "grade": "synthetic_only",
            "reason": "not allowed",
            "confirmation": _confirmation(
                "change_delivery_authorization", target
            ),
        },
    )
    assert non_admin.status_code == 403
    as_actor(ADMIN_ACTOR)
    state = client.get(auth_url).json()
    assert state["grade"] == "real_only"
    assert len(state["denials"]) == 1


# ── 2.7 delivery package ────────────────────────────────────────────────
def test_delivery_package_blocks_missing_members_and_assembles_when_complete(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    url = f"/api/projects/{project_id}/delivery/package"
    target = f"{project_id}/delivery/package"

    status = client.get(url)
    assert status.status_code == 200
    blocked = status.json()
    assert blocked["status"] == "blocked"
    assert blocked["ready"] is False
    assert "provenance_manifest" in blocked["missing_members"]
    assert blocked["members"]["dataset"]["available"] is True
    assert blocked["members"]["provenance_manifest"]["available"] is False
    assert blocked["package"] is None

    no_confirm = client.post(url, json={"reason": "assemble"})
    assert no_confirm.status_code == 422
    assert no_confirm.json()["field"] == "confirmation"

    confirmed = client.post(
        url,
        json={
            "reason": "assemble delivery",
            "confirmation": _confirmation("assemble_delivery_package", target),
        },
    )
    assert confirmed.status_code == 409
    assert confirmed.json()["error"] == "conflict"
    assert "provenance_manifest" in confirmed.json()["missing"]
    package_file = (
        _root(tmp_path)
        / "projects"
        / project_id
        / "governance"
        / "delivery"
        / "package.json"
    )
    assert not package_file.exists()

    # Create a second project with all required recorded members.
    _bind_provenance(tmp_path, "real")
    complete_id = _create_project(client)
    complete_url = f"/api/projects/{complete_id}/delivery/package"
    complete_target = f"{complete_id}/delivery/package"
    _write_json(
        tmp_path,
        complete_id,
        "cleaning_state.json",
        {"results": [], "scorer_version": "test"},
    )
    _store(tmp_path, complete_id, "governance/delivery/audit-evidence.json").write(
        {"reference": "audit-evidence-1"}
    )
    ready = client.get(complete_url)
    assert ready.status_code == 200
    ready_body = ready.json()
    assert ready_body["status"] == "ready"
    assert ready_body["ready"] is True
    assert ready_body["missing_members"] == []
    assert all(member["available"] for member in ready_body["members"].values())

    assembled = client.post(
        complete_url,
        json={
            "reason": "assemble delivery",
            "confirmation": _confirmation(
                "assemble_delivery_package", complete_target
            ),
        },
    )
    assert assembled.status_code == 201, assembled.text
    body = assembled.json()
    assert body["status"] == "assembled"
    assert body["ready"] is True
    assert len(body["manifest_digest"]) == 64
    assert body["manifest_digest"] == body["package"]["manifest_digest"]
    assert set(body["package"]["members"]) == {
        "dataset",
        "data_card",
        "quality_report",
        "provenance_manifest",
        "audit_evidence",
    }
    assert body["audit"]["action"] == "assemble_delivery_package"
    assert body["audit"]["actor"] == ACTOR_NAME
    assert body["audit"]["before"] is None
    assert body["audit"]["after"]["manifest_digest"] == body["manifest_digest"]
    assert len(body["audits"]) == 1

    persisted = client.get(complete_url).json()
    assert persisted["status"] == "ready"
    assert persisted["package"] == body["package"]
    assert len(persisted["audits"]) == 1


def test_budget_calibration_endpoint_returns_project_scoped_calibration(
    tmp_path: Path,
) -> None:
    from robot_data_studio.governance.acceptance import AcceptanceRecordStore

    _bind_provenance(tmp_path, "real")
    client = _client(tmp_path)
    project_id = _create_project(client)
    store = AcceptanceRecordStore(_root(tmp_path))
    store.create(
        "acceptance-1",
        "budget-calibration",
        {
            "project_id": project_id,
            "status": "calibrated",
            "calibration_version": "cal-1",
            "error_margin": 0.12,
        },
    )

    response = client.get(f"/api/projects/{project_id}/costs/budget-events")

    assert response.status_code == 200
    body = response.json()
    assert body["events"] == []
    assert body["calibration"] == {
        "status": "calibrated",
        "calibration_version": "cal-1",
        "error_margin": 0.12,
    }
