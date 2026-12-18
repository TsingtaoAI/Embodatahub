"""Frozen-corpus golden acceptance evaluation.

Evaluation is bound to a specific golden corpus version: the corpus identity,
frozen status, content digest, sample count, metric targets and all conclusions
are derived from that version. Unfrozen versions are rejected for formal
acceptance. Missing corpora or insufficient sample counts produce explicit
``unavailable`` / ``unverified`` metric results.

Constructed fixtures may be evaluated with ``fixture_only=True``; such results
are labelled ``fixture_validation`` / ``functional_only`` and never claim a
golden-set metric or production accuracy.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Literal

from robot_data_studio.quality.golden_corpus import (
    DEFAULT_ACCEPTANCE_TARGETS,
    GoldenCorpusError,
    GoldenCorpusNotFrozenError,
    GoldenCorpusVersion,
    load_corpus_version,
)
from robot_data_studio.quality.golden_set import GoldenSetError, evaluate_golden_set

GOLDEN_ACCEPTANCE_METRICS = (
    "stage_boundary_error",
    "subgoal_agreement",
    "instruction_agreement",
    "instruction_mismatch_recall",
    "mistake_recall",
    "spearman_rank_correlation",
)
MetricStatus = Literal["pass", "fail", "unavailable", "functional_only"]
ReportScope = Literal["golden_set", "fixture_validation"]
ReportVerification = Literal["verified", "unverified"]
FIXTURE_NOTE = (
    "constructed fixture validation only; not a golden-set metric or "
    "production-accuracy claim"
)
_MISSING_CORPUS_REASON = (
    "golden set is missing: no frozen golden corpus version was supplied"
)


@dataclass(frozen=True)
class GoldenMetricResult:
    metric: str
    target: dict[str, Any]
    value: float | None
    sample_size: int
    status: MetricStatus
    verification: ReportVerification
    met: bool | None
    reason: str | None = None
    scope: ReportScope = "golden_set"
    production_accuracy_claim: bool = False
    note: str | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "metric": self.metric,
            "target": deepcopy(self.target),
            "value": self.value,
            "sample_size": self.sample_size,
            "status": self.status,
            "verification": self.verification,
            "met": self.met,
            "reason": self.reason,
            "scope": self.scope,
            "production_accuracy_claim": self.production_accuracy_claim,
            "note": self.note,
            "details": deepcopy(self.details),
        }


@dataclass(frozen=True)
class GoldenAcceptanceReport:
    corpus_id: str | None
    corpus_version: str | None
    purpose: str | None
    corpus_frozen: bool
    corpus_content_digest: str | None
    scope: ReportScope
    verification: ReportVerification
    sample_size: int
    minimum_sample_size: int | None
    metrics: tuple[GoldenMetricResult, ...]
    conclusion: str
    limitations: tuple[str, ...]
    production_accuracy_claim: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "corpus_id": self.corpus_id,
            "corpus_version": self.corpus_version,
            "purpose": self.purpose,
            "corpus_frozen": self.corpus_frozen,
            "corpus_content_digest": self.corpus_content_digest,
            "scope": self.scope,
            "verification": self.verification,
            "sample_size": self.sample_size,
            "minimum_sample_size": self.minimum_sample_size,
            "metrics": [metric.as_dict() for metric in self.metrics],
            "conclusion": self.conclusion,
            "limitations": list(self.limitations),
            "production_accuracy_claim": self.production_accuracy_claim,
        }

    def metric(self, name: str) -> dict[str, Any]:
        for metric in self.metrics:
            if metric.metric == name:
                return metric.as_dict()
        raise KeyError(name)


def _unavailable_metric(
    metric: str,
    target: Mapping[str, Any],
    *,
    reason: str,
    scope: ReportScope,
    sample_size: int = 0,
    note: str | None = None,
    details: Mapping[str, Any] | None = None,
) -> GoldenMetricResult:
    return GoldenMetricResult(
        metric=metric,
        target=deepcopy(dict(target)),
        value=None,
        sample_size=sample_size,
        status="unavailable",
        verification="unverified",
        met=None,
        reason=reason,
        scope=scope,
        production_accuracy_claim=False,
        note=note,
        details=deepcopy(dict(details or {})),
    )


def _unavailable_report(
    *,
    version: GoldenCorpusVersion | None,
    reason: str,
    scope: ReportScope,
    note: str | None = None,
) -> GoldenAcceptanceReport:
    targets = (
        version.acceptance_targets
        if version is not None
        else DEFAULT_ACCEPTANCE_TARGETS
    )
    metrics = tuple(
        _unavailable_metric(
            metric,
            targets[metric],
            reason=reason,
            scope=scope,
            sample_size=len(version.episodes) if version is not None else 0,
            note=note,
        )
        for metric in GOLDEN_ACCEPTANCE_METRICS
    )
    limitations = [reason]
    if note:
        limitations.append(note)
    limitations.append("no production accuracy or golden-set metric is claimed")
    conclusion = "functional_only" if scope == "fixture_validation" else "unavailable"
    return GoldenAcceptanceReport(
        corpus_id=version.corpus_id if version is not None else None,
        corpus_version=version.version if version is not None else None,
        purpose=version.purpose if version is not None else None,
        corpus_frozen=version.frozen if version is not None else False,
        corpus_content_digest=(
            version.content_digest if version is not None else None
        ),
        scope=scope,
        verification="unverified",
        sample_size=len(version.episodes) if version is not None else 0,
        minimum_sample_size=(
            version.minimum_sample_size if version is not None else None
        ),
        metrics=metrics,
        conclusion=conclusion,
        limitations=tuple(limitations),
        production_accuracy_claim=False,
    )


def _number(value: object, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise GoldenCorpusError(f"{label} must be a finite number")
    number = float(value)
    if not math.isfinite(number):
        raise GoldenCorpusError(f"{label} must be a finite number")
    return number


def _integer(value: object, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise GoldenCorpusError(f"{label} must be an integer")
    return value


def _normalize_predictions(
    predictions: Mapping[str, Any] | Sequence[Mapping[str, Any]] | None,
    episode_keys: set[str],
) -> dict[str, Mapping[str, Any]]:
    if predictions is None:
        return {}
    if isinstance(predictions, Mapping):
        mapping: dict[str, Mapping[str, Any]] = {}
        for key, value in predictions.items():
            if not isinstance(value, Mapping):
                raise GoldenCorpusError(
                    f"prediction for episode {key!r} must be an object"
                )
            mapping[str(key)] = value
    elif isinstance(predictions, Sequence) and not isinstance(
        predictions, (str, bytes)
    ):
        mapping = {}
        for index, entry in enumerate(predictions):
            if not isinstance(entry, Mapping):
                raise GoldenCorpusError(f"predictions[{index}] must be an object")
            identifier = entry.get("episode_id")
            if identifier is None:
                identifier = entry.get("episode_index")
            if identifier is None:
                raise GoldenCorpusError(
                    f"predictions[{index}] requires episode_id or episode_index"
                )
            key = str(identifier)
            if key in mapping:
                raise GoldenCorpusError(
                    f"predictions contain duplicate episode identifier {key!r}"
                )
            mapping[key] = entry
    else:
        raise GoldenCorpusError(
            "predictions must be a mapping or a sequence of prediction objects"
        )
    unknown = sorted(set(mapping) - episode_keys)
    if unknown:
        raise GoldenCorpusError(
            "predictions reference episodes outside the golden corpus: "
            + ", ".join(unknown)
        )
    return mapping


def _gold_episode_key(episode: Mapping[str, Any]) -> str:
    identifier = episode.get("episode_id")
    if identifier is None:
        identifier = episode.get("episode_index")
    if identifier is None:
        raise GoldenCorpusError("golden corpus episode lacks an identifier")
    return str(identifier)


def _stage_boundaries(
    raw: object,
    *,
    label: str,
) -> list[tuple[int, float]] | None:
    if raw is None:
        return None
    if not isinstance(raw, list):
        raise GoldenCorpusError(f"{label} must be a list")
    if not raw:
        return None
    starts_frames: list[int] = []
    ends_frames: list[int] = []
    starts_seconds: list[float] = []
    ends_seconds: list[float] = []
    for index, stage in enumerate(raw):
        if not isinstance(stage, Mapping):
            raise GoldenCorpusError(f"{label}[{index}] must be an object")
        start_frame = _integer(
            stage.get("start_frame"), f"{label}[{index}].start_frame"
        )
        end_frame = _integer(stage.get("end_frame"), f"{label}[{index}].end_frame")
        if start_frame > end_frame:
            raise GoldenCorpusError(
                f"{label}[{index}].start_frame must not exceed end_frame"
            )
        start_seconds = _number(
            stage.get("start_seconds"), f"{label}[{index}].start_seconds"
        )
        end_seconds = _number(
            stage.get("end_seconds"), f"{label}[{index}].end_seconds"
        )
        if start_seconds > end_seconds:
            raise GoldenCorpusError(
                f"{label}[{index}].start_seconds must not exceed end_seconds"
            )
        starts_frames.append(start_frame)
        ends_frames.append(end_frame)
        starts_seconds.append(start_seconds)
        ends_seconds.append(end_seconds)
    return [
        (starts_frames[position], starts_seconds[position])
        for position in range(len(starts_frames))
    ] + [(ends_frames[-1], ends_seconds[-1])]


def _metric_result(
    metric: str,
    *,
    target: Mapping[str, Any],
    value: float,
    sample_size: int,
    met: bool,
    fixture_only: bool,
    reason: str | None = None,
    details: Mapping[str, Any] | None = None,
) -> GoldenMetricResult:
    if fixture_only:
        return GoldenMetricResult(
            metric=metric,
            target=deepcopy(dict(target)),
            value=value,
            sample_size=sample_size,
            status="functional_only",
            verification="unverified",
            met=None,
            reason=reason,
            scope="fixture_validation",
            production_accuracy_claim=False,
            note=FIXTURE_NOTE,
            details=deepcopy(dict(details or {})),
        )
    return GoldenMetricResult(
        metric=metric,
        target=deepcopy(dict(target)),
        value=value,
        sample_size=sample_size,
        status="pass" if met else "fail",
        verification="verified",
        met=met,
        reason=reason,
        scope="golden_set",
        production_accuracy_claim=False,
        note=None,
        details=deepcopy(dict(details or {})),
    )


def _evaluate_stage_boundary_error(
    version: GoldenCorpusVersion,
    predictions: Mapping[str, Mapping[str, Any]],
    *,
    target: Mapping[str, Any],
    fixture_only: bool,
) -> GoldenMetricResult:
    metric = "stage_boundary_error"
    eligible = 0
    total_seconds_error = 0.0
    total_frames_error = 0.0
    boundary_count = 0
    with_stage_label = 0
    for episode in version.episodes:
        key = _gold_episode_key(episode)
        gold = _stage_boundaries(episode.get("stages"), label=f"gold[{key}].stages")
        if gold is None:
            continue
        with_stage_label += 1
        predicted_raw = predictions.get(key, {}).get("stages")
        predicted = _stage_boundaries(
            predicted_raw, label=f"prediction[{key}].stages"
        )
        if predicted is None:
            return _unavailable_metric(
                metric,
                target,
                reason=(
                    f"prediction for golden episode {key} has no stage boundaries"
                ),
                scope="fixture_validation" if fixture_only else "golden_set",
                sample_size=with_stage_label - 1,
                note=FIXTURE_NOTE if fixture_only else None,
            )
        gold_frames = gold
        predicted_frames = predicted
        if len(gold_frames) != len(predicted_frames):
            return _unavailable_metric(
                metric,
                target,
                reason=(
                    f"predicted stage boundary count differs for golden episode {key}: "
                    f"gold {len(gold_frames)}, predicted {len(predicted_frames)}"
                ),
                scope="fixture_validation" if fixture_only else "golden_set",
                sample_size=with_stage_label - 1,
                note=FIXTURE_NOTE if fixture_only else None,
            )
        eligible += 1
        for (gold_f, gold_s), (pred_f, pred_s) in zip(
            gold_frames, predicted_frames, strict=True
        ):
            total_seconds_error += abs(gold_s - pred_s)
            total_frames_error += abs(gold_f - pred_f)
            boundary_count += 1
    if eligible == 0 or boundary_count == 0:
        return _unavailable_metric(
            metric,
            target,
            reason="no golden episodes provide comparable stage boundaries",
            scope="fixture_validation" if fixture_only else "golden_set",
            note=FIXTURE_NOTE if fixture_only else None,
        )
    mean_seconds = total_seconds_error / boundary_count
    mean_frames = total_frames_error / boundary_count
    max_seconds = float(target["max_seconds"])
    max_frames = float(target["max_frames"])
    met = mean_seconds <= max_seconds or mean_frames <= max_frames
    return _metric_result(
        metric,
        target=target,
        value=round(mean_seconds, 6),
        sample_size=eligible,
        met=met,
        fixture_only=fixture_only,
        details={
            "mean_absolute_frames": round(mean_frames, 6),
            "boundary_count": boundary_count,
            "episode_count": eligible,
            "within_seconds": mean_seconds <= max_seconds,
            "within_frames": mean_frames <= max_frames,
        },
    )


def _gold_subgoal_items(episode: Mapping[str, Any], key: str) -> list[tuple[str, str]]:
    items: list[tuple[str, str]] = []
    subgoals = episode.get("subgoals")
    if subgoals is not None:
        if not isinstance(subgoals, list):
            raise GoldenCorpusError(f"gold[{key}].subgoals must be a list")
        seen_names: set[str] = set()
        for index, raw in enumerate(subgoals):
            if not isinstance(raw, Mapping):
                raise GoldenCorpusError(
                    f"gold[{key}].subgoals[{index}] must be an object"
                )
            name = raw.get("name")
            status = raw.get("status")
            if not isinstance(name, str) or not name.strip():
                raise GoldenCorpusError(
                    f"gold[{key}].subgoals[{index}].name must be non-empty text"
                )
            if name in seen_names:
                raise GoldenCorpusError(
                    f"gold[{key}].subgoals has duplicate name {name!r}"
                )
            seen_names.add(name)
            if not isinstance(status, str) or not status.strip():
                raise GoldenCorpusError(
                    f"gold[{key}].subgoals[{index}].status must be non-empty text"
                )
            items.append((name, status))
    outcome = episode.get("outcome")
    if outcome is not None:
        if isinstance(outcome, Mapping):
            status = outcome.get("status")
        else:
            status = outcome
        if not isinstance(status, str) or not status.strip():
            raise GoldenCorpusError(
                f"gold[{key}].outcome must contain a non-empty status"
            )
        items.append(("outcome", status))
    return items


def _prediction_subgoal_map(
    record: Mapping[str, Any],
    key: str,
) -> dict[str, str]:
    predicted: dict[str, str] = {}
    subgoals = record.get("subgoals")
    if isinstance(subgoals, list):
        for index, raw in enumerate(subgoals):
            if not isinstance(raw, Mapping):
                raise GoldenCorpusError(
                    f"prediction[{key}].subgoals[{index}] must be an object"
                )
            name = raw.get("name")
            status = raw.get("status")
            if isinstance(name, str) and isinstance(status, str):
                predicted[name] = status
            elif isinstance(name, str) and name not in predicted:
                predicted[name] = ""
    outcome = record.get("outcome")
    if isinstance(outcome, Mapping):
        status = outcome.get("status")
        if isinstance(status, str):
            predicted["outcome"] = status
    elif isinstance(outcome, str):
        predicted["outcome"] = outcome
    return predicted


def _evaluate_subgoal_agreement(
    version: GoldenCorpusVersion,
    predictions: Mapping[str, Mapping[str, Any]],
    *,
    target: Mapping[str, Any],
    fixture_only: bool,
) -> GoldenMetricResult:
    metric = "subgoal_agreement"
    comparisons = 0
    matches = 0
    episode_count = 0
    for episode in version.episodes:
        key = _gold_episode_key(episode)
        gold_items = _gold_subgoal_items(episode, key)
        if not gold_items:
            continue
        episode_count += 1
        predicted = _prediction_subgoal_map(predictions.get(key, {}), key)
        for name, status in gold_items:
            comparisons += 1
            if predicted.get(name) == status:
                matches += 1
    if comparisons == 0:
        return _unavailable_metric(
            metric,
            target,
            reason="no golden episodes provide subgoal or outcome labels",
            scope="fixture_validation" if fixture_only else "golden_set",
            note=FIXTURE_NOTE if fixture_only else None,
        )
    value = matches / comparisons
    return _metric_result(
        metric,
        target=target,
        value=round(value, 6),
        sample_size=comparisons,
        met=value >= float(target["min"]),
        fixture_only=fixture_only,
        details={"matches": matches, "comparisons": comparisons, "episodes": episode_count},
    )


def _gold_instruction_verdict(episode: Mapping[str, Any], key: str) -> str | None:
    value = episode.get("instruction_verdict")
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise GoldenCorpusError(f"gold[{key}].instruction_verdict must be non-empty text")
    return value


def _predicted_instruction_verdict(record: Mapping[str, Any]) -> str | None:
    value = record.get("instruction_verdict")
    return value if isinstance(value, str) else None


def _evaluate_instruction_agreement(
    version: GoldenCorpusVersion,
    predictions: Mapping[str, Mapping[str, Any]],
    *,
    target: Mapping[str, Any],
    fixture_only: bool,
) -> GoldenMetricResult:
    metric = "instruction_agreement"
    eligible = 0
    matches = 0
    for episode in version.episodes:
        key = _gold_episode_key(episode)
        gold = _gold_instruction_verdict(episode, key)
        if gold is None:
            continue
        eligible += 1
        if _predicted_instruction_verdict(predictions.get(key, {})) == gold:
            matches += 1
    if eligible == 0:
        return _unavailable_metric(
            metric,
            target,
            reason="no golden episodes provide instruction verdicts",
            scope="fixture_validation" if fixture_only else "golden_set",
            note=FIXTURE_NOTE if fixture_only else None,
        )
    value = matches / eligible
    return _metric_result(
        metric,
        target=target,
        value=round(value, 6),
        sample_size=eligible,
        met=value >= float(target["min"]),
        fixture_only=fixture_only,
        details={"matches": matches, "episodes": eligible},
    )


def _evaluate_instruction_mismatch_recall(
    version: GoldenCorpusVersion,
    predictions: Mapping[str, Mapping[str, Any]],
    *,
    target: Mapping[str, Any],
    fixture_only: bool,
) -> GoldenMetricResult:
    metric = "instruction_mismatch_recall"
    eligible = 0
    recalled = 0
    for episode in version.episodes:
        key = _gold_episode_key(episode)
        gold = _gold_instruction_verdict(episode, key)
        if gold != "mismatch":
            continue
        eligible += 1
        if _predicted_instruction_verdict(predictions.get(key, {})) == "mismatch":
            recalled += 1
    if eligible == 0:
        return _unavailable_metric(
            metric,
            target,
            reason="no golden instruction mismatches are present in this corpus",
            scope="fixture_validation" if fixture_only else "golden_set",
            note=FIXTURE_NOTE if fixture_only else None,
        )
    value = recalled / eligible
    return _metric_result(
        metric,
        target=target,
        value=round(value, 6),
        sample_size=eligible,
        met=value >= float(target["min"]),
        fixture_only=fixture_only,
        details={"recalled": recalled, "gold_mismatches": eligible},
    )


def _gold_mistake_types(episode: Mapping[str, Any], key: str) -> list[str]:
    raw = episode.get("mistakes")
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise GoldenCorpusError(f"gold[{key}].mistakes must be a list")
    types: list[str] = []
    for index, item in enumerate(raw):
        if isinstance(item, Mapping):
            mistake_type = item.get("type")
        else:
            mistake_type = item
        if not isinstance(mistake_type, str) or not mistake_type.strip():
            raise GoldenCorpusError(
                f"gold[{key}].mistakes[{index}] requires a mistake type"
            )
        types.append(mistake_type)
    return types


def _predicted_mistake_types(record: Mapping[str, Any], key: str) -> list[str]:
    raw = record.get("mistakes")
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise GoldenCorpusError(f"prediction[{key}].mistakes must be a list")
    types: list[str] = []
    for index, item in enumerate(raw):
        if isinstance(item, Mapping):
            mistake_type = item.get("type")
        else:
            mistake_type = item
        if isinstance(mistake_type, str) and mistake_type.strip():
            types.append(mistake_type)
    return types


def _evaluate_mistake_recall(
    version: GoldenCorpusVersion,
    predictions: Mapping[str, Mapping[str, Any]],
    *,
    target: Mapping[str, Any],
    fixture_only: bool,
) -> GoldenMetricResult:
    metric = "mistake_recall"
    gold_types: Counter[str] = Counter()
    predicted_types: Counter[str] = Counter()
    for episode in version.episodes:
        key = _gold_episode_key(episode)
        gold_types.update(_gold_mistake_types(episode, key))
        predicted_types.update(_predicted_mistake_types(predictions.get(key, {}), key))
    total_gold = sum(gold_types.values())
    if total_gold == 0:
        return _unavailable_metric(
            metric,
            target,
            reason="no golden mistake labels are present in this corpus",
            scope="fixture_validation" if fixture_only else "golden_set",
            note=FIXTURE_NOTE if fixture_only else None,
        )
    matched = sum(
        min(count, predicted_types.get(mistake_type, 0))
        for mistake_type, count in gold_types.items()
    )
    value = matched / total_gold
    return _metric_result(
        metric,
        target=target,
        value=round(value, 6),
        sample_size=total_gold,
        met=value >= float(target["min"]),
        fixture_only=fixture_only,
        details={"matched": matched, "gold_mistakes": total_gold},
    )


def _gold_rank(episode: Mapping[str, Any], key: str) -> float | None:
    for field_name in ("human_rank", "human_score", "rank", "quality_rank"):
        if field_name in episode:
            value = _number(episode[field_name], f"gold[{key}].{field_name}")
            return value
    return None


def _evaluate_spearman(
    version: GoldenCorpusVersion,
    predictions: Mapping[str, Mapping[str, Any]],
    *,
    target: Mapping[str, Any],
    fixture_only: bool,
) -> GoldenMetricResult:
    metric = "spearman_rank_correlation"
    golden_episodes: list[dict[str, Any]] = []
    for episode in version.episodes:
        key = _gold_episode_key(episode)
        rank = _gold_rank(episode, key)
        if rank is None:
            continue
        golden_episodes.append({"episode_id": key, "human_rank": rank})
    if not golden_episodes:
        return _unavailable_metric(
            metric,
            target,
            reason="no golden human rankings are present in this corpus",
            scope="fixture_validation" if fixture_only else "golden_set",
            note=FIXTURE_NOTE if fixture_only else None,
        )
    results: list[dict[str, Any]] = []
    for key, record in predictions.items():
        score = record.get("score")
        if score is None:
            continue
        results.append({"episode_id": key, "score": score})
    try:
        evaluation = evaluate_golden_set(
            {"episodes": golden_episodes}, results, fixture_only=False
        )
    except GoldenSetError as error:
        raise GoldenCorpusError(f"invalid spearman golden inputs: {error}") from error
    if not evaluation.available or evaluation.value is None:
        return _unavailable_metric(
            metric,
            target,
            reason=evaluation.reason or "spearman rank correlation is unavailable",
            scope="fixture_validation" if fixture_only else "golden_set",
            sample_size=evaluation.sample_size,
            note=FIXTURE_NOTE if fixture_only else None,
        )
    met = evaluation.value >= float(target["min"])
    return _metric_result(
        metric,
        target=target,
        value=float(evaluation.value),
        sample_size=evaluation.sample_size,
        met=met,
        fixture_only=fixture_only,
    )


def _coerce_version(
    version: GoldenCorpusVersion | Mapping[str, Any] | None,
) -> GoldenCorpusVersion | None:
    if version is None:
        return None
    if isinstance(version, GoldenCorpusVersion):
        return version
    if isinstance(version, Mapping):
        return load_corpus_version(version)
    raise GoldenCorpusError("golden corpus version must be a corpus version or mapping")


def evaluate_golden_acceptance(
    version: GoldenCorpusVersion | Mapping[str, Any] | None,
    predictions: Mapping[str, Any] | Sequence[Mapping[str, Any]] | None,
    *,
    fixture_only: bool = False,
) -> GoldenAcceptanceReport:
    """Evaluate predictions bound to a specific golden corpus version."""

    scope: ReportScope = "fixture_validation" if fixture_only else "golden_set"
    note = FIXTURE_NOTE if fixture_only else None
    corpus = _coerce_version(version)
    if corpus is None:
        return _unavailable_report(
            version=None,
            reason=_MISSING_CORPUS_REASON,
            scope=scope,
            note=note,
        )
    if corpus.purpose != "quality_labels":
        raise GoldenCorpusError(
            f"golden acceptance requires a quality_labels corpus, got {corpus.purpose!r}"
        )
    if not fixture_only and not corpus.frozen:
        raise GoldenCorpusNotFrozenError(
            f"golden corpus {corpus.corpus_id}@{corpus.version} is not frozen; "
            "formal acceptance is rejected until the version is frozen"
        )
    if not fixture_only and len(corpus.episodes) < corpus.minimum_sample_size:
        return _unavailable_report(
            version=corpus,
            reason=(
                f"golden corpus has {len(corpus.episodes)} episodes; at least "
                f"{corpus.minimum_sample_size} are required for formal acceptance"
            ),
            scope=scope,
            note=note,
        )
    prediction_map = _normalize_predictions(predictions, set(corpus.episode_keys))
    targets = corpus.acceptance_targets
    metrics = (
        _evaluate_stage_boundary_error(
            corpus,
            prediction_map,
            target=targets["stage_boundary_error"],
            fixture_only=fixture_only,
        ),
        _evaluate_subgoal_agreement(
            corpus,
            prediction_map,
            target=targets["subgoal_agreement"],
            fixture_only=fixture_only,
        ),
        _evaluate_instruction_agreement(
            corpus,
            prediction_map,
            target=targets["instruction_agreement"],
            fixture_only=fixture_only,
        ),
        _evaluate_instruction_mismatch_recall(
            corpus,
            prediction_map,
            target=targets["instruction_mismatch_recall"],
            fixture_only=fixture_only,
        ),
        _evaluate_mistake_recall(
            corpus,
            prediction_map,
            target=targets["mistake_recall"],
            fixture_only=fixture_only,
        ),
        _evaluate_spearman(
            corpus,
            prediction_map,
            target=targets["spearman_rank_correlation"],
            fixture_only=fixture_only,
        ),
    )
    if fixture_only:
        verification: ReportVerification = "unverified"
        conclusion = "functional_only"
        limitations = (
            FIXTURE_NOTE,
            "no production accuracy or golden-set metric is claimed",
        )
    else:
        statuses = [metric.status for metric in metrics]
        if all(status == "pass" for status in statuses):
            conclusion = "accepted"
        elif any(status == "fail" for status in statuses):
            conclusion = "rejected"
        else:
            conclusion = "unavailable"
        verification = (
            "verified"
            if all(metric.verification == "verified" for metric in metrics)
            else "unverified"
        )
        limitations = (
            "no production accuracy claim is made beyond the frozen golden corpus",
        )
        if verification != "verified":
            limitations = (
                *limitations,
                "at least one metric is unavailable and remains unverified",
            )
    return GoldenAcceptanceReport(
        corpus_id=corpus.corpus_id,
        corpus_version=corpus.version,
        purpose=corpus.purpose,
        corpus_frozen=corpus.frozen,
        corpus_content_digest=corpus.content_digest,
        scope=scope,
        verification=verification,
        sample_size=len(corpus.episodes),
        minimum_sample_size=corpus.minimum_sample_size,
        metrics=metrics,
        conclusion=conclusion,
        limitations=limitations,
        production_accuracy_claim=False,
    )
