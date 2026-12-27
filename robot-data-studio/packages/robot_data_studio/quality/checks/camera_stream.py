"""Deterministic camera stream swap and duplicate detection.

The detector is pure: it consumes already sampled frames and configured identity
references, and returns a typed check result. It never decodes video, reads a
model, or infers a camera role from frame content alone.

Identity references are independent of the compared interval. A camera's
configured ``reference_frame`` is an absolute source frame index that the caller
decodes before the check; the supplied reference image is rejected when its
frame index disagrees with the profile. A ``semantic_anchor`` alone is recorded
but cannot be matched deterministically, so a swap check that only has anchors is
``indeterminate`` instead of inventing semantics.

Similarity is normalized mean absolute difference on downsampled grayscale
frames. Duplicate detection additionally requires temporal co-variation of both
streams' frame-to-frame changes, so two static views of one scene do not qualify.
"""

from __future__ import annotations

import math
from bisect import bisect_left
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import combinations, pairwise
from typing import Literal

import numpy as np

from robot_data_studio.quality.field_rules import (
    CameraRule,
    CameraRuleProfile,
    FieldRuleProfile,
    resolve_primary_camera,
)

from .image_metrics import frame_change, frame_similarity, pearson_correlation
from .models import (
    CameraStreamCheckResult,
    CameraStreamFinding,
    CheckCoverage,
    CheckFrame,
    CheckIdentity,
    CheckMeasurement,
    aggregate_status,
)

CAMERA_STREAM_CHECK_ID = "camera_stream"
CAMERA_STREAM_DETAIL_STAGE = "visual_quality"
CAMERA_STREAM_CHECK_VERSION = "1.0"

_ALIGNMENT_TOLERANCE_FLOOR = 1e-6
_CAMERA_SIMILARITY_LIMITATION = (
    "Camera identity and duplicate similarity are measured on downsampled grayscale "
    "sampled frames, so camera semantics beyond the configured identity references "
    "are not inferred."
)


@dataclass(frozen=True)
class CameraFrameSample:
    """One sampled frame of a camera stream."""

    frame: int
    timestamp: float
    image: np.ndarray

    def __post_init__(self) -> None:
        if self.frame < 0:
            raise ValueError("camera frame index must be non-negative")
        if not math.isfinite(self.timestamp) or self.timestamp < 0:
            raise ValueError("camera frame timestamp must be finite and non-negative")


@dataclass(frozen=True)
class CameraIdentityReference:
    """A configured identity reference decoded independently of the interval."""

    frame: int | None = None
    timestamp: float | None = None
    image: np.ndarray | None = None
    semantic_anchor: str | None = None

    def __post_init__(self) -> None:
        if self.frame is not None and self.frame < 0:
            raise ValueError("identity reference frame must be non-negative")
        if self.timestamp is not None and (not math.isfinite(self.timestamp) or self.timestamp < 0):
            raise ValueError("identity reference timestamp must be finite and non-negative")


@dataclass(frozen=True)
class CameraStreamView:
    """The sampled interval and optional identity reference for one camera."""

    camera: str
    frames: tuple[CameraFrameSample, ...]
    identity: CameraIdentityReference | None = None

    def __post_init__(self) -> None:
        if not self.camera.strip():
            raise ValueError("camera view name must not be empty")


@dataclass(frozen=True)
class _Outcome:
    status: Literal["passed", "finding", "indeterminate", "unavailable"]
    finding: CameraStreamFinding | None = None
    samples: int = 0
    evaluated: bool = False
    note: str | None = None


@dataclass(frozen=True)
class _Identity:
    image: np.ndarray | None
    note: str | None = None


