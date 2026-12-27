from __future__ import annotations

import json

import pytest
from robot_data_studio.quality.motioncore_runtime import (
    MotionCoreTaskStore,
    configured_motioncore_runtime,
    resolve_motioncore_mode,
)


def test_mock_mode_is_explicitly_ready_without_production_configuration() -> None:
    result = resolve_motioncore_mode(
        "mock", endpoint=None, credential=None, protocol_confirmed=False
    )

    assert result.as_dict() == {"mode": "mock", "status": "ready", "reason": None}


def test_production_mode_without_endpoint_or_credentials_is_unavailable() -> None:
    result = resolve_motioncore_mode(
        "production", endpoint=None, credential="secret", protocol_confirmed=True
    )

    assert result.as_dict() == {
        "mode": "production",
        "status": "unavailable",
        "reason": "not_configured",
    }


def test_production_mode_requires_written_protocol_confirmation() -> None:
    result = resolve_motioncore_mode(
        "production",
        endpoint="https://motioncore.example",
        credential="secret",
        protocol_confirmed=False,
    )

    assert result.as_dict() == {
        "mode": "production",
        "status": "unavailable",
        "reason": "protocol_unconfirmed",
    }
    ready = resolve_motioncore_mode(
        "production",
        endpoint="https://motioncore.example",
        credential="secret",
        protocol_confirmed=True,
    )
    assert ready.status == "ready"


def test_unknown_mode_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown MotionCore mode"):
        resolve_motioncore_mode(
            "automatic", endpoint=None, credential=None, protocol_confirmed=False
        )


def _write_confirmation(path, **overrides):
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


def test_configured_runtime_keeps_pending_or_incomplete_confirmation_unavailable(
    tmp_path,
) -> None:
    pending = tmp_path / "pending.json"
    _write_confirmation(pending, status="pending")
    env = {
        "RDS_MOTIONCORE_MODE": "production",
        "RDS_MOTIONCORE_ENDPOINT": "https://motioncore.example",
        "RDS_MOTIONCORE_CREDENTIAL": "secret",
        "RDS_MOTIONCORE_CONFIRMATION": str(pending),
    }
    runtime = configured_motioncore_runtime(env)
    assert runtime.status() == {
        "mode": "production",
        "status": "unavailable",
        "reason": "protocol_unconfirmed",
        "endpoint_configured": True,
        "credential_configured": True,
        "protocol_confirmed": False,
    }
    assert "secret" not in repr(runtime)

    incomplete = tmp_path / "incomplete.json"
    _write_confirmation(incomplete, confirmed_by="")
    env["RDS_MOTIONCORE_CONFIRMATION"] = str(incomplete)
    assert configured_motioncore_runtime(env).mode.reason == "protocol_unconfirmed"


def test_configured_runtime_is_ready_after_written_confirmation(tmp_path) -> None:
    confirmed = tmp_path / "confirmed.json"
    _write_confirmation(confirmed)
    runtime = configured_motioncore_runtime(
        {
            "RDS_MOTIONCORE_MODE": "production",
            "RDS_MOTIONCORE_ENDPOINT": "https://motioncore.example",
            "RDS_MOTIONCORE_CREDENTIAL": "secret",
            "RDS_MOTIONCORE_CONFIRMATION": str(confirmed),
        }
    )
    assert runtime.mode.status == "ready"
    assert runtime.protocol_confirmed is True
    assert runtime.status() == {
        "mode": "production",
        "status": "ready",
        "reason": None,
        "endpoint_configured": True,
        "credential_configured": True,
        "protocol_confirmed": True,
    }


def test_task_store_round_trips_records(tmp_path) -> None:
    store = MotionCoreTaskStore(tmp_path)
    saved = store.save(
        {
            "client_task_id": "client-1",
            "task_id": "remote-1",
            "state": "queued",
            "progress": 0.0,
            "error": None,
            "artifacts": [],
            "mode": "production",
            "cancellation": None,
            "transport_error": None,
        }
    )
    assert store.get("client-1") == saved
    assert store.list() == [saved]
    assert store.get("missing") is None
