from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, computed_field, model_validator

from .field_dictionary import validate_dictionary_reference
from .field_rules import FieldRuleProfile

FilterStageId = Literal[
    "visual_quality",
    "sudden_change",
    "state_action_alignment",
    "extreme_value",
    "kinematic_consistency",
    "orientation_alignment",
    "metadata_completeness",
    "multimodal_alignment",
]

ALL_FILTER_STAGE_IDS: list[FilterStageId] = [
    "visual_quality",
    "sudden_change",
    "state_action_alignment",
    "extreme_value",
    "kinematic_consistency",
    "orientation_alignment",
    "metadata_completeness",
    "multimodal_alignment",
]
FilterStatus = Literal[
    "failed", "unavailable", "indeterminate", "unconfigured", "skipped",
    "review", "passed", "disabled",
]
FilterSeverity = Literal["none", "warning", "critical"]
STAGE_STATUS_PRECEDENCE: tuple[FilterStatus, ...] = (
    "failed", "unavailable", "indeterminate", "unconfigured", "skipped", "review", "passed"
)


class FilterFinding(BaseModel):
    code: str
    severity: Literal["info", "warn", "error", "critical"]
    message: str


class FilterStageSummary(BaseModel):
    id: FilterStageId
    label: str
    count: int
    status: FilterStatus
    skipped_reason: str | None = None
    limitation_reason: str | None = None
    status_counts: dict[str, int] = Field(default_factory=dict)
    reasons: list[str] = Field(default_factory=list)


FilterCheckStatus = Literal["passed", "finding", "unconfigured", "unavailable", "indeterminate"]
FilterCheckId = Literal[
    "camera_stream",
    "video_timing",
    "signal_integrity",
    "field_metadata",
    "instruction_consistency",
]
ALL_FILTER_CHECK_IDS: tuple[FilterCheckId, ...] = (
    "camera_stream",
    "video_timing",
    "signal_integrity",
    "field_metadata",
    "instruction_consistency",
)
NOT_RUN_CHECK_REASON = (
    "deterministic check was not run: the stored inspection predates the check results"
)


class FilterCheckResult(BaseModel):
    """One deterministic check result exposed next to the legacy stage summary."""

    check_id: FilterCheckId
    status: FilterCheckStatus
    scope: Literal["dataset", "episode"]
    profile_id: str | None = None
    profile_version: str | None = None
    profile_digest: str | None = None
    dictionary_id: str | None = None
    dictionary_version: str | None = None
    dictionary_digest: str | None = None
    primary_camera: str | None = None
    primary_camera_source: str | None = None
    motion_evidence: list[dict[str, Any]] = Field(default_factory=list)
    evaluated: int = 0
    total: int = 0
    samples: int = 0
    sampling_rate: float | None = None
    reason: str
    limitations: list[str] = Field(default_factory=list)
    event_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _dictionary_reference(self) -> FilterCheckResult:
        validate_dictionary_reference(
            self.dictionary_id,
            self.dictionary_version,
            self.dictionary_digest,
        )
        return self


class FilterCheckReport(BaseModel):
    """Persisted check results and their audit events for one run."""

    run_id: str
    checks: list[FilterCheckResult] = Field(default_factory=list)
    events: list[dict[str, Any]] = Field(default_factory=list)


def not_run_check_results() -> list[FilterCheckResult]:
    """Report every deterministic check as not run for a historical inspection."""
    return [
        FilterCheckResult(
            check_id=check_id,
            status="unavailable",
            scope="dataset",
            reason=NOT_RUN_CHECK_REASON,
        )
        for check_id in ALL_FILTER_CHECK_IDS
    ]


class EpisodeFilterStageStatus(BaseModel):
    count: int
    status: FilterStatus
    score: float | None = Field(default=None, ge=0, le=1)
    severity: FilterSeverity = "none"
    skipped_reason: str | None = None
    limitation_reason: str | None = None
    semantics_version: str | None = None


