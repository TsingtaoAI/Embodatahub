"""Demand-side decisions remain explicit blockers until confirmed with evidence."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import pytest

from robot_data_studio.governance.decision_register import (
    DecisionRegisterError,
    decision_register_template,
    pending_decision_blockers,
    validate_decision_register,
)
from robot_data_studio.governance.acceptance import AcceptanceRecordStore


def test_template_covers_each_required_decision_and_blocks_all_pending_items() -> None:
    register = decision_register_template()

    assert len(register["items"]) == 5
    assert len(pending_decision_blockers(register)) == 5
    assert all(item["status"] == "pending" for item in register["items"])

    template_path = (
        Path(__file__).resolve().parents[2] / "docs" / "ACCEPTANCE_DECISION_REGISTER_TEMPLATE.json"
    )
    assert json.loads(template_path.read_text(encoding="utf-8")) == register


def test_confirmed_decisions_need_confirmer_date_and_evidence_and_clear_blockers() -> None:
    register = decision_register_template()
    for item in register["items"]:
        item.update(
            status="confirmed",
            disposition="confirmed disposition",
            confirmer="Product owner",
            confirmed_at="2026-12-27",
            evidence_refs=[f"meeting-notes/{item['item_id']}.md"],
            pending_reason=None,
        )

    normalized = validate_decision_register(register)

    assert pending_decision_blockers(normalized) == []


def test_pending_decision_blocks_and_invalid_confirmed_decision_is_rejected() -> None:
    register = decision_register_template()
    register["items"][0].update(
        status="confirmed",
        disposition="fail-closed",
        confirmer="Product owner",
        confirmed_at="2026-12-27",
        evidence_refs=["meeting-notes/R1.1-F9.1.md"],
    )

    assert pending_decision_blockers(register) == [
        "F4.4",
        "R3.1-R4.2-R4.3",
        "F2.3",
        "F9.4",
    ]

    invalid = deepcopy(register)
    invalid["items"][1].update(status="confirmed", disposition="project-scope")
    with pytest.raises(DecisionRegisterError, match="confirmer is required"):
        validate_decision_register(invalid)


def test_missing_required_decision_is_rejected() -> None:
    register = decision_register_template()
    register["items"].pop()

    with pytest.raises(DecisionRegisterError, match="missing required decision items"):
        validate_decision_register(register)


def test_acceptance_store_validates_decision_register_payload(tmp_path: Path) -> None:
    store = AcceptanceRecordStore(tmp_path)
    register = decision_register_template()
    stored = store.create("acceptance-decisions", "decision-register", register)
    assert stored["payload"] == register

    incomplete = decision_register_template()
    incomplete["items"].pop()
    with pytest.raises(DecisionRegisterError, match="missing required decision items"):
        store.create("acceptance-decisions", "decision-register", incomplete)
