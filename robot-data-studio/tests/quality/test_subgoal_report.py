from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest
from robot_data_studio.quality.subgoal_report import (
    SubgoalReportError,
    aggregate_subgoal_quality,
)


def _producer() -> dict[str, Any]:
    return {
        "name": "deterministic-subgoal",
        "kind": "deterministic",
        "inputs": ["observation.state"],
        "output": "subgoal",
        "confidence_semantics": "anchor strength",
        "provenance": {
            "source": "tests",
            "model": None,
            "model_version": None,
            "prompt_version": None,
            "taxonomy_version": "label-timeline-v1",
        },
    }


def _evidence(
    start_frame: int,
    end_frame: int,
    *,
    artifact_ref: str = "artifacts/label-timeline/thumb.png",
) -> dict[str, Any]:
    return {
        "frame": start_frame,
        "start_frame": start_frame,
        "end_frame": end_frame,
        "start_seconds": start_frame * 0.1,
        "end_seconds": end_frame * 0.1,
        "artifact_ref": artifact_ref,
        "resolved": True,
        "unresolved_references": [],
    }


def _subgoal(
    name: str,
    status: str,
    *,
    confidence: float | None,
    limitation: str,
    evidence: dict[str, Any],
    **extra: Any,
) -> dict[str, Any]:
    return {
        "confidence": confidence,
        "limitation": limitation,
        "producer": _producer(),
        "evidence": evidence,
        "name": name,
        "status": status,
        "start_frame": evidence["start_frame"],
        "end_frame": evidence["end_frame"],
        "start_seconds": evidence["start_seconds"],
        "end_seconds": evidence["end_seconds"],
        **extra,
    }


def _timeline() -> dict[str, Any]:
    outcome_evidence = _evidence(0, 20)
    return {
        "view": "v1",
        "episode_id": "proj/ep-0",
        "label_version": "a" * 64,
        "artifact_ref": "artifacts/label-timeline/label.json",
        "producer_identity": "deterministic-v1",
        "canonical_inputs": ["dataset://proj/ep-0/frames"],
        "stages": [],
        "subgoals": [
            _subgoal(
                "reach",
                "achieved",
                confidence=0.9,
                limitation="supported by gripper anchor",
                evidence=_evidence(0, 4, artifact_ref="artifacts/subgoals/reach.png"),
                audit_event_ids=["audit-reach"],
            ),
            _subgoal(
                "grasp",
                "partial",
                confidence=0.6,
                limitation="gripper evidence is partially occluded",
                evidence=_evidence(4, 8, artifact_ref="artifacts/subgoals/grasp.png"),
            ),
            _subgoal(
                "place",
                "failed",
                confidence=None,
                limitation="object missed the placement location",
                evidence=_evidence(8, 12, artifact_ref="artifacts/subgoals/place.png"),
            ),
        ],
        "mistakes": [],
        "outcome": {
            "confidence": 0.9,
            "limitation": "construct fixture outcome",
            "producer": _producer(),
            "evidence": outcome_evidence,
            "status": "success",
            "progress": 1.0,
        },
        "execution_score": {
            "value": 0.95,
            "producer_name": "episode-score",
            "limitation": "",
        },
        "linked_event_ids": [],
        "instruction_verifications": [],
    }