def evaluate_camera_stream_check(
    views: Mapping[str, CameraStreamView],
    profile: FieldRuleProfile | None,
    *,
    scope: str = "episode",
    sampling_rate: float | None = None,
    dataset_primary_camera: str | None = None,
    stream_names: Sequence[str] | None = None,
) -> CameraStreamCheckResult:
    """Run the camera swap and duplicate checks for one inspected scope."""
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
    if profile is None or profile.cameras is None:
        return _unconfigured(identity, scope, "no camera rule section is configured")

    rules = profile.cameras
    resolution = resolve_primary_camera(
        rules.primary_camera,
        dataset_primary_camera,
        set(rules.cameras) | set(stream_names if stream_names is not None else views),
    )
    if identity is not None:
        identity = CheckIdentity(
            identity.profile_id,
            identity.version,
            identity.digest,
            identity.dictionary_id,
            identity.dictionary_version,
            identity.dictionary_digest,
            resolution.camera,
            resolution.source,
        )
    if resolution.reason is not None:
        return _unconfigured(identity, scope, resolution.reason, total=len(views))
    configured = tuple(rules.cameras)
    if len(configured) < 2:
        return _unconfigured(
            identity,
            scope,
            "camera stream checks require at least two configured views",
            total=0,
        )

    available = {name: views[name] for name in configured if name in views and views[name].frames}
    missing = tuple(name for name in configured if name not in available)
    pairs = tuple(combinations(configured, 2))
    outcomes: list[_Outcome] = []
    notes: list[str] = []
    evaluated_pairs = 0
    samples = 0

    for first, second in pairs:
        left = available.get(first)
        right = available.get(second)
        if left is None or right is None:
            missing_names = ", ".join(name for name in (first, second) if name not in available)
            outcomes.append(
                _Outcome(
                    "unavailable",
                    note=f"pair {first}/{second} has no sampled frames for {missing_names}",
                )
            )
            continue

        duplicate = _duplicate_outcome(left, right, rules)
        swap = _swap_outcome(left, right, rules)
        pair_samples = max(duplicate.samples, swap.samples)
        samples += pair_samples
        if duplicate.evaluated or swap.evaluated:
            evaluated_pairs += 1
        for outcome in (duplicate, swap):
            if outcome.note:
                notes.append(outcome.note)

        # A swapped pair already explains identical content; do not publish a
        # duplicate for the same pair as well.
        if swap.finding is not None:
            outcomes.append(
                _Outcome(
                    "finding",
                    finding=swap.finding,
                    samples=pair_samples,
                    evaluated=True,
                )
            )
        elif duplicate.finding is not None:
            outcomes.append(
                _Outcome(
                    "finding",
                    finding=duplicate.finding,
                    samples=pair_samples,
                    evaluated=True,
                )
            )
        else:
            pair_status = aggregate_status((duplicate.status, swap.status))
            outcomes.append(
                _Outcome(
                    pair_status,  # type: ignore[arg-type]
                    samples=pair_samples,
                    evaluated=duplicate.evaluated or swap.evaluated,
                )
            )

    findings = tuple(
        sorted(
            (outcome.finding for outcome in outcomes if outcome.finding is not None),
            key=lambda finding: (finding.code, finding.cameras, finding.interval),
        )
    )
    statuses = [outcome.status for outcome in outcomes]
    if findings:
        statuses.append("finding")
    if missing:
        statuses.append("unavailable")
        notes.append(f"configured camera(s) without sampled frames: {', '.join(missing)}")
    status = aggregate_status(statuses)
    coverage = CheckCoverage(
        evaluated=evaluated_pairs,
        total=len(pairs),
        samples=samples,
        sampling_rate=sampling_rate if sampling_rate is not None else _sampling_rate(available),
        detail={
            "cameras": len(configured),
            "cameras_sampled": len(available),
            "pairs": len(pairs),
            "findings": len(findings),
        },
    )
    limitations = _unique((_CAMERA_SIMILARITY_LIMITATION, *notes))
    return CameraStreamCheckResult(
        check_id=CAMERA_STREAM_CHECK_ID,
        status=status,
        identity=identity,
        scope=scope,  # type: ignore[arg-type]
        reason=_reason(status, findings, len(pairs), missing),
        coverage=coverage,
        limitations=limitations,
        findings=findings,
    )


def _unconfigured(
    identity: CheckIdentity | None, scope: str, reason: str, *, total: int = 0
) -> CameraStreamCheckResult:
    return CameraStreamCheckResult(
        check_id=CAMERA_STREAM_CHECK_ID,
        status="unconfigured",
        identity=identity,
        scope=scope,  # type: ignore[arg-type]
        reason=reason,
        coverage=CheckCoverage(evaluated=0, total=total),
        limitations=(),
    )


