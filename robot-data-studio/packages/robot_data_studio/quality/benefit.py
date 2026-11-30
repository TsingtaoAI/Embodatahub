"""修复收益排序。

findings 只带 ``(code, severity, message)``, 用户面对一屏 warn/error 无从下手: 到底该先
去补动作字段, 还是先修那 3 集的时间戳抖动? 这里给每个 code 补上「对训练的影响」和
「修起来多贵」两个维度, 再按

    优先级 = 影响分 × 严重度 × 出现比例 / 修复成本

排一次序, 让「先修哪个」有个能讲清楚的依据。

刻意在**读取时**计算、不落盘: 影响分级是经验判断, 以后一定会调; 写进 cleaning_state.json
就意味着每次调整都要迁移老数据, 而它本质上只是个视图。
"""

from __future__ import annotations

from typing import Literal, NamedTuple

from pydantic import BaseModel

from .models import EpisodeQualityResult, FindingSeverity

TrainImpact = Literal["A", "B", "C", "D"]
Fixability = Literal["auto", "manual", "external"]

# A: 直接毒化训练信号(动作/状态本身是错的), 不修就不能用
# B: 不致命但显著降低样本价值或引入偏差
# C: 影响可用性与一致性, 一般不直接污染梯度
# D: 只影响元数据整洁度/管理, 不进训练
GRADE_WEIGHT: dict[str, float] = {"A": 1.0, "B": 0.6, "C": 0.3, "D": 0.1}

SEVERITY_WEIGHT: dict[str, float] = {
    "critical": 1.0,
    "error": 0.8,
    "warn": 0.5,
    "info": 0.25,
}
_SEVERITY_RANK: dict[str, int] = {"info": 0, "warn": 1, "error": 2, "critical": 3}

# 每条 finding 最多留几条样例消息给界面展示; 再多也只是重复。
MAX_SAMPLE_MESSAGES = 3


class FindingImpact(NamedTuple):
    train_impact: TrainImpact
    repair_cost: int  # 1(一条命令) .. 5(要重录/重新标定)
    fixability: Fixability
    note: str


def _impact(train_impact, repair_cost, fixability, note) -> FindingImpact:
    return FindingImpact(train_impact, repair_cost, fixability, note)


# 键是 scorer/filter_service/metadata_completeness 实际产出的 finding code。
# 改这些代码时记得回来对一眼, 漏掉的会落进 DEFAULT_IMPACT 并在 unknown_codes 里列出来。
FINDING_IMPACT: dict[str, FindingImpact] = {
    # ---- 直接损坏信号: 不修就没法训 ----
    "empty_episode": _impact("A", 1, "auto", "没有帧, 直接剔除即可"),
    "non_finite_signal": _impact("A", 2, "auto", "NaN/Inf 会把 loss 直接带崩"),
    "dimension_mismatch": _impact("A", 3, "manual", "维度对不上, 无法与动作对齐"),
    "action_missing": _impact("A", 4, "external", "没有动作标签就做不了模仿学习"),
    "time_sync": _impact("A", 3, "manual", "状态与动作错位是最隐蔽的毒药: 分数还行, 策略学歪"),
    # ---- 明显降低样本价值 ----
    "non_monotonic_timestamp": _impact("B", 2, "auto", "时间戳回退会打乱时序切分"),
    "episode_incomplete": _impact("B", 3, "manual", "演示没做完, 尾部动作没有意义"),
    "video_file_missing": _impact("B", 3, "external", "视觉策略缺视频等于废样本"),
    "action_jump": _impact("B", 2, "auto", "突变点会让动作分布长出重尾"),
    "extreme_value": _impact("B", 2, "auto", "越界值通常是传感器跳变"),
    "multimodal_alignment": _impact("B", 3, "manual", "视觉与动作不同步, 多模态策略会学错对应关系"),
    "visual_quality": _impact("B", 3, "manual", "画面质量差, 视觉编码器学到的是噪声"),
    "temporal": _impact("B", 3, "manual", "时序对齐问题"),
    # ---- 影响可用性/一致性 ----
    "kinematic_consistency": _impact("C", 3, "manual", "运动学不自洽, 但数值上仍可训"),
    "orientation_alignment": _impact("C", 3, "manual", "姿态标定偏差"),
    "vlm_failed": _impact("C", 3, "manual", "任务成功判定失败, 需要人工复核"),
    "dimension_metadata_mismatch": _impact("C", 3, "manual", "声明维度与实际不符, 埋着后患"),
    "camera_naming": _impact("C", 2, "auto", "相机命名不统一, 多数据集合并时会错位"),
    "resolution_inconsistent": _impact("C", 2, "manual", "分辨率不一致, 需要统一缩放"),
    "video_missing": _impact("C", 2, "external", "纯数值策略不需要视频; 用视觉时才要紧"),
    "action_names_missing": _impact("C", 2, "manual", "关节名缺失, 影响可读性与跨本体复用"),
    # ---- 只影响整洁度 ----
    "task_description_missing": _impact("D", 1, "manual", "只有语言条件训练才需要"),
    "resolution_unknown": _impact("D", 1, "auto", "元数据缺分辨率, 不影响数值通道"),
    "single_view": _impact("D", 1, "external", "单视角本身不是错, 看任务需求"),
    "metadata_completeness": _impact("D", 1, "manual", "元数据不齐, 影响管理不影响训练"),
    "not_configured": _impact("D", 1, "manual", "只是没配, 不是数据有问题"),
    "model_not_available": _impact("D", 1, "external", "缺模型文件, 与数据质量无关"),
    "vlm_unavailable": _impact("D", 1, "external", "VLM 服务不可用, 与数据质量无关"),
}

