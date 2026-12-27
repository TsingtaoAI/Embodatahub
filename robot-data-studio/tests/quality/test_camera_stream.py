from __future__ import annotations

import numpy as np
import pytest
from robot_data_studio.audit import events
from robot_data_studio.quality.audit_adapter import (
    EventContext,
    camera_stream_finding_to_event,
)
from robot_data_studio.quality.checks import (
    CAMERA_STREAM_CHECK_VERSION,
    CameraFrameSample,
    CameraIdentityReference,
    CameraStreamView,
    evaluate_camera_stream_check,
)
from robot_data_studio.quality.field_rules import FieldRuleProfile

SCENE_SIZE = (36, 48)
TIMESTAMPS = (0.0, 0.5, 1.0, 1.5, 2.0)


def scene(seed: int, offset: int = 0, *, static: bool = False) -> np.ndarray:
    rows, columns = np.indices(SCENE_SIZE)
    image = np.stack(
        (
            (columns * 4 + seed * 53) % 180 + 30,
            (rows * 5 + seed * 31) % 180 + 30,
            np.full(SCENE_SIZE, (seed * 67) % 180 + 30),
        ),
        axis=2,
    ).astype(np.uint8)
    left = 4 + (0 if static else offset)
    image[8:20, left : left + 8] = 255
    return image


def profile(**camera_overrides: object) -> FieldRuleProfile:
    camera_rules: dict[str, object] = {
        "primary_camera": "left",
        "cameras": {
            "left": {"reference_frame": 0},
            "right": {"reference_frame": 0},
        },
        "similarity_threshold": 0.85,
        "ambiguity_margin": 0.05,
        "min_covarying_samples": 3,
    }
    camera_rules.update(camera_overrides)
    return FieldRuleProfile.model_validate(
        {
            "profile_id": "camera-fixture",
            "version": "1",
            "cameras": camera_rules,
        }
    )


def frames(seed: int, *, static: bool = False) -> tuple[CameraFrameSample, ...]:
    return tuple(
        CameraFrameSample(index, timestamp, scene(seed, index * 2, static=static))
        for index, timestamp in enumerate(TIMESTAMPS)
    )


def view(
    camera: str,
    seed: int,
    *,
    identity_seed: int | None = None,
    static: bool = False,
    with_identity: bool = True,
) -> CameraStreamView:
    identity = None
    if with_identity:
        identity_seed = seed if identity_seed is None else identity_seed
        identity = CameraIdentityReference(
            frame=0,
            timestamp=0.0,
            image=scene(identity_seed, 0, static=static),
        )
    return CameraStreamView(camera, frames(seed, static=static), identity)


def context(*, dataset_level: bool = False) -> EventContext:
    return EventContext(
        project_id="project-1",
        run_id="run-1",
        dataset_id="dataset-1",
        stage_id="metadata_completeness",
        episode_id="3",
        episode_index=3,
        dataset_level=dataset_level,
    )


def test_swap_between_two_configured_views_is_detected() -> None:
    views = {
        "left": view("left", seed=2, identity_seed=1),
        "right": view("right", seed=1, identity_seed=2),
    }

    result = evaluate_camera_stream_check(views, profile())

    assert result.status == "finding"
    assert result.identity is not None
    assert result.identity.profile_id == "camera-fixture"
    swap = result.findings[0]
    assert swap.code == "camera_stream_swap"
    assert swap.cameras == ("left", "right")
    assert {frame.camera for frame in swap.frames} == {"left", "right"}
    assert {measurement.name for measurement in swap.measurements} == {
        "identity_similarity",
        "identity_similarity_margin",
    }
    assert swap.interval == (0.0, 2.0)
    assert result.coverage.total == 1
    assert result.coverage.evaluated == 1
    assert result.coverage.samples == 2 * len(TIMESTAMPS)


def test_primary_camera_override_precedes_dataset_declaration() -> None:
    result = evaluate_camera_stream_check(
        {"left": view("left", 1), "right": view("right", 2)},
        profile(),
        dataset_primary_camera="right",
        stream_names=("left", "right"),
    )

    assert result.identity is not None
    assert result.identity.primary_camera == "left"
    assert result.identity.primary_camera_source == "profile"


def test_dataset_primary_camera_is_used_when_profile_has_no_override() -> None:
    result = evaluate_camera_stream_check(
        {"left": view("left", 1), "right": view("right", 2)},
        profile(primary_camera=None),
        dataset_primary_camera="right",
        stream_names=("left", "right"),
    )

    assert result.identity is not None
    assert result.identity.primary_camera == "right"
    assert result.identity.primary_camera_source == "dataset"


