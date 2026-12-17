"""Golden-set rank-correlation evaluation for unified execution scores.

The evaluator is intentionally pure and dependency-light. It computes Spearman
rank correlation only when an explicit golden set with human rankings and at
least two comparable scored episodes are supplied. Without a golden set the
metric is reported as ``unavailable`` / ``unverified`` and the >= 0.70 target is
recorded as a target only, never as a measured result.

Constructed fixtures used to validate this calculation must pass
``fixture_only=True``. Their result is labelled ``fixture_validation`` and is
never a production-accuracy claim.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any, Literal

GOLDEN_SET_TARGET = 0.7
GOLDEN_SET_METRIC = "spearman_rank_correlation"
EvaluationStatus = Literal["pass", "fail", "unavailable"]
VerificationStatus = Literal["verified", "unverified"]
EvaluationScope = Literal["golden_set", "fixture_validation"]


class GoldenSetError(ValueError):
    """Raised when a supplied golden-set document is structurally invalid."""


@dataclass(frozen=True)
class GoldenSetEvaluation:
    """Result of comparing unified scores against human golden-set rankings."""

    metric: str = GOLDEN_SET_METRIC
    target: float = GOLDEN_SET_TARGET
    available: bool = False
    value: float | None = None
    status: EvaluationStatus = "unavailable"
    verification: VerificationStatus = "unverified"
    met: bool | None = None
    sample_size: int = 0
    reason: str | None = None
    scope: EvaluationScope = "golden_set"
    production_accuracy_claim: bool = False
    note: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _unavailable(
    reason: str,
    *,
    scope: EvaluationScope,
    note: str | None,
    sample_size: int = 0,
) -> GoldenSetEvaluation:
    return GoldenSetEvaluation(
        available=False,
        value=None,
        status="unavailable",
        verification="unverified",
        met=None,
        sample_size=sample_size,
        reason=reason,
        scope=scope,
        production_accuracy_claim=False,
        note=note,
    )


def _fixture_note(fixture_only: bool) -> str | None:
    if not fixture_only:
        return None
    return (
        "constructed fixture validation only; this is not a production-accuracy "
        "or golden-set metric"
    )


def _field(entry: Mapping[str, Any], names: tuple[str, ...]) -> Any:
    for name in names:
        if name in entry:
            return entry[name]
    return None


def _parse_golden_set(
    golden_set: Mapping[str, Any] | Sequence[Mapping[str, Any]],
) -> dict[str, float] | None:
    episodes: Any
    if isinstance(golden_set, Mapping):
        if "episodes" in golden_set:
            episodes = golden_set["episodes"]
        elif "rankings" in golden_set:
            episodes = golden_set["rankings"]
        else:
            raise GoldenSetError(
                "golden set document must contain an 'episodes' or 'rankings' list"
            )
    elif isinstance(golden_set, Sequence) and not isinstance(golden_set, (str, bytes)):
        episodes = golden_set
    else:
        raise GoldenSetError("golden set must be a mapping or a sequence of ranked episodes")

    if episodes is None:
        return None
    if not isinstance(episodes, Sequence) or isinstance(episodes, (str, bytes)):
        raise GoldenSetError("golden set episodes must be a list")

    entries: dict[str, float] = {}
    for index, raw in enumerate(episodes):
        if not isinstance(raw, Mapping):
            raise GoldenSetError(f"golden set entry {index} must be an object")
        identifier = _field(raw, ("episode_id", "episode_index", "id"))
        if identifier is None or isinstance(identifier, (dict, list, bool)):
            raise GoldenSetError(
                f"golden set entry {index} requires an episode_id or episode_index"
            )
        rank = _field(raw, ("human_rank", "human_score", "rank", "quality_rank"))
        if isinstance(rank, bool) or not isinstance(rank, (int, float)):
            raise GoldenSetError(
                f"golden set entry {index} requires a numeric human_rank or human_score"
            )
        if not math.isfinite(float(rank)):
            raise GoldenSetError(f"golden set entry {index} human rank must be finite")
        key = str(identifier)
        if key in entries:
            raise GoldenSetError(f"golden set contains duplicate episode identifier {key!r}")
        entries[key] = float(rank)
    return entries


def _result_pairs(
    results: Sequence[Any],
) -> dict[str, float]:
    scores: dict[str, float] = {}
    for index, result in enumerate(results):
        if isinstance(result, Mapping):
            identifier = _field(result, ("episode_index", "episode_id"))
            score = result.get("score")
        else:
            identifier = getattr(result, "episode_index", None)
            if identifier is None:
                identifier = getattr(result, "episode_id", None)
            score = getattr(result, "score", None)
        if identifier is None:
            raise GoldenSetError(f"scored result {index} has no episode identifier")
        if score is None:
            continue
        if isinstance(score, bool) or not isinstance(score, (int, float)):
            raise GoldenSetError(f"scored result {index} has a non-numeric unified score")
        if not math.isfinite(float(score)):
            raise GoldenSetError(f"scored result {index} has a non-finite unified score")
        scores[str(identifier)] = float(score)
    return scores


def _average_ranks(values: list[float]) -> list[float]:
    order = sorted(range(len(values)), key=values.__getitem__)
    ranks = [0.0] * len(values)
    start = 0
    while start < len(order):
        end = start + 1
        while end < len(order) and values[order[end]] == values[order[start]]:
            end += 1
        rank = (start + 1 + end) / 2
        for position in order[start:end]:
            ranks[position] = rank
        start = end
    return ranks


def spearman_rank_correlation(left: Sequence[float], right: Sequence[float]) -> float | None:
    """Return Spearman's rho with average ranks for ties, or None if undefined."""

    if len(left) != len(right):
        raise ValueError("spearman inputs must have the same length")
    if len(left) < 2:
        return None
    left_ranks = _average_ranks([float(value) for value in left])
    right_ranks = _average_ranks([float(value) for value in right])
    left_mean = sum(left_ranks) / len(left_ranks)
    right_mean = sum(right_ranks) / len(right_ranks)
    covariance = sum(
        (left_rank - left_mean) * (right_rank - right_mean)
        for left_rank, right_rank in zip(left_ranks, right_ranks, strict=True)
    )
    left_variance = sum((rank - left_mean) ** 2 for rank in left_ranks)
    right_variance = sum((rank - right_mean) ** 2 for rank in right_ranks)
    denominator = math.sqrt(left_variance * right_variance)
    if denominator <= 1e-12:
        return None
    return max(-1.0, min(1.0, covariance / denominator))


