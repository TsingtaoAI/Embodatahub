"""Seeded acceptance fixtures for the deterministic quality checks.

The corpus is fully determined by the manifest: each entry records the recipe,
its parameters and the seed, so ``build_fixture`` rebuilds byte-identical inputs
and the recorded content hash verifies them. Episode payloads are not committed;
only the manifest with hashes, expected codes and coordinates is.

Recipes produce one :class:`FixtureEpisode` each. Camera views, trajectory
arrays, declared metadata and instruction declarations are supplied explicitly so
the detectors consume exactly the inputs the manifest describes.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
from robot_data_studio.quality.check_runner import EpisodeCheckData, SignalDeclaration
from robot_data_studio.quality.checks import (
    CameraFrameSample,
    CameraIdentityReference,
    CameraStreamView,
    FrameTimestamp,
    InstructionDeclaration,
    InstructionEpisode,
    SampledFrame,
    SignalSeries,
    TimebaseReference,
    evaluate_camera_stream_check,
    evaluate_field_metadata_check,
    evaluate_instruction_consistency_check,
    evaluate_signal_integrity_check,
    evaluate_video_timing_check,
)
from robot_data_studio.quality.declaration_snapshot import DeclarationSnapshotStore
from robot_data_studio.quality.field_rules import FieldRuleProfile

GENERATOR_NAME = "rds-quality-check-fixtures"
GENERATOR_VERSION = "1"
MANIFEST_VERSION = "1"
CLEAN_CONTROL_COUNT = 60

FPS = 30.0
STATE_DIMENSIONS = 7
POSE_INDEX = 0
RANGE_INDEX = 1
EXTRINSIC_INDEX = 3
GRIPPER_INDEX = 6
SOURCE_COUNT = 181
VIDEO_SPAN_SECONDS = 6.0

CAMERA_LEFT = "observation.images.left"
CAMERA_RIGHT = "observation.images.right"
CAMERA_FRONT = "observation.images.front"
CAMERA_BACK = "observation.images.back"
CAMERAS = (CAMERA_LEFT, CAMERA_RIGHT, CAMERA_FRONT, CAMERA_BACK)
CAMERA_LEVELS = (0.0, 0.3, 0.6, 0.9)
SAMPLE_TIMES = (0.0, 0.5, 1.0, 1.5, 2.0, 2.5)
IDENTITY_FRAME = 0

CLEAN_INSTRUCTION = "pick up the cup"
CONFLICT_INSTRUCTION = "place the cup"

_PRECISION = 6
_LEVELS = CAMERA_LEVELS
_MARKERS = (0, 2, 3, 5, 6, 4)
_UNSET: object = object()


def _round(value: float) -> float:
    return round(float(value), _PRECISION)


def _canonical(payload: object) -> bytes:
    return json.dumps(
        payload,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def _hash(payload: object) -> str:
    return "sha256:" + hashlib.sha256(_canonical(payload)).hexdigest()


@dataclass(frozen=True)
class Frame:
    frame: int
    timestamp: float
    image: tuple[tuple[float, ...], ...]

    def document(self) -> dict[str, Any]:
        return {
            "frame": self.frame,
            "timestamp": _round(self.timestamp),
            "image": [[_round(value) for value in row] for row in self.image],
        }


@dataclass(frozen=True)
class Identity:
    frame: int
    timestamp: float
    image: tuple[tuple[float, ...], ...]

    def document(self) -> dict[str, Any]:
        return {
            "frame": self.frame,
            "timestamp": _round(self.timestamp),
            "image": [[_round(value) for value in row] for row in self.image],
        }


@dataclass(frozen=True)
class FixtureEpisode:
    """One episode's detector inputs, independent of where they are stored."""

    timestamps: tuple[float, ...]
    states: tuple[tuple[float, ...], ...]
    actions: tuple[tuple[float, ...], ...]
    duration_seconds: float
    video_span_seconds: float
    timebase_span_seconds: float
    tasks: tuple[str, ...]
    camera_frames: dict[str, tuple[Frame, ...]]
    camera_identities: dict[str, Identity]
    unit: str | None
    axis: str | None
    extrinsic: dict[str, float] | None
    language: str | None
    task_type: str | None
    declaration_languages: tuple[str | None, ...] | None
    declaration_task_types: tuple[str | None, ...] | None
    expected: dict[str, Any]

    def payload(self) -> dict[str, Any]:
        return {
            "timestamps": [_round(value) for value in self.timestamps],
            "states": [[_round(value) for value in row] for row in self.states],
            "actions": [[_round(value) for value in row] for row in self.actions],
            "duration_seconds": _round(self.duration_seconds),
            "video_span_seconds": _round(self.video_span_seconds),
            "timebase_span_seconds": _round(self.timebase_span_seconds),
            "tasks": list(self.tasks),
            "camera_frames": {
                camera: [frame.document() for frame in frames]
                for camera, frames in sorted(self.camera_frames.items())
            },
            "camera_identities": {
                camera: identity.document()
                for camera, identity in sorted(self.camera_identities.items())
            },
            "declarations": {
                "unit": self.unit,
                "axis": self.axis,
                "extrinsic": self.extrinsic,
                "language": self.language,
                "task_type": self.task_type,
                "declaration_languages": (
                    None
                    if self.declaration_languages is None
                    else list(self.declaration_languages)
                ),
                "declaration_task_types": (
                    None
                    if self.declaration_task_types is None
                    else list(self.declaration_task_types)
                ),
            },
        }

    def input_hash(self, profile: FieldRuleProfile) -> str:
        return _hash({"profile_digest": profile.content_digest(), "episode": self.payload()})


def _grid_image(level: float, marker: int) -> tuple[tuple[float, ...], ...]:
    canvas = np.full((8, 8), level, dtype=np.float64)
    for row in range(2):
        for column in range(2):
            canvas[row, (marker + column) % 8] = 1.0 - level
    return tuple(tuple(_round(value) for value in row) for row in canvas)


def _draft(
    *,
    frame: int,
    timestamp: float,
    level: float,
    marker: int,
) -> Frame:
    return Frame(frame=frame, timestamp=timestamp, image=_grid_image(level, marker))


def _camera_series(
    levels: tuple[float, ...],
    markers: tuple[int, ...],
    times: tuple[float, ...] = SAMPLE_TIMES,
) -> dict[str, tuple[Frame, ...]]:
    frames: dict[str, tuple[Frame, ...]] = {}
    for camera, level in zip(CAMERAS, levels, strict=True):
        frames[camera] = tuple(
            _draft(
                frame=round(timestamp * FPS),
                timestamp=timestamp,
                level=level,
                marker=markers[index],
            )
            for index, timestamp in enumerate(times)
        )
    return frames


