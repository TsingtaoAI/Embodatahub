"""Runtime acceptance metrics require scoped, traceable source evidence."""

from __future__ import annotations

import json
from pathlib import Path

from robot_data_studio.audit import events
from robot_data_studio.governance.runtime_report import build_runtime_report


def _event_document(event_id: str = "event-1") -> dict[str, object]:
    event = events.new_event(
        event_id=event_id,
        dataset_id="project-1",
        scope="episode",
        code="action_jump",
        summary="Unexpected action jump",
        detail_target=events.DetailTarget(
            project_id="project-1",
            run_id="run-1",
            stage_id="sudden_change",
            episode_id="project-1/ep-0",
        ),
        evidence=(events.MeasurementEvidence(name="delta", value=1.0),),
        confidence=0.9,
        limitation="sampled frames only",
        producer=events.EventProducer(kind="deterministic", name="checks", version="1"),
        created_at="2026-12-27T00:00:00Z",
        episode_id="project-1/ep-0",
    )
    return events.event_to_document(event)


def _complete_evidence() -> dict[str, object]:
    event = _event_document()
    return {
        "evidence_kind": "runtime",
        "source_refs": ["runs/run-1/checks.json", "browser/report.json"],
        "episode_scope": ["project-1/ep-0"],
        "cost_entries": [{"episode_id": "project-1/ep-0", "cost": 0.2, "source": "measured"}],
        "checks_runs": [{"run_id": "run-1", "events": [event]}],
        "normalized_events": [event],
        "event_navigation": [
            {"event_id": "event-1", "click_count": 1, "target_match": True, "context_loaded": True}
        ],
        "legacy_events": [{"event_id": "legacy-1"}],
        "budget": {
            "status": "calibrated",
            "calibration_version": "cal-1",
            "observations": [{"predicted_cost": 100, "actual_cost": 110}],
        },
        "episode_provenance": [{"episode_id": "project-1/ep-0", "origin": "real"}],
        "exports": [{"artifact_ref": "exports/labels.json", "schema_valid": True}],
        "archive_entries": [
            {"episode_id": "project-1/ep-0", "status": "archived", "bundle_status": "complete"}
        ],
        "review_events": [{"actor_uuid": "reviewer-1", "actor_authenticated": True}],
        "signal_provenance": {"signal_count": 10, "with_provenance": 9},
        "human_model_samples": [
            *[{"human_conclusion": "pass", "model_conclusion": "pass"} for _ in range(17)],
            *[{"human_conclusion": "pass", "model_conclusion": "reject"} for _ in range(3)],
        ],
    }


def test_report_computes_scoped_metrics_and_deduplicates_v1_events() -> None:
    report = build_runtime_report("acceptance-1", _complete_evidence())
    metrics = report["metrics"]

    assert metrics["cost_accounting"]["status"] == "met"
    assert metrics["event_jumpability"]["numerator"] == 1
    assert metrics["event_jumpability"]["denominator"] == 1
    assert metrics["event_jumpability"]["status"] == "met"
    assert metrics["legacy_events"]["numerator"] == 1
    assert metrics["budget_error"]["status"] == "met"
    assert metrics["synthetic_contamination"]["status"] == "met"
    assert metrics["export_schema"]["status"] == "met"
    assert metrics["archive_completeness"]["status"] == "met"
    assert metrics["anonymous_review_ratio"]["value"] == 0
    assert metrics["signal_provenance_coverage"]["status"] == "met"
    assert metrics["model_human_agreement"]["status"] == "met"


def test_missing_runtime_evidence_is_unavailable_and_never_a_pass() -> None:
    report = build_runtime_report("acceptance-1", {})

    assert all(metric["status"] == "unavailable" for metric in report["metrics"].values())
    assert all(metric["value"] is None for metric in report["metrics"].values())


def test_missing_event_navigation_is_counted_as_a_failure() -> None:
    evidence = _complete_evidence()
    evidence["event_navigation"] = [
        {
            "event_id": "event-1",
            "click_count": 1,
            "target_match": False,
            "context_loaded": False,
            "failure_reason": "event has no frame or interval target",
        }
    ]

    metric = build_runtime_report("acceptance-1", evidence)["metrics"]["event_jumpability"]

    assert metric["status"] == "not_met"
    assert metric["numerator"] == 0
    assert metric["denominator"] == 1
    assert metric["failures"] == [
        {"event_id": "event-1", "reason": "event has no frame or interval target"}
    ]


def test_fixture_input_cannot_produce_acceptance_pass() -> None:
    evidence = _complete_evidence()
    evidence["evidence_kind"] = "constructed-fixture"

    report = build_runtime_report("acceptance-1", evidence)

    assert all(metric["status"] == "unavailable" for metric in report["metrics"].values())


def test_real_run_threshold_failures_are_reported_as_not_met() -> None:
    evidence = _complete_evidence()
    evidence["episode_provenance"] = [{"episode_id": "project-1/ep-0", "origin": "synthetic"}]
    evidence["budget"] = {
        "status": "calibrated",
        "calibration_version": "cal-1",
        "observations": [{"predicted_cost": 100, "actual_cost": 1000}],
    }

    report = build_runtime_report("acceptance-1", evidence)

    assert report["overall_status"] == "not_met"
    assert report["metrics"]["synthetic_contamination"]["status"] == "not_met"
    assert report["metrics"]["budget_error"]["status"] == "not_met"


def test_missing_source_references_cannot_produce_acceptance_pass() -> None:
    evidence = _complete_evidence()
    evidence["source_refs"] = []

    report = build_runtime_report("acceptance-1", evidence)

    assert all(metric["status"] == "unavailable" for metric in report["metrics"].values())


def test_checked_in_example_is_explicitly_unavailable() -> None:
    path = Path(__file__).resolve().parents[2] / "docs" / "ACCEPTANCE_RUNTIME_REPORT_EXAMPLE.json"
    report = json.loads(path.read_text(encoding="utf-8"))

    assert report["evidence_kind"] == "runtime"
    assert report["overall_status"] == "unavailable"
    assert all(
        metric["status"] in {"unavailable", "recorded"} for metric in report["metrics"].values()
    )
    assert all(
        metric["value"] is None
        for metric in report["metrics"].values()
        if metric["status"] == "unavailable"
    )
