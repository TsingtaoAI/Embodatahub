"""Deterministic execution factors derived from recorded scoring evidence.

Factors never invent values: missing stages, trajectories or durations produce a
null factor with an explicit limitation. Per-stage quality weights are used inside
factor aggregation; the three factor weights aggregate the deterministic score.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

from robot_data_studio.lerobot.models import EpisodeFrame

from .filter_models import EpisodeFilterStageStatus
from .models import (
    DEFAULT_EXECUTION_WEIGHTS,
    ExecutionFactorName,
    ExecutionFactors,
    ExecutionFactorValue,
)
from .multimodal_alignment import SEMANTICS_VERSION

FACTOR_STAGE_GROUPS: dict[ExecutionFactorName, tuple[str, ...]] = {
    "cleanliness": (
        "visual_quality",
        "extreme_value",
        "metadata_completeness",
        "kinematic_consistency",
        "orientation_alignment",
    ),
    "steadiness": (
        "sudden_change",
        "state_action_alignment",
        "multimodal_alignment",
    ),
}

LEGACY_MULTIMODAL_SCORE_REASON = "legacy_unverified_score"


def _weighted_average(values: list[tuple[float, float]]) -> float | None:
    total = 0.0
    weight_total = 0.0
    for value, weight in values:
        if not math.isfinite(value) or not math.isfinite(weight) or weight <= 0:
            continue
        total += value * weight
        weight_total += weight
    if weight_total <= 0:
        return None
    return max(0.0, min(1.0, total / weight_total))


def _stage_missing_reason(
    stage_id: str,
    stage_status: Mapping[str, EpisodeFilterStageStatus] | None,
) -> str:
    if stage_status is None:
        return "not evaluated"
    status = stage_status.get(stage_id)
    if status is None:
        return "not evaluated"
    if status.skipped_reason:
        return status.skipped_reason
    if status.limitation_reason:
        return status.limitation_reason
    if (
        stage_id == "multimodal_alignment"
        and status.semantics_version != SEMANTICS_VERSION
    ):
        return LEGACY_MULTIMODAL_SCORE_REASON
    if status.score is None:
        return "score unavailable"
    return "not enabled"


def _derive_stage_factor(
    factor: ExecutionFactorName,
    per_attribute_scores: Mapping[str, float],
    stage_status: Mapping[str, EpisodeFilterStageStatus] | None,
    quality_weights: Mapping[str, float],
) -> ExecutionFactorValue:
    values: list[tuple[float, float]] = []
    missing: list[str] = []
    for stage_id in FACTOR_STAGE_GROUPS[factor]:
        score = per_attribute_scores.get(stage_id)
        status = stage_status.get(stage_id) if stage_status is not None else None
        if (
            stage_id == "multimodal_alignment"
            and score is not None
            and (status is None or status.semantics_version != SEMANTICS_VERSION)
        ):
            missing.append(
                f"{stage_id} ({LEGACY_MULTIMODAL_SCORE_REASON})"
            )
            continue
        if score is None:
            missing.append(f"{stage_id} ({_stage_missing_reason(stage_id, stage_status)})")
            continue
        if not math.isfinite(score):
            missing.append(f"{stage_id} (non-finite score)")
            continue
        weight = quality_weights.get(stage_id, 1.0)
        if not math.isfinite(weight) or weight <= 0:
            missing.append(f"{stage_id} (invalid quality weight)")
            continue
        values.append((score, weight))
    value = _weighted_average(values)
    if value is None:
        limitation = (
            f"no available stage scores for {factor}: "
            + ("; ".join(missing) if missing else "no stages configured")
        )
        return ExecutionFactorValue(value=None, limitation=limitation)
    limitation = f"unavailable stages: {'; '.join(missing)}" if missing else None
    return ExecutionFactorValue(value=value, limitation=limitation)


def _path_efficiency_metric(
    frames: Sequence[EpisodeFrame] | None,
    trajectory_error: str | None,
) -> tuple[float | None, str | None]:
    if trajectory_error:
        return None, trajectory_error
    if frames is None:
        return None, "trajectory frames are unavailable"
    if len(frames) < 2:
        return None, "at least two trajectory frames are required"
    vectors: list[list[float]] = []
    for frame in frames:
        state = list(frame.observation_state)
        if not state:
            return None, "observation.state is unavailable"
        if not all(math.isfinite(value) for value in state):
            return None, "observation.state contains non-finite values"
        vectors.append([float(value) for value in state])
    if any(len(vector) != len(vectors[0]) for vector in vectors):
        return None, "observation.state dimensions are inconsistent"
    path_length = sum(
        math.sqrt(
            sum(
                (vectors[index][axis] - vectors[index - 1][axis]) ** 2
                for axis in range(len(vectors[index]))
            )
        )
        for index in range(1, len(vectors))
    )
    if path_length <= 1e-9:
        return 0.0, None
    endpoint = math.sqrt(
        sum(
            (vectors[-1][axis] - vectors[0][axis]) ** 2
            for axis in range(len(vectors[0]))
        )
    )
    return max(0.0, min(1.0, endpoint / path_length)), None


def _runtime_efficiency_metric(
    duration_seconds: float,
    nominal_duration: float,
) -> tuple[float | None, str | None]:
    if not math.isfinite(duration_seconds) or duration_seconds < 0:
        return None, "episode duration is unavailable"
    if not math.isfinite(nominal_duration) or nominal_duration <= 0:
        return None, "nominal episode duration is unavailable"
    relative_error = abs(duration_seconds - nominal_duration) / nominal_duration
    return max(0.0, min(1.0, 1.0 - relative_error)), None


def _derive_efficiency(
    frames: Sequence[EpisodeFrame] | None,
    trajectory_error: str | None,
    duration_seconds: float,
    nominal_duration: float,
) -> ExecutionFactorValue:
    metrics: list[float] = []
    limitations: list[str] = []
    path_metric, path_limitation = _path_efficiency_metric(frames, trajectory_error)
    if path_metric is not None:
        metrics.append(path_metric)
    elif path_limitation:
        limitations.append(f"path efficiency: {path_limitation}")
    runtime_metric, runtime_limitation = _runtime_efficiency_metric(
        duration_seconds, nominal_duration
    )
    if runtime_metric is not None:
        metrics.append(runtime_metric)
    elif runtime_limitation:
        limitations.append(f"runtime efficiency: {runtime_limitation}")
    if not metrics:
        limitation = (
            "no available efficiency metrics: " + "; ".join(limitations)
            if limitations
            else "no available efficiency metrics"
        )
        return ExecutionFactorValue(value=None, limitation=limitation)
    limitation = f"unavailable metrics: {'; '.join(limitations)}" if limitations else None
    return ExecutionFactorValue(
        value=max(0.0, min(1.0, sum(metrics) / len(metrics))),
        limitation=limitation,
    )


def derive_execution_factors(
    *,
    per_attribute_scores: Mapping[str, float],
    stage_status: Mapping[str, EpisodeFilterStageStatus] | None,
    quality_weights: Mapping[str, float],
    frames: Sequence[EpisodeFrame] | None,
    trajectory_error: str | None,
    duration_seconds: float,
    nominal_duration: float,
) -> ExecutionFactors:
    return ExecutionFactors(
        cleanliness=_derive_stage_factor(
            "cleanliness", per_attribute_scores, stage_status, quality_weights
        ),
        steadiness=_derive_stage_factor(
            "steadiness", per_attribute_scores, stage_status, quality_weights
        ),
        efficiency=_derive_efficiency(
            frames, trajectory_error, duration_seconds, nominal_duration
        ),
    )


def aggregate_execution_score(
    factors: ExecutionFactors,
    execution_weights: Mapping[ExecutionFactorName, float],
) -> float | None:
    values: list[tuple[float, float]] = []
    for name in DEFAULT_EXECUTION_WEIGHTS:
        factor: ExecutionFactorValue = getattr(factors, name)
        if factor.value is None:
            continue
        weight = execution_weights.get(name)
        if weight is None or not math.isfinite(weight) or weight <= 0:
            continue
        values.append((factor.value, weight))
    return _weighted_average(values)
