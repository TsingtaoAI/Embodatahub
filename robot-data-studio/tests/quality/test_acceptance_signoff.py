"""The 64-item acceptance gate fails closed across five separately tracked batches."""

from __future__ import annotations

from copy import deepcopy

import pytest

from robot_data_studio.governance import acceptance_signoff as acceptance_signoff_module
from robot_data_studio.governance.acceptance_signoff import (
    build_acceptance_manifest,
    build_batch_records,
    evaluate_signoff,
)
from robot_data_studio.governance.decision_register import decision_register_template


def _confirmed_decisions() -> dict[str, object]:
    register = decision_register_template()
    for item in register["items"]:
        item.update(
            status="confirmed",
            disposition="confirmed for test",
            confirmer="Product owner",
            confirmed_at="2026-12-27",
            evidence_refs=[f"test://decision/{item['item_id']}"],
        )
    return register


def _confirmation() -> dict[str, str]:
    return {
        "status": "confirmed",
        "contract_version": "v1",
        "base_url": "https://motioncore.test",
        "authentication": "bearer",
        "state_semantics": "confirmed",
        "artifact_delivery": "confirmed",
        "confirmed_by": "Provider",
        "confirmed_at": "2026-12-27",
        "evidence_reference": "test://motioncore-confirmation",
    }


def _accept_all_items(manifest: dict[str, object]) -> None:
    for item in manifest["items"]:
        item["code_verification_status"] = "verified"
        item["acceptance_status"] = "accepted"
        item["acceptance_evidence_refs"] = [f"test://acceptance/{item['item_id']}"]


def _accept_batches(batches: list[dict[str, object]]) -> None:
    for batch in batches:
        batch["result"] = "accepted"
        batch["evidence"] = [f"test://batch/{batch['batch_id']}"]


def test_inventory_has_all_64_p0_p1_items_and_separate_non_scope_items() -> None:
    manifest = build_acceptance_manifest()
    ids = {item["item_id"] for item in manifest["items"]}
    expected_ids = set(
        "F1.3 F2.1 F2.2 F2.3 F2.4 F2.5 F2.6 F3.1 F3.2 F3.3 F3.5 F3.6 F4.1 F4.3 F4.5 "
        "F5.1 F5.4 F6.1 F6.2 F6.4 F8.1 F8.2 F9.1 F9.2 F9.3 F10.1 F10.3 "
        "F1.2 F1.4 F1.5 F1.6 F2.7 F3.4 F3.7 F4.2 F4.4 F5.2 F5.3 F6.3 F6.5 F7.1 F7.2 F7.3 "
        "F8.3 F9.4 F10.2 R1.1 R1.2 R1.3 R1.4 R2.1 R2.2 R2.3 R6.1 R6.2 R6.3 "
        "R2.4 R3.1 R3.2 R3.3 R3.4 R4.1 R4.2 R4.3".split()
    )

    assert len(ids) == manifest["required_item_count"] == 64
    assert ids == expected_ids
    assert sum(item["priority"] == "P0" for item in manifest["items"]) == 37
    assert sum(item["priority"] == "P1" for item in manifest["items"]) == 27
    assert manifest["separate_tracking"]["baseline"][0]["item_id"] == "F1.1"
    assert len(manifest["separate_tracking"]["p2"]) == 7
    assert len(manifest["separate_tracking"]["unnumbered"]) == 2
    motioncore = next(item for item in manifest["items"] if item["item_id"] == "R6.1")
    assert motioncore["acceptance_status"] == "unavailable"
    assert [task["task_id"] for task in manifest["skipped_tasks"]] == ["11.7"]
    assert manifest["skipped_tasks"][0]["status"] == "skipped"


def test_five_batch_records_follow_delivery_batches_and_cover_each_item_once() -> None:
    manifest = build_acceptance_manifest()
    batches = build_batch_records(manifest)
    assigned = [item_id for batch in batches for item_id in batch["item_ids"]]

    assert len(batches) == 5
    assert len(assigned) == len(set(assigned)) == 64
    assert [batch["batch_id"] for batch in batches] == [
        "batch-1",
        "batch-2",
        "batch-3",
        "batch-4",
        "batch-5",
    ]
    assert [batch["batch_name"] for batch in batches] == [
        "P0 events, detection semantics and review",
        "Main-site integration",
        "MotionCore production and mc.* signals",
        "P1 annotation, batch and model pipeline",
        "Acceptance evidence and sign-off",
    ]
    for batch in batches:
        assert batch["tasks"]
        assert batch["evidence"] == []
        assert batch["result"] == "unverified"
    motioncore = next(batch for batch in batches if batch["batch_id"] == "batch-3")
    assert "R6.1" in motioncore["item_ids"]
    assert {"5.1", "5.7", "10.3"} <= set(motioncore["tasks"])
    assert motioncore["result"] == "unverified"
    skipped = next(batch for batch in batches if batch["batch_id"] == "batch-5")
    assert [task["task_id"] for task in skipped["skipped_tasks"]] == ["11.7"]
    assert {"11.1", "11.7", "12.4"} <= set(skipped["tasks"])
    assert {"item_id": "task:11.7", "reason": "task_skipped"} in skipped["blockers"]


