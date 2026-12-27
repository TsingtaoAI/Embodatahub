from datetime import UTC, datetime
import json

from robot_data_studio.quality.filter_models import (
    EpisodeFilterStageStatus,
    EpisodeFilterSummary,
    FilterStageSummary,
    FilterSummary,
    aggregate_stage_statuses,
)
from robot_data_studio.lerobot.models import EpisodeSummary
from robot_data_studio.quality.models import CleaningConfig, EpisodeQualityResult
from robot_data_studio.quality.store import build_summary


def _status(value: str, reason: str | None = None) -> EpisodeFilterStageStatus:
    return EpisodeFilterStageStatus(
        count=0,
        status=value,  # type: ignore[arg-type]
        skipped_reason=reason,
    )


def test_stage_aggregation_uses_worst_first_status_and_keeps_reasons() -> None:
    status, counts, reasons = aggregate_stage_statuses(
        [
            _status("passed"),
            _status("skipped", "video_missing"),
            _status("failed", "integrity_failure"),
        ]
    )

    assert status == "failed"
    assert counts["passed"] == 1
    assert counts["skipped"] == 1
    assert counts["failed"] == 1
    assert reasons == ["integrity_failure", "video_missing"]


def test_unavailable_precedes_indeterminate_and_skipped() -> None:
    status, _, _ = aggregate_stage_statuses(
        [_status("skipped"), _status("indeterminate"), _status("unavailable")]
    )

    assert status == "unavailable"


def test_indeterminate_unconfigured_and_skipped_follow_declared_order() -> None:
    status, _, _ = aggregate_stage_statuses(
        [
            _status("skipped"),
            _status("review"),
            _status("passed"),
            _status("unconfigured"),
            _status("indeterminate"),
        ]
    )

    assert status == "indeterminate"


def test_disabled_stages_are_excluded_and_all_disabled_is_disabled() -> None:
    mixed, counts, _ = aggregate_stage_statuses(
        [_status("disabled", "disabled"), _status("passed")]
    )
    all_disabled, _, _ = aggregate_stage_statuses(
        [_status("disabled", "disabled")]
    )

    assert mixed == "passed"
    assert counts["disabled"] == 1
    assert all_disabled == "disabled"


def test_only_all_passed_aggregates_to_passed() -> None:
    status, _, _ = aggregate_stage_statuses([_status("passed"), _status("passed")])

    assert status == "passed"


def test_unconfigured_stage_is_not_accepted_as_passed() -> None:
    status, counts, reasons = aggregate_stage_statuses(
        [_status("passed"), _status("unconfigured", "no field-rule profile configured")]
    )

    assert status == "unconfigured"
    assert counts["unconfigured"] == 1
    assert reasons == ["no field-rule profile configured"]


def test_cleaning_state_uses_the_same_episode_stage_aggregation() -> None:
    episode = EpisodeSummary(
        episode_index=0,
        length=1,
        duration_seconds=1.0,
        tasks=[],
        data_file="episode.parquet",
        video_files={},
        video_start_seconds={},
        video_end_seconds={},
    )
    result = EpisodeQualityResult(
        episode_index=0,
        score=None,
        status="review",
        source="auto",
        per_attribute_scores={},
        findings=[],
        filter_stage_status={"visual_quality": _status("skipped", "video_missing")},
        updated_at=datetime.now(UTC),
    )

    summary = build_summary([episode], [result], CleaningConfig())

    assert summary.stage_statuses["visual_quality"].status == "skipped"
    assert summary.stage_statuses["visual_quality"].status_counts["skipped"] == 1
    assert summary.stage_statuses["visual_quality"].reasons == ["video_missing"]


def test_historical_aggregate_conflict_is_flagged_without_rewriting_input() -> None:
    raw = {
        "dataset_path": "/data",
        "total_episodes": 1,
        "total_frames": 1,
        "stages": [
            FilterStageSummary(
                id="visual_quality",
                label="Visual quality",
                count=0,
                status="passed",
            ).model_dump()
        ],
        "episodes": [
            EpisodeFilterSummary(
                episode_index=0,
                stage_status={"visual_quality": _status("skipped", "video_missing")},
            ).model_dump()
        ],
    }
    serialized = json.dumps(raw)

    summary = FilterSummary.model_validate_json(serialized)

    assert summary.consistency["consistent"] is False
    assert summary.consistency["inconsistencies"] == [
        {
            "stage_id": "visual_quality",
            "stored_status": "passed",
            "expected_status": "skipped",
            "status_counts": {
                "failed": 0,
                "unavailable": 0,
                "indeterminate": 0,
                "unconfigured": 0,
                "skipped": 1,
                "review": 0,
                "passed": 0,
                "disabled": 0,
            },
            "reasons": ["video_missing"],
        }
    ]
    assert FilterSummary.model_validate_json(serialized).stages[0].status == "passed"
