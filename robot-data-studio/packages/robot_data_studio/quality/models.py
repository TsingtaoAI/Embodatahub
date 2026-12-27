from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field, computed_field, field_validator, model_validator

from robot_data_studio.identity import Actor
from .filter_models import EpisodeFilterStageStatus

CleaningStatus = Literal["passed", "review", "excluded", "unscored"]
DecisionSource = Literal["auto", "manual"]

# 审核阶段。pending → verified → approved 是正常路径, 任一段都可以转到 rejected。
ReviewStage = Literal["pending", "verified", "approved", "rejected"]
ReviewAction = Literal["verify", "approve", "reject"]
# 驳回发生在哪一段 —— 「核验时就被否」和「核验过了、批准时被否」是两回事。
RejectedAt = Literal["verification", "approval", "manual"]
FindingSeverity = Literal["info", "warn", "error", "critical"]
VlmProvider = Literal["OpenAI", "Gemini", "Local"]
CostSource = Literal["measured", "estimated"]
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
ExecutionFactorName = Literal["cleanliness", "steadiness", "efficiency"]
FidelityStatus = Literal["recorded", "unavailable", "unverified"]

SCORER_VERSION = "quality-rules-v3"
EXECUTION_FACTOR_WEIGHT_MIN = 0.25
EXECUTION_FACTOR_WEIGHT_MAX = 3.0

DEFAULT_ENABLED_FILTER_STAGES: list[FilterStageId] = [
    "visual_quality",
    "sudden_change",
    "state_action_alignment",
    "extreme_value",
    "kinematic_consistency",
    "orientation_alignment",
    "metadata_completeness",
    "multimodal_alignment",
]

DEFAULT_QUALITY_WEIGHTS: dict[str, float] = {
    "visual_quality": 1.5,
    "sudden_change": 1.5,
    "state_action_alignment": 1.5,
    "extreme_value": 2.0,
    "kinematic_consistency": 2.0,
    "orientation_alignment": 1.0,
    "task_success": 2.0,
}

DEFAULT_EXECUTION_WEIGHTS: dict[ExecutionFactorName, float] = {
    "cleanliness": 1.0,
    "steadiness": 1.0,
    "efficiency": 1.0,
}


DEFAULT_VLM_PROMPT = (
    "You are an automated robot episode evaluator. The images are sampled from the "
    "main camera at important trajectory moments: the start, gripper open/close "
    "events, and the final state. Judge whether the task was successfully completed "
    "from the sequence and final object state. Transparent objects, grayscale video, "
    "and small buttons can be subtle; inspect the full sequence carefully instead of "
    "assuming absence from one low-contrast frame. Return only JSON with success, "
    "score, and reason."
)


class VlmSettings(BaseModel):
    enabled: bool = False
    provider: VlmProvider = "OpenAI"
    model: str = "gpt-4o-mini"
    model_version: str | None = None
    api_base_url: str | None = None
    api_key: str | None = Field(default=None, exclude=True)
    prompt: str = DEFAULT_VLM_PROMPT
    sample_frames: int = Field(default=4, ge=1, le=12)

    @computed_field
    @property
    def api_key_configured(self) -> bool:
        return bool(self.api_key)


class VlmEvaluation(BaseModel):
    success: bool
    score: float = Field(ge=0, le=1)
    reason: str = ""
    raw_response: dict | None = None
    token_usage: dict | None = None
    # Number of visual items actually submitted with the successful provider request.
    image_count: int | None = None


class CostSettings(BaseModel):
    """Token-based unit prices and an optional per-run budget for one project."""

    input_price_per_million: float = Field(default=0.0, ge=0)
    output_price_per_million: float = Field(default=0.0, ge=0)
    budget: float | None = Field(default=None, ge=0)

    @field_validator("input_price_per_million", "output_price_per_million")
    @classmethod
    def validate_finite_price(cls, value: float) -> float:
        if not math.isfinite(value) or value < 0:
            raise ValueError("prices must be finite and non-negative")
        return value

    @field_validator("budget")
    @classmethod
    def validate_budget(cls, value: float | None) -> float | None:
        if value is None:
            return None
        if not math.isfinite(value) or value <= 0:
            raise ValueError("budget must be finite and greater than zero when set")
        return value


class CostEntry(BaseModel):
    """Immutable per-episode cost record. Defaulted so legacy state stays readable."""

    episode_index: int
    image_count: int = 0
    duration_seconds: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    input_price_per_million: float = 0.0
    output_price_per_million: float = 0.0
    cost: float = 0.0
    cost_source: CostSource = "estimated"


class ExecutionFactorValue(BaseModel):
    """One deterministic execution factor: a bounded value or an explicit reason."""

    value: float | None = None
    limitation: str | None = None

    @field_validator("value")
    @classmethod
    def validate_value(cls, value: float | None) -> float | None:
        if value is None:
            return None
        if not math.isfinite(value) or not 0.0 <= value <= 1.0:
            raise ValueError("execution factor value must be finite and between 0 and 1")
        return value

    @model_validator(mode="after")
    def require_limitation_when_unavailable(self) -> ExecutionFactorValue:
        if self.value is None and (not self.limitation or not self.limitation.strip()):
            raise ValueError("unavailable execution factor requires a limitation")
        return self