def _reason(
    status: str,
    findings: Sequence[CameraStreamFinding],
    pair_count: int,
    missing: Sequence[str],
) -> str:
    if status == "finding":
        swaps = sum(1 for finding in findings if finding.code == "camera_stream_swap")
        duplicates = len(findings) - swaps
        return (
            f"camera stream check found {swaps} swap(s) and {duplicates} duplicate(s) "
            f"across {pair_count} configured pair(s)"
        )
    if status == "indeterminate":
        return (
            "camera stream check is indeterminate: at least one pair lacks usable "
            "identity evidence, samples, or independent motion"
        )
    if status == "unavailable":
        names = ", ".join(missing) if missing else "one or more configured cameras"
        return f"camera stream check is unavailable: no sampled frames for {names}"
    return (
        f"camera stream check passed {pair_count} configured pair(s): identity references "
        "distinguish the views and no duplicate content was found"
    )


def _duplicate_outcome(
    first: CameraStreamView, second: CameraStreamView, rules: CameraRuleProfile
) -> _Outcome:
    aligned = _aligned_samples(first, second)
    sample_count = len(aligned)
    if sample_count < rules.min_covarying_samples:
        return _Outcome(
            "indeterminate",
            samples=sample_count,
            note=(
                f"{first.camera}/{second.camera}: only {sample_count} aligned sample(s), "
                f"fewer than the configured {rules.min_covarying_samples}"
            ),
        )

    similarities: list[float] = []
    for left, right in aligned:
        value = frame_similarity(left.image, right.image)
        if value is None:
            return _Outcome(
                "indeterminate",
                samples=sample_count,
                note=f"{first.camera}/{second.camera}: sampled frame content is not comparable",
            )
        similarities.append(value)

    if min(similarities) < rules.similarity_threshold:
        return _Outcome("passed", samples=sample_count, evaluated=True)

    deltas_first: list[float] = []
    deltas_second: list[float] = []
    for index in range(1, sample_count):
        first_delta = frame_change(aligned[index - 1][0].image, aligned[index][0].image)
        second_delta = frame_change(aligned[index - 1][1].image, aligned[index][1].image)
        if first_delta is None or second_delta is None:
            return _Outcome(
                "indeterminate",
                samples=sample_count,
                note=f"{first.camera}/{second.camera}: frame changes cannot be measured",
            )
        deltas_first.append(first_delta)
        deltas_second.append(second_delta)

    motion_steps = [
        (first_delta, second_delta)
        for first_delta, second_delta in zip(deltas_first, deltas_second, strict=True)
        if first_delta > rules.motion_similarity_delta
        and second_delta > rules.motion_similarity_delta
    ]
    minimum_motion_steps = max(2, rules.min_covarying_samples - 1)
    if len(motion_steps) < minimum_motion_steps:
        return _Outcome(
            "indeterminate",
            samples=sample_count,
            evaluated=True,
            note=(
                f"{first.camera}/{second.camera}: a static or uniformly moving scene gives "
                f"only {len(motion_steps)} co-varying step(s), fewer than the configured "
                f"{minimum_motion_steps}"
            ),
        )

    correlation = pearson_correlation(
        [step[0] for step in motion_steps], [step[1] for step in motion_steps]
    )
    if correlation is None:
        return _Outcome(
            "indeterminate",
            samples=sample_count,
            evaluated=True,
            note=(
                f"{first.camera}/{second.camera}: one stream has no measurable frame-change "
                "variation to correlate"
            ),
        )
    if correlation < rules.min_covariation_correlation:
        return _Outcome(
            "passed",
            samples=sample_count,
            evaluated=True,
            note=(
                f"{first.camera}/{second.camera}: content is similar but frame changes do not "
                "co-vary, so the streams are treated as distinct"
            ),
        )

    middle = sorted(range(sample_count), key=lambda index: (similarities[index], index))[
        sample_count // 2
    ]
    left, right = aligned[middle]
    start = min(pair[0].timestamp for pair in aligned)
    end = max(pair[0].timestamp for pair in aligned)
    value = min(similarities)
    return _Outcome(
        "finding",
        finding=CameraStreamFinding(
            code="camera_stream_duplicate",
            cameras=(first.camera, second.camera),
            interval=(start, end),
            frames=(
                CheckFrame(first.camera, left.frame, left.timestamp),
                CheckFrame(second.camera, right.frame, right.timestamp),
            ),
            measurements=(
                CheckMeasurement("frame_content_similarity", value, rules.similarity_threshold),
                CheckMeasurement(
                    "frame_change_correlation",
                    correlation,
                    rules.min_covariation_correlation,
                ),
            ),
            summary=(
                f"Cameras {first.camera} and {second.camera} contain duplicate sampled "
                f"content (similarity {value:.3f} at or above "
                f"{rules.similarity_threshold:.3f} over {sample_count} samples)"
            ),
            limitation=(
                "Duplicate content is established by frame similarity plus co-varying frame "
                "changes; scene semantics and stream provenance are not inferred."
            ),
        ),
        samples=sample_count,
        evaluated=True,
    )


