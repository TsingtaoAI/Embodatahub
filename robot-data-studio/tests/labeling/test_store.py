from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest
from robot_data_studio.labeling.declarations import ProducerRegistry
from robot_data_studio.labeling.store import TimelinePackageError, TimelinePackageStore


def _timeline() -> dict[str, Any]:
    return {
        "view": "v1",
        "episode_id": "proj/ep-1",
        "label_version": "0" * 64,
        "artifact_ref": "artifacts/label-timeline/placeholder.json",
        "producer_identity": "vlm-producer",
        "canonical_inputs": ["dataset://proj/ep-1/frames"],
        "stages": [],
        "subgoals": [],
        "mistakes": [],
        "outcome": {"status": "indeterminate", "progress": 0.0},
        "execution_score": {"value": None, "producer_name": None, "limitation": "not produced"},
        "linked_event_ids": [],
        "instruction_verifications": [],
    }


def _declaration(prompt_version: str = "p1") -> dict[str, Any]:
    return {
        "name": "vlm-producer",
        "kind": "model",
        "inputs": ["frame"],
        "output": "stage",
        "confidence_semantics": "model confidence",
        "provenance": {
            "source": "tests",
            "model": "vlm-test",
            "model_version": "v1",
            "prompt_version": prompt_version,
            "taxonomy_version": "label-timeline-v1",
        },
    }


def _versions(prompt_version: str) -> dict[str, str]:
    return {
        "kind": "model",
        "model": "vlm-test",
        "model_version": "v1",
        "prompt_version": prompt_version,
        "taxonomy_version": "label-timeline-v1",
    }


def test_prompt_version_changes_package_identity(tmp_path: Any) -> None:
    store = TimelinePackageStore(tmp_path)
    first = store.publish(
        _timeline(),
        producer_identity="vlm-producer",
        producer_versions=_versions("p1"),
        canonical_inputs=("dataset://proj/ep-1/frames",),
    )
    second = store.publish(
        _timeline(),
        producer_identity="vlm-producer",
        producer_versions=_versions("p2"),
        canonical_inputs=("dataset://proj/ep-1/frames",),
    )
    assert first.reference != second.reference
    assert first.label_version != second.label_version
    assert store.resolve(first.reference)["producer_versions"]["prompt_version"] == "p1"
    assert store.resolve(second.reference)["producer_versions"]["prompt_version"] == "p2"


def test_altered_bytes_fail_closed(tmp_path: Any) -> None:
    store = TimelinePackageStore(tmp_path)
    result = store.publish(
        _timeline(),
        producer_identity="vlm-producer",
        producer_versions=_versions("p1"),
        canonical_inputs=("dataset://proj/ep-1/frames",),
    )
    target = tmp_path / result.reference
    target.write_text("{}", encoding="utf-8")
    with pytest.raises(TimelinePackageError, match="inconsistent version|digest check"):
        store.resolve(result.reference)


def test_replay_uses_recorded_version_without_overwriting(tmp_path: Any) -> None:
    store = TimelinePackageStore(tmp_path)
    registry = ProducerRegistry()
    registry.register(_declaration("p1"))
    registry.register(_declaration("p2"))

    first = store.publish(
        _timeline(),
        producer_identity="vlm-producer",
        producer_versions=_versions("p1"),
        canonical_inputs=("dataset://proj/ep-1/frames",),
    )
    replay_plan = registry.plan_replay(store.resolve(first.reference))
    assert replay_plan.available
    assert replay_plan.version == "vlm-test/v1/p1/label-timeline-v1"

    changed = deepcopy(_timeline())
    second = store.publish(
        changed,
        producer_identity="vlm-producer",
        producer_versions=_versions("p2"),
        canonical_inputs=("dataset://proj/ep-1/frames",),
    )
    assert store.current_ref("proj/ep-1") == second.reference
    assert store.resolve(first.reference)["label_version"] == first.label_version
    assert first.reference in store.history("proj/ep-1")
    assert second.reference in store.history("proj/ep-1")

    earlier = store.resolve(first.reference)
    assert registry.plan_replay(earlier).version == replay_plan.version
    assert store.current_ref("proj/ep-1") != first.reference


def test_unavailable_producer_is_reported(tmp_path: Any) -> None:
    store = TimelinePackageStore(tmp_path)
    registry = ProducerRegistry()
    result = store.publish(
        _timeline(),
        producer_identity="vlm-producer",
        producer_versions=_versions("p1"),
        canonical_inputs=("dataset://proj/ep-1/frames",),
    )
    plan = registry.plan_replay(store.resolve(result.reference))
    assert not plan.available
    assert "unavailable" in (plan.unavailable_reason or "")
