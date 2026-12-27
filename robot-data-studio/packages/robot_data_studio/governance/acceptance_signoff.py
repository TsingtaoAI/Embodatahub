"""P0/P1 requirement inventory, batch records and fail-closed sign-off gate."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from .decision_register import pending_decision_blockers

SOURCE_REPORT = "local/P0_P1_最终确认报告.md (v3.2), §§2.1–2.4"

_BATCH_ITEMS: dict[str, dict[str, list[str]]] = {
    "batch-1": {
        "docx-p0": [
            "F1.3",
            "F2.1",
            "F2.2",
            "F2.3",
            "F2.4",
            "F2.5",
            "F2.6",
            "F3.6",
            "F5.1",
            "F5.4",
        ],
        "docx-p1": ["F2.7", "F4.4"],
        "pdf-p0": ["R2.1", "R2.2", "R2.3"],
    },
    "batch-2": {
        "docx-p0": ["F8.1", "F9.1", "F9.2", "F9.3", "F10.1", "F10.3"],
        "docx-p1": ["F10.2"],
        "pdf-p0": ["R1.2", "R1.3", "R6.2", "R6.3"],
    },
    "batch-3": {
        "docx-p1": ["F9.4"],
        "pdf-p0": ["R6.1"],
        "pdf-p1": ["R3.2", "R3.4"],
    },
    "batch-4": {
        "docx-p0": [
            "F3.1",
            "F3.2",
            "F3.3",
            "F3.5",
            "F4.1",
            "F4.3",
            "F4.5",
            "F6.1",
            "F6.2",
            "F6.4",
        ],
        "docx-p1": [
            "F1.4",
            "F1.5",
            "F3.4",
            "F3.7",
            "F4.2",
            "F5.2",
            "F5.3",
            "F6.3",
            "F6.5",
            "F7.1",
            "F7.2",
            "F7.3",
            "F8.3",
        ],
        "pdf-p1": ["R3.1", "R3.3", "R4.2", "R4.3"],
    },
    "batch-5": {
        "docx-p0": ["F8.2"],
        "docx-p1": ["F1.2", "F1.6"],
        "pdf-p0": ["R1.1", "R1.4"],
        "pdf-p1": ["R2.4", "R4.1"],
    },
}
_BATCH_NAMES = {
    "batch-1": "P0 events, detection semantics and review",
    "batch-2": "Main-site integration",
    "batch-3": "MotionCore production and mc.* signals",
    "batch-4": "P1 annotation, batch and model pipeline",
    "batch-5": "Acceptance evidence and sign-off",
}
_BATCH_TASKS: dict[str, tuple[str, ...]] = {
    "batch-1": (
        "1.1",
        "1.2",
        "1.3",
        "2.1",
        "2.2",
        "2.3",
        "2.4",
        "2.5",
        "3.1",
        "3.2",
        "3.3",
        "3.4",
        "3.5",
        "10.1",
        "10.2",
    ),
    "batch-2": ("8.1", "8.2", "8.3", "8.4", "9.1", "9.2", "9.3", "9.4", "9.5", "9.6"),
    "batch-3": ("5.1", "5.2", "5.3", "5.4", "5.5", "5.6", "5.7", "10.3"),
    "batch-4": (
        "4.1",
        "4.2",
        "4.3",
        "4.4",
        "6.1",
        "6.2",
        "6.3",
        "6.4",
        "7.1",
        "7.2",
        "7.3",
        "7.4",
        "7.5",
        "7.6",
        "10.3",
        "10.4",
    ),
    "batch-5": (
        "11.1",
        "11.2",
        "11.3",
        "11.4",
        "11.5",
        "11.6",
        "11.7",
        "11.8",
        "11.9",
        "12.1",
        "12.2",
        "12.3",
        "12.4",
    ),
}
_SKIPPED_TASKS: tuple[dict[str, str], ...] = (
    {
        "task_id": "11.7",
        "reason": "Skipped by user instruction; not counted as completed, listed in the 12.4 delivery review.",
        "status": "skipped",
    },
)
_PARTIAL = frozenset(
    {
        "F2.1",
        "F2.2",
        "F2.3",
        "F3.1",
        "F3.2",
        "F3.3",
        "F3.6",
        "F5.1",
        "F1.5",
        "F3.4",
        "F3.7",
        "F4.2",
        "F4.4",
        "F7.1",
        "F7.2",
        "F7.3",
        "F8.3",
        "F10.2",
        "R1.1",
        "R1.3",
        "R2.4",
        "R3.2",
        "R3.3",
        "R4.1",
        "R4.2",
        "R4.3",
    }
)
_NOT_IMPLEMENTED = frozenset({"R6.1", "R3.1", "R3.4"})
_P0 = frozenset(
    {
        "F1.3",
        "F2.1",
        "F2.2",
        "F2.3",
        "F2.4",
        "F2.5",
        "F2.6",
        "F3.1",
        "F3.2",
        "F3.3",
        "F3.5",
        "F3.6",
        "F4.1",
        "F4.3",
        "F4.5",
        "F5.1",
        "F5.4",
        "F6.1",
        "F6.2",
        "F6.4",
        "F8.1",
        "F8.2",
        "F9.1",
        "F9.2",
        "F9.3",
        "F10.1",
        "F10.3",
        "R1.1",
        "R1.2",
        "R1.3",
        "R1.4",
        "R2.1",
        "R2.2",
        "R2.3",
        "R6.1",
        "R6.2",
        "R6.3",
    }
)


def _inventory_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for batch_id, sources in _BATCH_ITEMS.items():
        for source_group, item_ids in sources.items():
            source_document = "docx" if source_group.startswith("docx") else "pdf"
            for item_id in item_ids:
                rows.append(
                    {
                        "item_id": item_id,
                        "source_document": source_document,
                        "priority": "P0" if item_id in _P0 else "P1",
                        "batch_id": batch_id,
                        "reported_code_status": (
                            "not_implemented"
                            if item_id in _NOT_IMPLEMENTED
                            else "partial"
                            if item_id in _PARTIAL
                            else "implemented"
                        ),
                        "reported_code_source_refs": [SOURCE_REPORT],
                        "code_verification_status": "unverified",
                        "acceptance_status": "unavailable" if item_id == "R6.1" else "unverified",
                        "acceptance_evidence_refs": [],
                    }
                )
    return rows


def _expected_skipped_tasks() -> list[dict[str, str]]:
    return [dict(task) for task in _SKIPPED_TASKS]


def _skipped_tasks_for_batch(batch_id: str) -> list[dict[str, str]]:
    batch_tasks = set(_BATCH_TASKS[batch_id])
    return [dict(task) for task in _SKIPPED_TASKS if task["task_id"] in batch_tasks]


def build_acceptance_manifest() -> dict[str, Any]:
    """Create the 64-item P0/P1 baseline with other scopes listed separately."""
    items = _inventory_rows()
    if len(items) != 64 or len({item["item_id"] for item in items}) != 64:
        raise ValueError("P0/P1 inventory is not exactly 64 unique items")
    if {item["item_id"] for item in items if item["priority"] == "P0"} != set(_P0):
        raise ValueError("P0/P1 inventory priority mapping does not match the source report")
    return {
        "manifest_version": "1",
        "source_report": SOURCE_REPORT,
        "required_item_count": 64,
        "items": items,
        "skipped_tasks": _expected_skipped_tasks(),
        "separate_tracking": {
            "baseline": [
                {"item_id": "F1.1", "source_document": "docx", "status": "outside_p0_p1_scope"}
            ],
            "p2": [
                {"item_id": item_id, "source_document": source}
                for source, item_ids in (
                    ("docx", ["F3.8"]),
                    ("pdf", ["R4.4", "R5.1", "R5.2", "R5.3", "R5.4", "R6.4"]),
                )
                for item_id in item_ids
            ],
            "unnumbered": [
                {"label": "紧耦合协同", "priority": "P2"},
                {"label": "客户交付包集成", "priority": "P2"},
            ],
        },
        "inventory_note": (
            "reported_code_status is the v3.2 static-review snapshot; current code verification "
            "and formal acceptance are separate and start unverified."
        ),
    }


def build_batch_records(manifest: Mapping[str, Any]) -> list[dict[str, Any]]:
    items = manifest.get("items")
    if not isinstance(items, list):
        raise ValueError("acceptance manifest items must be an array")
    records = []
    for batch_id, batch_name in _BATCH_NAMES.items():
        batch_items = [
            dict(item)
            for item in items
            if isinstance(item, Mapping) and item.get("batch_id") == batch_id
        ]
        skipped_tasks = _skipped_tasks_for_batch(batch_id)
        blockers = [
            {"item_id": item["item_id"], "reason": item["acceptance_status"]}
            for item in batch_items
            if item["acceptance_status"] != "accepted"
        ]
        blockers.extend(
            {"item_id": f"task:{task['task_id']}", "reason": "task_skipped"}
            for task in skipped_tasks
        )
        records.append(
            {
                "batch_id": batch_id,
                "batch_name": batch_name,
                "tasks": list(_BATCH_TASKS[batch_id]),
                "skipped_tasks": skipped_tasks,
                "result": "unverified",
                "item_ids": [item["item_id"] for item in batch_items],
                "items": batch_items,
                "evidence": [],
                "blockers": blockers,
            }
        )
    return records


def _batch_result(batch: Mapping[str, Any]) -> str:
    result = batch.get("result")
    return result if isinstance(result, str) and result.strip() else "unverified"


def _confirmation_valid(confirmation: Mapping[str, Any] | None) -> bool:
    if confirmation is None or confirmation.get("status") != "confirmed":
        return False
    required = (
        "contract_version",
        "base_url",
        "authentication",
        "state_semantics",
        "artifact_delivery",
        "confirmed_by",
        "confirmed_at",
        "evidence_reference",
    )
    return all(
        isinstance(confirmation.get(field), str) and confirmation[field].strip()
        for field in required
    )


def evaluate_signoff(
    manifest: Mapping[str, Any],
    batch_records: Sequence[Mapping[str, Any]],
    decision_register: object,
    motioncore_confirmation: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Approve only if all 64 items and five batches are verified and decisions closed."""
    items_raw = manifest.get("items")
    if not isinstance(items_raw, list):
        raise ValueError("acceptance manifest items must be an array")
    items: dict[str, Mapping[str, Any]] = {}
    for item in items_raw:
        if not isinstance(item, Mapping) or not isinstance(item.get("item_id"), str):
            raise ValueError("sign-off inventory contains an invalid item")
        item_id = item["item_id"]
        if item_id in items:
            raise ValueError(f"sign-off inventory repeats {item_id}")
        items[item_id] = item
    expected_inventory = {item["item_id"]: item for item in _inventory_rows()}
    expected_ids = set(expected_inventory)
    if len(items) != 64 or set(items) != expected_ids:
        raise ValueError("sign-off requires the complete 64-item P0/P1 inventory")
    for item_id, expected in expected_inventory.items():
        actual = items[item_id]
        if any(
            actual.get(field) != expected[field]
            for field in ("source_document", "priority", "batch_id")
        ):
            raise ValueError(f"sign-off inventory mapping is invalid for {item_id}")

    batch_by_id: dict[str, Mapping[str, Any]] = {}
    if len(batch_records) != len(_BATCH_NAMES):
        raise ValueError("sign-off requires acceptance records for Batch 1 through Batch 5")
    for batch in batch_records:
        batch_id = batch.get("batch_id")
        if not isinstance(batch_id, str) or batch_id in batch_by_id:
            raise ValueError("batch records contain an invalid or duplicate batch_id")
        batch_by_id[batch_id] = batch
    if set(batch_by_id) != set(_BATCH_NAMES):
        raise ValueError("sign-off requires acceptance records for Batch 1 through Batch 5")
    skipped_tasks = _expected_skipped_tasks()
    if manifest.get("skipped_tasks") != skipped_tasks:
        raise ValueError("sign-off manifest skipped tasks do not match the registered skipped tasks")

    blockers: list[dict[str, str]] = []
    for item_id, item in items.items():
        if item.get("code_verification_status") != "verified":
            blockers.append({"item_id": item_id, "reason": "code_unverified"})
        if item.get("acceptance_status") != "accepted":
            blockers.append({"item_id": item_id, "reason": str(item.get("acceptance_status"))})
        if not item.get("acceptance_evidence_refs"):
            blockers.append({"item_id": item_id, "reason": "acceptance_evidence_missing"})
    expected_by_batch: dict[str, set[str]] = {batch_id: set() for batch_id in _BATCH_NAMES}
    for item in items.values():
        expected_by_batch[item["batch_id"]].add(item["item_id"])
    for batch_id, batch in batch_by_id.items():
        expected_ids_for_batch = expected_by_batch[batch_id]
        declared_ids = batch.get("item_ids")
        batch_items = batch.get("items")
        if batch.get("batch_name") != _BATCH_NAMES[batch_id]:
            blockers.append({"item_id": batch_id, "reason": "batch_name_mismatch"})
        declared_tasks = batch.get("tasks")
        if not isinstance(declared_tasks, list) or not all(
            isinstance(task, str) and task.strip() for task in declared_tasks
        ):
            blockers.append({"item_id": batch_id, "reason": "batch_tasks_missing"})
        elif len(declared_tasks) != len(set(declared_tasks)) or set(declared_tasks) != set(
            _BATCH_TASKS[batch_id]
        ):
            blockers.append({"item_id": batch_id, "reason": "batch_tasks_mismatch"})
        if batch.get("skipped_tasks") != _skipped_tasks_for_batch(batch_id):
            blockers.append({"item_id": batch_id, "reason": "batch_skipped_tasks_mismatch"})
        evidence = batch.get("evidence")
        if not isinstance(evidence, list) or any(
            not isinstance(reference, str) or not reference.strip() for reference in evidence
        ):
            blockers.append({"item_id": batch_id, "reason": "batch_evidence_invalid"})
        result = batch.get("result")
        if not isinstance(result, str) or not result.strip():
            blockers.append({"item_id": batch_id, "reason": "batch_result_missing"})
        elif result != "accepted":
            blockers.append({"item_id": batch_id, "reason": result})
        elif isinstance(evidence, list) and not evidence:
            blockers.append({"item_id": batch_id, "reason": "batch_evidence_missing"})
        if (
            not isinstance(declared_ids, list)
            or not all(isinstance(item_id, str) for item_id in declared_ids)
            or set(declared_ids) != expected_ids_for_batch
        ):
            blockers.append({"item_id": batch_id, "reason": "batch_item_inventory_mismatch"})
        if not isinstance(batch_items, list):
            blockers.append({"item_id": batch_id, "reason": "batch_item_statuses_missing"})
        elif {
            item.get("item_id")
            for item in batch_items
            if isinstance(item, Mapping) and isinstance(item.get("item_id"), str)
        } != expected_ids_for_batch:
            blockers.append({"item_id": batch_id, "reason": "batch_item_statuses_incomplete"})
        if result == "accepted" and isinstance(batch_items, list):
            for item in batch_items:
                if not isinstance(item, Mapping):
                    continue
                if (
                    item.get("code_verification_status") != "verified"
                    or item.get("acceptance_status") != "accepted"
                    or not item.get("acceptance_evidence_refs")
                ):
                    blockers.append(
                        {"item_id": str(item.get("item_id")), "reason": "batch_item_not_accepted"}
                    )

    pending_decisions = pending_decision_blockers(decision_register)
    blockers.extend(
        {"item_id": item_id, "reason": "decision_pending"} for item_id in pending_decisions
    )
    motioncore_valid = _confirmation_valid(motioncore_confirmation)
    if not motioncore_valid:
        blockers.append(
            {"item_id": "R6.1", "reason": "motioncore_written_confirmation_unavailable"}
        )
    if items["R6.1"].get("acceptance_status") == "accepted" and not motioncore_valid:
        blockers.append({"item_id": "R6.1", "reason": "motioncore_production_must_not_pass"})
    blockers.extend(
        {"item_id": f"task:{task['task_id']}", "reason": "task_skipped"}
        for task in skipped_tasks
    )

    effective_batch_statuses = {
        batch_id: (
            "unavailable" if batch_id == "batch-3" and not motioncore_valid else _batch_result(batch)
        )
        for batch_id, batch in sorted(batch_by_id.items())
    }
    accepted_item_count = sum(
        1
        for item_id, item in items.items()
        if item.get("acceptance_status") == "accepted" and (item_id != "R6.1" or motioncore_valid)
    )
    return {
        "signoff_status": "blocked" if blockers else "approved",
        "required_item_count": 64,
        "accepted_item_count": accepted_item_count,
        "batch_statuses": effective_batch_statuses,
        "skipped_tasks": skipped_tasks,
        "pending_decisions": pending_decisions,
        "motioncore_confirmation_status": "confirmed" if motioncore_valid else "unavailable",
        "blockers": blockers,
        "checked_at": datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
    }