# *_unconfigured 是「这个检查项还没配」, 不代表数据有问题 —— 排在后面, 但要让用户能一眼
# 看出来「这堆 warn 其实是同一件事: 去把配置补上」。
UNCONFIGURED_IMPACT = _impact("C", 1, "manual", "检查项未配置: 补配置即可, 不用改数据")

# 前缀表按长度倒序匹配, 所以更具体的前缀要写成更长的那个。
PREFIX_IMPACT: tuple[tuple[str, FindingImpact], ...] = (
    # 分数偏低的软判据: 分数本身是启发式的, 不值得当成必须修的硬伤。
    ("low_", _impact("C", 2, "manual", "评分偏低, 属软判据, 建议抽查而非全修")),
    ("temporal_", _impact("B", 3, "manual", "时序对齐问题")),
    ("vlm_", _impact("C", 2, "external", "VLM 相关, 与数据本身无关")),
)

DEFAULT_IMPACT = _impact("C", 3, "manual", "未收录的规则, 按中等优先级处理")


def resolve_impact(code: str) -> tuple[FindingImpact, bool]:
    """(影响分级, 是否已收录)。未收录的绝不丢弃, 只是标出来让人来补表。"""
    exact = FINDING_IMPACT.get(code)
    if exact is not None:
        return exact, True
    if code.endswith("_unconfigured"):
        return UNCONFIGURED_IMPACT, True
    for prefix, impact in PREFIX_IMPACT:
        if code.startswith(prefix):
            return impact, True
    return DEFAULT_IMPACT, False


class BenefitRow(BaseModel):
    code: str
    train_impact: TrainImpact
    fixability: Fixability
    repair_cost: int
    severity: FindingSeverity
    affected_episodes: int
    prevalence: float
    priority: float
    known: bool
    note: str
    sample_messages: list[str]


class BenefitReport(BaseModel):
    total_episodes: int
    scored_episodes: int
    rows: list[BenefitRow]
    unknown_codes: list[str]


class _Accumulator:
    __slots__ = ("episodes", "severities", "messages")

    def __init__(self) -> None:
        self.episodes = 0
        self.severities: set[str] = set()
        self.messages: list[str] = []


def build_benefit_report(
    results: list[EpisodeQualityResult],
    total_episodes: int | None = None,
) -> BenefitReport:
    total = total_episodes if total_episodes is not None else len(results)
    if total <= 0:
        total = len(results)

    by_code: dict[str, _Accumulator] = {}
    for result in results:
        # 同一集里同一个 code 可能出现多次; 只按集计一次, 否则 prevalence 会超过 1。
        # 但消息照收 —— 一集里「第 3 帧跳变」和「第 9 帧跳变」是两条不同的证据。
        seen: set[str] = set()
        for finding in result.findings:
            accumulator = by_code.setdefault(finding.code, _Accumulator())
            if finding.code not in seen:
                seen.add(finding.code)
                accumulator.episodes += 1
            accumulator.severities.add(finding.severity)
            if finding.message not in accumulator.messages:
                accumulator.messages.append(finding.message)

    rows: list[BenefitRow] = []
    for code, accumulator in by_code.items():
        severity = max(
            accumulator.severities,
            key=lambda item: _SEVERITY_RANK.get(item, 0),
        )
        impact, known = resolve_impact(code)
        prevalence = accumulator.episodes / total if total else 0.0
        priority = (
            100.0
            * GRADE_WEIGHT[impact.train_impact]
            * SEVERITY_WEIGHT.get(severity, 0.5)
            * prevalence
            / impact.repair_cost
        )
        rows.append(
            BenefitRow(
                code=code,
                train_impact=impact.train_impact,
                fixability=impact.fixability,
                repair_cost=impact.repair_cost,
                severity=severity,
                affected_episodes=accumulator.episodes,
                prevalence=round(prevalence, 4),
                priority=round(priority, 2),
                known=known,
                note=impact.note,
                sample_messages=accumulator.messages[:MAX_SAMPLE_MESSAGES],
            )
        )

    # 优先级降序; 同分按影响面、再按 code 排序, 保证两次请求的顺序一致。
    rows.sort(key=lambda row: (-row.priority, -row.affected_episodes, row.code))
    return BenefitReport(
        total_episodes=total,
        scored_episodes=sum(1 for result in results if result.findings),
        rows=rows,
        unknown_codes=[row.code for row in rows if not row.known],
    )
