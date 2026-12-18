from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from robot_data_studio.quality.golden_acceptance import (
    FIXTURE_NOTE,
    GOLDEN_ACCEPTANCE_METRICS,
    evaluate_golden_acceptance,
)
from robot_data_studio.quality.golden_corpus import (
    GoldenCorpusError,
    GoldenCorpusNotFrozenError,
    GoldenCorpusStore,
)


def _episode(index: int, **overrides: Any) -> dict[str, Any]:
    episode: dict[str, Any] = {
        "episode_id": f"ep-{index}",
        "stages": [
            {
                "start_frame": 0,
                "end_frame": 10,
                "start_seconds": 0.0,
                "end_seconds": 1.0,
            }
        ],
        "subgoals": [{"name": "reach", "status": "achieved"}],
        "outcome": {"status": "success"},
        "instruction_verdict": "mismatch" if index == 0 else "match",
        "mistakes": [{"type": "slip"}],
        "human_rank": float(index + 1),
    }
    episode.update(overrides)
    return episode


def _prediction(index: int, **overrides: Any) -> dict[str, Any]:
    prediction: dict[str, Any] = {
        "episode_id": f"ep-{index}",
        "stages": [
            {
                "start_frame": 0,
                "end_frame": 10,
                "start_seconds": 0.0,
                "end_seconds": 1.0,
            }
        ],
        "subgoals": [{"name": "reach", "status": "achieved"}],
        "outcome": {"status": "success"},
        "instruction_verdict": "mismatch" if index == 0 else "match",
        "mistakes": [{"type": "slip"}],
        "score": float(index + 1),
    }
    prediction.update(overrides)
    return prediction


def _freeze_corpus(
    tmp_path: Path,
    episodes: list[dict[str, Any]],
    *,
    version: str = "v1",
    acceptance_targets: dict[str, Any] | None = None,
    minimum_sample_size: int | None = None,
) -> Any:
    store = GoldenCorpusStore(tmp_path)
    store.create_version(
        "golden",
        version,
        purpose="quality_labels",
        episodes=episodes,
        annotators=["annotator-a"],
        annotated_at="2026-12-18T10:00:00Z",
        source="human_annotation",
        acceptance_targets=acceptance_targets,
        minimum_sample_size=minimum_sample_size,
    )
    return store.freeze("golden", version, frozen_at="2026-12-18T12:00:00Z")


def test_acceptance_is_reproducible_from_frozen_version(tmp_path: Path) -> None:
    episodes = [_episode(index) for index in range(50)]
    frozen = _freeze_corpus(tmp_path, episodes)
    predictions = {episode["episode_id"]: _prediction(index) for index, episode in enumerate(episodes)}

    report = evaluate_golden_acceptance(frozen, predictions)
    reloaded_report = evaluate_golden_acceptance(frozen.as_dict(), predictions)

    assert report.as_dict() == reloaded_report.as_dict()
    assert report.corpus_id == "golden"
    assert report.corpus_version == "v1"
    assert report.purpose == "quality_labels"
    assert report.corpus_frozen is True
    assert report.corpus_content_digest == frozen.content_digest
    assert report.sample_size == 50
    assert report.minimum_sample_size == 50
    assert report.scope == "golden_set"
    assert report.verification == "verified"
    assert report.conclusion == "accepted"
    assert report.production_accuracy_claim is False
    assert report.corpus_content_digest == frozen.compute_digest()

    for metric_name in GOLDEN_ACCEPTANCE_METRICS:
        metric = report.metric(metric_name)
        assert metric["status"] == "pass"
        assert metric["verification"] == "verified"
        assert metric["met"] is True
        assert metric["target"] == frozen.acceptance_targets[metric_name]
        assert metric["sample_size"] > 0
        assert metric["production_accuracy_claim"] is False

    assert report.metric("stage_boundary_error")["value"] == 0.0
    assert report.metric("subgoal_agreement")["value"] == 1.0
    assert report.metric("instruction_agreement")["value"] == 1.0
    assert report.metric("instruction_mismatch_recall")["value"] == 1.0
    assert report.metric("mistake_recall")["value"] == 1.0
    assert report.metric("spearman_rank_correlation")["value"] == pytest.approx(1.0)


def test_acceptance_uses_version_targets_and_reports_failures(tmp_path: Path) -> None:
    episodes = [_episode(index) for index in range(50)]
    frozen = _freeze_corpus(
        tmp_path,
        episodes,
        acceptance_targets={
            "stage_boundary_error": {"max_seconds": 0.05, "max_frames": 0.0}
        },
    )
    predictions = {
        episode["episode_id"]: _prediction(
            index,
            stages=[
                {
                    "start_frame": 0,
                    "end_frame": 12,
                    "start_seconds": 0.0,
                    "end_seconds": 1.2,
                }
            ],
        )
        for index, episode in enumerate(episodes)
    }

    report = evaluate_golden_acceptance(frozen, predictions)

    boundary = report.metric("stage_boundary_error")
    assert boundary["target"] == {"max_seconds": 0.05, "max_frames": 0.0}
    assert boundary["status"] == "fail"
    assert boundary["met"] is False
    assert boundary["verification"] == "verified"
    assert boundary["value"] == pytest.approx(0.1)
    assert report.conclusion == "rejected"
    assert report.verification == "verified"


