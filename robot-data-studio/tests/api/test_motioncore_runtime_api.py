from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path

import pytest
from apps.api import main as main_module
from apps.api.main import create_app
from fastapi.testclient import TestClient
from robot_data_studio.quality.motioncore_http import MotionCoreRequestError

SAMPLE = Path("data/samples/lerobot-pusht").resolve()


def _client(tmp_path: Path) -> tuple[TestClient, str]:
    client = TestClient(create_app(artifact_root=tmp_path))
    project_response = client.post("/api/projects", json={"path": str(SAMPLE)})
    assert project_response.status_code == 201, project_response.text
    return client, project_response.json()["id"]


def _write_confirmation(path: Path, **overrides) -> None:
    payload = {
        "status": "confirmed",
        "contract_version": "v1",
        "base_url": "https://motioncore.example",
        "authentication": "bearer",
        "state_semantics": "docs/states.md",
        "artifact_delivery": "https+sha256",
        "confirmed_by": "motioncore-owner",
        "confirmed_at": "2026-12-27",
        "evidence_reference": "mail-1",
    }
    payload.update(overrides)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _task_request(client_task_id: str = "client-1") -> dict:
    return {
        "client_task_id": client_task_id,
        "scope": {"episode_ids": ["ep-1"]},
        "pipeline": ["slam"],
        "inputs": [{"reference": "ep-1"}],
    }


