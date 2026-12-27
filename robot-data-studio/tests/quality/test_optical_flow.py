import numpy as np

from robot_data_studio.quality.checks.optical_flow import estimate_optical_flow


def test_decoded_frame_translation_produces_motion_evidence() -> None:
    random = np.random.default_rng(42).integers(0, 255, (64, 64), dtype=np.uint8)
    moved = np.roll(random, shift=2, axis=1)

    result = estimate_optical_flow([random, moved, np.roll(moved, shift=2, axis=1)])

    assert result.status == "available"
    assert result.source == "decoded_frame_block_matching"
    assert result.coverage >= 0.5
    assert result.motion_detected is True
    assert result.mean_magnitude_px is not None and result.mean_magnitude_px >= 0.75


def test_static_decoded_frames_do_not_claim_motion() -> None:
    image = np.random.default_rng(3).integers(0, 255, (64, 64), dtype=np.uint8)

    result = estimate_optical_flow([image, image.copy()])

    assert result.status == "available"
    assert result.motion_detected is False
    assert result.mean_magnitude_px == 0


def test_missing_frames_report_optical_flow_unavailable() -> None:
    result = estimate_optical_flow([])

    assert result.status == "unavailable"
    assert result.motion_detected is None
    assert "fewer than two" in (result.reason or "")


def test_texture_coverage_below_threshold_is_indeterminate() -> None:
    flat = np.zeros((64, 64), dtype=np.uint8)

    result = estimate_optical_flow([flat, flat.copy()])

    assert result.status == "indeterminate"
    assert result.coverage < 0.5
    assert result.motion_detected is None
