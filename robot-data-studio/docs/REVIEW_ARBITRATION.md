# Review arbitration, manual queue and sampling reports

Conflicting reviews open a dedicated arbitration slot that records both reviews with their
basis-event snapshots, the arbitrator, time, final conclusion and reason. Until the
arbitration is recorded, the episode reads as `arbitrating` rather than approved or
excluded. The slot is separate from `verification`, `approval` and `manual`; legacy records
read their arbitration slot as `unrecorded`.

```python
from robot_data_studio.quality import (
    ReviewSnapshot,
    arbitration_slot,
    conclude_arbitration,
    final_review_state,
    open_arbitration,
    read_arbitration_slot,
)

alice = ReviewSnapshot(
    reviewer="alice",
    conclusion="approve",
    basis_event_ids=("event-1",),
    at="2026-01-01T00:00:00Z",
)
bob = ReviewSnapshot(
    reviewer="bob",
    conclusion="reject",
    basis_event_ids=("event-2",),
    at="2026-01-01T01:00:00Z",
)
pending = open_arbitration("ep-1", [alice, bob])
assert final_review_state(pending, "approve") == "arbitrating"

recorded = conclude_arbitration(
    pending,
    arbitrator="carol",
    arbitrated_at="2026-01-02T00:00:00Z",
    final_conclusion="reject",
    reason="basis events show unresolved contact",
)
assert recorded.arbitrator == "carol"
assert final_review_state(recorded, "approve") == "reject"

document = {"verification": {"action": "verify"}, "arbitration": arbitration_slot(recorded)}
assert read_arbitration_slot(document).final_conclusion == "reject"
assert read_arbitration_slot({"verification": {"action": "verify"}}).status == "unrecorded"
```

A failed main-site write-back returns the failure reason and keeps the local arbitration
record intact; a later retry can sync the same slot.

```python
from robot_data_studio.quality import sync_arbitration


def unavailable_main_site(_slot):
    raise RuntimeError("network down")


failed = sync_arbitration(recorded, write=unavailable_main_site)
assert failed.status == "failed"
assert "network down" in failed.reason
assert recorded.status == "recorded"
assert sync_arbitration(recorded, write=lambda _slot: None).status == "synced"
```

## Manual review queue and monthly agreement reports

Queue items record the selection reason, assignee, status and a full actor/time history.
Completing a queue item records the human conclusion but does **not** auto-approve the
episode; gate rules remain independent. Sampling configuration is versioned, and a monthly
human-model agreement report states `unavailable` or `insufficient` instead of inventing a
rate from missing or too-small samples.

```python
from robot_data_studio.quality import (
    AgreementSample,
    SamplingConfig,
    create_queue_item,
    monthly_agreement_report,
    transition_queue_item,
)

item = create_queue_item(
    item_id="q-1",
    episode_id="ep-1",
    selection_reason="monthly sample 20%",
    assignee="alice",
    sampling_ref="s1/2026-01",
    actor="system",
    at="2026-01-01T00:00:00Z",
)
reviewing = transition_queue_item(
    item, status="in_review", actor="alice", at="2026-01-02T00:00:00Z", reason="started"
)
completed = transition_queue_item(
    reviewing,
    status="completed",
    actor="alice",
    at="2026-01-03T00:00:00Z",
    reason="done",
    conclusion="reject",
)
assert completed.status == "completed"
assert completed.conclusion == "reject"
assert [entry.status for entry in completed.transitions] == ["pending", "in_review", "completed"]

config = SamplingConfig(
    version="s1", ratio=0.2, minimum_sample=2, month_boundary_day=1
)
samples = [
    AgreementSample("ep-1", "approve", "approve", "m1", "p1"),
    AgreementSample("ep-2", "reject", "approve", "m1", "p1"),
]
report = monthly_agreement_report(config=config, month="2026-01", samples=samples)
assert report.status == "computed"
assert report.agreement == 0.5
assert report.disagreements == ("ep-2",)

missing = monthly_agreement_report(config=None, month="2026-01", samples=samples)
assert missing.status == "unavailable"
assert missing.as_dict()["agreement"] is None
small = monthly_agreement_report(
    config=config, month="2026-01", samples=samples[:1]
)
assert small.status == "insufficient"
assert small.agreement is None
```

Arbitration records and sampling reviews are additive. They do not rewrite audit events,
basis-event snapshots, annotation timelines, model outputs or gate decisions.

```python
from robot_data_studio.quality import evidence_unchanged

evidence = {"events": [{"event_id": "event-1", "summary": "contact"}], "timeline": {"stages": []}}
before = dict(evidence)
assert evidence_unchanged(evidence, before) is True
assert evidence["events"][0]["summary"] == "contact"
```