def evaluate_golden_set(
    golden_set: Mapping[str, Any] | Sequence[Mapping[str, Any]] | None,
    results: Sequence[Any],
    *,
    fixture_only: bool = False,
) -> GoldenSetEvaluation:
    """Evaluate unified scores against an explicit human-ranked golden set."""

    scope: EvaluationScope = "fixture_validation" if fixture_only else "golden_set"
    note = _fixture_note(fixture_only)
    if golden_set is None:
        return _unavailable(
            "golden set is missing: no annotated human rankings were supplied",
            scope=scope,
            note=note,
        )

    entries = _parse_golden_set(golden_set)
    if not entries:
        return _unavailable(
            "golden set is missing ranked episodes: the golden set contains no episodes",
            scope=scope,
            note=note,
        )
    if len(entries) < 2:
        return _unavailable(
            "golden set requires at least two ranked episodes",
            scope=scope,
            note=note,
            sample_size=len(entries),
        )

    scored = _result_pairs(results)
    comparable = sorted(key for key in entries if key in scored)
    if len(comparable) < 2:
        return _unavailable(
            "fewer than two golden-set episodes have comparable unified scores "
            f"(matched {len(comparable)} of {len(entries)})",
            scope=scope,
            note=note,
            sample_size=len(comparable),
        )

    human_ranks = [entries[key] for key in comparable]
    unified_scores = [scored[key] for key in comparable]
    value = spearman_rank_correlation(unified_scores, human_ranks)
    if value is None:
        return _unavailable(
            "spearman rank correlation is undefined because unified scores or human "
            "ranks have no rank variation",
            scope=scope,
            note=note,
            sample_size=len(comparable),
        )

    met = value >= GOLDEN_SET_TARGET
    return GoldenSetEvaluation(
        available=True,
        value=value,
        status="pass" if met else "fail",
        verification="verified",
        met=met,
        sample_size=len(comparable),
        reason=None,
        scope=scope,
        production_accuracy_claim=False,
        note=note,
    )