def test_missing_metrics_stay_unavailable_and_unverified(tmp_path: Path) -> None:
    episodes = [_episode(index, mistakes=[]) for index in range(50)]
    for episode in episodes:
        episode.pop("human_rank")
    frozen = _freeze_corpus(tmp_path, episodes)
    predictions = {
        episode["episode_id"]: _prediction(index)
        for index, episode in enumerate(episodes)
    }

    report = evaluate_golden_acceptance(frozen, predictions)

    assert report.metric("mistake_recall")["status"] == "unavailable"
    assert report.metric("mistake_recall")["verification"] == "unverified"
    assert report.metric("mistake_recall")["value"] is None
    assert report.metric("spearman_rank_correlation")["status"] == "unavailable"
    assert report.metric("spearman_rank_correlation")["verification"] == "unverified"
    assert report.verification == "unverified"
    assert report.conclusion == "unavailable"
    assert any("unverified" in item for item in report.limitations)


def test_unfrozen_or_paired_corpus_cannot_drive_formal_acceptance(
    tmp_path: Path,
) -> None:
    store = GoldenCorpusStore(tmp_path)
    draft = store.create_version(
        "golden",
        "draft-v1",
        purpose="quality_labels",
        episodes=[_episode(0)],
        annotators=["annotator-a"],
        annotated_at="2026-12-18T10:00:00Z",
        source="human_annotation",
    )
    with pytest.raises(GoldenCorpusNotFrozenError):
        evaluate_golden_acceptance(draft, [])

    def resolver(path: str) -> bool:
        return path == "/data/video.mp4"

    paired_episode = {
        "signal_derivations": {"action": "recorded"},
        "video_refs": [{"camera": "front", "path": "/data/video.mp4"}],
        "truth_signal_source": "torque_sensor",
        "calibration_basis": "factory_calibration",
        "sync_basis": "hardware_trigger",
    }
    paired = store.create_version(
        "pairs",
        "v1",
        purpose="paired_training",
        episodes=[
            {**paired_episode, "episode_id": "ep-0"},
            {**paired_episode, "episode_id": "ep-1"},
        ],
        annotators=["annotator-a"],
        annotated_at="2026-12-18T10:00:00Z",
        source="recorded_pairs",
        split={"train": ["ep-0"], "holdout": ["ep-1"]},
        split_version="split-v1",
        video_exists=resolver,
    )
    paired = store.freeze(
        "pairs", "v1", frozen_at="2026-12-18T12:00:00Z", video_exists=resolver
    )
    with pytest.raises(GoldenCorpusError, match="quality_labels corpus"):
        evaluate_golden_acceptance(paired, [])


def test_no_golden_set_is_unavailable_and_unverified(tmp_path: Path) -> None:
    report = evaluate_golden_acceptance(None, [])

    assert report.scope == "golden_set"
    assert report.verification == "unverified"
    assert report.conclusion == "unavailable"
    assert report.corpus_id is None
    assert report.corpus_version is None
    assert report.corpus_content_digest is None
    assert report.corpus_frozen is False
    assert report.sample_size == 0
    assert report.production_accuracy_claim is False
    assert all(
        metric["status"] == "unavailable"
        and metric["verification"] == "unverified"
        and metric["value"] is None
        and metric["met"] is None
        for metric in (entry.as_dict() for entry in report.metrics)
    )


def test_small_frozen_corpus_is_unavailable_for_formal_acceptance(
    tmp_path: Path,
) -> None:
    frozen = _freeze_corpus(tmp_path, [_episode(0)])
    report = evaluate_golden_acceptance(frozen, {"ep-0": _prediction(0)})

    assert frozen.frozen is True
    assert report.corpus_frozen is True
    assert report.sample_size == 1
    assert report.minimum_sample_size == 50
    assert report.verification == "unverified"
    assert report.conclusion == "unavailable"
    assert all(metric.status == "unavailable" for metric in report.metrics)
    assert any("at least 50" in item for item in report.limitations)


def test_constructed_fixtures_are_labelled_functional_only(tmp_path: Path) -> None:
    frozen = _freeze_corpus(tmp_path, [_episode(0)])
    report = evaluate_golden_acceptance(
        frozen, {"ep-0": _prediction(0)}, fixture_only=True
    )

    assert report.scope == "fixture_validation"
    assert report.verification == "unverified"
    assert report.conclusion == "functional_only"
    assert report.production_accuracy_claim is False
    assert FIXTURE_NOTE in report.limitations
    assert report.metric("subgoal_agreement")["status"] == "functional_only"
    assert report.metric("subgoal_agreement")["met"] is None
    assert report.metric("subgoal_agreement")["note"] == FIXTURE_NOTE
    assert all(metric.status != "pass" for metric in report.metrics)
    assert report.metric("stage_boundary_error")["value"] == 0.0

    missing = evaluate_golden_acceptance(None, None, fixture_only=True)
    assert missing.scope == "fixture_validation"
    assert missing.verification == "unverified"
    assert missing.conclusion == "functional_only"
    assert all(metric.status == "unavailable" for metric in missing.metrics)


def test_acceptance_rejects_unknown_prediction_episode(
    tmp_path: Path,
) -> None:
    frozen = _freeze_corpus(tmp_path, [_episode(0)])
    with pytest.raises(GoldenCorpusError, match="outside the golden corpus"):
        evaluate_golden_acceptance(
            frozen, {"ep-unknown": _prediction(0)}, fixture_only=True
        )