def _identities(frames: dict[str, tuple[Frame, ...]]) -> dict[str, Identity]:
    return {
        camera: Identity(
            frame=IDENTITY_FRAME,
            timestamp=frames[camera][IDENTITY_FRAME].timestamp,
            image=frames[camera][IDENTITY_FRAME].image,
        )
        for camera in frames
    }


def _arrays(
    source_count: int,
    *,
    pose_jump_at: int | None = None,
    pose_jump_delta: float = 0.7,
    range_peak_at: int | None = None,
    range_peak_value: float = 2.0,
    gripper_command_at: int | None = None,
) -> tuple[tuple[tuple[float, ...], ...], tuple[tuple[float, ...], ...]]:
    states = np.zeros((source_count, STATE_DIMENSIONS), dtype=np.float64)
    actions = np.zeros((source_count, STATE_DIMENSIONS), dtype=np.float64)
    indices = np.arange(source_count, dtype=np.float64)
    states[:, POSE_INDEX] = 0.001 * indices
    states[:, RANGE_INDEX] = 0.002 * indices
    states[:, GRIPPER_INDEX] = 0.005 * indices
    if pose_jump_at is not None:
        states[pose_jump_at:, POSE_INDEX] += pose_jump_delta
    if range_peak_at is not None:
        states[range_peak_at, RANGE_INDEX] = range_peak_value
    if gripper_command_at is not None:
        states[:, GRIPPER_INDEX] = 0.0
        actions[gripper_command_at:, GRIPPER_INDEX] = 1.0
    return (
        tuple(tuple(_round(value) for value in row) for row in states),
        tuple(tuple(_round(value) for value in row) for row in actions),
    )


def _source_timestamps(source_count: int, gap_at: int | None = None) -> tuple[float, ...]:
    timestamps = np.arange(source_count, dtype=np.float64) / FPS
    if gap_at is not None:
        timestamps[gap_at + 1 :] += 2.0 / FPS
    return tuple(_round(value) for value in timestamps)


def _episode(
    *,
    states: tuple[tuple[float, ...], ...],
    actions: tuple[tuple[float, ...], ...],
    timestamps: tuple[float, ...],
    duration_seconds: float = VIDEO_SPAN_SECONDS,
    video_span_seconds: float = VIDEO_SPAN_SECONDS,
    timebase_span_seconds: float = VIDEO_SPAN_SECONDS,
    tasks: tuple[str, ...] = (CLEAN_INSTRUCTION,),
    frames: dict[str, tuple[Frame, ...]] | None = None,
    identities: dict[str, Identity] | None = None,
    unit: str | None = "m",
    axis: str | None = "x",
    extrinsic: dict[str, float] | None | object = _UNSET,
    language: str | None = "en",
    task_type: str | None = "pick",
    declaration_languages: tuple[str | None, ...] | None = None,
    declaration_task_types: tuple[str | None, ...] | None = None,
    expected: dict[str, Any] | None = None,
) -> FixtureEpisode:
    camera_frames = frames if frames is not None else _camera_series(_LEVELS, _MARKERS)
    if extrinsic is _UNSET:
        declarations: dict[str, float] | None = {"roll": 0.0}
    else:
        declarations = extrinsic  # type: ignore[assignment]
    return FixtureEpisode(
        timestamps=timestamps,
        states=states,
        actions=actions,
        duration_seconds=duration_seconds,
        video_span_seconds=video_span_seconds,
        timebase_span_seconds=timebase_span_seconds,
        tasks=tasks,
        camera_frames=camera_frames,
        camera_identities=identities if identities is not None else _identities(camera_frames),
        unit=unit,
        axis=axis,
        extrinsic=declarations,
        language=language,
        task_type=task_type,
        declaration_languages=declaration_languages,
        declaration_task_types=declaration_task_types,
        expected=expected or {"status": "passed", "codes": []},
    )


def full_profile() -> FieldRuleProfile:
    """The single resolved profile every fixture records."""
    return FieldRuleProfile.model_validate(
        {
            "profile_id": "fixture-dictionary",
            "version": "1",
            "cameras": {
                "primary_camera": CAMERA_LEFT,
                "cameras": {camera: {"reference_frame": IDENTITY_FRAME} for camera in CAMERAS},
                "similarity_threshold": 0.8,
                "ambiguity_margin": 0.05,
                "min_covarying_samples": 3,
                "min_covariation_correlation": 0.5,
                "motion_similarity_delta": 0.002,
            },
            "timing": {
                "reference_timebase": "episode_duration",
                "speed_ratio_tolerance": 0.05,
                "dropped_frame_gap_multiple": 2.0,
                "repeated_frame_similarity": 0.99,
                "repeated_frame_min_run": 2,
                "repeated_frame_motion_delta": 0.002,
                "expected_frame_interval_seconds": 1.0 / FPS,
                "min_sampling_fps": 1.0,
            },
            "signals": [
                {
                    "path": "observation.state",
                    "indices": [POSE_INDEX],
                    "semantics": "pose",
                    "step_threshold": 0.5,
                    "step_window_frames": 1,
                },
                {
                    "path": "observation.state",
                    "indices": [GRIPPER_INDEX],
                    "semantics": "gripper",
                    "position_tolerance": 0.01,
                    "freeze_duration_seconds": 0.2,
                    "command_path": "action",
                    "command_indices": [GRIPPER_INDEX],
                    "command_delta": 0.5,
                },
                {
                    "path": "action",
                    "indices": [GRIPPER_INDEX],
                    "semantics": "gripper_command",
                },
            ],
            "metadata": [
                {
                    "path": "observation.state",
                    "indices": [POSE_INDEX],
                    "expected_unit": "m",
                    "expected_axis": "x",
                    "required_declarations": ["unit", "axis"],
                },
                {
                    "path": "observation.state",
                    "indices": [RANGE_INDEX],
                    "range": {"min": -1.0, "max": 1.0},
                },
                {
                    "path": "observation.state",
                    "indices": [EXTRINSIC_INDEX],
                    "extrinsic": {"expected": {"roll": 0.0}, "tolerance": 0.01},
                    "required_declarations": ["extrinsic"],
                },
            ],
            "instructions": {
                "rules": [
                    {
                        "id": "pick_cup",
                        "language": "en",
                        "task_type": "pick",
                        "forms": [CLEAN_INSTRUCTION],
                    },
                    {
                        "id": "place_cup",
                        "language": "en",
                        "task_type": "place",
                        "forms": [CONFLICT_INSTRUCTION],
                    },
                ],
                "incompatible_pairs": [["pick_cup", "place_cup"]],
            },
        }
    )


# ---------------------------------------------------------------------------
# Recipes. Each returns the fixture inputs plus the expected finding coordinates.
# ---------------------------------------------------------------------------


