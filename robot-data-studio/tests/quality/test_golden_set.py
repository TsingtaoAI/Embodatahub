from __future__ import annotations

import pytest
from robot_data_studio.quality.golden_set import (
    GOLDEN_SET_METRIC,
    GOLDEN_SET_TARGET,
    GoldenSetError,
    evaluate_golden_set,
    spearman_rank_correlation,
)


def _scored(*pairs: tuple[int, float | None]) -> list[dict[str, object]]:
    return [{"episode_index": episode, "score": score} for episode, score in pairs]


def test_missing_golden_set_is_unavailable_and_unverified() -> None:
    evaluation = evaluate_golden_set(None, _scored((0, 0.9), (1, 0.4)))

    assert evaluation.available is False
    assert evaluation.value is None
    assert evaluation.metric == GOLDEN_SET_METRIC
    assert evaluation.target == GOLDEN_SET_TARGET
    assert evaluation.met is None
    assert evaluation.status == "unavailable"
    assert evaluation.verification == "unverified"
    assert evaluation.reason is not None
    assert "golden set is missing" in evaluation.reason
    assert evaluation.production_accuracy_claim is False


def test_empty_or_small_or_unmatched_golden_set_stays_unavailable() -> None:
    results = _scored((0, 0.9), (1, 0.4))
    empty = evaluate_golden_set({"episodes": []}, results)
    assert empty.status == "unavailable"
    assert "no episodes" in (empty.reason or "")

    single = evaluate_golden_set(
        {"episodes": [{"episode_id": 0, "human_rank": 2.0}]}, results
    )
    assert single.status == "unavailable"
    assert "at least two ranked episodes" in (single.reason or "")

    unmatched = evaluate_golden_set(
        {
            "episodes": [
                {"episode_id": "missing-a", "human_rank": 2.0},
                {"episode_id": "missing-b", "human_rank": 1.0},
            ]
        },
        results,
    )
    assert unmatched.status == "unavailable"
    assert "fewer than two golden-set episodes" in (unmatched.reason or "")


def test_fixture_calculation_identifies_rank_correlation_and_target() -> None:
    golden_set = {
        "episodes": [
            {"episode_id": 0, "human_rank": 4.0},
            {"episode_id": 1, "human_rank": 3.0},
            {"episode_id": 2, "human_rank": 2.0},
            {"episode_id": 3, "human_rank": 1.0},
        ]
    }
    results = _scored((0, 0.92), (1, 0.71), (2, 0.44), (3, 0.18))

    evaluation = evaluate_golden_set(golden_set, results, fixture_only=True)

    assert evaluation.available is True
    assert evaluation.value == pytest.approx(1.0)
    assert evaluation.met is True
    assert evaluation.status == "pass"
    assert evaluation.verification == "verified"
    assert evaluation.sample_size == 4
    assert evaluation.scope == "fixture_validation"
    assert evaluation.production_accuracy_claim is False
    assert evaluation.note is not None
    assert "not a production-accuracy" in evaluation.note
    assert "golden-set metric" in evaluation.note


def test_fixture_calculation_reports_fail_below_target_and_uses_average_ties() -> None:
    golden_set = [
        {"episode_id": "a", "human_rank": 1.0},
        {"episode_id": "b", "human_rank": 2.0},
        {"episode_id": "c", "human_rank": 3.0},
    ]
    # Episode identifiers are matched as strings for both golden entries and results.
    results = [
        {"episode_id": "a", "score": 0.9},
        {"episode_id": "b", "score": 0.5},
        {"episode_id": "c", "score": 0.1},
    ]
    failure = evaluate_golden_set(golden_set, results, fixture_only=True)
    assert failure.value == pytest.approx(-1.0)
    assert failure.met is False
    assert failure.status == "fail"

    tied = evaluate_golden_set(
        {
            "episodes": [
                {"episode_index": 0, "human_score": 1.0},
                {"episode_index": 1, "human_score": 2.0},
                {"episode_index": 2, "human_score": 2.0},
                {"episode_index": 3, "human_score": 3.0},
            ]
        },
        _scored((0, 0.2), (1, 0.5), (2, 0.5), (3, 0.8)),
    )
    assert tied.value == pytest.approx(1.0)
    assert tied.scope == "golden_set"
    assert tied.note is None


def test_undefined_correlation_is_unavailable_not_zero() -> None:
    golden_set = {
        "episodes": [
            {"episode_id": 0, "human_rank": 1.0},
            {"episode_id": 1, "human_rank": 1.0},
        ]
    }
    evaluation = evaluate_golden_set(golden_set, _scored((0, 0.9), (1, 0.2)))
    assert evaluation.available is False
    assert evaluation.value is None
    assert "no rank variation" in (evaluation.reason or "")
    assert spearman_rank_correlation([1.0, 1.0], [0.2, 0.9]) is None


def test_malformed_golden_set_and_non_finite_scores_are_rejected() -> None:
    with pytest.raises(GoldenSetError):
        evaluate_golden_set({"episodes": [{"episode_id": 0}]}, [])
    with pytest.raises(GoldenSetError):
        evaluate_golden_set(
            {"episodes": [{"episode_id": 0, "human_rank": float("nan")}]}, []
        )
    with pytest.raises(GoldenSetError):
        evaluate_golden_set(
            {
                "episodes": [
                    {"episode_id": 0, "human_rank": 1.0},
                    {"episode_id": 1, "human_rank": 2.0},
                ]
            },
            [{"episode_index": 0, "score": float("inf")}],
        )