def test_unmatched_declared_primary_camera_is_unconfigured() -> None:
    result = evaluate_camera_stream_check(
        {"left": view("left", 1), "right": view("right", 2)},
        profile(primary_camera=None),
        dataset_primary_camera="unknown",
        stream_names=("left", "right"),
    )

    assert result.status == "unconfigured"
    assert "does not match a configured stream" in result.reason
    assert result.identity is not None
    assert result.identity.primary_camera is None
    assert result.identity.primary_camera_source == "unconfigured"


def test_duplicate_streams_require_co_varying_motion() -> None:
    views = {
        "left": view("left", seed=7),
        "right": view("right", seed=7),
    }

    result = evaluate_camera_stream_check(views, profile())

    assert result.status == "finding"
    duplicate = result.findings[0]
    assert duplicate.code == "camera_stream_duplicate"
    assert duplicate.cameras == ("left", "right")
    assert {measurement.name for measurement in duplicate.measurements} == {
        "frame_content_similarity",
        "frame_change_correlation",
    }
    assert len(duplicate.frames) == 2


def test_static_identical_views_are_indeterminate_not_duplicate() -> None:
    views = {
        "left": view("left", seed=5, static=True),
        "right": view("right", seed=5, static=True),
    }

    result = evaluate_camera_stream_check(views, profile())

    assert result.status == "indeterminate"
    assert result.findings == ()
    assert any("static" in limitation for limitation in result.limitations)


def test_configured_views_without_identity_references_are_indeterminate() -> None:
    views = {
        "left": view("left", seed=1, with_identity=False),
        "right": view("right", seed=2, with_identity=False),
    }

    result = evaluate_camera_stream_check(views, profile())

    assert result.status == "indeterminate"
    assert result.findings == ()
    assert any("reference frame" in limitation for limitation in result.limitations)


def test_duplicate_runs_when_swap_identity_is_missing() -> None:
    views = {
        "left": view("left", seed=7, with_identity=False),
        "right": view("right", seed=7, with_identity=False),
    }

    result = evaluate_camera_stream_check(views, profile())

    assert result.status == "finding"
    assert result.findings[0].code == "camera_stream_duplicate"
    assert any("reference frame" in limitation for limitation in result.limitations)


def test_semantic_anchor_without_reference_frame_is_indeterminate() -> None:
    views = {
        "left": view("left", seed=1),
        "right": view("right", seed=2),
    }
    anchor_profile = profile(
        cameras={
            "left": {"reference_frame": 0},
            "right": {"semantic_anchor": "right-arm"},
        }
    )

    result = evaluate_camera_stream_check(views, anchor_profile)

    assert result.status == "indeterminate"
    assert result.findings == ()
    assert any("semantic anchor" in limitation for limitation in result.limitations)


def test_distinct_streams_with_matching_identities_pass() -> None:
    views = {
        "left": view("left", seed=1),
        "right": view("right", seed=2),
    }

    result = evaluate_camera_stream_check(views, profile())

    assert result.status == "passed"
    assert result.findings == ()
    assert result.coverage.evaluated == 1
    assert result.coverage.sampling_rate == pytest.approx(2.0)


def test_missing_camera_stream_reports_unavailable_with_coverage() -> None:
    views = {"left": view("left", seed=1)}

    result = evaluate_camera_stream_check(views, profile())

    assert result.status == "unavailable"
    assert result.findings == ()
    assert "right" in result.reason
    assert result.coverage.evaluated == 0
    assert result.coverage.total == 1


def test_absent_camera_rules_report_unconfigured() -> None:
    result = evaluate_camera_stream_check(
        {"left": view("left", seed=1), "right": view("right", seed=2)},
        None,
    )

    assert result.status == "unconfigured"
    assert result.coverage.total == 0
    assert result.identity is None

    single_profile = FieldRuleProfile.model_validate(
        {
            "profile_id": "camera-fixture",
            "version": "1",
            "cameras": {
                "primary_camera": "left",
                "cameras": {"left": {"reference_frame": 0}},
                "similarity_threshold": 0.85,
                "ambiguity_margin": 0.05,
            },
        }
    )
    single = evaluate_camera_stream_check({"left": view("left", seed=1)}, single_profile)
    assert single.status == "unconfigured"
    assert "at least two" in single.reason


def test_identity_frame_mismatch_is_rejected() -> None:
    mismatched = CameraStreamView(
        "left",
        frames(1),
        CameraIdentityReference(frame=4, timestamp=0.0, image=scene(1, 0)),
    )
    views = {"left": mismatched, "right": view("right", seed=2)}

    result = evaluate_camera_stream_check(views, profile())

    assert result.status == "indeterminate"
    assert any("does not match configured reference frame" in note for note in result.limitations)


def test_front_back_swap_names_only_the_exchanged_pair() -> None:
    three_camera_profile = profile(
        primary_camera="front",
        cameras={
            "front": {"reference_frame": 0},
            "back": {"reference_frame": 0},
            "wrist": {"reference_frame": 0},
        },
    )
    views = {
        "front": view("front", seed=2, identity_seed=1),
        "back": view("back", seed=1, identity_seed=2),
        "wrist": view("wrist", seed=3),
    }

    result = evaluate_camera_stream_check(views, three_camera_profile)

    assert result.status == "finding"
    swap = result.findings[0]
    assert swap.code == "camera_stream_swap"
    assert swap.cameras == ("front", "back")
    assert result.coverage.total == 3