def _clean(ordinal: int) -> FixtureEpisode:
    rotation = ordinal % len(CAMERAS)
    levels = _LEVELS[rotation:] + _LEVELS[:rotation]
    markers = _MARKERS[rotation:] + _MARKERS[:rotation]
    amplitude = 0.001 * (1 + ordinal % 3)
    states, actions = _arrays(SOURCE_COUNT)
    adjusted_states = tuple(
        (round(amplitude * index, _PRECISION),)
        + tuple(row[1:])
        for index, row in enumerate(states)
    )
    return _episode(
        states=adjusted_states,
        actions=actions,
        timestamps=_source_timestamps(SOURCE_COUNT),
        frames=_camera_series(levels, markers),
    )


def _camera_swap(pair: tuple[str, str], orientation: str) -> FixtureEpisode:
    frames = _camera_series(_LEVELS, _MARKERS)
    identities = _identities(frames)
    first, second = pair
    swapped = dict(frames)
    swapped[first] = frames[second]
    swapped[second] = frames[first]
    states, actions = _arrays(SOURCE_COUNT)
    return _episode(
        states=states,
        actions=actions,
        timestamps=_source_timestamps(SOURCE_COUNT),
        frames=swapped,
        identities=identities,
        expected={
            "status": "finding",
            "code": "camera_stream_swap",
            "cameras": [first, second],
            "interval": [SAMPLE_TIMES[0], SAMPLE_TIMES[-1]],
            "orientation": orientation,
        },
    )


def _camera_duplicate(pair: tuple[str, str], label: str) -> FixtureEpisode:
    frames = _camera_series(_LEVELS, _MARKERS)
    first, second = pair
    duplicated = dict(frames)
    duplicated[second] = frames[first]
    identities = _identities(frames)
    identities[second] = replace(identities[first])
    states, actions = _arrays(SOURCE_COUNT)
    return _episode(
        states=states,
        actions=actions,
        timestamps=_source_timestamps(SOURCE_COUNT),
        frames=duplicated,
        identities=identities,
        expected={
            "status": "finding",
            "code": "camera_stream_duplicate",
            "cameras": [first, second],
            "interval": [SAMPLE_TIMES[0], SAMPLE_TIMES[-1]],
            "label": label,
        },
    )


def _video_speed(ratio: float) -> FixtureEpisode:
    span = VIDEO_SPAN_SECONDS / ratio
    source_count = round(span * FPS) + 1
    states, actions = _arrays(source_count)
    return _episode(
        states=states,
        actions=actions,
        timestamps=_source_timestamps(source_count),
        duration_seconds=span,
        video_span_seconds=span,
        timebase_span_seconds=VIDEO_SPAN_SECONDS,
        expected={
            "status": "finding",
            "code": "video_speed_change",
            "camera": CAMERA_LEFT,
            "interval": [0.0, round(span, _PRECISION)],
            "ratio": ratio,
        },
    )


def _video_dropped(gap_at: int, gap_multiple: int = 3) -> FixtureEpisode:
    states, actions = _arrays(SOURCE_COUNT)
    timestamps = list(_source_timestamps(SOURCE_COUNT))
    shift = (gap_multiple - 1) / FPS
    timestamps = [
        round(value + (shift if index > gap_at else 0.0), _PRECISION)
        for index, value in enumerate(timestamps)
    ]
    return _episode(
        states=states,
        actions=actions,
        timestamps=tuple(timestamps),
        expected={
            "status": "finding",
            "code": "video_dropped_frames",
            "camera": CAMERA_LEFT,
            "interval": [timestamps[gap_at], timestamps[gap_at + 1]],
            "gap_index": gap_at,
        },
    )


def _video_repeated(run_start: int = 2) -> FixtureEpisode:
    markers = list(_MARKERS)
    for offset in range(3):
        markers[run_start + offset] = 3
    states, actions = _arrays(SOURCE_COUNT)
    frames = _camera_series(_LEVELS, tuple(markers))
    return _episode(
        states=states,
        actions=actions,
        timestamps=_source_timestamps(SOURCE_COUNT),
        frames=frames,
        expected={
            "status": "finding",
            "code": "video_repeated_frames",
            "camera": CAMERA_LEFT,
            "interval": [SAMPLE_TIMES[run_start], SAMPLE_TIMES[run_start + 2]],
            "run_start": run_start,
        },
    )


def _signal_pose_jump(jump_at: int, delta: float = 0.7) -> FixtureEpisode:
    states, actions = _arrays(SOURCE_COUNT, pose_jump_at=jump_at, pose_jump_delta=delta)
    return _episode(
        states=states,
        actions=actions,
        timestamps=_source_timestamps(SOURCE_COUNT),
        expected={
            "status": "finding",
            "code": "action_jump",
            "signal": "observation.state",
            "interval": [
                round((jump_at - 1) / FPS, _PRECISION),
                round(jump_at / FPS, _PRECISION),
            ],
            "jump_at": jump_at,
        },
    )


def _signal_gripper_frozen(command_at: int) -> FixtureEpisode:
    states, actions = _arrays(SOURCE_COUNT, gripper_command_at=command_at)
    return _episode(
        states=states,
        actions=actions,
        timestamps=_source_timestamps(SOURCE_COUNT),
        expected={
            "status": "finding",
            "code": "gripper_frozen",
            "signal": "observation.state",
            "interval": [
                round(command_at / FPS, _PRECISION),
                round((SOURCE_COUNT - 1) / FPS, _PRECISION),
            ],
            "command_at": command_at,
        },
    )


def _metadata(**overrides: Any) -> FixtureEpisode:
    states, actions = _arrays(SOURCE_COUNT)
    if overrides.pop("out_of_range", False):
        states = tuple(
            row[:RANGE_INDEX] + (2.0,) + row[RANGE_INDEX + 1 :]
            if index == 12
            else row
            for index, row in enumerate(states)
        )
    expected = overrides.pop("expected")
    return _episode(
        states=states,
        actions=actions,
        timestamps=_source_timestamps(SOURCE_COUNT),
        expected=expected,
        **overrides,
    )


def _instruction(
    texts: tuple[str, ...],
    language: str | None,
    task_type: str | None,
    expected: dict[str, Any],
    declaration_languages: tuple[str | None, ...] | None = None,
    declaration_task_types: tuple[str | None, ...] | None = None,
) -> FixtureEpisode:
    states, actions = _arrays(SOURCE_COUNT)
    return _episode(
        states=states,
        actions=actions,
        timestamps=_source_timestamps(SOURCE_COUNT),
        tasks=texts,
        language=language,
        task_type=task_type,
        declaration_languages=declaration_languages,
        declaration_task_types=declaration_task_types,
        expected=expected,
    )


Recipe = Callable[..., FixtureEpisode]

