from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from robot_data_studio.quality import (
    AgreementSample,
    InvalidReviewError,
    QueueStateError,
    ReviewArbitrationError,
    ReviewQueueItem,
    ReviewSnapshot,
    SamplingConfig,
    SamplingConfigConflictError,
    SamplingConfigError,
    SamplingConfigStore,
    arbitration_slot,
    conclude_arbitration,
    create_queue_item,
    evidence_unchanged,
    final_review_state,
    monthly_agreement_report,
    open_arbitration,
    read_arbitration_slot,
    sync_arbitration,
    transition_queue_item,
)


def _review(reviewer: str, conclusion: str) -> ReviewSnapshot:
    return ReviewSnapshot(
        reviewer=reviewer,
        conclusion=conclusion,
        basis_event_ids=(f"event-{reviewer}",),
        at="2026-01-01T00:00:00Z",
    )


def _config(**overrides: Any) -> SamplingConfig:
    parameters: dict[str, Any] = {
        "version": "s1",
        "ratio": 0.2,
        "minimum_sample": 2,
        "month_boundary_day": 1,
    }
    parameters.update(overrides)
    return SamplingConfig(**parameters)


def _sample(episode_id: str, human: str, model: str) -> AgreementSample:
    return AgreementSample(
        episode_id=episode_id,
        human_conclusion=human,
        model_conclusion=model,
        model_version="m1",
        prompt_version="p1",
    )


def test_conflicting_reviews_enter_arbitration_and_pending_is_not_final() -> None:
    pending = open_arbitration("ep-1", [_review("alice", "approve"), _review("bob", "reject")])
    assert pending.status == "pending"
    assert len(pending.reviews) == 2
    assert final_review_state(pending, "approve") == "arbitrating"
    with pytest.raises(InvalidReviewError, match="conflicting"):
        open_arbitration("ep-1", [_review("alice", "approve"), _review("bob", "approve")])
    with pytest.raises(InvalidReviewError, match="distinct reviewers"):
        open_arbitration("ep-1", [_review("alice", "approve"), _review("alice", "reject")])

    recorded = conclude_arbitration(
        pending,
        arbitrator="carol",
        arbitrated_at="2026-01-02T00:00:00Z",
        final_conclusion="reject",
        reason="basis events show unresolved contact",
    )
    assert recorded.status == "recorded"
    assert recorded.arbitrator == "carol"
    assert final_review_state(recorded, "approve") == "reject"
    assert arbitration_slot(recorded)["reviews"][0]["reviewer"] == "alice"
    with pytest.raises(ReviewArbitrationError):
        conclude_arbitration(
            recorded,
            arbitrator="dave",
            arbitrated_at="2026-01-03T00:00:00Z",
            final_conclusion="approve",
            reason="late",
        )


def test_arbitration_slot_round_trips_and_legacy_reads_unrecorded() -> None:
    pending = open_arbitration("ep-1", [_review("alice", "approve"), _review("bob", "reject")])
    recorded = conclude_arbitration(
        pending,
        arbitrator="carol",
        arbitrated_at="2026-01-02T00:00:00Z",
        final_conclusion="approve",
        reason="evidence supports approval",
    )
    document = {"verification": {"action": "verify"}, "arbitration": arbitration_slot(recorded)}
    restored = read_arbitration_slot(document)
    assert restored.status == "recorded"
    assert restored.final_conclusion == "approve"
    assert restored.reviews[1].conclusion == "reject"

    legacy = read_arbitration_slot({"verification": {"action": "verify"}})
    assert legacy.status == "unrecorded"
    assert final_review_state(legacy, "rejected") == "rejected"


def test_sync_failure_preserves_local_arbitration() -> None:
    recorded = conclude_arbitration(
        open_arbitration("ep-1", [_review("alice", "approve"), _review("bob", "reject")]),
        arbitrator="carol",
        arbitrated_at="2026-01-02T00:00:00Z",
        final_conclusion="approve",
        reason="ok",
    )

    def fail(_slot: dict[str, Any]) -> None:
        raise RuntimeError("main site unavailable")

    result = sync_arbitration(recorded, write=fail)
    assert result.status == "failed"
    assert "main site unavailable" in (result.reason or "")
    assert result.slot["final_conclusion"] == "approve"
    assert recorded.status == "recorded"

    synced = sync_arbitration(recorded, write=lambda _slot: None)
    assert synced.status == "synced"


