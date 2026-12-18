from __future__ import annotations

import pytest
from pydantic import ValidationError
from robot_data_studio.quality import (
    EpisodeFieldObservation,
    build_field_consistency_report,
)
from robot_data_studio.quality.field_dictionary import validate_field_dictionary


def dictionary():
    return validate_field_dictionary(
        {
            "schema_version": "1.0",
            "dictionary_id": "rds-canonical-fields",
            "version": "1.0.0",
            "fields": [
                {
                    "path": "observation.state",
                    "semantics": "pose",
                    "unit": "rad",
                    "axis": "z",
                    "sampling_rate_hz": 30.0,
                    "range": {"min": -1.0, "max": 1.0},
                    "action_target": False,
                },
                {
                    "path": "action",
                    "semantics": "action",
                    "unit": "rad",
                    "axis": "z",
                    "sampling_rate_hz": 30.0,
                    "range": {"min": -1.0, "max": 1.0},
                    "action_target": True,
                },
                {
                    "path": "camera.front",
                    "semantics": "camera",
                    "unit": "px",
                    "axis": "image",
                    "sampling_rate_hz": 30.0,
                    "range": {"min": 0.0, "max": 255.0},
                    "action_target": False,
                },
                {
                    "path": "camera.back",
                    "semantics": "camera",
                    "unit": "px",
                    "axis": "image",
                    "sampling_rate_hz": 30.0,
                    "range": {"min": 0.0, "max": 255.0},
                    "action_target": False,
                },
            ],
        }
    )


ALL_FIELDS = ["observation.state", "action", "camera.front", "camera.back"]
ALL_RATES = {
    "observation.state": 30.0,
    "action": 30.0,
    "camera.front": 30.0,
    "camera.back": 30.0,
}
ALL_UNITS = {
    "observation.state": "rad",
    "action": "rad",
    "camera.front": "px",
    "camera.back": "px",
}


def observation(episode_index: int, **overrides: object) -> EpisodeFieldObservation:
    values: dict[str, object] = {
        "episode_index": episode_index,
        "field_names": list(ALL_FIELDS),
        "sampling_rates_hz": dict(ALL_RATES),
        "camera_order": ["camera.front", "camera.back"],
        "units": dict(ALL_UNITS),
    }
    values.update(overrides)
    return EpisodeFieldObservation(**values)


def key(mismatch) -> tuple[object, ...]:
    return (
        mismatch.dimension,
        mismatch.code,
        tuple(mismatch.episode_indexes),
        mismatch.field_path,
    )


def test_consistent_dataset_has_no_mismatches_and_records_dictionary_version() -> None:
    report = build_field_consistency_report(
        dictionary(),
        [observation(0), observation(1)],
    )

    assert report.status == "consistent"
    assert report.mismatches == []
    assert report.limitations == []
    assert report.evaluated_episodes == 2
    assert report.dictionary_id == "rds-canonical-fields"
    assert report.dictionary_version == "1.0.0"
    assert report.dictionary_digest == dictionary().content_digest()


def test_mixed_dataset_enumerates_every_mismatch() -> None:
    first = observation(0)
    second = observation(
        1,
        field_names=[
            "observation.state",
            "camera.front",
            "camera.back",
            "extra.sensor",
            "camera.side",
        ],
        sampling_rates_hz={
            "observation.state": 60.0,
            "action": 30.0,
            "camera.front": 30.0,
            "camera.back": 30.0,
            "extra.sensor": 15.0,
            "camera.side": 30.0,
        },
        units={
            "observation.state": "deg",
            "action": "rad",
            "camera.front": "px",
            "camera.back": "px",
            "extra.sensor": "raw",
            "camera.side": "raw",
        },
        camera_order=["camera.back", "camera.front"],
    )

    report = build_field_consistency_report(dictionary(), [first, second])

    assert report.status == "inconsistent"
    assert report.limitations == []
    assert report.dictionary_version == "1.0.0"
    assert report.dictionary_digest == dictionary().content_digest()
    assert {key(mismatch) for mismatch in report.mismatches} == {
        ("naming", "missing_field", (1,), "action"),
        ("naming", "unknown_field", (1,), "extra.sensor"),
        ("naming", "unknown_field", (1,), "camera.side"),
        ("frequency", "sampling_rate_mismatch", (0, 1), "observation.state"),
        ("frequency", "missing_declaration", (1,), "extra.sensor"),
        ("frequency", "missing_declaration", (1,), "camera.side"),
        ("unit", "unit_mismatch", (0, 1), "observation.state"),
        ("unit", "missing_declaration", (1,), "extra.sensor"),
        ("unit", "missing_declaration", (1,), "camera.side"),
        ("camera_order", "camera_order_mismatch", (1,), None),
    }
    assert len(report.mismatches) == 10

    unit_mismatch = next(
        mismatch
        for mismatch in report.mismatches
        if mismatch.dimension == "unit" and mismatch.code == "unit_mismatch"
    )
    assert unit_mismatch.expected == "rad"
    assert unit_mismatch.observed == {"0": "rad", "1": "deg"}
    assert unit_mismatch.episode_indexes == [0, 1]
    assert report.dictionary_id in unit_mismatch.message

    frequency_mismatch = next(
        mismatch
        for mismatch in report.mismatches
        if mismatch.dimension == "frequency"
        and mismatch.code == "sampling_rate_mismatch"
    )
    assert frequency_mismatch.expected == 30.0
    assert frequency_mismatch.observed == {"0": 30.0, "1": 60.0}

    camera_mismatch = next(
        mismatch
        for mismatch in report.mismatches
        if mismatch.dimension == "camera_order"
    )
    assert camera_mismatch.expected == ["camera.front", "camera.back"]
    assert camera_mismatch.observed == ["camera.back", "camera.front"]


def test_camera_order_with_undeclared_camera_is_explicit() -> None:
    report = build_field_consistency_report(
        dictionary(),
        [
            observation(
                0,
                camera_order=["camera.front", "camera.side"],
            )
        ],
    )

    assert report.status == "inconsistent"
    assert [key(mismatch) for mismatch in report.mismatches] == [
        ("camera_order", "missing_declaration", (0,), "camera.side")
    ]
    assert report.mismatches[0].observed == ["camera.front", "camera.side"]


def test_missing_observations_are_unavailable_not_passed() -> None:
    report = build_field_consistency_report(dictionary(), [])

    assert report.status == "unavailable"
    assert report.evaluated_episodes == 0
    assert report.mismatches == []
    assert report.limitations
    assert "no episode field observations" in report.limitations[0]
    assert report.dictionary_version == "1.0.0"


def test_partial_observations_remain_indeterminate() -> None:
    report = build_field_consistency_report(
        dictionary(),
        [observation(0, units=None)],
    )

    assert report.status == "indeterminate"
    assert report.mismatches == []
    assert report.limitations == ["episode 0 did not record field units"]


def test_duplicate_episode_observation_is_rejected() -> None:
    with pytest.raises(ValueError, match="observed more than once"):
        build_field_consistency_report(dictionary(), [observation(0), observation(0)])


def test_observation_rejects_invalid_declarations() -> None:
    with pytest.raises(ValidationError):
        EpisodeFieldObservation(
            episode_index=0,
            field_names=["observation.state", "observation.state"],
        )
    with pytest.raises(ValidationError):
        EpisodeFieldObservation(
            episode_index=0,
            sampling_rates_hz={"observation.state": 0.0},
        )
    with pytest.raises(ValidationError):
        EpisodeFieldObservation(episode_index=0, units={"observation.state": " "})