def test_insufficient_aligned_samples_are_indeterminate() -> None:
    single = tuple(frames(1)[:1])
    views = {
        "left": CameraStreamView("left", single, view("left", seed=1).identity),
        "right": CameraStreamView("right", tuple(frames(2)[:1]), view("right", seed=2).identity),
    }

    result = evaluate_camera_stream_check(views, profile())

    assert result.status == "indeterminate"
    assert result.findings == ()
    assert result.coverage.samples == 2
    assert any("aligned sample" in limitation for limitation in result.limitations)


def test_similar_views_without_co_varying_motion_are_indeterminate() -> None:
    views = {
        "left": view("left", seed=1, static=True),
        "right": view("right", seed=1),
    }

    result = evaluate_camera_stream_check(views, profile())

    assert result.status == "indeterminate"
    assert result.findings == ()
    assert any("co-varying step" in limitation for limitation in result.limitations)


def test_primary_view_missing_from_samples_is_unavailable() -> None:
    views = {"right": view("right", seed=2, identity_seed=2)}

    result = evaluate_camera_stream_check(views, profile())

    assert result.status == "unavailable"
    assert "left" in result.reason
    assert result.coverage.evaluated == 0


def test_callers_can_supply_the_sampling_rate() -> None:
    views = {
        "left": view("left", seed=1),
        "right": view("right", seed=2),
    }

    result = evaluate_camera_stream_check(views, profile(), sampling_rate=4.0)

    assert result.coverage.sampling_rate == 4.0


def test_camera_check_is_reproducible() -> None:
    views = {
        "left": view("left", seed=2, identity_seed=1),
        "right": view("right", seed=1, identity_seed=2),
    }

    first = evaluate_camera_stream_check(views, profile())
    second = evaluate_camera_stream_check(views, profile())

    assert first == second


def test_invalid_camera_thresholds_are_rejected() -> None:
    with pytest.raises(ValueError):
        profile(min_covariation_correlation=2.0)
    with pytest.raises(ValueError):
        profile(motion_similarity_delta=-0.1)


def test_swap_finding_becomes_a_valid_visual_quality_event() -> None:
    views = {
        "left": view("left", seed=2, identity_seed=1),
        "right": view("right", seed=1, identity_seed=2),
    }
    finding = evaluate_camera_stream_check(views, profile()).findings[0]

    converted = camera_stream_finding_to_event(
        finding, context(), created_at="2026-01-01T00:00:00Z"
    )

    assert isinstance(converted.event, events.AuditEvent)
    document = events.event_to_document(converted.event)
    validated = events.validate_event(document)
    assert validated.code == "camera_stream_swap"
    assert validated.category is events.EventCategory.RECORDING_FAULT
    assert validated.severity is events.EventSeverity.WARN
    assert document["detail_target"]["stage_id"] == "visual_quality"
    assert document["episode_id"] == "3"
    assert document["producer"]["kind"] == "deterministic"
    assert document["producer"]["name"] == "camera_stream_check"
    assert [item["kind"] for item in document["evidence"]].count("frame") == 2
    assert [item["kind"] for item in document["evidence"]].count("interval") == 1
    assert [item["kind"] for item in document["evidence"]].count("measurement") == 3
    assert {item["camera"] for item in document["evidence"] if item["kind"] == "frame"} == {
        "left",
        "right",
    }


def test_duplicate_finding_becomes_a_valid_visual_quality_event() -> None:
    views = {
        "left": view("left", seed=7),
        "right": view("right", seed=7),
    }
    finding = evaluate_camera_stream_check(views, profile()).findings[0]

    converted = camera_stream_finding_to_event(
        finding, context(), created_at="2026-01-01T00:00:00Z"
    )

    document = events.event_to_document(converted.event)
    assert events.validate_event(document).code == "camera_stream_duplicate"
    assert document["detail_target"]["stage_id"] == "visual_quality"
    assert document["producer"]["version"] == CAMERA_STREAM_CHECK_VERSION


def test_camera_event_builder_rejects_incomplete_finding() -> None:
    with pytest.raises(ValueError):
        camera_stream_finding_to_event(
            {"code": "camera_stream_swap", "frames": []}, context()
        )


def test_camera_event_requires_an_episode_context() -> None:
    finding = evaluate_camera_stream_check(
        {"left": view("left", seed=2, identity_seed=1), "right": view("right", seed=1, identity_seed=2)},
        profile(),
    ).findings[0]

    with pytest.raises(ValueError):
        camera_stream_finding_to_event(finding, context(dataset_level=True))