RECIPES: dict[str, Recipe] = {
    "clean": _clean,
    "camera_swap": _camera_swap,
    "camera_duplicate": _camera_duplicate,
    "video_speed": _video_speed,
    "video_dropped": _video_dropped,
    "video_repeated": _video_repeated,
    "signal_pose_jump": _signal_pose_jump,
    "signal_gripper_frozen": _signal_gripper_frozen,
    "metadata": _metadata,
    "instruction": _instruction,
}


def build_fixture(entry: dict[str, Any]) -> tuple[FixtureEpisode, FieldRuleProfile]:
    """Rebuild one fixture from its manifest entry."""
    recipe = RECIPES[entry["injection"]["recipe"]]
    parameters = dict(entry["injection"]["parameters"])
    if entry["injection"]["recipe"] == "camera_swap":
        parameters["pair"] = tuple(parameters["pair"])
    if entry["injection"]["recipe"] == "camera_duplicate":
        parameters["pair"] = tuple(parameters["pair"])
    if entry["injection"]["recipe"] == "instruction":
        parameters["texts"] = tuple(parameters["texts"])
    episode = recipe(**parameters)
    profile = full_profile()
    if episode.input_hash(profile) != entry["input_hash"]:
        raise ValueError(
            f"fixture {entry['fixture_id']} does not reproduce its recorded input hash"
        )
    if profile.content_digest() != entry["profile"]["digest"]:
        raise ValueError(f"fixture {entry['fixture_id']} profile digest does not match")
    return episode, profile


# ---------------------------------------------------------------------------
# Manifest construction
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FixtureSpec:
    fixture_id: str
    check_id: str
    defect_class: str
    split: str
    recipe: str
    parameters: dict[str, Any]
    suite: str | None = None


def _camera_entry(
    fixture_id: str,
    check_id: str,
    defect_class: str,
    recipe: str,
    parameters: dict[str, Any],
) -> FixtureSpec:
    return FixtureSpec(
        fixture_id=fixture_id,
        check_id=check_id,
        defect_class=defect_class,
        split="injected",
        recipe=recipe,
        parameters=parameters,
    )


def _specs(clean_count: int = CLEAN_CONTROL_COUNT) -> list[FixtureSpec]:
    specs: list[FixtureSpec] = []

    def add(
        check_id: str,
        defect_class: str,
        recipe: str,
        count: int,
        parameters: Callable[[int], dict[str, Any]],
        prefix: str,
        suite: str | None = None,
    ) -> None:
        for index in range(count):
            specs.append(
                FixtureSpec(
                    fixture_id=f"{prefix}-{index:03d}",
                    check_id=check_id,
                    defect_class=defect_class,
                    split="injected",
                    recipe=recipe,
                    parameters=parameters(index),
                    suite=suite,
                )
            )

    for index in range(12):
        specs.append(
            _camera_entry(
                f"camera-swap-lr-{index:03d}",
                "camera_stream",
                "camera_swap_left_right",
                "camera_swap",
                {"pair": [CAMERA_LEFT, CAMERA_RIGHT], "orientation": "left_right"},
            )
        )
    for index in range(12):
        specs.append(
            _camera_entry(
                f"camera-swap-fb-{index:03d}",
                "camera_stream",
                "camera_swap_front_back",
                "camera_swap",
                {"pair": [CAMERA_FRONT, CAMERA_BACK], "orientation": "front_back"},
            )
        )
    for index in range(24):
        pair = [CAMERA_LEFT, CAMERA_RIGHT] if index % 2 == 0 else [CAMERA_FRONT, CAMERA_BACK]
        specs.append(
            _camera_entry(
                f"camera-duplicate-{index:03d}",
                "camera_stream",
                "camera_duplicate",
                "camera_duplicate",
                {"pair": pair, "label": "duplicate"},
            )
        )

    add(
        "video_timing",
        "video_speed_1_2",
        "video_speed",
        10,
        lambda index: {"ratio": 1.2},
        "video-speed-1-2",
    )
    add(
        "video_timing",
        "video_speed_1_5",
        "video_speed",
        10,
        lambda index: {"ratio": 1.5},
        "video-speed-1-5",
    )
    add(
        "video_timing",
        "video_speed_2_0",
        "video_speed",
        10,
        lambda index: {"ratio": 2.0},
        "video-speed-2-0",
    )
    add(
        "video_timing",
        "video_dropped_frames",
        "video_dropped",
        14,
        lambda index: {"gap_at": 30 + 7 * index},
        "video-dropped",
    )
    add(
        "video_timing",
        "video_repeated_frames",
        "video_repeated",
        12,
        lambda index: {"run_start": 2},
        "video-repeated",
    )

    add(
        "signal_integrity",
        "pose_jump",
        "signal_pose_jump",
        20,
        lambda index: {"jump_at": 30 + 4 * index, "delta": 0.7},
        "signal-pose-jump",
    )
    add(
        "signal_integrity",
        "frozen_gripper",
        "signal_gripper_frozen",
        20,
        lambda index: {"command_at": 60 + 3 * index},
        "signal-gripper-frozen",
    )

    add(
        "field_metadata",
        "wrong_unit",
        "metadata",
        20,
        lambda index: {
            "unit": "mm",
            "expected": {
                "status": "finding",
                "code": "field_unit_mismatch",
                "signal": "observation.state",
                "interval": None,
            },
        },
        "metadata-unit",
    )
    add(
        "field_metadata",
        "out_of_range_value",
        "metadata",
        20,
        lambda index: {
            "out_of_range": True,
            "expected": {
                "status": "finding",
                "code": "extreme_value",
                "signal": "observation.state",
                "interval": [round(12 / FPS, _PRECISION), round(12 / FPS, _PRECISION)],
            },
        },
        "metadata-range",
    )
    add(
        "field_metadata",
        "wrong_axis",
        "metadata",
        12,
        lambda index: {
            "axis": "y",
            "expected": {
                "status": "finding",
                "code": "field_axis_mismatch",
                "signal": "observation.state",
                "interval": None,
            },
        },
        "metadata-axis",
    )
    add(
        "field_metadata",
        "extrinsic_mismatch",
        "metadata",
        12,
        lambda index: {
            "extrinsic": {"roll": 0.5},
            "expected": {
                "status": "finding",
                "code": "extrinsic_mismatch",
                "signal": "observation.state",
                "interval": None,
            },
        },
        "metadata-extrinsic",
    )
    add(
        "field_metadata",
        "missing_declaration",
        "metadata",
        12,
        lambda index: {
            "unit": None,
            "axis": None,
            "extrinsic": None,
            "expected": {
                "status": "finding",
                "code": "field_metadata_missing",
                "signal": "observation.state",
                "interval": None,
            },
        },
        "metadata-missing",
    )

    def language_parameters(_index: int) -> dict[str, Any]:
        return {
            "texts": [CLEAN_INSTRUCTION],
            "language": "fr",
            "task_type": "pick",
            "expected": {
                "status": "finding",
                "code": "instruction_language_mismatch",
                "episode_id": "0",
            },
        }

    def task_parameters(_index: int) -> dict[str, Any]:
        return {
            "texts": [CLEAN_INSTRUCTION],
            "language": "en",
            "task_type": "place",
            "expected": {
                "status": "finding",
                "code": "instruction_task_mismatch",
                "episode_id": "0",
            },
        }

    def conflict_parameters(_index: int) -> dict[str, Any]:
        return {
            "texts": [CLEAN_INSTRUCTION, CONFLICT_INSTRUCTION],
            "language": "en",
            "task_type": "pick",
            "declaration_languages": ["en", "en"],
            "declaration_task_types": ["pick", "place"],
            "expected": {
                "status": "finding",
                "code": "instruction_conflict",
                "episode_id": "0",
            },
        }

    instruction_sets = (
        ("instruction_language", language_parameters, "instruction-language"),
        ("instruction_task_type", task_parameters, "instruction-task"),
        ("instruction_conflict", conflict_parameters, "instruction-conflict"),
    )
    for defect_class, parameters, prefix in instruction_sets:
        add("instruction_consistency", defect_class, "instruction", 10, parameters, prefix)
        add(
            "instruction_consistency",
            defect_class,
            "instruction",
            20,
            parameters,
            f"{prefix}-suite",
            suite="instruction-consistency",
        )

    for index in range(clean_count):
        specs.append(
            FixtureSpec(
                fixture_id=f"clean-{index:03d}",
                check_id="all",
                defect_class="clean_control",
                split="clean_control",
                recipe="clean",
                parameters={"ordinal": index},
                suite=None,
            )
        )
    return specs