def aggregate_stage_statuses(
    statuses: list[EpisodeFilterStageStatus],
    *,
    enabled_stage: bool = True,
) -> tuple[FilterStatus, dict[str, int], list[str]]:
    """Aggregate enabled episode results with the shared worst-first order."""
    counts = {status: 0 for status in (*STAGE_STATUS_PRECEDENCE, "disabled")}
    reasons_by_status: dict[str, list[str]] = {status: [] for status in counts}
    for item in statuses:
        counts[item.status] += 1
        reason = item.skipped_reason or item.limitation_reason
        if reason and reason not in reasons_by_status[item.status]:
            reasons_by_status[item.status].append(reason)
    reasons = [
        reason
        for status in (*STAGE_STATUS_PRECEDENCE, "disabled")
        for reason in reasons_by_status[status]
    ]
    present = [item.status for item in statuses if item.status != "disabled"]
    if not enabled_stage:
        return "disabled", counts, reasons
    if statuses and not present:
        return "disabled", counts, reasons
    if not present:
        return "unavailable", counts, [*reasons, "no episode results"]
    return next(status for status in STAGE_STATUS_PRECEDENCE if status in present), counts, reasons


class EpisodeFilterSummary(BaseModel):
    episode_index: int
    stage_status: dict[FilterStageId, EpisodeFilterStageStatus]
    critical_findings: list[FilterFinding] = Field(default_factory=list)


class FilterSummary(BaseModel):
    dataset_path: str
    total_episodes: int
    total_frames: int
    stages: list[FilterStageSummary]
    episodes: list[EpisodeFilterSummary]
    checks: list[FilterCheckResult] = Field(default_factory=list)

    @computed_field
    @property
    def consistency(self) -> dict[str, Any]:
        """Expose historical stage disagreements without rewriting stored data."""
        inconsistencies: list[dict[str, str]] = []
        for stage in self.stages:
            episode_statuses = [
                episode.stage_status[stage.id]
                for episode in self.episodes
                if stage.id in episode.stage_status
            ]
            if not episode_statuses:
                continue
            expected, counts, reasons = aggregate_stage_statuses(episode_statuses)
            if stage.status != expected:
                inconsistencies.append(
                    {
                        "stage_id": stage.id,
                        "stored_status": stage.status,
                        "expected_status": expected,
                        "status_counts": counts,
                        "reasons": reasons,
                    }
                )
        return {"consistent": not inconsistencies, "inconsistencies": inconsistencies}


class FilterRun(BaseModel):
    run_id: str
    status: Literal["succeeded", "failed"]
    summary: FilterSummary


class VisualQualityEvidenceFrame(BaseModel):
    frame: int
    timestamp: float


class VisualQualityMetricSample(BaseModel):
    frame: int
    timestamp: float
    sharpness: float | None = None
    brightness: float | None = None
    contrast: float | None = None


class VisualQualityIncident(BaseModel):
    id: str
    camera: str
    issue: str
    start_frame: int
    end_frame: int
    start_timestamp: float
    end_timestamp: float
    sample_count: int
    worst_value: float | str
    threshold: float | str
    representative_frames: list[VisualQualityEvidenceFrame] = Field(default_factory=list)


class VisualQualityDetail(BaseModel):
    sampled_frame_count: int
    camera_count: int
    issue_sample_count: int
    affected_camera_count: int
    episode_frame_count: int
    episode_duration_seconds: float
    incidents: list[VisualQualityIncident] = Field(default_factory=list)
    metrics: dict[str, list[VisualQualityMetricSample]] = Field(default_factory=dict)
    limitations: list[str] = Field(default_factory=list)


class FilterDetail(BaseModel):
    stage_id: FilterStageId
    episode_index: int
    title: str
    status: FilterStatus
    series: dict[str, list[float]] = Field(default_factory=dict)
    thresholds: dict[str, dict[str, float]] = Field(default_factory=dict)
    table_rows: list[dict[str, Any]] = Field(default_factory=list)
    parameters: dict[str, Any] = Field(default_factory=dict)
    findings: list[FilterFinding] = Field(default_factory=list)
    skipped_reason: str | None = None
    limitation_reason: str | None = None
    limitations: list[str] = Field(default_factory=list)
    visual_quality: VisualQualityDetail | None = None


class FilterKinematicsConfig(BaseModel):
    urdf_path: str | None = None
    end_effector_link: str | None = None
    joint_names: list[str] = Field(default_factory=list)
    joint_state_indices: list[int] = Field(default_factory=list)
    eef_position_indices: list[int] = Field(default_factory=list)
    position_tolerance: float = 0.05
    resolve_tcp_offset: bool = True