class ExecutionFactors(BaseModel):
    cleanliness: ExecutionFactorValue
    steadiness: ExecutionFactorValue
    efficiency: ExecutionFactorValue


class BudgetContinuation(BaseModel):
    """Durable, one-shot record of an accepted over-budget estimate."""

    project_id: str
    estimate: float
    actor: Actor
    accepted_at: datetime
    consumed_at: datetime | None = None

    @field_validator("estimate")
    @classmethod
    def validate_estimate(cls, value: float) -> float:
        if not math.isfinite(value) or value <= 0:
            raise ValueError("estimate must be finite and greater than zero")
        return value


class CleaningConfig(BaseModel):
    pass_threshold: float = Field(default=0.8, ge=0, le=1)
    review_threshold: float = Field(default=0.6, ge=0, le=1)
    overwrite_manual: bool = False
    enabled_filter_stages: list[FilterStageId] = Field(
        default_factory=lambda: DEFAULT_ENABLED_FILTER_STAGES.copy()
    )
    quality_weights: dict[str, float] = Field(default_factory=lambda: DEFAULT_QUALITY_WEIGHTS.copy())
    execution_weights: dict[ExecutionFactorName, float] = Field(
        default_factory=lambda: DEFAULT_EXECUTION_WEIGHTS.copy()
    )
    vlm: VlmSettings = Field(default_factory=VlmSettings)
    # 价格来自项目的 CostSettingsStore, 在 run_cleaning 时注入; 默认保证旧状态可读。
    cost: CostSettings = Field(default_factory=CostSettings)

    @field_validator("quality_weights")
    @classmethod
    def validate_quality_weights(cls, weights: dict[str, float]) -> dict[str, float]:
        invalid = {
            name: value
            for name, value in weights.items()
            if not 0.25 <= value <= 3.0
        }
        if invalid:
            raise ValueError("quality weights must be between 0.25 and 3.0")
        return weights

    @field_validator("execution_weights")
    @classmethod
    def validate_execution_weights(
        cls, weights: dict[ExecutionFactorName, float]
    ) -> dict[ExecutionFactorName, float]:
        if set(weights) != set(DEFAULT_EXECUTION_WEIGHTS):
            raise ValueError(
                "execution_weights must define exactly cleanliness, steadiness and efficiency"
            )
        invalid = {
            name: value
            for name, value in weights.items()
            if not math.isfinite(value)
            or not EXECUTION_FACTOR_WEIGHT_MIN <= value <= EXECUTION_FACTOR_WEIGHT_MAX
        }
        if invalid:
            raise ValueError(
                f"execution weights must be finite and between "
                f"{EXECUTION_FACTOR_WEIGHT_MIN} and {EXECUTION_FACTOR_WEIGHT_MAX}"
            )
        return weights


class QualityFinding(BaseModel):
    code: str
    severity: FindingSeverity
    message: str


ProducerSnapshotSource = Literal["audit_event", "label_timeline"]


class ReviewProducerSnapshot(BaseModel):
    """Authoritative producer metadata captured with a review decision."""

    source: ProducerSnapshotSource
    kind: str | None = None
    name: str | None = None
    version: str | None = None
    model_name: str | None = None
    model_version: str | None = None
    prompt_version: str | None = None


class ReviewVlmSnapshot(BaseModel):
    """Recorded VLM scoring configuration used by the stored cleaning run."""

    provider: str | None = None
    model: str | None = None
    model_version: str | None = None
    prompt_version: str | None = None


class ReviewBasisEvent(BaseModel):
    """Immutable snapshot of one cited v1 audit event."""

    event_id: str
    code: str
    severity: FindingSeverity
    summary: str
    start_seconds: float | None = None
    end_seconds: float | None = None
    producer: ReviewProducerSnapshot


class StageDecision(BaseModel):
    """一次留痕: 谁、什么时候、按了哪个键、说了什么、依据了什么。"""

    action: ReviewAction
    actor: Actor
    at: datetime
    note: str | None = None
    basis_event_ids: list[str] = Field(default_factory=list)
    resolution_refs: list[str] = Field(default_factory=list)
    basis_events: list[ReviewBasisEvent] = Field(default_factory=list)
    producer_snapshots: list[ReviewProducerSnapshot] = Field(default_factory=list)
    vlm_snapshot: ReviewVlmSnapshot | None = None
    effective_status: CleaningStatus | None = None
    gate_denial_reasons: list[str] = Field(default_factory=list)


