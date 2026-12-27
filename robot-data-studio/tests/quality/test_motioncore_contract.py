from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, ValidationError

from robot_data_studio.quality.motioncore_contract import (
    MotionCoreProtocolError,
    validate_state,
    validate_transition,
)

CONTRACT_ROOT = Path(__file__).resolve().parents[3] / "contracts/motioncore/v1"


def _validator(name: str) -> Draft202012Validator:
    schema = json.loads((CONTRACT_ROOT / name).resolve().read_text(encoding="utf-8"))
    return Draft202012Validator(schema)


def test_motioncore_request_and_responses_match_v1_schemas() -> None:
    _validator("task-request.schema.json").validate(
        {
            "client_task_id": "task-1",
            "scope": {"episode_ids": ["episode-1"]},
            "pipeline": ["tracking"],
            "inputs": [{"reference": "dataset/episode-1"}],
        }
    )
    _validator("task-status.schema.json").validate(
        {
            "task_id": "remote-1",
            "state": "succeeded",
            "progress": 1,
            "error": None,
            "artifacts": [{"artifact_id": "a1", "sha256": "a" * 64}],
        }
    )
    _validator("task-cancel.schema.json").validate(
        {"task_id": "remote-1", "state": "cancelled"}
    )
    _validator("task-cancel-request.schema.json").validate(
        {"actor": "reviewer-1", "reason": "operator stop"}
    )
    _validator("artifact.schema.json").validate(
        {"artifact_id": "a1", "sha256": "b" * 64, "content_base64": "YWJj"}
    )


def test_motioncore_schemas_reject_missing_submission_fields_and_bad_hash() -> None:
    with pytest.raises(ValidationError):
        _validator("task-request.schema.json").validate(
            {"client_task_id": "task-1", "scope": {}, "pipeline": []}
        )
    with pytest.raises(ValidationError):
        _validator("task-status.schema.json").validate(
            {
                "task_id": "remote-1",
                "state": "succeeded",
                "progress": 1,
                "error": None,
                "artifacts": [{"artifact_id": "a1", "sha256": "bad"}],
            }
        )


def test_motioncore_state_machine_accepts_only_declared_transitions() -> None:
    assert validate_state("queued") == "queued"
    assert validate_transition("queued", "running") == "running"
    assert validate_transition("running", "succeeded") == "succeeded"
    assert validate_transition("queued", "cancelled") == "cancelled"
    with pytest.raises(MotionCoreProtocolError, match="unknown"):
        validate_state("completed")
    with pytest.raises(MotionCoreProtocolError, match="transition"):
        validate_transition("succeeded", "running")


def test_motioncore_provider_confirmation_remains_pending() -> None:
    confirmation = json.loads((CONTRACT_ROOT / "confirmation.json").resolve().read_text())
    assert confirmation["status"] == "pending"
    assert confirmation["base_url"] is None
    assert confirmation["evidence_reference"] is None