def _entry(spec: FixtureSpec, seed: int) -> dict[str, Any]:
    episode = RECIPES[spec.recipe](**spec.parameters)
    profile = full_profile()
    return {
        "fixture_id": spec.fixture_id,
        "check_id": spec.check_id,
        "defect_class": spec.defect_class,
        "split": spec.split,
        "suite": spec.suite,
        "generator": {"name": GENERATOR_NAME, "version": GENERATOR_VERSION, "seed": seed},
        "injection": {"recipe": spec.recipe, "parameters": spec.parameters},
        "input_hash": episode.input_hash(profile),
        "profile": {
            "profile_id": profile.profile_id,
            "version": profile.version,
            "digest": profile.content_digest(),
        },
        "expected": episode.expected,
    }


def build_manifest(seed: int, clean_count: int = CLEAN_CONTROL_COUNT) -> dict[str, Any]:
    fixtures = [_entry(spec, seed) for spec in _specs(clean_count)]
    by_check: dict[str, int] = {}
    by_class: dict[str, int] = {}
    for fixture in fixtures:
        if fixture["split"] != "injected":
            continue
        by_check[fixture["check_id"]] = by_check.get(fixture["check_id"], 0) + 1
        by_class[fixture["defect_class"]] = by_class.get(fixture["defect_class"], 0) + 1
    return {
        "manifest_version": MANIFEST_VERSION,
        "generator": {
            "name": GENERATOR_NAME,
            "version": GENERATOR_VERSION,
            "seed": seed,
            "clean_control_count": clean_count,
        },
        "counts": {
            "injected": sum(by_check.values()),
            "clean_control": sum(1 for item in fixtures if item["split"] == "clean_control"),
            "by_check": dict(sorted(by_check.items())),
            "by_defect_class": dict(sorted(by_class.items())),
        },
        "fixtures": fixtures,
    }


