"""Decision-gate adapters for cleaning results and automatic archive.

All eligibility decisions are delegated to the shared audit policy. Records
stay plain mappings so these adapters are testable without pydantic/FastAPI.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from robot_data_studio.audit import policy

__all__ = ["gate_cleaning_result", "filter_archive_indexes"]


def pending_review_item_ids(
    items: Iterable[Mapping[str, Any]], resolution_refs: Iterable[str] = ()
) -> tuple[str, ...]:
    """Return matched current-version item identities not cited by this decision."""
    cited = set(resolution_refs)
    return tuple(
        str(item["item_id"])
        for item in items
        if isinstance(item.get("item_id"), str) and item["item_id"] not in cited
    )


def gate_cleaning_result(
    result_record: Mapping[str, Any],
    episode_record: Mapping[str, Any],
    *,
    relevant_signals: Iterable[str],
) -> tuple[str, tuple[str, ...]]:
    """Return the effective status and denial reasons for one cleaning result.

    Only a requested ``passed`` status is subject to the real-data gate; any
    other decision is returned unchanged so review/excluded stay as requested.
    """
    status = result_record.get("status")
    if status != "passed":
        return status, ()
    decision = policy.check_passed_status(
        episode_record, relevant_signals=relevant_signals
    )
    if decision.allowed:
        return status, ()
    return "review", decision.reasons


def _index_of(record: Mapping[str, Any]) -> int | None:
    index = record.get("episode_index")
    if isinstance(index, bool) or not isinstance(index, int):
        return None
    return index


def filter_archive_indexes(
    indexes: Iterable[int],
    result_records: Iterable[Mapping[str, Any]],
    episode_records: Iterable[Mapping[str, Any]],
    *,
    relevant_signals: Iterable[str],
) -> tuple[list[int], dict[int, tuple[str, ...]]]:
    """Keep only passed results whose episodes pass the automatic archive gate."""
    results: dict[int, Mapping[str, Any]] = {}
    for record in result_records:
        index = _index_of(record)
        if index is not None:
            results[index] = record

    episodes: dict[int, Mapping[str, Any]] = {}
    for record in episode_records:
        index = _index_of(record)
        if index is not None:
            episodes[index] = record

    allowed: list[int] = []
    denied: dict[int, tuple[str, ...]] = {}
    seen: set[int] = set()
    for index in indexes:
        if index in seen:
            continue
        seen.add(index)
        result = results.get(index)
        if result is None or result.get("status") != "passed":
            denied[index] = ("result status is not passed",)
            continue
        episode = episodes.get(index)
        if episode is None:
            denied[index] = ("episode provenance is missing",)
            continue
        decision = policy.check_automatic_archive(
            episode, relevant_signals=relevant_signals
        )
        if not decision.allowed:
            denied[index] = decision.reasons
            continue
        allowed.append(index)
    return allowed, denied
