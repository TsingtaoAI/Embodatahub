from __future__ import annotations

import math
from collections.abc import Callable
from statistics import median

from robot_data_studio.formats.models import DatasetAdapter
from robot_data_studio.lerobot.models import EpisodeFrame

from .cost import build_cost_entry
from .execution import aggregate_execution_score, derive_execution_factors
from .filter_models import EpisodeFilterSummary, FilterConfig, FilterSummary
from .filter_service import (
    NO_SIGNAL_SKIP_REASON,
    DatasetFilterService,
    infer_gripper_indices,
)
from .models import (
    SCORER_VERSION,
    CleaningConfig,
    EpisodeQualityResult,
    ExecutionFactors,
    QualityFinding,
    VlmEvaluation,
    utc_now,
)
from .vlm import VlmEvaluationError, VlmTaskSuccessEvaluator

ProgressCallback = Callable[[int, int], None]
DETERMINISTIC_FUSION_WEIGHT = 0.7
VLM_FUSION_WEIGHT = 0.3


def _distance(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    return math.sqrt(sum((a - b) ** 2 for a, b in zip(left, right, strict=True)))


def _clamp_score(value: float) -> float:
    return max(0.0, min(1.0, value))


def _path_efficiency(values: list[list[float]]) -> float:
    if len(values) < 2:
        return 0.0
    path_length = sum(_distance(values[index - 1], values[index]) for index in range(1, len(values)))
    if path_length <= 1e-9:
        return 0.0
    return _clamp_score(_distance(values[0], values[-1]) / path_length)


def _smoothness(values: list[list[float]]) -> float:
    if len(values) < 3:
        return 0.0
    second_derivatives = []
    for index in range(2, len(values)):
        previous = values[index - 2]
        current = values[index - 1]
        next_value = values[index]
        if len(previous) != len(current) or len(current) != len(next_value):
            continue
        second_derivatives.append(
            math.sqrt(
                sum(
                    (next_value[axis] - 2 * current[axis] + previous[axis]) ** 2
                    for axis in range(len(current))
                )
            )
        )
    if not second_derivatives:
        return 0.0
    mean_acceleration = sum(second_derivatives) / len(second_derivatives)
    return _clamp_score(1.0 / (1.0 + mean_acceleration / 20.0))


def _runtime_score(duration: float, nominal_duration: float) -> float:
    if nominal_duration <= 0:
        return 1.0
    relative_error = abs(duration - nominal_duration) / nominal_duration
    return _clamp_score(1.0 - relative_error)


def _tracking_score(frames: list[EpisodeFrame]) -> float:
    errors = [
        _distance(frame.action, frame.observation_state)
        for frame in frames
        if frame.action and frame.observation_state and len(frame.action) == len(frame.observation_state)
    ]
    if not errors:
        return 0.0
    mean_error = sum(errors) / len(errors)
    return _clamp_score(1.0 / (1.0 + mean_error / 100.0))


def _status_for_score(score: float, config: CleaningConfig) -> str:
    if score >= config.pass_threshold:
        return "passed"
    if score >= config.review_threshold:
        return "review"
    return "excluded"


_STATUS_RANK = {"excluded": 0, "review": 1, "passed": 2}


def _more_restrictive_status(left: str, right: str) -> str:
    return left if _STATUS_RANK[left] <= _STATUS_RANK[right] else right


def _status_for_episode(
    unified_score: float | None,
    deterministic_score: float | None,
    config: CleaningConfig,
    vlm_evaluation: VlmEvaluation | None,
    critical: bool,
) -> str:
    if critical:
        return "excluded"
    if deterministic_score is None:
        return "unscored"
    deterministic_status = _status_for_score(deterministic_score, config)
    if unified_score is None:
        return deterministic_status
    status = _more_restrictive_status(
        _status_for_score(unified_score, config), deterministic_status
    )
    if vlm_evaluation is not None and not vlm_evaluation.success and status == "passed":
        return "review"
    return status


def _fuse_execution_score(
    deterministic_score: float | None,
    vlm_evaluation: VlmEvaluation | None,
) -> float | None:
    if deterministic_score is None:
        return None
    if vlm_evaluation is None:
        return deterministic_score
    vlm_score = vlm_evaluation.score
    if not math.isfinite(vlm_score) or not 0.0 <= vlm_score <= 1.0:
        return deterministic_score
    return _clamp_score(
        DETERMINISTIC_FUSION_WEIGHT * deterministic_score + VLM_FUSION_WEIGHT * vlm_score
    )


def _read_frames(
    reader: DatasetAdapter, episode_index: int
) -> tuple[list[EpisodeFrame] | None, str | None]:
    try:
        return list(reader.read_episode_frames(episode_index)), None
    except Exception as error:  # noqa: BLE001 - surfaced as an explicit factor limitation
        return None, f"trajectory frames could not be read: {error}"


def _configured_weight(config: CleaningConfig, key: str) -> float:
    value = config.quality_weights.get(key, 1.0)
    if not math.isfinite(value):
        return 1.0
    return max(0.0, value)


def _weighted_score(scores: dict[str, float], config: CleaningConfig) -> float:
    weighted_total = 0.0
    weight_total = 0.0
    for stage_id in config.enabled_filter_stages:
        if stage_id not in scores:
            continue
        weight = _configured_weight(config, stage_id)
        if weight <= 0:
            continue
        weighted_total += scores[stage_id] * weight
        weight_total += weight
    if weight_total <= 0:
        return 0.0
    return weighted_total / weight_total


def _filter_findings(
    filter_episode: EpisodeFilterSummary,
    config: CleaningConfig,
) -> list[QualityFinding]:
    messages = {
        "visual_quality": ("visual_quality", "Visual quality issues require review."),
        "sudden_change": ("action_jump", "Sudden motion or action changes require review."),
        "state_action_alignment": ("time_sync", "Timestamp synchronization requires review."),
        "extreme_value": ("extreme_value", "Extreme values are outside the expected range."),
        "kinematic_consistency": (
            "kinematic_consistency",
            "Kinematic consistency requires review.",
        ),
        "orientation_alignment": (
            "orientation_alignment",
            "Orientation alignment requires review.",
        ),
        "metadata_completeness": (
            "metadata_completeness",
            "Metadata completeness issues require review.",
        ),
        "multimodal_alignment": (
            "multimodal_alignment",
            "Multi-modal alignment issues require review.",
        ),
    }
    skipped_messages = {
        "visual_quality": (
            "video_missing",
            "No video stream is available for visual quality scoring.",
        ),
        "kinematic_consistency": (
            "kinematic_consistency_unconfigured",
            "Kinematic consistency is not configured. Import a URDF file and configure the end-effector/joint mapping.",
        ),
        "orientation_alignment": (
            "orientation_alignment_unconfigured",
            "Orientation alignment is not configured. Set up the correction matrix to enable scoring.",
        ),
    }
    findings = [
        QualityFinding(
            code=finding.code,
            severity="critical",
            message=finding.message,
        )
        for finding in filter_episode.critical_findings
    ]
    for stage_id in config.enabled_filter_stages:
        stage = filter_episode.stage_status.get(stage_id)
        if stage is None:
            continue
        if stage.skipped_reason:
            if (
                stage_id in skipped_messages
                and stage.skipped_reason != NO_SIGNAL_SKIP_REASON
            ):
                code, message = skipped_messages[stage_id]
                findings.append(QualityFinding(code=code, severity="warn", message=message))
            continue
        if stage.count <= 0:
            continue
        entry = messages.get(stage_id)
        if entry is None:
            continue
        code, message = entry
        severity = "error" if stage.severity == "critical" else "warn"
        findings.append(
            QualityFinding(
                code=code,
                severity=severity,
                message=f"{message} Count: {stage.count}.",
            )
        )
    return findings


def _findings(scores: dict[str, float], has_video: bool) -> list[QualityFinding]:
    findings = []
    if not has_video:
        findings.append(
            QualityFinding(
                code="video_missing",
                severity="warn",
                message="No video stream is available for visual scoring.",
            )
        )
    for name, score in scores.items():
        if name == "kinematic_consistency":
            continue
        if score < 0.5:
            findings.append(
                QualityFinding(
                    code=f"low_{name}",
                    severity="warn",
                    message=f"{name.replace('_', ' ').title()} score is low ({score:.2f}).",
                )
            )
    return findings


def _deterministic_findings(scores: dict[str, float], config: CleaningConfig) -> list[QualityFinding]:
    low_score_messages = {
        "visual_quality": ("visual_quality", "Visual quality score is low."),
        "sudden_change": ("action_jump", "Sudden motion or action changes require review."),
        "state_action_alignment": ("time_sync", "Timestamp synchronization score is low."),
        "extreme_value": ("extreme_value", "Extreme values are outside the expected range."),
        "orientation_alignment": ("orientation_alignment", "Orientation alignment score is low."),
        "multimodal_alignment": (
            "multimodal_alignment",
            "Multi-modal alignment score is low.",
        ),
    }
    unconfigured_messages = {
        "kinematic_consistency": (
            "kinematic_consistency_unconfigured",
            "Kinematic consistency is not configured. Import a URDF file and configure the end-effector/joint mapping.",
        ),
        "orientation_alignment": (
            "orientation_alignment_unconfigured",
            "Orientation alignment is not configured. Set up the correction matrix to enable scoring.",
        ),
    }
    findings: list[QualityFinding] = []
    for stage_id in config.enabled_filter_stages:
        if stage_id in unconfigured_messages:
            code, message = unconfigured_messages[stage_id]
            findings.append(QualityFinding(code=code, severity="warn", message=message))
            continue
        score = scores.get(stage_id)
        if score is None or score >= 0.5:
            continue
        entry = low_score_messages.get(stage_id)
        if entry is None:
            continue
        code, message = entry
        findings.append(QualityFinding(code=code, severity="warn", message=message))
    return findings


def _vlm_findings(evaluation: VlmEvaluation | None, error: str | None) -> list[QualityFinding]:
    if error:
        return [
            QualityFinding(
                code="vlm_unavailable",
                severity="warn",
                message=error,
            )
        ]
    if evaluation and not evaluation.success:
        return [
            QualityFinding(
                code="vlm_failed",
                severity="warn",
                message=evaluation.reason or "VLM task success check failed.",
            )
        ]
    return []


class EpisodeQualityScorer:
    """A local scorer adapter shaped after RoboticsData/score_lerobot_episodes output."""

    scorer_version = SCORER_VERSION

    def __init__(self, vlm_evaluator: VlmTaskSuccessEvaluator | None = None) -> None:
        self._vlm_evaluator = vlm_evaluator or VlmTaskSuccessEvaluator()

    def score_dataset(
        self,
        reader: DatasetAdapter,
        config: CleaningConfig,
        episode_indexes: list[int] | None = None,
        on_progress: ProgressCallback | None = None,
        filter_summary: FilterSummary | None = None,
    ) -> list[EpisodeQualityResult]:
        episodes = reader.list_episodes()
        if episode_indexes is not None:
            selected = set(episode_indexes)
            episodes = [episode for episode in episodes if episode.episode_index in selected]
        if filter_summary is None:
            filter_summary = DatasetFilterService(
                reader,
                FilterConfig(gripper_indices=infer_gripper_indices(reader)),
            ).summary()
        filter_by_episode = {
            episode.episode_index: episode for episode in filter_summary.episodes
        }
        nominal_duration = median([episode.duration_seconds for episode in episodes]) if episodes else 0.0
        total = len(episodes)
        results: list[EpisodeQualityResult] = []
        for completed, episode in enumerate(episodes, start=1):
            results.append(
                self.score_episode(
                    reader,
                    episode.episode_index,
                    episode.duration_seconds,
                    nominal_duration,
                    config,
                    filter_by_episode[episode.episode_index],
                )
            )
            if on_progress is not None:
                on_progress(completed, total)
        return results

    def score_episode(
        self,
        reader: DatasetAdapter,
        episode_index: int,
        duration_seconds: float,
        nominal_duration: float,
        config: CleaningConfig,
        filter_episode: EpisodeFilterSummary | None = None,
    ) -> EpisodeQualityResult:
        if filter_episode is None:
            summary = DatasetFilterService(
                reader,
                FilterConfig(gripper_indices=infer_gripper_indices(reader)),
            ).summary()
            filter_episode = next(
                episode
                for episode in summary.episodes
                if episode.episode_index == episode_index
            )
        per_attribute_scores = {
            stage_id: stage.score
            for stage_id, stage in filter_episode.stage_status.items()
            if stage_id in config.enabled_filter_stages and stage.score is not None
        }
        vlm_evaluation = None
        vlm_error = None
        cost_entry = None
        if config.vlm.enabled:
            try:
                vlm_evaluation = self._vlm_evaluator.evaluate(reader, episode_index, config.vlm)
            except VlmEvaluationError as error:
                vlm_error = str(error)
            # Local is a stub and provider failures never reach here as a usable
            # evaluation. Only a successful billable call may produce a CostEntry,
            # even when its usage block is malformed (then the entry is an estimate).
            billable_call = (
                vlm_evaluation is not None and config.vlm.provider != "Local"
            )
            if billable_call:
                cost_entry = build_cost_entry(
                    episode_index=episode_index,
                    image_count=vlm_evaluation.image_count or 0,
                    duration_seconds=duration_seconds,
                    usage=vlm_evaluation.token_usage,
                    settings=config.cost,
                    prompt=config.vlm.prompt,
                )
        integrity_critical = bool(filter_episode.critical_findings)
        frames, trajectory_error = _read_frames(reader, episode_index)
        execution_factors: ExecutionFactors = derive_execution_factors(
            per_attribute_scores=per_attribute_scores,
            stage_status=filter_episode.stage_status,
            quality_weights=config.quality_weights,
            frames=frames,
            trajectory_error=trajectory_error,
            duration_seconds=duration_seconds,
            nominal_duration=nominal_duration,
        )
        deterministic_score = aggregate_execution_score(
            execution_factors, config.execution_weights
        )
        if integrity_critical:
            deterministic_score = 0.0
        unified_score = (
            0.0
            if integrity_critical
            else _fuse_execution_score(deterministic_score, vlm_evaluation)
        )
        critical = integrity_critical or any(
            stage_id in config.enabled_filter_stages
            and stage.severity == "critical"
            and not stage.skipped_reason
            for stage_id, stage in filter_episode.stage_status.items()
        )
        status = _status_for_episode(
            unified_score,
            deterministic_score,
            config,
            vlm_evaluation,
            critical,
        )
        return EpisodeQualityResult(
            episode_index=episode_index,
            score=unified_score,
            data_quality_score=deterministic_score,
            task_success_score=vlm_evaluation.score if vlm_evaluation is not None else None,
            status=status,
            source="auto",
            per_attribute_scores=per_attribute_scores,
            findings=[
                *_filter_findings(filter_episode, config),
                *_vlm_findings(vlm_evaluation, vlm_error),
            ],
            cost=cost_entry,
            execution_factors=execution_factors,
            updated_at=utc_now(),
        )