class EpisodeReview(BaseModel):
    """两段式审核留痕: 核验与批准分别落笔, 任一段都可以驳回。

    单独存三个槽位而不是一个最终状态, 是为了让「谁批的」和「谁核验的」都留得住 ——
    只记一个 approved 的话, 那段核验意见就永久消失了。
    """

    verification: StageDecision | None = None
    approval: StageDecision | None = None
    # 旧 {status} 接口的直接裁决。它是跳过流程的, 所以不写进上面两个槽位 ——
    # 替用户伪造一次核验, 比没有核验更糟。
    manual: StageDecision | None = None

    @computed_field
    @property
    def stage(self) -> ReviewStage:
        if self.manual is not None:
            return "approved" if self.manual.action == "approve" else "rejected"
        if self.approval is not None:
            return "approved" if self.approval.action == "approve" else "rejected"
        if self.verification is not None:
            return "verified" if self.verification.action == "verify" else "rejected"
        return "pending"

    @computed_field
    @property
    def rejected_at(self) -> RejectedAt | None:
        if self.manual is not None and self.manual.action == "reject":
            return "manual"
        if self.approval is not None and self.approval.action == "reject":
            return "approval"
        if self.verification is not None and self.verification.action == "reject":
            return "verification"
        return None


class BudgetPausedError(Exception):
    """批处理前的费用估算超过项目预算, 在调用模型前暂停。"""

    def __init__(self, estimate: float, budget: float) -> None:
        self.estimate = estimate
        self.budget = budget
        super().__init__(
            f"estimated cost {estimate} exceeds budget {budget}; "
            "explicit continuation is required before spending"
        )


class ReviewTransitionError(Exception):
    """非法的审核跃迁。main.py 把它映射成 409 —— 这是「和当前状态冲突」, 不是「请求写错了」。"""


class EpisodeFidelity(BaseModel):
    """Independent, exportable fidelity basis for one episode."""

    status: FidelityStatus
    basis: str
    unavailable_reasons: list[str] = Field(default_factory=list)
    evidence_digest: str | None = None
    value: float | None = None

    @model_validator(mode="after")
    def require_reasons_when_unavailable(self) -> EpisodeFidelity:
        if self.status == "unavailable" and not self.unavailable_reasons:
            raise ValueError("an unavailable fidelity dimension must name missing evidence")
        return self


class FidelityScoredFactor(BaseModel):
    """A score retained as reference only because its signal is not recorded."""

    name: str
    value: float
    source_signal: str
    reference_only: bool = False
    reason: str | None = None


class EpisodeQualityResult(BaseModel):
    episode_index: int
    score: float | None
    data_quality_score: float | None = None
    task_success_score: float | None = None
    status: CleaningStatus
    source: DecisionSource
    per_attribute_scores: dict[str, float]
    findings: list[QualityFinding]
    review_note: str | None = None
    # 有默认值 ⇒ 老的 cleaning_state.json 不用迁移, 读出来就是「没有留痕」。
    review: EpisodeReview | None = None
    cost: CostEntry | None = None
    execution_factors: ExecutionFactors | None = None
    fidelity: EpisodeFidelity | None = None
    reference_only_factors: list[FidelityScoredFactor] = Field(default_factory=list)
    result_version: str | None = None
    filter_stage_status: dict[str, EpisodeFilterStageStatus] = Field(default_factory=dict)
    updated_at: datetime

    @model_validator(mode="after")
    def populate_compatible_scores(self) -> EpisodeQualityResult:
        if self.result_version is None:
            self.result_version = self.updated_at.isoformat()
        if self.data_quality_score is None and self.score is not None:
            self.data_quality_score = self.score
        elif self.score is None and self.data_quality_score is not None:
            self.score = self.data_quality_score
        return self


class ReviewSyncResult(BaseModel):
    status: Literal["synced", "skipped", "failed"]
    reason: str | None = None
    error: str | None = None


class EpisodeDecisionResponse(EpisodeQualityResult):
    """HTTP response for a decision; sync state is transient, not persisted locally."""

    review_sync: ReviewSyncResult


class CleaningStageSummary(BaseModel):
    status: str
    episode_count: int
    status_counts: dict[str, int]
    reasons: list[str] = Field(default_factory=list)


class CleaningSummary(BaseModel):
    total: int
    passed_count: int
    review_count: int
    excluded_count: int
    unscored_count: int
    results: list[EpisodeQualityResult]
    config: CleaningConfig
    scorer_version: str
    requires_rerun: bool = False
    previous_scorer_version: str | None = None
    total_cost: float = 0.0
    stage_statuses: dict[str, CleaningStageSummary] = Field(default_factory=dict)

    @computed_field
    @property
    def cost_count(self) -> int:
        return sum(1 for result in self.results if result.cost is not None)


class CleaningRun(BaseModel):
    run_id: str
    status: Literal["queued", "running", "succeeded", "failed"]
    summary: CleaningSummary


class EpisodeDecisionRequest(BaseModel):
    """两种用法: 新的 ``action`` 走两段式审核, 老的 ``status`` 仍是一次直接裁决。

    两者互斥 —— 同时给会让「这句到底是留痕还是越权」变得没法解释。
    """

    status: Literal["passed", "review", "excluded"] | None = None
    action: ReviewAction | None = None
    note: str | None = None
    basis_event_ids: list[str] | None = None
    resolution_refs: list[str] | None = None

    @model_validator(mode="after")
    def require_exactly_one_intent(self) -> EpisodeDecisionRequest:
        if (self.status is None) == (self.action is None):
            raise ValueError("provide exactly one of 'action' or 'status'")
        return self


def utc_now() -> datetime:
    return datetime.now(UTC)
