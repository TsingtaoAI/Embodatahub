"""Profile-specific calibration from completed formal runs."""

from __future__ import annotations

from robot_data_studio.governance.budget_calibration import (
    calibrate_acceptance_records,
    calibrate_budget,
)


def _run(run_id: str, dataset: str = "dataset-a") -> dict[str, object]:
    return {
        "run_id": run_id,
        "status": "completed",
        "model_profile": "model-v1",
        "dataset_profile": dataset,
        "estimated_cost": 10.0,
        "actual_cost": 12.0,
        "estimated_duration_seconds": 100.0,
        "actual_duration_seconds": 120.0,
    }


def test_calibration_uses_completed_observations_by_model_and_dataset_profile() -> None:
    runs = [_run("run-1"), _run("run-2"), _run("run-3", "dataset-b")]
    result = calibrate_budget(runs)

    assert result["status"] == "calibrated"
    assert result["calibration_version"].startswith("budget-calibration-v1-")
    assert result["profile_count"] == 2
    first = result["profiles"][0]
    assert first["model_profile"] == "model-v1"
    assert first["dataset_profile"] == "dataset-a"
    assert first["sample_count"] == 2
    assert first["cost"]["multiplier"] == 1.2
    assert first["duration"]["multiplier"] == 1.2
    assert first["cost"]["error_margin"] == 0
    assert result["error_margin"] == 0
    assert len(result["observations"]) == 3


def test_uncalibrated_when_there_are_no_eligible_completed_observations() -> None:
    result = calibrate_budget([_run("running", dataset="dataset-a") | {"status": "running"}])

    assert result["status"] == "uncalibrated"
    assert result["calibration_version"] is None
    assert result["profiles"] == []
    assert result["reason"]


def test_incomplete_observations_are_excluded_and_recorded() -> None:
    invalid = _run("run-invalid")
    invalid["actual_cost"] = 0
    result = calibrate_budget([_run("run-valid"), invalid])

    assert result["status"] == "calibrated"
    assert len(result["observations_used"]) == 1
    assert result["excluded"] == [
        {
            "run_id": "run-invalid",
            "reason": "invalid observations: actual_cost",
        }
    ]


def test_calibration_reads_only_formal_run_record_envelopes() -> None:
    records = [
        {"record_type": "formal-run", "version": 3, "payload": _run("run-3")},
        {"record_type": "runtime-report", "version": 1, "payload": _run("ignored")},
    ]

    result = calibrate_acceptance_records(records)

    assert result["status"] == "calibrated"
    assert result["source_refs"] == ["formal-run/v3"]
    assert result["observations_used"][0]["run_id"] == "run-3"


def test_project_scoped_calibration_filters_formal_runs_and_sets_project_id() -> None:
    records = [
        {
            "record_type": "formal-run",
            "version": 1,
            "payload": {**_run("run-a"), "project_id": "project-a"},
        },
        {
            "record_type": "formal-run",
            "version": 2,
            "payload": {**_run("run-b"), "project_id": "project-b"},
        },
    ]

    result = calibrate_acceptance_records(records, project_id="project-a")

    assert result["status"] == "calibrated"
    assert result["project_id"] == "project-a"
    assert result["source_refs"] == ["formal-run/v1"]
    assert [item["run_id"] for item in result["observations_used"]] == ["run-a"]


def test_project_cost_calibration_reads_latest_project_scoped_record(tmp_path) -> None:
    from pathlib import Path as _Path

    from robot_data_studio.governance.acceptance import AcceptanceRecordStore
    from robot_data_studio.projects.service import ProjectService

    sample = _Path(__file__).resolve().parents[2] / "data/samples/lerobot-pusht"
    artifact_root = tmp_path / "artifacts"
    service = ProjectService(artifact_root)
    project = service.create(str(sample))
    store = AcceptanceRecordStore(artifact_root)
    store.create(
        "acceptance-before",
        "budget-calibration",
        {
            "project_id": project.id,
            "status": "calibrated",
            "calibration_version": "cal-old",
            "error_margin": 0.4,
        },
    )
    store.create(
        "acceptance-unrelated",
        "budget-calibration",
        {
            "project_id": "other-project",
            "status": "calibrated",
            "calibration_version": "cal-other",
            "error_margin": 0.01,
        },
    )
    store.create(
        "acceptance-after",
        "budget-calibration",
        {
            "project_id": project.id,
            "status": "calibrated",
            "calibration_version": "cal-current",
            "error_margin": 0.12,
        },
    )

    calibration = service.cost_calibration(project.id)

    assert calibration == {
        "status": "calibrated",
        "calibration_version": "cal-current",
        "error_margin": 0.12,
    }

    other_project = service.create(str(sample))
    assert service.cost_calibration(other_project.id) == {
        "status": "uncalibrated",
        "calibration_version": None,
        "error_margin": None,
    }
