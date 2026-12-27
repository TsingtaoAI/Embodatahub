from __future__ import annotations

import numpy as np
import pytest
from robot_data_studio.quality.checks import (
    FrameTimestamp,
    FreezeCondition,
    SampledFrame,
    TimebaseReference,
    evaluate_video_timing_check,
)
from robot_data_studio.quality.field_rules import FieldRuleProfile

SCENE_SIZE = (36, 48)
FPS = 30.0
SAMPLED_FPS = 2.0


def scene(offset: int, seed: int = 1) -> np.ndarray:
    rows, columns = np.indices(SCENE_SIZE)
    image = np.stack(
        (
            (columns * 4 + seed * 53) % 180 + 30,
            (rows * 5 + seed * 31) % 180 + 30,
            np.full(SCENE_SIZE, (seed * 67) % 180 + 30),
        ),
        axis=2,
    ).astype(np.uint8)
    left = 4 + offset
    image[8:20, left : left + 8] = 255
    return image


def profile(**overrides: object) -> FieldRuleProfile:
    timing: dict[str, object] = {
        "reference_timebase": "state_action_timestamps",
        "speed_ratio_tolerance": 0.05,
        "dropped_frame_gap_multiple": 2.0,
        "repeated_frame_similarity": 0.99,
        "repeated_frame_min_run": 3,
        "repeated_frame_motion_delta": 0.002,
        "expected_frame_interval_seconds": 1.0 / FPS,
        "min_sampling_fps": 2.0,
    }
    timing.update(overrides)
    return FieldRuleProfile.model_validate(
        {
            "profile_id": "timing-fixture",
            "version": "1",
            "timing": timing,
        }
    )


def source_frames(
    *, duration: float = 2.0, dropped: tuple[int, ...] = ()
) -> tuple[FrameTimestamp, ...]:
    count = int(duration * FPS) + 1
    return tuple(
        FrameTimestamp(index, index / FPS)
        for index in range(count)
        if index not in dropped
    )


def sampled_frames(offsets: list[int]) -> tuple[SampledFrame, ...]:
    return tuple(
        SampledFrame(index, index / SAMPLED_FPS, scene(offset))
        for index, offset in enumerate(offsets)
    )


def timebase(source: str = "state_action_timestamps", span: float = 2.0) -> TimebaseReference:
    return TimebaseReference(source, span, sample_count=61)  # type: ignore[arg-type]


def complete_inputs(
    *, offsets: list[int] | None = None
) -> dict[str, object]:
    return {
        "frame_timestamps": source_frames(),
        "sampled_frames": sampled_frames(offsets or [0, 2, 4, 6, 8]),
        "timebase": timebase(),
        "video_span_seconds": 2.0,
        "profile": profile(),
    }


def test_speed_ratios_1_2_1_5_and_2_are_detected() -> None:
    for ratio in (1.2, 1.5, 2.0):
        result = evaluate_video_timing_check(
            frame_timestamps=None,
            sampled_frames=None,
            timebase=timebase(span=2.0),
            video_span_seconds=2.0 / ratio,
            profile=profile(),
        )

        assert result.status == "finding"
        finding = result.findings[0]
        assert finding.code == "video_speed_change"
        measurements = {item.name: item for item in finding.measurements}
        assert measurements["speed_ratio"].value == pytest.approx(ratio)
        assert measurements["speed_ratio_deviation"].threshold == pytest.approx(0.05)
        assert measurement_over_threshold(measurements["speed_ratio_deviation"])


def measurement_over_threshold(measurement: object) -> bool:
    value = measurement.value
    threshold = measurement.threshold
    return threshold is not None and value > threshold


def test_speed_within_tolerance_and_clean_timing_pass() -> None:
    result = evaluate_video_timing_check(**complete_inputs())  # type: ignore[arg-type]

    assert result.status == "passed"
    assert result.findings == ()
    assert result.coverage.evaluated == 3
    assert result.coverage.sampling_rate == pytest.approx(SAMPLED_FPS)


def test_missing_optical_flow_keeps_video_check_indeterminate() -> None:
    result = evaluate_video_timing_check(
        **complete_inputs(),
        motion_evidence={
            "status": "unavailable",
            "source": "decoded_frame_block_matching",
            "reason": "frame decode failed",
        },
    )  # type: ignore[arg-type]

    assert result.status == "indeterminate"
    assert result.motion_evidence is not None
    assert result.motion_evidence["reason"] == "frame decode failed"
    assert "frame decode failed" in result.limitations