def _swap_outcome(
    first: CameraStreamView, second: CameraStreamView, rules: CameraRuleProfile
) -> _Outcome:
    first_identity = _identity_image(first, rules.cameras[first.camera])
    second_identity = _identity_image(second, rules.cameras[second.camera])
    if first_identity.image is None or second_identity.image is None:
        note = first_identity.note or second_identity.note
        return _Outcome(
            "indeterminate",
            note=f"{first.camera}/{second.camera}: {note}",
        )

    own_first = _median_identity_similarity(first.frames, first_identity.image)
    own_second = _median_identity_similarity(second.frames, second_identity.image)
    cross_first = _median_identity_similarity(first.frames, second_identity.image)
    cross_second = _median_identity_similarity(second.frames, first_identity.image)
    if None in (own_first, own_second, cross_first, cross_second):
        return _Outcome(
            "indeterminate",
            note=(
                f"{first.camera}/{second.camera}: identity reference images are not comparable "
                "with the sampled frames"
            ),
        )

    assert own_first is not None
    assert own_second is not None
    assert cross_first is not None
    assert cross_second is not None
    first_margin = cross_first - own_first
    second_margin = cross_second - own_second
    first_swapped = (
        cross_first >= rules.similarity_threshold and first_margin > rules.ambiguity_margin
    )
    second_swapped = (
        cross_second >= rules.similarity_threshold and second_margin > rules.ambiguity_margin
    )

    if first_swapped != second_swapped:
        return _Outcome(
            "indeterminate",
            samples=len(first.frames) + len(second.frames),
            evaluated=True,
            note=(
                f"{first.camera}/{second.camera}: only one direction matches the other "
                "camera's identity reference"
            ),
        )

    if not first_swapped:
        if max(cross_first, cross_second) >= rules.similarity_threshold:
            return _Outcome(
                "indeterminate",
                samples=len(first.frames) + len(second.frames),
                evaluated=True,
                note=(
                    f"{first.camera}/{second.camera}: identity similarities stay within the "
                    "configured ambiguity margin"
                ),
            )
        if min(own_first, own_second) < rules.similarity_threshold:
            return _Outcome(
                "indeterminate",
                samples=len(first.frames) + len(second.frames),
                evaluated=True,
                note=(
                    f"{first.camera}/{second.camera}: a stream does not match its configured "
                    "identity reference"
                ),
            )
        return _Outcome(
            "passed",
            samples=len(first.frames) + len(second.frames),
            evaluated=True,
        )

    first_frame = _best_identity_frame(first.frames, second_identity.image)
    second_frame = _best_identity_frame(second.frames, first_identity.image)
    if first_frame is None or second_frame is None:
        return _Outcome(
            "indeterminate",
            samples=len(first.frames) + len(second.frames),
            note=f"{first.camera}/{second.camera}: no representative frame resolves the swap",
        )
    assert first_frame is not None
    assert second_frame is not None
    left, left_similarity = first_frame
    right, right_similarity = second_frame
    timestamps = [sample.timestamp for sample in first.frames] + [
        sample.timestamp for sample in second.frames
    ]
    return _Outcome(
        "finding",
        finding=CameraStreamFinding(
            code="camera_stream_swap",
            cameras=(first.camera, second.camera),
            interval=(min(timestamps), max(timestamps)),
            frames=(
                CheckFrame(first.camera, left.frame, left.timestamp),
                CheckFrame(second.camera, right.frame, right.timestamp),
            ),
            measurements=(
                CheckMeasurement(
                    "identity_similarity",
                    left_similarity,
                    rules.similarity_threshold,
                    camera=first.camera,
                ),
                CheckMeasurement(
                    "identity_similarity",
                    right_similarity,
                    rules.similarity_threshold,
                    camera=second.camera,
                ),
                CheckMeasurement(
                    "identity_similarity_margin",
                    min(first_margin, second_margin),
                    rules.ambiguity_margin,
                ),
            ),
            summary=(
                f"Cameras {first.camera} and {second.camera} show each other's configured "
                f"identity references (similarity {min(left_similarity, right_similarity):.3f}, "
                f"margin {min(first_margin, second_margin):.3f})"
            ),
            limitation=(
                "Swap detection matches sampled content against configured reference frames; "
                "it cannot establish a semantic camera role without those references."
            ),
        ),
        samples=len(first.frames) + len(second.frames),
        evaluated=True,
    )