def test_report_aggregates_evaluated_subgoals_and_preserves_evidence() -> None:
    timeline = _timeline()
    results = [
        {
            "name": "reach",
            "execution_quality": 0.9,
            "completion": 1.0,
            "audit_event_ids": ["audit-reach-quality"],
        },
        {
            "name": "place",
            "execution_quality": 0.4,
            "completion": 0.0,
            "audit_event_ids": ["audit-place-quality"],
            "limitation": "placement frame was partially visible",
        },
    ]

    report = aggregate_subgoal_quality(timeline, results)

    assert report.episode_id == "proj/ep-0"
    assert report.total_subgoals == 3
    assert report.evaluated_subgoals == 2
    assert report.unevaluated_subgoals == ["grasp"]
    assert report.aggregate_coverage == pytest.approx(1.0)
    assert report.aggregate_validation_rate == pytest.approx(1.0)
    assert report.aggregate_confidence == pytest.approx(0.75)
    assert report.completion_status_counts == {
        "achieved": 1,
        "failed": 1,
        "partial": 1,
    }
    assert report.aggregate_execution_quality == pytest.approx(0.65)
    assert report.aggregate_execution_quality_limitation is None
    assert report.aggregate_completion == pytest.approx(0.5)
    assert report.aggregate_completion_limitation is None

    entries = {entry.name: entry for entry in report.subgoals}
    assert [entry.name for entry in report.subgoals] == ["reach", "grasp", "place"]

    reach = entries["reach"]
    assert reach.completion_status == "achieved"
    assert reach.evaluated is True
    assert reach.execution_quality_status == "available"
    assert reach.coverage == 1.0
    assert reach.validation_status == "valid"
    assert reach.execution_quality == pytest.approx(0.9)
    assert reach.completion == pytest.approx(1.0)
    assert reach.evidence == timeline["subgoals"][0]["evidence"]
    assert reach.confidence == 0.9
    assert reach.limitation == "supported by gripper anchor"
    assert reach.producer == _producer()
    assert reach.audit_event_ids == ["audit-reach", "audit-reach-quality"]
    assert reach.reason is None

    place = entries["place"]
    assert place.execution_quality == pytest.approx(0.4)
    assert place.evidence == timeline["subgoals"][2]["evidence"]
    assert place.confidence is None
    assert place.limitation == "object missed the placement location"
    assert place.evaluation_limitation == "placement frame was partially visible"
    assert place.audit_event_ids == ["audit-place-quality"]

    grasp = entries["grasp"]
    assert grasp.completion_status == "partial"
    assert grasp.evaluated is False
    assert grasp.execution_quality_status == "not_evaluated"
    assert grasp.coverage == 1.0
    assert grasp.validation_status == "valid"
    assert grasp.execution_quality is None
    assert grasp.completion is None
    assert grasp.evidence == timeline["subgoals"][1]["evidence"]
    assert grasp.confidence == 0.6
    assert grasp.limitation == "gripper evidence is partially occluded"
    assert grasp.reason == "no subgoal result was provided"
    assert grasp.audit_event_ids == []


def test_missing_subgoal_results_remain_unevaluated_not_filled_by_episode() -> None:
    timeline = _timeline()
    timeline["outcome"]["status"] = "success"
    timeline["outcome"]["progress"] = 1.0
    timeline["execution_score"] = {
        "value": 0.99,
        "producer_name": "episode-score",
        "limitation": "",
    }

    report = aggregate_subgoal_quality(timeline, [])

    assert report.evaluated_subgoals == 0
    assert report.unevaluated_subgoals == ["reach", "grasp", "place"]
    assert report.aggregate_execution_quality is None
    assert "no subgoal execution-quality results" in (
        report.aggregate_execution_quality_limitation or ""
    )
    assert report.aggregate_completion is None
    assert "no numeric subgoal completion values" in (
        report.aggregate_completion_limitation or ""
    )
    assert all(entry.evaluated is False for entry in report.subgoals)
    assert all(entry.execution_quality is None for entry in report.subgoals)
    assert all(entry.completion is None for entry in report.subgoals)
    assert all(entry.evidence is not None for entry in report.subgoals)


def test_expected_subgoals_without_annotations_or_results_stay_explicit() -> None:
    report = aggregate_subgoal_quality(
        _timeline(),
        [{"name": "wipe", "execution_quality": 0.5, "completion": 0.25}],
        expected_subgoals=["wipe", "inspect"],
    )

    entries = {entry.name: entry for entry in report.subgoals}
    assert report.total_subgoals == 5
    assert report.evaluated_subgoals == 1
    assert report.unevaluated_subgoals == ["reach", "grasp", "place", "inspect"]
    assert report.aggregate_execution_quality == pytest.approx(0.5)
    assert report.aggregate_completion == pytest.approx(0.25)
    assert report.aggregate_coverage == pytest.approx(0.6)
    assert report.aggregate_validation_rate == pytest.approx(0.6)

    wipe = entries["wipe"]
    assert wipe.completion_status == "not_evaluated"
    assert wipe.evaluated is True
    assert wipe.evidence is None
    assert wipe.confidence is None
    assert wipe.limitation == ""
    assert wipe.reason is not None
    assert "annotation is missing" in wipe.reason
    assert wipe.coverage == 0.0
    assert wipe.validation_status == "unavailable"


