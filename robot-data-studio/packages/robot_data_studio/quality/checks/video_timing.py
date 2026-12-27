"""Deterministic video speed, dropped-frame and repeated-frame checks.

The video span is the tested artifact. The speed ratio divides the independently
recorded trajectory or episode time span by that video span, so faster playback
yields a ratio above 1. A timebase derived from the video under test is rejected
as circular instead of being used as evidence.

Dropped frames come from source frame timestamp gaps against the configured
expected frame interval. Repetition comes from consecutive sampled-frame
similarity, but a repeated run also needs differing frames outside the run;
otherwise a genuinely static scene is reported ``indeterminate``. A run that the
visual-quality stage reports as ``freeze`` is suppressed here.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Literal

import numpy as np

from robot_data_studio.quality.field_rules import FieldRuleProfile, TimingRuleProfile

from .image_metrics import (
    frame_change,
    frame_mean_squared_error,
    frame_similarity,
)
from .models import (
    CheckCoverage,
    CheckFrame,
    CheckIdentity,
    CheckMeasurement,
    VideoTimingCheckResult,
    VideoTimingFinding,
    aggregate_status,
)

VIDEO_TIMING_CHECK_ID = "video_timing"
VIDEO_TIMING_CHECK_VERSION = "1.0"
VIDEO_TIMING_SPEED_STAGE = "state_action_alignment"
VIDEO_TIMING_REPEATED_STAGE = "visual_quality"

TimebaseSource = Literal[
    "state_action_timestamps",
    "episode_duration",
    "video_timestamps",
    "video_container",
]
_INDEPENDENT_TIMEBASES = frozenset({"state_action_timestamps", "episode_duration"})
_VIDEO_TIMING_LIMITATION = (
    "Video timing uses sampled frames, source timestamps and the configured timebase; "
    "it does not use dense optical flow or infer playback intent."
)
_FREEZE_MOTION_LIMITATION = (
    "Freeze checks require robot motion evidence; the dataset declares no state/action signals."
)


@dataclass(frozen=True)
class TimebaseReference:
    """An independently recorded time span used to judge the video span."""

    source: TimebaseSource
    span_seconds: float
    sample_count: int = 0

    def __post_init__(self) -> None:
        if self.source not in (
            "state_action_timestamps",
            "episode_duration",
            "video_timestamps",
            "video_container",
        ):
            raise ValueError(f"unknown timebase source {self.source!r}")
        if not math.isfinite(self.span_seconds) or self.span_seconds <= 0:
            raise ValueError("timebase span must be finite and positive")
        if self.sample_count < 0:
            raise ValueError("timebase sample count must be non-negative")


@dataclass(frozen=True)
class FrameTimestamp:
    """A source frame timestamp, independent of the sampled frame images."""

    frame: int
    timestamp: float

    def __post_init__(self) -> None:
        if self.frame < 0:
            raise ValueError("frame index must be non-negative")
        if not math.isfinite(self.timestamp) or self.timestamp < 0:
            raise ValueError("frame timestamp must be finite and non-negative")


@dataclass(frozen=True)
class SampledFrame(FrameTimestamp):
    """A sampled frame with decoded image content."""

    image: np.ndarray


@dataclass(frozen=True)
class FreezeCondition:
    """The visual-quality freeze rule used to suppress repeated-frame findings."""

    mse_threshold: float
    min_run: int = 2
    has_motion: bool = True

    def __post_init__(self) -> None:
        if not math.isfinite(self.mse_threshold) or self.mse_threshold < 0:
            raise ValueError("freeze mse threshold must be finite and non-negative")
        if self.min_run < 2:
            raise ValueError("freeze min run must be at least 2")


@dataclass(frozen=True)
class _Outcome:
    status: Literal["passed", "finding", "indeterminate", "unavailable"]
    findings: tuple[VideoTimingFinding, ...] = ()
    evaluated: bool = False
    samples: int = 0
    notes: tuple[str, ...] = ()


def evaluate_video_timing_check(
    *,
    frame_timestamps: Sequence[FrameTimestamp] | None,
    sampled_frames: Sequence[SampledFrame] | None,
    timebase: TimebaseReference | None,
    video_span_seconds: float | None,
    profile: FieldRuleProfile | None,
    freeze: FreezeCondition | None = None,
    camera: str = "video",
    scope: str = "episode",
    sampling_rate: float | None = None,
    motion_evidence: dict[str, object] | None = None,
) -> VideoTimingCheckResult:
    """Run the video timing checks for one inspected video stream."""
    if not camera.strip():
        raise ValueError("video timing camera must not be empty")
    identity = (
        None
        if profile is None
        else CheckIdentity(
            profile.profile_id,
            profile.version,
            profile.content_digest(),
            dictionary_id=profile.dictionary_id,
            dictionary_version=profile.dictionary_version,
            dictionary_digest=profile.dictionary_digest,
        )
    )
    if profile is None or profile.timing is None:
        return _unconfigured(identity, scope)

    timing = profile.timing
    source_frames = tuple(sorted(frame_timestamps or (), key=lambda item: item.timestamp))
    sampled = tuple(sorted(sampled_frames or (), key=lambda item: item.timestamp))
    rate = sampling_rate
    if rate is None:
        rate = _sampling_rate(sampled) or _sampling_rate(source_frames)
    elif not math.isfinite(rate) or rate <= 0:
        raise ValueError("sampling_rate must be finite and positive")

    speed = _speed_outcome(timing, timebase, video_span_seconds, source_frames, sampled, camera)
    gap = _gap_outcome(timing, source_frames, camera)
    repetition = _repetition_outcome(
        timing,
        sampled,
        freeze,
        camera,
        rate,
        has_source_timestamps=frame_timestamps is not None,
        motion_evidence=motion_evidence,
    )
    outcomes = (speed, gap, repetition)

    findings = tuple(
        sorted(
            (finding for outcome in outcomes for finding in outcome.findings),
            key=lambda finding: (finding.code, finding.interval),
        )
    )
    statuses = [outcome.status for outcome in outcomes]
    if motion_evidence is not None and motion_evidence.get("status") != "available":
        statuses.append("indeterminate")
    if findings:
        statuses.append("finding")
    status = aggregate_status(statuses)
    notes = tuple(note for outcome in outcomes for note in outcome.notes)
    limitations = (
        (_VIDEO_TIMING_LIMITATION, *notes)
        if freeze is None or freeze.has_motion
        else (_VIDEO_TIMING_LIMITATION, _FREEZE_MOTION_LIMITATION, *notes)
    )
    if motion_evidence is not None and motion_evidence.get("reason"):
        limitations = (*limitations, str(motion_evidence["reason"]))
    coverage = CheckCoverage(
        evaluated=sum(1 for outcome in outcomes if outcome.evaluated),
        total=3,
        samples=max(len(source_frames), len(sampled)),
        sampling_rate=rate,
        detail={
            "source_frames": len(source_frames),
            "sampled_frames": len(sampled),
            "findings": len(findings),
            "items": 3,
        },
    )
    return VideoTimingCheckResult(
        check_id=VIDEO_TIMING_CHECK_ID,
        status=status,
        identity=identity,
        scope=scope,  # type: ignore[arg-type]
        reason=_reason(status, findings, speed, gap, repetition),
        coverage=coverage,
        limitations=_unique(limitations),
        findings=findings,
        motion_evidence=motion_evidence,
    )


def _unconfigured(identity: CheckIdentity | None, scope: str) -> VideoTimingCheckResult:
    return VideoTimingCheckResult(
        check_id=VIDEO_TIMING_CHECK_ID,
        status="unconfigured",
        identity=identity,
        scope=scope,  # type: ignore[arg-type]
        reason="no timing rule section is configured",
        coverage=CheckCoverage(evaluated=0, total=3),
    )


def _reason(
    status: str,
    findings: tuple[VideoTimingFinding, ...],
    speed: _Outcome,
    gap: _Outcome,
    repetition: _Outcome,
) -> str:
    if status == "finding":
        counts = {code: 0 for code in ("speed", "dropped", "repeated")}
        for finding in findings:
            if finding.code == "video_speed_change":
                counts["speed"] += 1
            elif finding.code == "video_dropped_frames":
                counts["dropped"] += 1
            else:
                counts["repeated"] += 1
        return (
            f"video timing check found {counts['speed']} speed, {counts['dropped']} "
            f"dropped-frame and {counts['repeated']} repeated-frame finding(s)"
        )
    if status == "indeterminate":
        return (
            "video timing check is indeterminate: sampled-frame repetition or external "
            "motion evidence is inconclusive"
        )
    if status == "unavailable":
        for outcome in (speed, gap, repetition):
            if outcome.status == "unavailable" and outcome.notes:
                return f"video timing check is unavailable: {outcome.notes[0]}"
        return "video timing check is unavailable: required timing evidence is missing"
    if any("reported as freeze" in note for note in repetition.notes):
        return (
            "video timing check has no publishable repeated-frame defect: the candidate run "
            "is reported as freeze by the visual-quality stage"
        )
    return (
        "video timing check passed: the speed ratio is within tolerance, no source-frame "
        "gap exceeds its threshold and no repeated-frame run has independent motion"
    )


def _speed_outcome(
    timing: TimingRuleProfile,
    timebase: TimebaseReference | None,
    video_span_seconds: float | None,
    source_frames: tuple[FrameTimestamp, ...],
    sampled: tuple[SampledFrame, ...],
    camera: str,
) -> _Outcome:
    if timebase is None:
        return _Outcome("unavailable", notes=("no independent trajectory timebase was supplied",))
    if timebase.source not in _INDEPENDENT_TIMEBASES:
        return _Outcome(
            "unavailable",
            notes=(
                (
                    f"timebase source {timebase.source!r} is derived from the video under "
                    "test and cannot serve as independent evidence"
                ),
            ),
        )
    if timebase.source != timing.reference_timebase:
        return _Outcome(
            "unavailable",
            notes=(
                (
                    f"timebase source {timebase.source!r} does not match the configured "
                    f"reference_timebase {timing.reference_timebase!r}"
                ),
            ),
        )

    span = _video_span(video_span_seconds, source_frames)
    if span is None:
        return _Outcome(
            "unavailable",
            notes=("the recorded video span is unavailable",),
        )
    start, end, duration = span
    ratio = timebase.span_seconds / duration
    deviation = abs(ratio - 1.0)
    measurements = [
        CheckMeasurement("speed_ratio", ratio, 1.0),
        CheckMeasurement("speed_ratio_deviation", deviation, timing.speed_ratio_tolerance),
    ]
    notes: list[str] = []
    if timing.motion_estimator is not None:
        motion = _motion_per_second(sampled)
        if motion is None:
            notes.append("the configured frame-content motion estimate could not be computed")
        else:
            measurements.append(CheckMeasurement("frame_content_motion_per_second", motion))
    evidence_frames = _frame_refs(camera, sampled, source_frames)
    if deviation <= timing.speed_ratio_tolerance:
        return _Outcome(
            "passed",
            evaluated=True,
            samples=max(len(source_frames), len(sampled)),
            notes=tuple(notes),
        )
    finding = VideoTimingFinding(
        code="video_speed_change",
        camera=camera,
        interval=(start, end),
        frames=evidence_frames,
        measurements=tuple(measurements),
        summary=(
            f"Recorded video span {duration:.3f}s against the independent "
            f"{timebase.source} span {timebase.span_seconds:.3f}s gives a speed ratio of "
            f"{ratio:.3f}, beyond the configured tolerance "
            f"{timing.speed_ratio_tolerance:.3f}"
        ),
        limitation=(
            "The speed ratio compares the recorded video span with an independent timebase; "
            "frame-content motion is supporting evidence only."
        ),
    )
    return _Outcome(
        "finding",
        findings=(finding,),
        evaluated=True,
        samples=max(len(source_frames), len(sampled)),
        notes=tuple(notes),
    )


def _gap_outcome(
    timing: TimingRuleProfile, frames: tuple[FrameTimestamp, ...], camera: str
) -> _Outcome:
    expected = timing.expected_frame_interval_seconds
    if expected is None:
        return _Outcome(
            "unavailable",
            notes=("the expected frame interval is not configured",),
        )
    if not frames:
        return _Outcome("unavailable", notes=("no source frame timestamps were supplied",))
    for previous, current in pairwise(frames):
        if current.timestamp <= previous.timestamp:
            return _Outcome(
                "unavailable",
                notes=("source frame timestamps are not strictly increasing",),
            )
    intervals = [current.timestamp - previous.timestamp for previous, current in pairwise(frames)]
    median_interval = float(np.median(intervals))
    threshold = expected * timing.dropped_frame_gap_multiple
    if median_interval > threshold:
        return _Outcome(
            "unavailable",
            notes=(
                (
                    "source frame timestamps are sampled more sparsely than the configured "
                    "expected interval, so gaps would be misread as drops"
                ),
            ),
        )

    findings = tuple(
        VideoTimingFinding(
            code="video_dropped_frames",
            camera=camera,
            interval=(previous.timestamp, current.timestamp),
            frames=(
                CheckFrame(camera, previous.frame, previous.timestamp),
                CheckFrame(camera, current.frame, current.timestamp),
            ),
            measurements=(
                CheckMeasurement(
                    "frame_timestamp_gap",
                    current.timestamp - previous.timestamp,
                    threshold,
                ),
                CheckMeasurement(
                    "frame_timestamp_gap_ratio",
                    (current.timestamp - previous.timestamp) / expected,
                    timing.dropped_frame_gap_multiple,
                ),
            ),
            summary=(
                f"Frame timestamp gap {current.timestamp - previous.timestamp:.3f}s between "
                f"frames {previous.frame} and {current.frame} exceeds the configured "
                f"{timing.dropped_frame_gap_multiple:g}x expected interval "
                f"({threshold:.3f}s)"
            ),
            limitation=(
                "Dropped frames are inferred from source frame timestamp gaps against the "
                "configured expected interval; decoded content is not used for this item."
            ),
        )
        for previous, current in pairwise(frames)
        if current.timestamp - previous.timestamp > threshold
    )
    if findings:
        return _Outcome(
            "finding",
            findings=findings,
            evaluated=True,
            samples=len(frames),
        )
    return _Outcome("passed", evaluated=True, samples=len(frames))


def _repetition_outcome(
    timing: TimingRuleProfile,
    sampled: tuple[SampledFrame, ...],
    freeze: FreezeCondition | None,
    camera: str,
    sampling_rate: float | None,
    *,
    has_source_timestamps: bool,
    motion_evidence: dict[str, object] | None = None,
) -> _Outcome:
    if not has_source_timestamps:
        return _Outcome(
            "unavailable",
            notes=("frame timestamps are absent, so repetition cannot be located",),
        )
    if not sampled:
        return _Outcome("unavailable", notes=("no sampled frames were supplied",))
    minimum = timing.repeated_frame_min_run
    if len(sampled) < minimum:
        return _Outcome(
            "unavailable",
            notes=(f"only {len(sampled)} sampled frame(s), fewer than the configured {minimum}",),
        )
    for previous, current in pairwise(sampled):
        if current.timestamp <= previous.timestamp:
            return _Outcome(
                "unavailable",
                notes=("sampled frame timestamps are not strictly increasing",),
            )
    if timing.min_sampling_fps is not None:
        if sampling_rate is None:
            return _Outcome(
                "unavailable",
                notes=(
                    (
                        "the sampled-frame rate cannot be established against the configured "
                        "minimum sampling rate"
                    ),
                ),
            )
        if sampling_rate < timing.min_sampling_fps:
            return _Outcome(
                "unavailable",
                notes=(
                    (
                        f"sampling rate {sampling_rate:.3f} fps is below the configured "
                        f"minimum {timing.min_sampling_fps:.3f} fps"
                    ),
                ),
            )

    pair_similarities: list[float] = []
    for previous, current in pairwise(sampled):
        similarity = frame_similarity(previous.image, current.image)
        if similarity is None:
            return _Outcome(
                "indeterminate",
                evaluated=True,
                notes=("sampled frame content is not comparable",),
            )
        pair_similarities.append(similarity)

    runs = _similarity_runs(pair_similarities, timing.repeated_frame_similarity, minimum)
    if not runs:
        return _Outcome(
            "passed",
            evaluated=True,
            samples=len(sampled),
        )

    freeze_runs = _freeze_runs(sampled, freeze)
    findings: list[VideoTimingFinding] = []
    notes: list[str] = []
    indeterminate = False
    for start_index, end_index in runs:
        if _overlaps_freeze(start_index, end_index, freeze_runs):
            notes.append(
                f"repeated run {sampled[start_index].frame}-{sampled[end_index].frame} "
                "is reported as freeze by the visual-quality stage"
            )
            continue
        if start_index == 0 or end_index == len(sampled) - 1:
            indeterminate = True
            notes.append(
                f"repeated run {sampled[start_index].frame}-{sampled[end_index].frame} "
                "touches a video boundary, so no frame outside it can establish motion"
            )
            continue
        if motion_evidence is not None:
            if motion_evidence.get("status") != "available":
                indeterminate = True
                notes.append(
                    f"repeated run {sampled[start_index].frame}-{sampled[end_index].frame} "
                    "has no usable decoded-frame optical-flow evidence"
                )
                continue
            if motion_evidence.get("motion_detected") is not True:
                indeterminate = True
                notes.append(
                    f"repeated run {sampled[start_index].frame}-{sampled[end_index].frame} "
                    "has no optical-flow motion outside it; a static scene is not a repeated-frame finding"
                )
                continue
        motion = frame_change(sampled[start_index - 1].image, sampled[end_index + 1].image)
        if motion is None:
            indeterminate = True
            notes.append(
                f"frames outside repeated run {sampled[start_index].frame}-"
                f"{sampled[end_index].frame} are not comparable"
            )
            continue
        if motion <= timing.repeated_frame_motion_delta:
            indeterminate = True
            notes.append(
                f"repeated run {sampled[start_index].frame}-{sampled[end_index].frame} "
                "has no independent motion outside it; a static scene is not a repeated-frame "
                "finding"
            )
            continue
        run_similarity = min(pair_similarities[start_index:end_index])
        findings.append(
            VideoTimingFinding(
                code="video_repeated_frames",
                camera=camera,
                interval=(
                    sampled[start_index].timestamp,
                    sampled[end_index].timestamp,
                ),
                frames=(
                    CheckFrame(
                        camera,
                        sampled[start_index].frame,
                        sampled[start_index].timestamp,
                    ),
                    CheckFrame(
                        camera,
                        sampled[end_index].frame,
                        sampled[end_index].timestamp,
                    ),
                ),
                measurements=(
                    CheckMeasurement(
                        "repeated_frame_similarity",
                        run_similarity,
                        timing.repeated_frame_similarity,
                    ),
                    CheckMeasurement(
                        "external_motion",
                        motion,
                        timing.repeated_frame_motion_delta,
                    ),
                    *(
                        (
                            CheckMeasurement(
                                "optical_flow_mean_magnitude_px",
                                float(motion_evidence["mean_magnitude_px"]),
                                float(motion_evidence["motion_threshold_px"]),
                            ),
                        )
                        if motion_evidence is not None
                        and isinstance(motion_evidence.get("mean_magnitude_px"), (int, float))
                        else ()
                    ),
                ),
                summary=(
                    f"Sampled frames {sampled[start_index].frame}-"
                    f"{sampled[end_index].frame} repeat at similarity "
                    f"{run_similarity:.3f} for {end_index - start_index + 1} frames while "
                    f"frames outside the run differ by {motion:.3f}"
                ),
                limitation=(
                    "Repetition is measured on sampled frames and requires independently "
                    "differing frames outside the run; a static scene remains indeterminate."
                ),
            )
        )
    if findings:
        return _Outcome(
            "finding",
            findings=tuple(findings),
            evaluated=True,
            samples=len(sampled),
            notes=tuple(notes),
        )
    if indeterminate:
        return _Outcome(
            "indeterminate",
            evaluated=True,
            samples=len(sampled),
            notes=tuple(notes),
        )
    return _Outcome(
        "passed",
        evaluated=True,
        samples=len(sampled),
        notes=tuple(notes),
    )


def _video_span(
    provided: float | None, frames: tuple[FrameTimestamp, ...]
) -> tuple[float, float, float] | None:
    if provided is not None:
        if not math.isfinite(provided) or provided <= 0:
            return None
        start = frames[0].timestamp if frames else 0.0
        return start, start + provided, provided
    if len(frames) < 2:
        return None
    start = frames[0].timestamp
    end = frames[-1].timestamp
    duration = end - start
    if duration <= 0:
        return None
    return start, end, duration


def _sampling_rate(frames: tuple[FrameTimestamp, ...]) -> float | None:
    if len(frames) < 2:
        return None
    intervals = [
        current.timestamp - previous.timestamp
        for previous, current in pairwise(frames)
        if current.timestamp > previous.timestamp
    ]
    if not intervals:
        return None
    interval = float(np.median(intervals))
    if interval <= 0 or not math.isfinite(interval):
        return None
    return 1.0 / interval


def _motion_per_second(sampled: tuple[SampledFrame, ...]) -> float | None:
    changes: list[float] = []
    seconds: list[float] = []
    for previous, current in pairwise(sampled):
        change = frame_change(previous.image, current.image)
        if change is None:
            return None
        changes.append(change)
        seconds.append(current.timestamp - previous.timestamp)
    if not changes or sum(seconds) <= 0:
        return None
    return float(np.mean(changes) / (sum(seconds) / len(seconds)))


def _frame_refs(
    camera: str,
    sampled: tuple[SampledFrame, ...],
    source_frames: tuple[FrameTimestamp, ...],
) -> tuple[CheckFrame, ...]:
    frames: tuple[FrameTimestamp, ...] = sampled or source_frames
    if len(frames) < 2:
        return ()
    return (
        CheckFrame(camera, frames[0].frame, frames[0].timestamp),
        CheckFrame(camera, frames[-1].frame, frames[-1].timestamp),
    )


def _similarity_runs(
    similarities: list[float], threshold: float, minimum: int
) -> list[tuple[int, int]]:
    runs: list[tuple[int, int]] = []
    start = 0
    for index, similarity in enumerate(similarities):
        if similarity >= threshold:
            continue
        if index - start + 1 >= minimum:
            runs.append((start, index))
        start = index + 1
    if len(similarities) - start + 1 >= minimum:
        runs.append((start, len(similarities)))
    return runs


def _freeze_runs(
    sampled: tuple[SampledFrame, ...], freeze: FreezeCondition | None
) -> list[tuple[int, int]]:
    if freeze is None or not freeze.has_motion or len(sampled) < freeze.min_run:
        return []
    runs: list[tuple[int, int]] = []
    start = 0
    for index, (previous, current) in enumerate(pairwise(sampled), start=1):
        mse = frame_mean_squared_error(previous.image, current.image)
        if mse is not None and mse <= freeze.mse_threshold:
            continue
        if index - start >= freeze.min_run:
            runs.append((start, index - 1))
        start = index
    if len(sampled) - start >= freeze.min_run:
        runs.append((start, len(sampled) - 1))
    return runs


def _overlaps_freeze(start: int, end: int, freeze_runs: list[tuple[int, int]]) -> bool:
    return any(
        start <= freeze_end and freeze_start <= end for freeze_start, freeze_end in freeze_runs
    )


def _unique(values: tuple[str, ...]) -> tuple[str, ...]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return tuple(result)