def write_manifest(manifest: dict[str, Any], path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target


def load_manifest(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Evaluation helpers used by the acceptance tests and report
# ---------------------------------------------------------------------------


def _frames(frames: tuple[Frame, ...]) -> tuple[CameraFrameSample, ...]:
    return tuple(
        CameraFrameSample(
            frame=frame.frame,
            timestamp=frame.timestamp,
            image=np.asarray(frame.image, dtype=np.float64),
        )
        for frame in frames
    )


def _views(episode: FixtureEpisode) -> dict[str, CameraStreamView]:
    views: dict[str, CameraStreamView] = {}
    for camera in CAMERAS:
        if camera not in episode.camera_frames:
            continue
        identity = episode.camera_identities.get(camera)
        views[camera] = CameraStreamView(
            camera=camera,
            frames=_frames(episode.camera_frames[camera]),
            identity=(
                None
                if identity is None
                else CameraIdentityReference(
                    frame=identity.frame,
                    timestamp=identity.timestamp,
                    image=np.asarray(identity.image, dtype=np.float64),
                )
            ),
        )
    return views


def _series(episode: FixtureEpisode) -> list[SignalSeries]:
    states = SignalSeries(
        path="observation.state",
        timestamps=episode.timestamps,
        values=episode.states,
        unit=episode.unit,
        axis=episode.axis,
        extrinsic=episode.extrinsic,
    )
    actions = SignalSeries(
        path="action",
        timestamps=episode.timestamps,
        values=episode.actions,
    )
    return [states, actions]


def _instruction_episode(episode: FixtureEpisode) -> InstructionEpisode:
    declarations = tuple(
        InstructionDeclaration(
            text=text,
            reference=f"episodes/0/tasks/{position}",
            language=(
                episode.language
                if episode.declaration_languages is None
                else episode.declaration_languages[position]
            ),
            task_type=(
                episode.task_type
                if episode.declaration_task_types is None
                else episode.declaration_task_types[position]
            ),
        )
        for position, text in enumerate(episode.tasks)
    )
    return InstructionEpisode(episode_id="0", instructions=declarations)


def episode_check_data(episode: FixtureEpisode) -> EpisodeCheckData:
    """Adapt a fixture to the inputs the composed check runner consumes."""
    return EpisodeCheckData(
        episode_index=0,
        states=np.asarray(episode.states, dtype=np.float64),
        actions=np.asarray(episode.actions, dtype=np.float64),
        timestamps=episode.timestamps,
        duration_seconds=episode.timebase_span_seconds,
        tasks=episode.tasks,
        camera_frames={
            camera: _frames(frames) for camera, frames in episode.camera_frames.items()
        },
        camera_identities={
            camera: CameraIdentityReference(
                frame=identity.frame,
                timestamp=identity.timestamp,
                image=np.asarray(identity.image, dtype=np.float64),
            )
            for camera, identity in episode.camera_identities.items()
        },
        camera_spans={camera: episode.video_span_seconds for camera in episode.camera_frames},
        freeze=None,
        signal_declarations={
            "observation.state": SignalDeclaration(
                unit=episode.unit,
                axis=episode.axis,
                extrinsic=episode.extrinsic,
            ),
            "action": SignalDeclaration(),
        },
        instruction_language=episode.language,
        instruction_task_type=episode.task_type,
    )


def evaluate_manifest(
    manifest: dict[str, Any],
    store: DeclarationSnapshotStore,
) -> list[tuple[dict[str, Any], list[Any]]]:
    """Evaluate every manifest entry and return its results in manifest order."""
    runs: list[tuple[dict[str, Any], list[Any]]] = []
    for entry in manifest["fixtures"]:
        results, _episode, _profile = evaluate_entry(entry, store)
        runs.append((entry, results))
    return runs


def evaluate_entry(
    entry: dict[str, Any],
    store: DeclarationSnapshotStore,
) -> tuple[list[Any], FixtureEpisode, FieldRuleProfile]:
    """Run the entry's check (or all checks for a clean control)."""
    episode, profile = build_fixture(entry)
    check_id = entry["check_id"]
    results: list[Any] = []
    if check_id in ("camera_stream", "all"):
        results.append(evaluate_camera_stream_check(_views(episode), profile))
    if check_id in ("video_timing", "all"):
        source = [
            FrameTimestamp(index, timestamp)
            for index, timestamp in enumerate(episode.timestamps)
        ]
        timebase = TimebaseReference(
            source="episode_duration",
            span_seconds=episode.timebase_span_seconds,
            sample_count=len(episode.timestamps),
        )
        for camera in sorted(episode.camera_frames):
            results.append(
                evaluate_video_timing_check(
                    frame_timestamps=source,
                    sampled_frames=tuple(
                        SampledFrame(
                            frame=frame.frame,
                            timestamp=frame.timestamp,
                            image=np.asarray(frame.image, dtype=np.float64),
                        )
                        for frame in episode.camera_frames[camera]
                    ),
                    timebase=timebase,
                    video_span_seconds=episode.video_span_seconds,
                    profile=profile,
                    camera=camera,
                )
            )
    if check_id in ("signal_integrity", "all"):
        results.append(evaluate_signal_integrity_check(profile, _series(episode)))
    if check_id in ("field_metadata", "all"):
        results.append(
            evaluate_field_metadata_check(profile, _series(episode), snapshot_store=store)
        )
    if check_id in ("instruction_consistency", "all"):
        results.append(
            evaluate_instruction_consistency_check(
                profile,
                [_instruction_episode(episode)],
                snapshot_store=store,
            )
        )
    return results, episode, profile


# ---------------------------------------------------------------------------
# Acceptance report
# ---------------------------------------------------------------------------

CHECK_IDS: tuple[str, ...] = (
    "camera_stream",
    "video_timing",
    "signal_integrity",
    "field_metadata",
    "instruction_consistency",
)

TARGET_ROWS: tuple[dict[str, Any], ...] = (
    {
        "label": "camera swap, left/right and front/back",
        "classes": ("camera_swap_left_right", "camera_swap_front_back"),
        "minimum": 20,
        "check_id": "camera_stream",
        "requirement": "100% detected",
        "threshold": 1.0,
    },
    {
        "label": "camera duplicate",
        "classes": ("camera_duplicate",),
        "minimum": 20,
        "check_id": "camera_stream",
        "requirement": "100% detected",
        "threshold": 1.0,
    },
    {
        "label": "speed change 1.2x",
        "classes": ("video_speed_1_2",),
        "minimum": 10,
        "check_id": "video_timing",
        "requirement": "100% detected",
        "threshold": 1.0,
    },
    {
        "label": "speed change 1.5x",
        "classes": ("video_speed_1_5",),
        "minimum": 10,
        "check_id": "video_timing",
        "requirement": "100% detected",
        "threshold": 1.0,
    },
    {
        "label": "speed change 2x",
        "classes": ("video_speed_2_0",),
        "minimum": 10,
        "check_id": "video_timing",
        "requirement": "100% detected",
        "threshold": 1.0,
    },
    {
        "label": "dropped frames",
        "classes": ("video_dropped_frames",),
        "minimum": 10,
        "check_id": "video_timing",
        "requirement": "100% detected",
        "threshold": 1.0,
    },
    {
        "label": "repeated frames",
        "classes": ("video_repeated_frames",),
        "minimum": 10,
        "check_id": "video_timing",
        "requirement": "100% detected",
        "threshold": 1.0,
    },
    {
        "label": "pose jump",
        "classes": ("pose_jump",),
        "minimum": 20,
        "check_id": "signal_integrity",
        "requirement": "recall at least 95%",
        "threshold": 0.95,
    },
    {
        "label": "frozen gripper",
        "classes": ("frozen_gripper",),
        "minimum": 20,
        "check_id": "signal_integrity",
        "requirement": "recall at least 95%",
        "threshold": 0.95,
    },
    {
        "label": "wrong unit",
        "classes": ("wrong_unit",),
        "minimum": 20,
        "check_id": "field_metadata",
        "requirement": "100% detected",
        "threshold": 1.0,
    },
    {
        "label": "out-of-range value",
        "classes": ("out_of_range_value",),
        "minimum": 20,
        "check_id": "field_metadata",
        "requirement": "100% detected",
        "threshold": 1.0,
    },
    {
        "label": "axis, extrinsic, missing declaration - axis",
        "classes": ("wrong_axis",),
        "minimum": 10,
        "check_id": "field_metadata",
        "requirement": "all constructed cases detected",
        "threshold": 1.0,
    },
    {
        "label": "axis, extrinsic, missing declaration - extrinsic",
        "classes": ("extrinsic_mismatch",),
        "minimum": 10,
        "check_id": "field_metadata",
        "requirement": "all constructed cases detected",
        "threshold": 1.0,
    },
    {
        "label": "axis, extrinsic, missing declaration - missing declaration",
        "classes": ("missing_declaration",),
        "minimum": 10,
        "check_id": "field_metadata",
        "requirement": "all constructed cases detected",
        "threshold": 1.0,
    },
    {
        "label": "instruction language",
        "classes": ("instruction_language",),
        "minimum": 10,
        "check_id": "instruction_consistency",
        "requirement": "100% detected",
        "threshold": 1.0,
    },
    {
        "label": "instruction task type",
        "classes": ("instruction_task_type",),
        "minimum": 10,
        "check_id": "instruction_consistency",
        "requirement": "100% detected",
        "threshold": 1.0,
    },
    {
        "label": "instruction conflict",
        "classes": ("instruction_conflict",),
        "minimum": 10,
        "check_id": "instruction_consistency",
        "requirement": "100% detected",
        "threshold": 1.0,
    },
)

INSTRUCTION_SUITE = "instruction-consistency"
UNVERIFIED_NOTES: tuple[dict[str, str], ...] = (
    {
        "target": "production accuracy",
        "reason": (
            "Every count in this report comes from constructed fixtures; no production "
            "dataset or gold set was measured, so no production accuracy is claimed."
        ),
    },
    {
        "target": "eight-dimension standard conformity",
        "reason": (
            "The eight-dimension standard text and thresholds are not verified here; this "
            "report makes no conformity claim."
        ),
    },
    {
        "target": "front/back camera semantics",
        "reason": (
            "Front/back exchange is simulated as a configured view pair. Production still "
            "needs an independent per-camera identity reference; semantic orientation is not "
            "inferred."
        ),
    },
    {
        "target": "freeze and static-scene precedence",
        "reason": (
            "Freeze precedence, static-scene indeterminate outcomes and unavailable evidence "
            "are covered by the detector fixtures and unit tests, not by the constructed "
            "recall targets in this report."
        ),
    },
)


def _expected_code(entry: dict[str, Any]) -> str:
    return entry["expected"]["code"]


def _entry_findings(results: list[Any]) -> list[Any]:
    return [finding for result in results for finding in getattr(result, "findings", ())]


def build_acceptance_report(
    manifest: dict[str, Any],
    runs: list[tuple[dict[str, Any], list[Any]]],
) -> dict[str, Any]:
    """Summarize recall, clean-control false positives and unverified targets."""
    by_id = {entry["fixture_id"]: results for entry, results in runs}
    fixtures = manifest["fixtures"]
    targets: list[dict[str, Any]] = []
    for row in TARGET_ROWS:
        selected = [
            entry
            for entry in fixtures
            if entry["split"] == "injected" and entry["defect_class"] in row["classes"]
        ]
        detected = [
            entry
            for entry in selected
            if _expected_code(entry)
            in {finding.code for finding in _entry_findings(by_id[entry["fixture_id"]])}
        ]
        denominator = len(selected)
        numerator = len(detected)
        recall = numerator / denominator if denominator else 0.0
        status = "met"
        reason = ""
        if denominator < row["minimum"]:
            status = "unverified"
            reason = f"only {denominator} fixture(s), fewer than {row['minimum']}"
        elif recall < row["threshold"]:
            status = "unverified"
            reason = (
                f"detected {numerator} of {denominator} fixture(s), below the "
                f"{row['threshold']:.0%} target"
            )
        targets.append(
            {
                "label": row["label"],
                "check_id": row["check_id"],
                "denominator": denominator,
                "numerator": numerator,
                "recall": recall,
                "requirement": row["requirement"],
                "status": status,
                "reason": reason,
            }
        )

    clean_entries = [entry for entry in fixtures if entry["split"] == "clean_control"]
    clean_controls: list[dict[str, Any]] = []
    for check_id in CHECK_IDS:
        false_positives = 0
        for entry in clean_entries:
            results = [item for item in by_id[entry["fixture_id"]] if item.check_id == check_id]
            if any(getattr(result, "findings", ()) for result in results):
                false_positives += 1
        denominator = len(clean_entries)
        upper_bound = 1.0 - 0.05 ** (1.0 / denominator) if denominator else None
        status = "met"
        reason = ""
        if denominator < CLEAN_CONTROL_COUNT:
            status = "unverified"
            reason = f"only {denominator} clean episode(s), fewer than {CLEAN_CONTROL_COUNT}"
        elif false_positives:
            status = "unverified"
            reason = f"{false_positives} false positive(s) in the clean control set"
        clean_controls.append(
            {
                "check_id": check_id,
                "denominator": denominator,
                "false_positives": false_positives,
                "upper_bound": upper_bound,
                "status": status,
                "reason": reason,
            }
        )

    checks_summary: list[dict[str, Any]] = []
    for check_id in CHECK_IDS:
        selected = [
            entry
            for entry in fixtures
            if entry["split"] == "injected" and entry["check_id"] == check_id
        ]
        detected = sum(
            1
            for entry in selected
            if _expected_code(entry)
            in {finding.code for finding in _entry_findings(by_id[entry["fixture_id"]])}
        )
        control = next(item for item in clean_controls if item["check_id"] == check_id)
        checks_summary.append(
            {
                "check_id": check_id,
                "denominator": len(selected),
                "numerator": detected,
                "clean_denominator": control["denominator"],
                "clean_false_positives": control["false_positives"],
            }
        )

    injected = [entry for entry in fixtures if entry["split"] == "injected"]
    detected_total = sum(
        1
        for entry in injected
        if _expected_code(entry)
        in {finding.code for finding in _entry_findings(by_id[entry["fixture_id"]])}
    )
    suite = [entry for entry in injected if entry.get("suite") == INSTRUCTION_SUITE]
    suite_detected = sum(
        1
        for entry in suite
        if _expected_code(entry)
        in {finding.code for finding in _entry_findings(by_id[entry["fixture_id"]])}
    )
    instruction_defect_classes = sorted(
        {
            entry["defect_class"]
            for entry in injected
            if entry["check_id"] == "instruction_consistency"
        }
    )
    instruction_class_summary = []
    for defect_class in instruction_defect_classes:
        full_class = [
            entry
            for entry in injected
            if entry["check_id"] == "instruction_consistency"
            and entry["defect_class"] == defect_class
        ]
        suite_class = [entry for entry in suite if entry["defect_class"] == defect_class]
        instruction_class_summary.append(
            {
                "defect_class": defect_class,
                "full_denominator": len(full_class),
                "full_numerator": sum(
                    1
                    for entry in full_class
                    if _expected_code(entry)
                    in {
                        finding.code
                        for finding in _entry_findings(by_id[entry["fixture_id"]])
                    }
                ),
                "suite_denominator": len(suite_class),
                "suite_numerator": sum(
                    1
                    for entry in suite_class
                    if _expected_code(entry)
                    in {
                        finding.code
                        for finding in _entry_findings(by_id[entry["fixture_id"]])
                    }
                ),
            }
        )
    aggregate = {
        "injected_denominator": len(injected),
        "injected_numerator": detected_total,
        "injected_recall": detected_total / len(injected) if injected else 0.0,
        "instruction_suite_denominator": len(suite),
        "instruction_suite_numerator": suite_detected,
        "instruction_suite_recall": suite_detected / len(suite) if suite else 0.0,
    }
    unverified = [dict(note) for note in UNVERIFIED_NOTES]
    for target in targets:
        if target["status"] == "unverified":
            unverified.append(
                {
                    "target": target["label"],
                    "reason": target["reason"],
                }
            )
    for control in clean_controls:
        if control["status"] == "unverified":
            unverified.append(
                {
                    "target": f"clean control: {control['check_id']}",
                    "reason": control["reason"],
                }
            )
    if aggregate["injected_recall"] < 0.95:
        unverified.append(
            {
                "target": "aggregate injected recall",
                "reason": (
                    f"detected {aggregate['injected_numerator']} of "
                    f"{aggregate['injected_denominator']} fixture(s), below 95%"
                ),
            }
        )
    if aggregate["instruction_suite_recall"] < 0.90 or aggregate["instruction_suite_denominator"] < 60:
        unverified.append(
            {
                "target": "aggregate instruction suite recall",
                "reason": (
                    f"suite has {aggregate['instruction_suite_denominator']} case(s) and "
                    f"recall {aggregate['instruction_suite_recall']:.1%}; target is at least "
                    "60 cases and 90%"
                ),
            }
        )
    return {
        "generator": manifest["generator"],
        "counts": manifest["counts"],
        "targets": targets,
        "checks": checks_summary,
        "clean_controls": clean_controls,
        "aggregate": aggregate,
        "instruction_defect_classes": instruction_class_summary,
        "unverified": unverified,
    }


def _markdown_table(headers: list[str], rows: list[list[str]]) -> list[str]:
    widths = [
        max(3, len(header), *(len(row[index]) for row in rows))
        for index, header in enumerate(headers)
    ]

    def format_row(cells: list[str]) -> str:
        padded = [cell.ljust(width) for cell, width in zip(cells, widths, strict=True)]
        return "| " + " | ".join(padded) + " |"

    lines = [format_row(headers), format_row(["-" * width for width in widths])]
    lines.extend(format_row(row) for row in rows)
    return lines


def render_acceptance_markdown(report: dict[str, Any]) -> str:
    """Render the acceptance report as deterministic Markdown."""
    generator = report["generator"]
    lines = [
        "# Deterministic quality check acceptance report",
        "",
        (
            "Generated from `tests/acceptance/fixtures/quality_checks_manifest.json` by "
            "`scripts/generate_quality_acceptance_report.py`."
        ),
        "",
        f"- Generator: `{generator['name']}` version `{generator['version']}`",
        f"- Seed: `{generator['seed']}`",
        f"- Injected fixtures: {report['counts']['injected']}",
        f"- Clean-control episodes: {report['counts']['clean_control']}",
        "",
        (
            "> These are constructed-fixture results. This report makes no "
            "production-accuracy claim and no claim of eight-dimension standard conformity."
        ),
        "",
        "## Injection targets",
        "",
    ]
    target_rows = [
        [
            target["label"],
            f"`{target['check_id']}`",
            str(target["denominator"]),
            str(target["numerator"]),
            target["requirement"],
            target["status"],
        ]
        for target in report["targets"]
    ]
    lines.extend(
        _markdown_table(
            ["target", "check", "fixtures", "detected", "requirement", "outcome"],
            target_rows,
        )
    )
    lines.extend(
        [
            "",
            "## Per-check summary",
            "",
        ]
    )
    check_rows = [
        [
            f"`{summary['check_id']}`",
            str(summary["denominator"]),
            str(summary["numerator"]),
            str(summary["clean_denominator"]),
            str(summary["clean_false_positives"]),
        ]
        for summary in report["checks"]
    ]
    lines.extend(
        _markdown_table(
            ["check", "injected fixtures", "detected", "clean controls", "clean false positives"],
            check_rows,
        )
    )
    lines.extend(
        [
            "",
            "## Clean controls",
            "",
        ]
    )
    control_rows = []
    for control in report["clean_controls"]:
        upper = "n/a" if control["upper_bound"] is None else f"{control['upper_bound']:.2%}"
        control_rows.append(
            [
                f"`{control['check_id']}`",
                str(control["denominator"]),
                str(control["false_positives"]),
                upper,
                control["status"],
            ]
        )
    lines.extend(
        _markdown_table(
            ["check", "clean episodes", "false positives", "95% upper bound", "outcome"],
            control_rows,
        )
    )
    lines.extend(
        [
            "",
            "## Instruction consistency by defect class",
            "",
        ]
    )
    instruction_rows = [
        [
            f"`{summary['defect_class']}`",
            str(summary["full_denominator"]),
            str(summary["full_numerator"]),
            str(summary["suite_denominator"]),
            str(summary["suite_numerator"]),
        ]
        for summary in report["instruction_defect_classes"]
    ]
    lines.extend(
        _markdown_table(
            ["defect class", "full cases", "full detected", "suite cases", "suite detected"],
            instruction_rows,
        )
    )
    aggregate = report["aggregate"]
    lines.extend(
        [
            "",
            "## Aggregate",
            "",
            (
                f"- Injected recall: {aggregate['injected_numerator']}/"
                f"{aggregate['injected_denominator']} "
                f"({aggregate['injected_recall']:.1%}), target at least 95%."
            ),
            (
                f"- Instruction suite recall: {aggregate['instruction_suite_numerator']}/"
                f"{aggregate['instruction_suite_denominator']} "
                f"({aggregate['instruction_suite_recall']:.1%}), target at least 60 cases "
                "and 90%."
            ),
            "",
            "## Check semantics exercised",
            "",
            (
                "- **Primary camera precedence**: explicit profile `primary_camera` override, "
                "then dataset-declared `primary_camera`, otherwise `unconfigured`; an unmatched "
                "declaration is never replaced by an arbitrary stream and the source is recorded "
                "in `primary_camera_source`."
            ),
            (
                "- **Motion evidence**: optical flow is estimated from decoded frames with "
                "`source=decoded_frame_block_matching`, `flow_motion_threshold_px` and "
                "`flow_minimum_coverage`; evidence records `status`, `sampled_pairs`, "
                "`evaluated_vectors`, `expected_vectors`, `coverage`, `mean_magnitude_px`, "
                "`moving_fraction`, `motion_detected` and `reason`. Missing or undecodable "
                "frames yield `unavailable`/`indeterminate`; container metadata is never "
                "motion evidence."
            ),
            (
                "- **Stage aggregation**: enabled stages aggregate worst-first by `failed > "
                "unavailable > indeterminate > unconfigured > skipped > review > passed` with "
                "`status_counts` and reasons; `disabled` stages are excluded from the denominator "
                "and only all-`passed` enabled results report `passed`."
            ),
            (
                "- **Historical contradictions**: stored summaries whose stage status disagrees "
                "with per-episode outcomes are flagged on read as `consistency.consistent=false` "
                "with `stored_status`, `expected_status`, `status_counts` and `reasons`; stored "
                "artifacts are not rewritten."
            ),
            "",
            "## Unverified and not claimed",
            "",
        ]
    )
    for note in report["unverified"]:
        lines.append(f"- **{note['target']}**: {note['reason']}")
    lines.append("")
    return "\n".join(lines)


def write_acceptance_report(report: dict[str, Any], path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render_acceptance_markdown(report), encoding="utf-8")
    return target