def test_coverage_reports_one_missing_stored_subgoal() -> None:
    report = aggregate_subgoal_quality(
        _timeline(), [], expected_subgoals=["reach", "grasp", "place", "inspect"]
    )

    entries = {entry.name: entry for entry in report.subgoals}
    assert report.aggregate_coverage == pytest.approx(0.75)
    assert report.aggregate_validation_rate == pytest.approx(0.75)
    assert entries["inspect"].coverage == 0.0
    assert entries["inspect"].validation_status == "unavailable"
    inspect = entries["inspect"]
    assert inspect.completion_status == "not_evaluated"
    assert inspect.evaluated is False
    assert inspect.evidence is None
    assert inspect.confidence is None
    assert inspect.limitation == ""
    assert inspect.reason == "subgoal annotation and result are missing"


def test_validation_rate_uses_resolved_evidence_and_producer_provenance() -> None:
    timeline = _timeline()
    timeline["subgoals"][0]["evidence"]["resolved"] = False
    timeline["subgoals"][0]["evidence"]["unresolved_references"] = [
        "missing frame artifact"
    ]

    report = aggregate_subgoal_quality(timeline, [])

    assert report.aggregate_coverage == 1.0
    assert report.aggregate_validation_rate == pytest.approx(2 / 3)
    assert report.aggregate_confidence == pytest.approx(0.6)
    assert report.subgoals[0].validation_status == "incomplete"


def test_report_rejects_unknown_duplicate_or_invalid_inputs() -> None:
    timeline = _timeline()

    with pytest.raises(SubgoalReportError, match="invalid"):
        aggregate_subgoal_quality(
            timeline, [{"name": "reach", "execution_quality": 1.2}]
        )
    with pytest.raises(SubgoalReportError, match="invalid"):
        aggregate_subgoal_quality(
            timeline, [{"name": "reach", "execution_quality": float("nan")}]
        )
    with pytest.raises(SubgoalReportError, match="undeclared subgoals"):
        aggregate_subgoal_quality(
            timeline, [{"name": "ghost", "execution_quality": 0.5}]
        )
    with pytest.raises(SubgoalReportError, match="duplicate subgoal result"):
        aggregate_subgoal_quality(
            timeline,
            [
                {"name": "reach", "execution_quality": 0.5},
                {"name": "reach", "execution_quality": 0.6},
            ],
        )
    with pytest.raises(SubgoalReportError, match="duplicate expected subgoal"):
        aggregate_subgoal_quality(timeline, [], expected_subgoals=["wipe", "wipe"])

    invalid_timeline = deepcopy(timeline)
    del invalid_timeline["outcome"]
    with pytest.raises(SubgoalReportError, match="not a valid LabelTimeline v1"):
        aggregate_subgoal_quality(invalid_timeline, [])

    duplicate_subgoals = deepcopy(timeline)
    duplicate_subgoals["subgoals"].append(deepcopy(duplicate_subgoals["subgoals"][0]))
    duplicate_subgoals["subgoals"][-1]["start_frame"] = 12
    duplicate_subgoals["subgoals"][-1]["end_frame"] = 14
    duplicate_subgoals["subgoals"][-1]["start_seconds"] = 1.2
    duplicate_subgoals["subgoals"][-1]["end_seconds"] = 1.4
    duplicate_subgoals["subgoals"][-1]["evidence"] = _evidence(12, 14)
    with pytest.raises(SubgoalReportError, match="duplicate name"):
        aggregate_subgoal_quality(duplicate_subgoals, [])