def test_circular_video_timebase_is_unavailable() -> None:
    result = evaluate_video_timing_check(
        frame_timestamps=source_frames(),
        sampled_frames=sampled_frames([0, 2, 4, 6, 8]),
        timebase=timebase("video_timestamps"),
        video_span_seconds=2.0,
        profile=profile(),
    )

    assert result.status == "unavailable"
    assert result.findings == ()
    assert result.coverage.sampling_rate == pytest.approx(SAMPLED_FPS)
    assert any("derived from the video" in limitation for limitation in result.limitations)


def test_timebase_source_must_match_the_profile() -> None:
    result = evaluate_video_timing_check(
        frame_timestamps=None,
        sampled_frames=None,
        timebase=timebase("episode_duration"),
        video_span_seconds=2.0,
        profile=profile(),
    )

    assert result.status == "unavailable"
    assert any("does not match" in limitation for limitation in result.limitations)


def test_missing_timebase_is_unavailable() -> None:
    result = evaluate_video_timing_check(
        frame_timestamps=None,
        sampled_frames=None,
        timebase=None,
        video_span_seconds=2.0,
        profile=profile(),
    )

    assert result.status == "unavailable"
    assert any("no independent" in limitation for limitation in result.limitations)


def test_dropped_frame_gap_is_detected() -> None:
    timestamps = source_frames(dropped=(15, 16))

    result = evaluate_video_timing_check(
        frame_timestamps=timestamps,
        sampled_frames=sampled_frames([0, 2, 4, 6, 8]),
        timebase=timebase(),
        video_span_seconds=2.0,
        profile=profile(),
    )

    assert result.status == "finding"
    dumped = [finding for finding in result.findings if finding.code == "video_dropped_frames"]
    assert len(dumped) == 1
    gap = dumped[0]
    assert gap.interval == (pytest.approx(14 / FPS), pytest.approx(17 / FPS))
    measurements = {item.name: item for item in gap.measurements}
    assert measurements["frame_timestamp_gap"].value == pytest.approx(3 / FPS)
    assert measurements["frame_timestamp_gap_ratio"].value == pytest.approx(3.0)


def test_sparse_source_timestamps_are_unavailable_not_dropped_frames() -> None:
    dense = source_frames()
    sparse = tuple(dense[index] for index in range(0, len(dense), 15))

    result = evaluate_video_timing_check(
        frame_timestamps=sparse,
        sampled_frames=sampled_frames([0, 2, 4, 6, 8]),
        timebase=timebase(),
        video_span_seconds=2.0,
        profile=profile(),
    )

    assert result.status == "unavailable"
    assert not any(finding.code == "video_dropped_frames" for finding in result.findings)
    assert any("more sparsely" in limitation for limitation in result.limitations)


def test_repeated_run_with_external_motion_is_detected() -> None:
    result = evaluate_video_timing_check(
        frame_timestamps=source_frames(),
        sampled_frames=sampled_frames([0, 20, 20, 20, 40]),
        timebase=timebase(),
        video_span_seconds=2.0,
        profile=profile(),
    )

    assert result.status == "finding"
    repeated = [item for item in result.findings if item.code == "video_repeated_frames"]
    assert len(repeated) == 1
    finding = repeated[0]
    assert finding.interval == (pytest.approx(0.5), pytest.approx(1.5))
    measurements = {item.name: item for item in finding.measurements}
    assert measurements["repeated_frame_similarity"].value == pytest.approx(1.0)
    assert measurement_over_threshold(measurements["external_motion"])


def test_static_scene_without_external_motion_is_indeterminate() -> None:
    result = evaluate_video_timing_check(
        frame_timestamps=source_frames(),
        sampled_frames=sampled_frames([0, 20, 20, 20, 0]),
        timebase=timebase(),
        video_span_seconds=2.0,
        profile=profile(),
    )

    assert result.status == "indeterminate"
    assert result.findings == ()
    assert any("static scene" in limitation for limitation in result.limitations)


def test_repeated_run_touching_a_boundary_is_indeterminate() -> None:
    result = evaluate_video_timing_check(
        frame_timestamps=source_frames(),
        sampled_frames=sampled_frames([20, 20, 20, 40, 60]),
        timebase=timebase(),
        video_span_seconds=2.0,
        profile=profile(),
    )

    assert result.status == "indeterminate"
    assert result.findings == ()
    assert any("boundary" in limitation for limitation in result.limitations)