def _identity_image(view: CameraStreamView, rule: CameraRule) -> _Identity:
    if rule.reference_frame is None:
        if rule.semantic_anchor is not None:
            return _Identity(
                None,
                "the configured semantic anchor cannot be matched deterministically without "
                "a reference frame",
            )
        return _Identity(None, "no identity reference is configured")
    if view.identity is None or view.identity.image is None:
        return _Identity(
            None, f"configured reference frame {rule.reference_frame} was not supplied"
        )
    if view.identity.frame is not None and view.identity.frame != rule.reference_frame:
        return _Identity(
            None,
            f"supplied reference frame {view.identity.frame} does not match configured "
            f"reference frame {rule.reference_frame}",
        )
    return _Identity(view.identity.image)


def _aligned_samples(
    first: CameraStreamView, second: CameraStreamView
) -> list[tuple[CameraFrameSample, CameraFrameSample]]:
    left = sorted(first.frames, key=lambda sample: sample.timestamp)
    right = sorted(second.frames, key=lambda sample: sample.timestamp)
    if len(left) < 2 or len(right) < 2:
        return []
    first_interval = _median_interval(left)
    second_interval = _median_interval(right)
    if first_interval is None or second_interval is None:
        return []
    tolerance = max(min(first_interval, second_interval) / 2.0, _ALIGNMENT_TOLERANCE_FLOOR)
    right_times = [sample.timestamp for sample in right]
    used: set[int] = set()
    aligned: list[tuple[CameraFrameSample, CameraFrameSample]] = []
    for sample in left:
        index = bisect_left(right_times, sample.timestamp)
        candidates = [
            candidate
            for candidate in (index - 1, index)
            if 0 <= candidate < len(right) and candidate not in used
        ]
        if not candidates:
            continue
        best = min(candidates, key=lambda candidate: abs(right_times[candidate] - sample.timestamp))
        if abs(right[best].timestamp - sample.timestamp) > tolerance:
            continue
        used.add(best)
        aligned.append((sample, right[best]))
    return aligned


def _median_interval(samples: Sequence[CameraFrameSample]) -> float | None:
    deltas = [
        current.timestamp - previous.timestamp
        for previous, current in pairwise(samples)
        if current.timestamp > previous.timestamp
    ]
    if not deltas:
        return None
    return float(np.median(deltas))


def _sampling_rate(views: Mapping[str, CameraStreamView]) -> float | None:
    for view in views.values():
        interval = _median_interval(sorted(view.frames, key=lambda sample: sample.timestamp))
        if interval is not None and interval > 0:
            return 1.0 / interval
    return None


def _median_identity_similarity(
    frames: Sequence[CameraFrameSample], identity: np.ndarray
) -> float | None:
    values = [
        value
        for value in (frame_similarity(sample.image, identity) for sample in frames)
        if value is not None
    ]
    if not values:
        return None
    return float(np.median(values))


def _best_identity_frame(
    frames: Sequence[CameraFrameSample], identity: np.ndarray
) -> tuple[CameraFrameSample, float] | None:
    best: tuple[CameraFrameSample, float] | None = None
    for sample in frames:
        value = frame_similarity(sample.image, identity)
        if value is None:
            continue
        if best is None or value > best[1]:
            best = (sample, value)
    return best


def _unique(values: Sequence[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return tuple(result)