def test_signoff_is_blocked_by_unverified_items_pending_decisions_and_motioncore() -> None:
    manifest = build_acceptance_manifest()
    result = evaluate_signoff(
        manifest, build_batch_records(manifest), decision_register_template(), None
    )

    assert result["signoff_status"] == "blocked"
    assert result["required_item_count"] == 64
    assert len(result["pending_decisions"]) == 5
    assert result["skipped_tasks"] == manifest["skipped_tasks"]
    assert {"item_id": "task:11.7", "reason": "task_skipped"} in result["blockers"]
    assert {batch_id: status for batch_id, status in result["batch_statuses"].items()} == {
        f"batch-{index}": "unverified" for index in range(1, 6)
    } | {"batch-3": "unavailable"}
    assert any(
        blocker["reason"] == "motioncore_written_confirmation_unavailable"
        for blocker in result["blockers"]
    )


def test_complete_evidence_remains_blocked_while_task_11_7_is_skipped() -> None:
    manifest = build_acceptance_manifest()
    _accept_all_items(manifest)
    batches = build_batch_records(manifest)
    _accept_batches(batches)

    result = evaluate_signoff(manifest, batches, _confirmed_decisions(), _confirmation())

    assert result["signoff_status"] == "blocked"
    assert result["accepted_item_count"] == 64
    assert result["blockers"] == [{"item_id": "task:11.7", "reason": "task_skipped"}]


def test_complete_evidence_can_pass_when_no_task_is_skipped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(acceptance_signoff_module, "_SKIPPED_TASKS", ())
    manifest = build_acceptance_manifest()
    _accept_all_items(manifest)
    batches = build_batch_records(manifest)
    _accept_batches(batches)

    result = evaluate_signoff(manifest, batches, _confirmed_decisions(), _confirmation())

    assert result["signoff_status"] == "approved"
    assert result["accepted_item_count"] == 64
    assert result["skipped_tasks"] == []


def test_motioncore_cannot_pass_without_written_confirmation() -> None:
    manifest = build_acceptance_manifest()
    _accept_all_items(manifest)
    batches = build_batch_records(manifest)
    _accept_batches(batches)

    result = evaluate_signoff(manifest, batches, _confirmed_decisions(), None)

    assert result["signoff_status"] == "blocked"
    assert result["accepted_item_count"] == 63
    assert result["batch_statuses"]["batch-3"] == "unavailable"
    assert {item["reason"] for item in result["blockers"] if item["item_id"] == "R6.1"} >= {
        "motioncore_written_confirmation_unavailable",
        "motioncore_production_must_not_pass",
    }


def test_batch_records_require_tasks_evidence_result_and_delivery_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(acceptance_signoff_module, "_SKIPPED_TASKS", ())
    manifest = build_acceptance_manifest()
    _accept_all_items(manifest)
    batches = build_batch_records(manifest)
    _accept_batches(batches)
    assert (
        evaluate_signoff(manifest, batches, _confirmed_decisions(), _confirmation())[
            "signoff_status"
        ]
        == "approved"
    )

    batches[0].pop("tasks")
    batches[1]["evidence"] = []
    batches[2].pop("result")
    batches[3]["tasks"] = ["1.1"]
    batches[4]["batch_name"] = "Cost, compliance, archive and main-site integration"
    result = evaluate_signoff(manifest, batches, _confirmed_decisions(), _confirmation())

    assert result["signoff_status"] == "blocked"
    reasons = {blocker["reason"] for blocker in result["blockers"]}
    assert {
        "batch_tasks_missing",
        "batch_evidence_missing",
        "batch_result_missing",
        "batch_tasks_mismatch",
        "batch_name_mismatch",
    } <= reasons


def test_signoff_rejects_unregistered_skipped_tasks() -> None:
    manifest = build_acceptance_manifest()
    manifest["skipped_tasks"] = []
    with pytest.raises(ValueError, match="skipped tasks"):
        evaluate_signoff(
            manifest, build_batch_records(manifest), _confirmed_decisions(), _confirmation()
        )

    manifest = build_acceptance_manifest()
    _accept_all_items(manifest)
    batches = build_batch_records(manifest)
    _accept_batches(batches)
    batches[4]["skipped_tasks"] = []
    result = evaluate_signoff(manifest, batches, _confirmed_decisions(), _confirmation())

    assert result["signoff_status"] == "blocked"
    assert {"item_id": "batch-5", "reason": "batch_skipped_tasks_mismatch"} in result["blockers"]


def test_signoff_rejects_incomplete_inventory_or_batch_set() -> None:
    manifest = build_acceptance_manifest()
    incomplete = deepcopy(manifest)
    incomplete["items"].pop()
    with pytest.raises(ValueError, match="complete 64-item"):
        evaluate_signoff(
            incomplete, build_batch_records(manifest), _confirmed_decisions(), _confirmation()
        )

    with pytest.raises(ValueError, match="Batch 1 through Batch 5"):
        evaluate_signoff(manifest, [], _confirmed_decisions(), _confirmation())
