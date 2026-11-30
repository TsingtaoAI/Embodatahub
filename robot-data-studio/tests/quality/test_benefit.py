from __future__ import annotations

from datetime import datetime, timezone

from robot_data_studio.quality.benefit import (
    build_benefit_report,
    resolve_impact,
)
from robot_data_studio.quality.models import EpisodeQualityResult, QualityFinding


def _result(index: int, findings: list[QualityFinding]) -> EpisodeQualityResult:
    return EpisodeQualityResult(
        episode_index=index,
        score=0.9,
        status="passed",
        source="auto",
        per_attribute_scores={},
        findings=findings,
        updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )


def test_unknown_codes_are_kept_not_dropped() -> None:
    """表里没有的 code 也必须出现 —— 悄悄丢掉正是这套排序最不该犯的错。"""
    report = build_benefit_report([_result(0, [QualityFinding(code="brand_new_check", severity="warn", message="?")])])

    assert [row.code for row in report.rows] == ["brand_new_check"]
    assert report.unknown_codes == ["brand_new_check"]
    assert report.rows[0].known is False


def test_known_codes_are_not_listed_as_unknown() -> None:
    report = build_benefit_report(
        [
            _result(
                0,
                [
                    QualityFinding(code="empty_episode", severity="critical", message="no frames"),
                    QualityFinding(code="low_score", severity="info", message="soft"),
                ],
            )
        ]
    )

    assert report.rows[0].code == "empty_episode"
    assert report.unknown_codes == []


def test_prevalence_counts_each_episode_once() -> None:
    """同一集里同一 code 出现多次只能算一集, 否则 prevalence 会超过 1。"""
    repeated = [
        QualityFinding(code="action_jump", severity="warn", message="at frame 3"),
        QualityFinding(code="action_jump", severity="warn", message="at frame 9"),
    ]
    report = build_benefit_report([_result(0, repeated), _result(1, [])], total_episodes=2)

    row = next(item for item in report.rows if item.code == "action_jump")
    assert row.affected_episodes == 1
    assert row.prevalence == 0.5
    # 只算一集, 但两条消息都留着 —— 第 3 帧和第 9 帧是两处不同的毛病。
    assert row.sample_messages == ["at frame 3", "at frame 9"]


def test_hard_and_cheap_outranks_slow_and_cosmetic() -> None:
    """同样普遍: 直接毒化信号且一键可修的, 必须排在只影响元数据的之前。"""
    report = build_benefit_report(
        [
            _result(
                0,
                [
                    QualityFinding(code="non_finite_signal", severity="error", message="nan"),
                    QualityFinding(code="task_description_missing", severity="error", message="no text"),
                ],
            )
        ]
    )

    assert [row.code for row in report.rows] == ["non_finite_signal", "task_description_missing"]
    assert report.rows[0].priority > report.rows[1].priority


def test_widespread_issue_outranks_an_equally_cheap_rarity() -> None:
    """等级、严重度、修复成本都一样时, 影响面大的先修。"""
    results = [
        _result(0, [QualityFinding(code="non_monotonic_timestamp", severity="warn", message="back")])
    ]
    results += [
        _result(index, [QualityFinding(code="action_jump", severity="warn", message="jump")])
        for index in range(1, 5)
    ]
    report = build_benefit_report(results, total_episodes=5)

    assert [row.code for row in report.rows] == ["action_jump", "non_monotonic_timestamp"]


def test_a_severe_defect_beats_a_common_cosmetic_one() -> None:
    """影响面盖不过等级×严重度/成本: 4 集的抖动不该压过 1 集的不修就没法训。"""
    results = [
        _result(index, [QualityFinding(code="action_jump", severity="warn", message="jump")])
        for index in range(4)
    ]
    results.append(
        _result(4, [QualityFinding(code="empty_episode", severity="critical", message="empty")])
    )
    report = build_benefit_report(results, total_episodes=5)

    assert [row.code for row in report.rows] == ["empty_episode", "action_jump"]


def test_severity_taken_from_the_worst_occurrence() -> None:
    report = build_benefit_report(
        [
            _result(0, [QualityFinding(code="kinematic_consistency", severity="info", message="ok")]),
            _result(1, [QualityFinding(code="kinematic_consistency", severity="error", message="bad")]),
        ]
    )

    assert report.rows[0].severity == "error"


def test_empty_input_is_a_valid_report() -> None:
    report = build_benefit_report([])

    assert report.total_episodes == 0
    assert report.rows == []
    assert report.scored_episodes == 0


def test_unconfigured_codes_read_as_one_configuration_gap() -> None:
    impact, known = resolve_impact("visual_quality_unconfigured")

    assert known is True
    assert impact.fixability == "manual"
    assert impact.repair_cost == 1
    assert "配置" in impact.note


def test_ordering_is_stable_across_calls() -> None:
    results = [
        _result(0, [QualityFinding(code="extreme_value", severity="warn", message="a")]),
        _result(1, [QualityFinding(code="action_jump", severity="warn", message="b")]),
    ]

    first = [row.code for row in build_benefit_report(results).rows]
    second = [row.code for row in build_benefit_report(results).rows]

    assert first == second
