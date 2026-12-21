from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from robot_data_studio.governance.common import (
    GovernanceValidationError,
    audit_fingerprint,
    build_audit_event,
    canonical_json,
    parse_write_payload,
    utc_now,
    validate_confirmation,
)


def _payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "reason": "operator approved",
        "confirmation": {
            "action": "resume",
            "target": "job-1",
            "acknowledged": True,
            "accepted_estimate": 2.5,
        },
    }
    payload.update(overrides)
    return payload


def test_valid_confirmation_returns_canonical_decision() -> None:
    payload = parse_write_payload(_payload())
    decision = validate_confirmation(
        payload,
        allowed_actions=("resume",),
        allowed_targets=("job-1",),
        canonical_action="resume",
        require_estimate=True,
        minimum_estimate=2.0,
    )
    assert decision.action == "resume"
    assert decision.target == "job-1"
    assert decision.reason == "operator approved"
    assert decision.acknowledged is True
    assert decision.accepted_estimate == 2.5
    assert decision.as_dict()["accepted_estimate"] == 2.5


def test_missing_confirmation_is_rejected() -> None:
    payload = parse_write_payload(_payload(confirmation=None))
    with pytest.raises(GovernanceValidationError) as excinfo:
        validate_confirmation(
            payload,
            allowed_actions=("resume",),
            allowed_targets=("job-1",),
            canonical_action="resume",
        )
    assert excinfo.value.status_code == 422
    assert excinfo.value.field == "confirmation"
    assert excinfo.value.detail()["error"] == "validation_error"


def test_unacknowledged_confirmation_is_rejected() -> None:
    raw = _payload()
    raw["confirmation"]["acknowledged"] = False
    with pytest.raises(GovernanceValidationError) as excinfo:
        validate_confirmation(
            parse_write_payload(raw),
            allowed_actions=("resume",),
            allowed_targets=("job-1",),
            canonical_action="resume",
        )
    assert excinfo.value.field == "confirmation.acknowledged"


def test_action_mismatch_is_rejected() -> None:
    raw = _payload()
    raw["confirmation"]["action"] = "cancel"
    with pytest.raises(GovernanceValidationError) as excinfo:
        validate_confirmation(
            parse_write_payload(raw),
            allowed_actions=("resume",),
            allowed_targets=("job-1",),
            canonical_action="resume",
        )
    assert excinfo.value.field == "confirmation.action"


def test_target_mismatch_is_rejected() -> None:
    raw = _payload()
    raw["confirmation"]["target"] = "job-2"
    with pytest.raises(GovernanceValidationError) as excinfo:
        validate_confirmation(
            parse_write_payload(raw),
            allowed_actions=("resume",),
            allowed_targets=("job-1",),
            canonical_action="resume",
        )
    assert excinfo.value.field == "confirmation.target"
    assert excinfo.value.detail()["conflicts"] == ["job-1"]


def test_estimate_below_minimum_is_rejected() -> None:
    raw = _payload()
    raw["confirmation"]["accepted_estimate"] = 1.2
    with pytest.raises(GovernanceValidationError) as excinfo:
        validate_confirmation(
            parse_write_payload(raw),
            allowed_actions=("resume",),
            allowed_targets=("job-1",),
            canonical_action="resume",
            require_estimate=True,
            minimum_estimate=2.0,
        )
    assert excinfo.value.field == "confirmation.accepted_estimate"


def test_missing_estimate_when_required_is_rejected() -> None:
    raw = _payload()
    raw["confirmation"].pop("accepted_estimate")
    with pytest.raises(GovernanceValidationError) as excinfo:
        validate_confirmation(
            parse_write_payload(raw),
            allowed_actions=("resume",),
            allowed_targets=("job-1",),
            canonical_action="resume",
            require_estimate=True,
            minimum_estimate=2.0,
        )
    assert excinfo.value.field == "confirmation.accepted_estimate"


def test_missing_reason_is_rejected() -> None:
    with pytest.raises(GovernanceValidationError) as excinfo:
        validate_confirmation(
            parse_write_payload(_payload(reason="  ")),
            allowed_actions=("resume",),
            allowed_targets=("job-1",),
            canonical_action="resume",
        )
    assert excinfo.value.field == "reason"


def test_forged_actor_and_time_are_ignored() -> None:
    raw = _payload(actor="forged", operator="forged", at="2000-01-01T00:00:00Z")
    payload = parse_write_payload(raw)
    assert not hasattr(payload, "actor")
    assert not hasattr(payload, "operator")
    assert not hasattr(payload, "at")

    actor = SimpleNamespace(name="Real Operator", uuid="user-uuid", email="real@example.com")
    event = build_audit_event(
        action="resume",
        target="job-1",
        actor=actor,
        at=None,
        reason=payload.reason,
        before={"state": "paused"},
        after={"state": "queued"},
        accepted_estimate=2.5,
    )
    assert event.actor == "Real Operator"
    assert event.actor_uuid == "user-uuid"
    assert event.actor_email == "real@example.com"
    assert event.at.endswith("Z")
    assert event.at != "2000-01-01T00:00:00Z"
    data = event.as_dict()
    assert data["operator"] == "Real Operator"
    assert data["before"] == {"state": "paused"}
    assert data["after"] == {"state": "queued"}


def test_audit_time_can_be_supplied_by_server_and_fingerprint_is_stable() -> None:
    actor = SimpleNamespace(name="Server", uuid=None, email="s@example.com")
    event = build_audit_event(
        action="publish",
        target="model-1",
        actor=actor,
        at="2026-01-02T03:04:05.000000Z",
        reason="approved",
    )
    entry = event.as_dict()
    assert entry["at"] == "2026-01-02T03:04:05.000000Z"
    assert entry["confirmation_action"] == "publish"
    assert audit_fingerprint(entry) == audit_fingerprint(dict(entry))
    assert canonical_json(entry) == canonical_json(dict(entry))


def test_utc_now_is_isoformat_in_utc() -> None:
    now = utc_now()
    assert now.endswith("Z")
    assert "T" in now