def test_freeze_precedence_suppresses_repeated_frames() -> None:
    result = evaluate_video_timing_check(
        frame_timestamps=source_frames(),
        sampled_frames=sampled_frames([0, 20, 20, 20, 40]),
        timebase=timebase(),
        video_span_seconds=2.0,
        profile=profile(),
        freeze=FreezeCondition(mse_threshold=0.0, min_run=3, has_motion=True),
    )

    assert result.status == "passed"
    assert not any(finding.code == "video_repeated_frames" for finding in result.findings)
    assert "freeze" in result.reason
    assert any("freeze" in limitation for limitation in result.limitations)


def test_missing_motion_evidence_records_freeze_limitation() -> None:
    result = evaluate_video_timing_check(
        frame_timestamps=source_frames(),
        sampled_frames=sampled_frames([0, 2, 4, 6, 8]),
        timebase=timebase(),
        video_span_seconds=2.0,
        profile=profile(),
        freeze=FreezeCondition(mse_threshold=0.0, min_run=3, has_motion=False),
    )

    assert result.status == "passed"
    assert any("motion evidence" in limitation for limitation in result.limitations)


def test_video_span_falls_back_to_frame_timestamps() -> None:
    result = evaluate_video_timing_check(
        frame_timestamps=source_frames(),
        sampled_frames=sampled_frames([0, 2, 4, 6, 8]),
        timebase=timebase(span=2.5),
        video_span_seconds=None,
        profile=profile(),
    )

    assert result.status == "finding"
    finding = result.findings[0]
    assert finding.code == "video_speed_change"
    measurements = {item.name: item for item in finding.measurements}
    assert measurements["speed_ratio"].value == pytest.approx(1.25)


def test_low_content_sampling_makes_repetition_unavailable() -> None:
    result = evaluate_video_timing_check(
        frame_timestamps=source_frames(),
        sampled_frames=sampled_frames([0, 2, 4, 6, 8]),
        timebase=timebase(),
        video_span_seconds=2.0,
        profile=profile(min_sampling_fps=5.0),
    )

    assert result.status == "unavailable"
    assert result.findings == ()
    assert result.coverage.sampling_rate == pytest.approx(SAMPLED_FPS)
    assert any("below the configured minimum" in limitation for limitation in result.limitations)


def test_missing_frame_timestamps_leave_speed_available() -> None:
    result = evaluate_video_timing_check(
        frame_timestamps=None,
        sampled_frames=sampled_frames([0, 2, 4, 6, 8]),
        timebase=timebase(),
        video_span_seconds=2.0,
        profile=profile(),
    )

    assert result.status == "unavailable"
    assert not any(finding.code == "video_speed_change" for finding in result.findings)
    assert result.coverage.sampling_rate == pytest.approx(SAMPLED_FPS)
    assert any("frame timestamps are absent" in limitation for limitation in result.limitations)


def test_configured_motion_estimate_supports_the_speed_finding() -> None:
    result = evaluate_video_timing_check(
        frame_timestamps=source_frames(),
        sampled_frames=sampled_frames([0, 2, 4, 6, 8]),
        timebase=timebase(span=2.0),
        video_span_seconds=1.0,
        profile=profile(motion_estimator="mean_absolute_difference"),
    )

    assert result.status == "finding"
    finding = result.findings[0]
    assert any(
        measurement.name == "frame_content_motion_per_second"
        for measurement in finding.measurements
    )


def test_absent_timing_section_is_unconfigured() -> None:
    result = evaluate_video_timing_check(
        frame_timestamps=None,
        sampled_frames=None,
        timebase=None,
        video_span_seconds=None,
        profile=None,
    )

    assert result.status == "unconfigured"
    assert result.coverage.total == 3


def test_invalid_sampling_rate_is_rejected() -> None:
    with pytest.raises(ValueError):
        evaluate_video_timing_check(
            **complete_inputs(),  # type: ignore[arg-type]
            sampling_rate=0.0,
        )


def test_video_timing_check_is_reproducible() -> None:
    first = evaluate_video_timing_check(**complete_inputs())  # type: ignore[arg-type]
    second = evaluate_video_timing_check(**complete_inputs())  # type: ignore[arg-type]

    assert first == second