class MetadataCompletenessConfig(BaseModel):
    require_task_description: bool = True
    min_camera_count: int = Field(default=2, ge=1)
    expected_camera_prefix: str = "observation.images."


class FilterVisualQualityConfig(BaseModel):
    sample_fps: float = Field(default=2.0, gt=0)
    max_frames_per_video: int = Field(default=48, ge=1)
    max_parallel_video_decodes: int = Field(default=4, ge=1, le=8)
    sample_width: int = Field(default=160, ge=16)
    sample_height: int = Field(default=120, ge=16)
    blur_laplacian_threshold: float = Field(default=18.0, ge=0)
    dark_mean_threshold: float = Field(default=25.0, ge=0, le=255)
    bright_mean_threshold: float = Field(default=235.0, ge=0, le=255)
    dark_global_mean_threshold: float = Field(default=85.0, ge=0, le=255)
    dark_global_p75_threshold: float = Field(default=120.0, ge=0, le=255)
    bright_global_mean_threshold: float = Field(default=155.0, ge=0, le=255)
    bright_global_p75_threshold: float = Field(default=185.0, ge=0, le=255)
    low_contrast_std_threshold: float = Field(default=12.0, ge=0)
    freeze_mse_threshold: float = Field(default=1.0, ge=0)
    freeze_min_run: int = Field(default=4, ge=2)


class FilterTimeSyncConfig(BaseModel):
    timestamp_jitter_seconds: float = Field(default=0.01, ge=0)
    timestamp_jitter_ratio: float = Field(default=0.25, ge=0)
    duration_tolerance_seconds: float = Field(default=0.1, ge=0)
    video_boundary_tolerance_seconds: float = Field(default=0.1, ge=0)


class MultiModalAlignmentConfig(BaseModel):
    """多模态对齐配置"""
    target_fps: float = Field(default=30.0, gt=0)
    """统一目标频率"""
    interpolation: Literal["nearest", "linear", "cubic"] = "linear"
    """插值方法"""
    max_gap_fill_ms: float = Field(default=100.0, ge=0)
    """最大插值间隙 (ms)"""
    timestamp_jitter_threshold_ms: float = Field(default=5.0, ge=0)
    """时间戳抖动阈值 (ms)"""
    enable_cross_modal: bool = True
    """启用跨模态语义对齐"""
    enable_vision_tactile: bool = True
    """启用视觉-触觉对齐"""
    enable_action_vision: bool = True
    """启用动作-视觉对齐"""
    enable_audio_text: bool = False
    """启用音频-文本对齐"""
    similarity_threshold: float = Field(default=0.6, ge=0, le=1)
    """跨模态相似度阈值"""
    dtw_radius: int = Field(default=10, ge=1)
    """DTW 搜索半径"""
    device: Literal["cpu", "cuda"] = "cpu"
    """推理设备"""


class FilterConfig(BaseModel):
    gripper_indices: list[int] = Field(default_factory=list)
    enabled_filter_stages: list[FilterStageId] = Field(
        default_factory=lambda: ALL_FILTER_STAGE_IDS.copy()
    )
    kinematics: FilterKinematicsConfig = Field(default_factory=FilterKinematicsConfig)
    visual_quality: FilterVisualQualityConfig = Field(default_factory=FilterVisualQualityConfig)
    time_sync: FilterTimeSyncConfig = Field(default_factory=FilterTimeSyncConfig)
    metadata_completeness: MetadataCompletenessConfig = Field(
        default_factory=MetadataCompletenessConfig
    )
    multimodal_alignment: MultiModalAlignmentConfig = Field(
        default_factory=MultiModalAlignmentConfig
    )
    field_rules: FieldRuleProfile | None = None


class FilterConfigPatch(BaseModel):
    gripper_indices: list[int] | None = None
    kinematics: FilterKinematicsConfig | None = None
    visual_quality: FilterVisualQualityConfig | None = None
    time_sync: FilterTimeSyncConfig | None = None
    metadata_completeness: MetadataCompletenessConfig | None = None
    multimodal_alignment: MultiModalAlignmentConfig | None = None
    field_rules: FieldRuleProfile | None = None