def test_runtime_reports_protocol_unconfirmed_and_blocks_submission(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    confirmation = tmp_path / "confirmation.json"
    _write_confirmation(confirmation, status="pending", confirmed_by=None)
    monkeypatch.setenv("RDS_MOTIONCORE_MODE", "production")
    monkeypatch.setenv("RDS_MOTIONCORE_ENDPOINT", "https://motioncore.example")
    monkeypatch.setenv("RDS_MOTIONCORE_CREDENTIAL", "secret-token")
    monkeypatch.setenv("RDS_MOTIONCORE_CONFIRMATION", str(confirmation))
    created: list[object] = []
    monkeypatch.setattr(
        main_module, "MotionCoreHttpAdapter", lambda *args, **kwargs: created.append(1)
    )
    client, project_id = _client(tmp_path)

    runtime = client.get(f"/api/projects/{project_id}/motioncore/runtime")
    assert runtime.status_code == 200
    assert runtime.json() == {
        "mode": "production",
        "status": "unavailable",
        "reason": "protocol_unconfirmed",
        "endpoint_configured": True,
        "credential_configured": True,
        "protocol_confirmed": False,
        "tasks": [],
    }
    assert "secret-token" not in runtime.text

    submitted = client.post(
        f"/api/projects/{project_id}/motioncore/tasks", json=_task_request()
    )
    assert submitted.status_code == 503
    assert submitted.json()["detail"] == {
        "status": "unavailable",
        "reason": "protocol_unconfirmed",
    }
    assert created == []
    assert client.get(f"/api/projects/{project_id}/motioncore/runtime").json()["tasks"] == []


def test_mock_mode_is_exposed_but_cannot_submit_production_tasks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RDS_MOTIONCORE_MODE", "mock")
    monkeypatch.delenv("RDS_MOTIONCORE_ENDPOINT", raising=False)
    monkeypatch.delenv("RDS_MOTIONCORE_CREDENTIAL", raising=False)
    client, project_id = _client(tmp_path)

    runtime = client.get(f"/api/projects/{project_id}/motioncore/runtime")
    assert runtime.status_code == 200
    assert runtime.json()["mode"] == "mock"
    assert runtime.json()["status"] == "ready"
    submitted = client.post(
        f"/api/projects/{project_id}/motioncore/tasks", json=_task_request()
    )
    assert submitted.status_code == 409


class _FakeAdapter:
    instances: list["_FakeAdapter"] = []

    def __init__(self, endpoint, credential, *, protocol_confirmed, client=None, sleep=None):
        self.endpoint = endpoint
        self.credential = credential
        self.protocol_confirmed = protocol_confirmed
        self.closed = False
        self.calls: list[tuple[str, str]] = []
        _FakeAdapter.instances.append(self)

    def close(self) -> None:
        self.closed = True

    def submit_task(self, request):
        self.calls.append(("submit", request["client_task_id"]))
        return {
            "task_id": "remote-1",
            "state": "queued",
            "progress": 0.0,
            "error": None,
            "artifacts": [{"artifact_id": "artifact-1", "sha256": "a" * 64}],
            "mode": "production",
        }

    def get_task(self, task_id):
        self.calls.append(("get", task_id))
        return {
            "task_id": task_id,
            "state": "running",
            "progress": 0.5,
            "error": None,
            "artifacts": [],
            "mode": "production",
        }

    def cancel_task(self, task_id, *, actor, reason):
        self.calls.append(("cancel", task_id))
        return {
            "task_id": task_id,
            "state": "cancelled",
            "cancellation": {"actor": actor, "reason": reason},
            "mode": "production",
        }

    def get_artifact(self, task_id, artifact_id):
        self.calls.append(("artifact", artifact_id))
        content = b"motioncore-content"
        digest = hashlib.sha256(content).hexdigest()
        return {
            "task_id": task_id,
            "artifact_id": artifact_id,
            "content": content,
            "sha256": digest,
            "mode": "production",
            "lineage": {
                "provenance_ref": f"motioncore/{task_id}/{artifact_id}",
                "provenance_hash": digest,
                "remote_task_id": task_id,
                "artifact_id": artifact_id,
                "mode": "production",
            },
            "cancellation": None,
            "disposition": "available",
        }


def test_confirmed_protocol_submits_polls_cancels_and_reads_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _FakeAdapter.instances = []
    confirmation = tmp_path / "confirmation.json"
    _write_confirmation(confirmation)
    monkeypatch.setenv("RDS_MOTIONCORE_MODE", "production")
    monkeypatch.setenv("RDS_MOTIONCORE_ENDPOINT", "https://motioncore.example")
    monkeypatch.setenv("RDS_MOTIONCORE_CREDENTIAL", "secret-token")
    monkeypatch.setenv("RDS_MOTIONCORE_CONFIRMATION", str(confirmation))
    monkeypatch.setattr(main_module, "MotionCoreHttpAdapter", _FakeAdapter)
    client, project_id = _client(tmp_path)
    tasks = f"/api/projects/{project_id}/motioncore/tasks"

    submitted = client.post(tasks, json=_task_request())
    assert submitted.status_code == 201, submitted.text
    assert submitted.json() == {
        "client_task_id": "client-1",
        "task_id": "remote-1",
        "state": "queued",
        "progress": 0.0,
        "error": None,
        "artifacts": [{"artifact_id": "artifact-1", "sha256": "a" * 64}],
        "mode": "production",
        "cancellation": None,
        "transport_error": None,
    }
    assert _FakeAdapter.instances[0].protocol_confirmed is True
    assert _FakeAdapter.instances[0].closed is True

    runtime = client.get(f"/api/projects/{project_id}/motioncore/runtime")
    assert runtime.status_code == 200
    assert runtime.json()["status"] == "ready"
    assert [task["client_task_id"] for task in runtime.json()["tasks"]] == ["client-1"]

    polled = client.get(f"{tasks}/client-1")
    assert polled.status_code == 200
    assert polled.json()["state"] == "running"
    assert polled.json()["progress"] == 0.5

    artifact = client.get(f"{tasks}/client-1/artifacts/artifact-1")
    assert artifact.status_code == 200
    assert base64.b64decode(artifact.json()["content_base64"]) == b"motioncore-content"
    assert artifact.json()["lineage"]["provenance_ref"] == "motioncore/remote-1/artifact-1"

    cancelled = client.post(
        f"{tasks}/client-1/cancel", json={"actor": "reviewer-1", "reason": "operator stop"}
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["state"] == "cancelled"
    assert cancelled.json()["cancellation"] == {
        "actor": "reviewer-1",
        "reason": "operator stop",
    }
    assert _FakeAdapter.instances[-1].calls == [("cancel", "remote-1")]


def test_submission_transport_failure_is_recorded_explicitly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _TimeoutAdapter(_FakeAdapter):
        def submit_task(self, request):
            raise MotionCoreRequestError("timeout", "MotionCore request timed out")

    confirmation = tmp_path / "confirmation.json"
    _write_confirmation(confirmation)
    monkeypatch.setenv("RDS_MOTIONCORE_MODE", "production")
    monkeypatch.setenv("RDS_MOTIONCORE_ENDPOINT", "https://motioncore.example")
    monkeypatch.setenv("RDS_MOTIONCORE_CREDENTIAL", "secret-token")
    monkeypatch.setenv("RDS_MOTIONCORE_CONFIRMATION", str(confirmation))
    monkeypatch.setattr(main_module, "MotionCoreHttpAdapter", _TimeoutAdapter)
    client, project_id = _client(tmp_path)
    tasks = f"/api/projects/{project_id}/motioncore/tasks"

    submitted = client.post(tasks, json=_task_request("client-timeout"))
    assert submitted.status_code == 502
    assert submitted.json()["detail"] == {
        "status": "failed",
        "kind": "timeout",
        "message": "MotionCore request timed out",
    }
    record = client.get(f"{tasks}/client-timeout").json()
    assert record["state"] == "failed"
    assert record["transport_error"] == {
        "kind": "timeout",
        "message": "MotionCore request timed out",
    }