def test_manual_queue_completion_does_not_auto_approve() -> None:
    item = create_queue_item(
        item_id="q-1",
        episode_id="ep-1",
        selection_reason="monthly sample 20%",
        assignee="alice",
        sampling_ref="s1/2026-01",
        actor="system",
        at="2026-01-01T00:00:00Z",
    )
    assert isinstance(item, ReviewQueueItem)
    assert item.status == "pending"
    assert item.sampling_ref == "s1/2026-01"

    reviewing = transition_queue_item(
        item,
        status="in_review",
        actor="alice",
        at="2026-01-02T00:00:00Z",
        reason="started",
    )
    returned = transition_queue_item(
        reviewing,
        status="returned",
        actor="alice",
        at="2026-01-03T00:00:00Z",
        reason="need more evidence",
    )
    assert returned.status == "returned"
    reassigned = transition_queue_item(
        returned,
        status="in_review",
        actor="bob",
        at="2026-01-04T00:00:00Z",
        reason="reassigned",
        assignee="bob",
    )
    completed = transition_queue_item(
        reassigned,
        status="completed",
        actor="bob",
        at="2026-01-05T00:00:00Z",
        reason="review finished",
        conclusion="reject",
    )
    assert completed.status == "completed"
    assert completed.conclusion == "reject"
    assert completed.conclusion != "approve"
    assert [entry.status for entry in completed.transitions] == [
        "pending",
        "in_review",
        "returned",
        "in_review",
        "completed",
    ]
    with pytest.raises(QueueStateError, match="cannot move"):
        transition_queue_item(
            completed,
            status="in_review",
            actor="bob",
            at="2026-01-06T00:00:00Z",
            reason="reopen",
        )


def test_sampling_report_handles_missing_insufficient_and_computed(tmp_path: Path) -> None:
    unavailable = monthly_agreement_report(
        config=None, month="2026-01", samples=[_sample("ep-1", "approve", "approve")]
    )
    assert unavailable.status == "unavailable"
    assert unavailable.as_dict()["agreement"] is None

    insufficient = monthly_agreement_report(
        config=_config(),
        month="2026-01",
        samples=[_sample("ep-1", "approve", "approve")],
    )
    assert insufficient.status == "insufficient"
    assert insufficient.agreement is None
    assert "below the configured minimum" in (insufficient.reason or "")

    computed = monthly_agreement_report(
        config=_config(),
        month="2026-01",
        samples=[
            _sample("ep-1", "approve", "approve"),
            _sample("ep-2", "reject", "approve"),
        ],
    )
    assert computed.status == "computed"
    assert computed.agreement == 0.5
    assert computed.disagreements == ("ep-2",)
    assert computed.config_version == "s1"
    assert computed.model_versions == ("m1",)
    assert computed.prompt_versions == ("p1",)

    store = SamplingConfigStore(tmp_path)
    store.create(
        "project-1",
        config=_config(),
        actor="alice",
        at="2026-01-01T00:00:00Z",
        reason="initial",
    )
    assert store.current("project-1").version == "s1"
    with pytest.raises(SamplingConfigError, match="not retained"):
        store.rollback(
            "project-1",
            version="missing",
            actor="bob",
            at="2026-01-02T00:00:00Z",
            reason="invalid",
        )


def test_arbitration_and_sampling_are_read_only_to_evidence() -> None:
    evidence = {"events": [{"event_id": "e1", "summary": "contact"}], "timeline": {"stages": []}}
    snapshot = dict(evidence)
    _ = open_arbitration(
        "ep-1", [_review("alice", "approve"), _review("bob", "reject")]
    )
    _ = monthly_agreement_report(
        config=_config(), month="2026-01", samples=[]
    )
    assert evidence_unchanged(evidence, snapshot) is True
    assert evidence["events"][0]["summary"] == "contact"


def test_sampling_version_append_rollback_preserves_history_and_audits(
    tmp_path: Path,
) -> None:
    store = SamplingConfigStore(tmp_path)
    store.create(
        "project-1",
        config=_config(),
        actor="alice",
        at="2026-01-01T00:00:00Z",
        reason="initial",
    )
    second = _config(version="s2", ratio=0.5, minimum_sample=3, month_boundary_day=5)
    store.append_version(
        "project-1",
        config=second,
        actor="bob",
        at="2026-01-02T00:00:00Z",
        reason="coverage",
    )
    with pytest.raises(SamplingConfigConflictError):
        store.append_version(
            "project-1",
            config=_config(version="s2"),
            actor="bob",
            at="2026-01-03T00:00:00Z",
            reason="duplicate",
        )
    state = store.state("project-1")
    assert state is not None
    assert state["current"]["version"] == "s2"
    assert [entry["version"] for entry in state["history"]] == ["s1", "s2"]
    append_audit = state["audits"][-1]
    assert append_audit["action"] == "version"
    assert append_audit["actor"] == "bob"
    assert append_audit["before"]["version"] == "s1"
    assert append_audit["after"]["version"] == "s2"

    rolled = store.rollback(
        "project-1",
        version="s1",
        actor="carol",
        at="2026-01-04T00:00:00Z",
        reason="revert",
    )
    assert rolled.version == "s1"
    state = store.state("project-1")
    assert state is not None
    assert state["current"]["version"] == "s1"
    assert [entry["version"] for entry in state["history"]] == ["s1", "s2"]
    rollback_audit = state["audits"][-1]
    assert rollback_audit["action"] == "rollback"
    assert rollback_audit["before"]["version"] == "s2"
    assert rollback_audit["after"]["version"] == "s1"
    assert rollback_audit["reason"] == "revert"
