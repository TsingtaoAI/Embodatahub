from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError
from robot_data_studio.lerobot.models import (
    DatasetMetadata,
    EpisodeFrame,
    EpisodeSummary,
)
from robot_data_studio.projects.archive_evidence import build_archive_report
from robot_data_studio.projects.models import Project
from robot_data_studio.projects.service import ProjectService
from robot_data_studio.quality.execution import (
    aggregate_execution_score,
    derive_execution_factors,
)
from robot_data_studio.quality.filter_models import (
    EpisodeFilterStageStatus,
    EpisodeFilterSummary,
)
from robot_data_studio.quality.models import (
    SCORER_VERSION,
    CleaningConfig,
    CleaningSummary,
    EpisodeQualityResult,
    ExecutionFactors,
    ExecutionFactorValue,
    FilterStageId,
    VlmEvaluation,
    VlmSettings,
)
from robot_data_studio.quality.multimodal_alignment import SEMANTICS_VERSION
from robot_data_studio.quality.scorer import EpisodeQualityScorer
from robot_data_studio.quality.store import (
    SCORER_VERSION as STORE_SCORER_VERSION,
)
from robot_data_studio.quality.store import CleaningStateStore

ALL_STAGES: tuple[FilterStageId, ...] = (
    "visual_quality",
    "sudden_change",
    "state_action_alignment",
    "extreme_value",
    "kinematic_consistency",
    "orientation_alignment",
    "metadata_completeness",
    "multimodal_alignment",
)


class StubReader:
    root = Path("/tmp/execution-scoring-stub")

    def __init__(
        self,
        frames: list[EpisodeFrame] | None = None,
        *,
        fail_frames: bool = False,
    ) -> None:
        self._frames = list(frames or [])
        self._fail_frames = fail_frames

    def metadata(self) -> DatasetMetadata:
        return DatasetMetadata(
            path=str(self.root),
            format="lerobot",
            version="v3.0",
            robot_type="test",
            total_episodes=1,
            total_frames=3,
            fps=10,
            video_keys=[],
            scalar_keys=["observation.state", "action"],
            features={},
        )

    def list_episodes(self, limit: int | None = None) -> list[EpisodeSummary]:
        episodes = [
            EpisodeSummary(
                episode_index=0,
                length=3,
                duration_seconds=1.0,
                tasks=["test"],
                data_file="data.parquet",
                video_files={},
                video_start_seconds={},
                video_end_seconds={},
            )
        ]
        return episodes[:limit] if limit is not None else episodes

    def read_episode_frames(self, episode_index: int) -> list[EpisodeFrame]:
        del episode_index
        if self._fail_frames:
            raise RuntimeError("trajectory source unavailable")
        return list(self._frames)


class StaticVlmEvaluator:
    def __init__(self, *, success: bool, score: float) -> None:
        self._success = success
        self._score = score

    def evaluate(self, reader, episode_index: int, settings: VlmSettings) -> VlmEvaluation:
        del reader, episode_index, settings
        return VlmEvaluation(success=self._success, score=self._score, reason="recorded")


class RaisingVlmEvaluator:
    def evaluate(self, reader, episode_index: int, settings: VlmSettings) -> VlmEvaluation:
        del reader, episode_index, settings
        from robot_data_studio.quality.vlm import VlmEvaluationError

        raise VlmEvaluationError("provider unavailable")


def _frames(states: list[list[float]]) -> list[EpisodeFrame]:
    return [
        EpisodeFrame(
            frame_index=index,
            timestamp=index * 0.1,
            observation_state=list(state),
            action=list(state),
        )
        for index, state in enumerate(states)
    ]


def _stage(
    score: float | None,
    *,
    status: str = "passed",
    skipped_reason: str | None = None,
    semantics_version: str | None = None,
) -> EpisodeFilterStageStatus:
    return EpisodeFilterStageStatus(
        count=0,
        status=status,
        score=score,
        severity="none",
        skipped_reason=skipped_reason,
        semantics_version=semantics_version,
    )


def _filter_episode(
    scores: dict[str, float | None],
    *,
    critical_findings: list[dict[str, str]] | None = None,
) -> EpisodeFilterSummary:
    stage_status = {
        stage: _stage(
            scores.get(stage),
            skipped_reason="disabled" if scores.get(stage) is None else None,
            semantics_version=(
                SEMANTICS_VERSION
                if stage == "multimodal_alignment" and scores.get(stage) is not None
                else None
            ),
        )
        for stage in ALL_STAGES
    }
    return EpisodeFilterSummary(
        episode_index=0,
        stage_status=stage_status,
        critical_findings=critical_findings or [],
    )


def _complete_episode(score: float = 1.0) -> EpisodeFilterSummary:
    return _filter_episode({stage: score for stage in ALL_STAGES})


def test_execution_factor_models_and_weights_validate_boundaries() -> None:
    assert CleaningConfig().execution_weights == {
        "cleanliness": 1.0,
        "steadiness": 1.0,
        "efficiency": 1.0,
    }
    missing = ExecutionFactorValue(value=None, limitation="video missing")
    assert missing.value is None
    with pytest.raises(ValidationError):
        ExecutionFactorValue(value=None)
    for invalid in (-0.1, 1.1, float("nan"), float("inf")):
        with pytest.raises(ValidationError):
            ExecutionFactorValue(value=invalid)
    with pytest.raises(ValidationError):
        ExecutionFactors(
            cleanliness=ExecutionFactorValue(value=None, limitation=""),
            steadiness=ExecutionFactorValue(value=0.5),
            efficiency=ExecutionFactorValue(value=0.5),
        )

    for invalid_weights in (
        {"cleanliness": 1.0, "steadiness": 1.0},
        {"cleanliness": 1.0, "steadiness": 1.0, "efficiency": 0.0},
        {"cleanliness": 1.0, "steadiness": 1.0, "efficiency": -1.0},
        {"cleanliness": 1.0, "steadiness": 1.0, "efficiency": 3.5},
        {"cleanliness": float("nan"), "steadiness": 1.0, "efficiency": 1.0},
        {"cleanliness": float("inf"), "steadiness": 1.0, "efficiency": 1.0},
    ):
        with pytest.raises(ValidationError):
            CleaningConfig(execution_weights=invalid_weights)


def test_derive_execution_factors_from_recorded_evidence_and_explicit_missing() -> None:
    factors = derive_execution_factors(
        per_attribute_scores={
            "visual_quality": 0.8,
            "extreme_value": 0.9,
            "metadata_completeness": 1.0,
            "kinematic_consistency": 1.0,
            "orientation_alignment": 0.5,
            "sudden_change": 0.6,
            "state_action_alignment": 0.8,
            "multimodal_alignment": 1.0,
        },
        stage_status={
            "multimodal_alignment": _stage(
                1.0,
                semantics_version=SEMANTICS_VERSION,
            ),
        },
        quality_weights=CleaningConfig().quality_weights,
        frames=_frames([[0.0, 0.0], [1.0, 0.0], [2.0, 0.0]]),
        trajectory_error=None,
        duration_seconds=1.0,
        nominal_duration=1.0,
    )
    assert factors.cleanliness.value == pytest.approx(6.5 / 7.5)
    assert factors.steadiness.value == pytest.approx(3.1 / 4.0)
    assert factors.efficiency.value == pytest.approx(1.0)
    assert all(value.limitation is None for value in (
        factors.cleanliness, factors.steadiness, factors.efficiency
    ))

    partial = derive_execution_factors(
        per_attribute_scores={"visual_quality": 0.8},
        stage_status={"sudden_change": _stage(None, status="skipped", skipped_reason="disabled")},
        quality_weights={},
        frames=_frames([[0.0, 0.0], [1.0, 0.0], [2.0, 0.0]]),
        trajectory_error=None,
        duration_seconds=2.0,
        nominal_duration=1.0,
    )
    assert partial.cleanliness.value == pytest.approx(0.8)
    assert partial.steadiness.value is None
    assert "no available stage scores for steadiness" in (partial.steadiness.limitation or "")
    assert partial.efficiency.value == pytest.approx(0.5)
    assert aggregate_execution_score(partial, CleaningConfig().execution_weights) == pytest.approx(
        0.65
    )

    unavailable = derive_execution_factors(
        per_attribute_scores={},
        stage_status={},
        quality_weights={},
        frames=None,
        trajectory_error="trajectory frames could not be read: boom",
        duration_seconds=1.0,
        nominal_duration=0.0,
    )
    assert unavailable.cleanliness.value is None
    assert unavailable.steadiness.value is None
    assert unavailable.efficiency.value is None
    assert "trajectory frames could not be read" in (unavailable.efficiency.limitation or "")
    assert aggregate_execution_score(unavailable, CleaningConfig().execution_weights) is None


def test_scorer_factors_preserve_stage_scores_and_independent_weights() -> None:
    scores = {
        "visual_quality": 0.4,
        "extreme_value": 0.8,
        "metadata_completeness": 0.6,
        "kinematic_consistency": 0.7,
        "orientation_alignment": 0.9,
        "sudden_change": 0.5,
        "state_action_alignment": 0.6,
        "multimodal_alignment": 0.7,
    }
    filter_episode = _filter_episode(scores)
    reader = StubReader(_frames([[0.0, 0.0], [1.0, 0.0], [2.0, 0.0]]))
    base = EpisodeQualityScorer().score_episode(
        reader, 0, 1.0, 1.0, CleaningConfig(), filter_episode
    )
    assert base.per_attribute_scores == scores
    assert base.execution_factors is not None
    assert base.data_quality_score == pytest.approx(
        aggregate_execution_score(base.execution_factors, CleaningConfig().execution_weights)
    )
    assert base.score == base.data_quality_score

    changed_stage_weight = EpisodeQualityScorer().score_episode(
        reader,
        0,
        1.0,
        1.0,
        CleaningConfig(quality_weights={"visual_quality": 3.0}),
        filter_episode,
    )
    assert changed_stage_weight.execution_factors is not None
    assert (
        changed_stage_weight.execution_factors.cleanliness.value
        != base.execution_factors.cleanliness.value
    )
    assert changed_stage_weight.data_quality_score != base.data_quality_score

    changed_factor_weight = EpisodeQualityScorer().score_episode(
        reader,
        0,
        1.0,
        1.0,
        CleaningConfig(execution_weights={"cleanliness": 3.0, "steadiness": 1.0, "efficiency": 1.0}),
        filter_episode,
    )
    assert changed_factor_weight.execution_factors == base.execution_factors
    assert changed_factor_weight.data_quality_score != base.data_quality_score


def test_scorer_exports_fidelity_dimension_and_downgrades_estimated_actions() -> None:
    reader = StubReader(_frames([[0.0, 0.0], [1.0, 0.0], [2.0, 0.0]]))
    filter_episode = _complete_episode(1.0)
    scorer = EpisodeQualityScorer()

    recorded = scorer.score_episode(
        reader,
        0,
        1.0,
        1.0,
        CleaningConfig(),
        filter_episode,
        signal_derivations={"action": "recorded", "wrench": "recorded"},
    )
    assert recorded.status == "passed"
    assert recorded.fidelity is not None
    assert recorded.fidelity.status == "recorded"
    assert recorded.fidelity.basis == "recorded_signals"
    assert recorded.reference_only_factors == []

    estimated = scorer.score_episode(
        reader,
        0,
        1.0,
        1.0,
        CleaningConfig(),
        filter_episode,
        signal_derivations={"action": "estimated"},
    )
    assert estimated.fidelity is not None
    assert estimated.fidelity.status == "unavailable"
    assert "holdout error for derived signals" in estimated.fidelity.unavailable_reasons
    assert "OOD evidence for derived signals" in estimated.fidelity.unavailable_reasons
    assert {factor.name for factor in estimated.reference_only_factors} == {
        "state_action_alignment",
        "kinematic_consistency",
    }
    assert all(factor.reference_only for factor in estimated.reference_only_factors)
    assert estimated.status == "review"
    assert any(
        finding.code == "fidelity_reference_only" for finding in estimated.findings
    )

    document, _, _ = build_archive_report(
        project_id="proj",
        episode_index=0,
        episode_id="proj/ep-0",
        quality=estimated,
        quality_version="quality-rules-v3",
        audit_events=(),
    )
    assert document["quality_result"]["fidelity"]["status"] == "unavailable"
    assert document["quality_result"]["reference_only_factors"]


def test_scorer_reports_all_factors_unavailable_as_unscored() -> None:
    result = EpisodeQualityScorer().score_episode(
        StubReader([]),
        0,
        1.0,
        0.0,
        CleaningConfig(),
        _filter_episode({}),
    )
    assert result.execution_factors is not None
    assert result.execution_factors.cleanliness.value is None
    assert result.execution_factors.steadiness.value is None
    assert result.execution_factors.efficiency.value is None
    assert result.data_quality_score is None
    assert result.score is None
    assert result.status == "unscored"


def test_critical_integrity_gate_dominates_available_vlm_score() -> None:
    result = EpisodeQualityScorer(vlm_evaluator=StaticVlmEvaluator(success=True, score=1.0)).score_episode(
        StubReader(_frames([[0.0, 0.0], [1.0, 0.0], [2.0, 0.0]])),
        0,
        1.0,
        1.0,
        CleaningConfig(vlm=VlmSettings(enabled=True)),
        _filter_episode(
            {stage: 1.0 for stage in ALL_STAGES},
            critical_findings=[
                {"code": "non_finite_signal", "severity": "critical", "message": "bad value"}
            ],
        ),
    )
    assert result.status == "excluded"
    assert result.score == 0.0
    assert result.data_quality_score == 0.0
    assert result.task_success_score == 1.0


def test_unified_total_fuses_deterministic_and_vlm_scores() -> None:
    result = EpisodeQualityScorer(vlm_evaluator=StaticVlmEvaluator(success=True, score=0.5)).score_episode(
        StubReader(_frames([[0.0, 0.0], [1.0, 0.0], [2.0, 0.0]])),
        0,
        1.0,
        1.0,
        CleaningConfig(vlm=VlmSettings(enabled=True)),
        _complete_episode(),
    )
    assert result.data_quality_score == pytest.approx(1.0)
    assert result.task_success_score == pytest.approx(0.5)
    assert result.score == pytest.approx(0.85)
    assert result.status == "passed"
    assert result.execution_factors is not None
    assert result.execution_factors.efficiency.value == pytest.approx(1.0)


def test_unavailable_vlm_falls_back_to_deterministic_total() -> None:
    result = EpisodeQualityScorer(vlm_evaluator=RaisingVlmEvaluator()).score_episode(
        StubReader(_frames([[0.0, 0.0], [1.0, 0.0], [2.0, 0.0]])),
        0,
        1.0,
        1.0,
        CleaningConfig(vlm=VlmSettings(enabled=True)),
        _complete_episode(),
    )
    assert result.data_quality_score == pytest.approx(1.0)
    assert result.score == result.data_quality_score
    assert result.task_success_score is None
    assert any(finding.code == "vlm_unavailable" for finding in result.findings)


def test_unsuccessful_vlm_cannot_auto_pass_high_deterministic_score() -> None:
    result = EpisodeQualityScorer(vlm_evaluator=StaticVlmEvaluator(success=False, score=0.9)).score_episode(
        StubReader(_frames([[0.0, 0.0], [1.0, 0.0], [2.0, 0.0]])),
        0,
        1.0,
        1.0,
        CleaningConfig(vlm=VlmSettings(enabled=True), pass_threshold=0.8, review_threshold=0.6),
        _complete_episode(),
    )
    assert result.score == pytest.approx(0.97)
    assert result.score > 0.8
    assert result.status == "review"
    assert result.task_success_score == pytest.approx(0.9)
    assert any(finding.code == "vlm_failed" for finding in result.findings)


def test_vlm_cannot_promote_deterministically_non_passed_episode() -> None:
    result = EpisodeQualityScorer(vlm_evaluator=StaticVlmEvaluator(success=True, score=1.0)).score_episode(
        StubReader(fail_frames=True),
        0,
        1.0,
        0.0,
        CleaningConfig(
            enabled_filter_stages=["visual_quality", "sudden_change"],
            vlm=VlmSettings(enabled=True),
            pass_threshold=0.8,
            review_threshold=0.6,
        ),
        _filter_episode({"visual_quality": 0.5, "sudden_change": 0.5}),
    )
    assert result.data_quality_score == pytest.approx(0.5)
    assert result.score == pytest.approx(0.65)
    assert result.status == "excluded"


def test_scorer_version_is_shared_and_advanced() -> None:
    assert EpisodeQualityScorer.scorer_version == SCORER_VERSION == STORE_SCORER_VERSION
    assert SCORER_VERSION == "quality-rules-v3"


def test_legacy_stored_result_reads_original_scores_without_factor_breakdown(
    tmp_path: Path,
) -> None:
    legacy_payload = {
        "episode_index": 0,
        "score": 0.72,
        "data_quality_score": 0.72,
        "task_success_score": None,
        "status": "review",
        "source": "auto",
        "per_attribute_scores": {"sudden_change": 0.72},
        "findings": [],
        "updated_at": "2026-06-27T00:00:00Z",
    }
    legacy_summary = {
        "total": 1,
        "passed_count": 0,
        "review_count": 1,
        "excluded_count": 0,
        "unscored_count": 0,
        "results": [legacy_payload],
        "config": {"pass_threshold": 0.8, "review_threshold": 0.6},
        "scorer_version": "quality-rules-v2",
    }
    store = CleaningStateStore(tmp_path / "legacy-cleaning.json")
    store.path.write_text(json.dumps(legacy_summary), encoding="utf-8")

    loaded = store.load()

    assert loaded is not None
    assert loaded.scorer_version == "quality-rules-v2"
    assert loaded.config.execution_weights == {
        "cleanliness": 1.0,
        "steadiness": 1.0,
        "efficiency": 1.0,
    }
    assert loaded.results[0].score == pytest.approx(0.72)
    assert loaded.results[0].data_quality_score == pytest.approx(0.72)
    assert loaded.results[0].task_success_score is None
    assert loaded.results[0].execution_factors is None

    service = ProjectService(tmp_path / "artifacts")
    reader = StubReader(_frames([[0.0, 0.0], [1.0, 0.0], [2.0, 0.0]]))
    project = Project(id="legacy-project", dataset=reader.metadata())
    service._projects[project.id] = (project, reader)  # type: ignore[assignment]
    service._cleaning_store(project.id).path.parent.mkdir(parents=True, exist_ok=True)
    service._cleaning_store(project.id).path.write_text(
        json.dumps(legacy_summary), encoding="utf-8"
    )

    summary = service.cleaning_summary(project.id)

    assert summary.scorer_version == SCORER_VERSION
    assert summary.requires_rerun is True
    assert summary.previous_scorer_version == "quality-rules-v2"
    # The stored legacy file is not rewritten; its original scores remain on disk.
    persisted = service._cleaning_store(project.id).load()
    assert persisted is not None
    assert persisted.scorer_version == "quality-rules-v2"
    assert persisted.results[0].score == pytest.approx(0.72)


def test_new_result_records_factor_breakdown_and_shared_version() -> None:
    result = EpisodeQualityScorer().score_episode(
        StubReader(_frames([[0.0, 0.0], [1.0, 0.0], [2.0, 0.0]])),
        0,
        1.0,
        1.0,
        CleaningConfig(execution_weights={"cleanliness": 2.0, "steadiness": 1.0, "efficiency": 0.5}),
        _complete_episode(),
    )
    assert isinstance(result, EpisodeQualityResult)
    assert result.execution_factors is not None
    assert result.data_quality_score == pytest.approx(
        aggregate_execution_score(result.execution_factors, {"cleanliness": 2.0, "steadiness": 1.0, "efficiency": 0.5})
    )
    serialized = CleaningSummary(
        total=1,
        passed_count=1,
        review_count=0,
        excluded_count=0,
        unscored_count=0,
        results=[result],
        config=CleaningConfig(),
        scorer_version=SCORER_VERSION,
    ).model_dump(mode="json")
    assert serialized["scorer_version"] == "quality-rules-v3"
    assert serialized["results"][0]["execution_factors"]["cleanliness"]["value"] == pytest.approx(1.0)


def test_legacy_multimodal_placeholder_score_is_not_propagated_to_new_scoring() -> None:
    scores: dict[str, float | None] = {
        "sudden_change": 0.5,
        "state_action_alignment": 0.6,
        "multimodal_alignment": 1.0,
    }
    legacy_stage_status = {
        "sudden_change": _stage(0.5),
        "state_action_alignment": _stage(0.6),
        "multimodal_alignment": _stage(1.0),
    }
    frames = _frames([[0.0, 0.0], [1.0, 0.0], [2.0, 0.0]])
    factors = derive_execution_factors(
        per_attribute_scores={
            "sudden_change": 0.5,
            "state_action_alignment": 0.6,
            "multimodal_alignment": 1.0,
        },
        stage_status=legacy_stage_status,
        quality_weights=CleaningConfig().quality_weights,
        frames=frames,
        trajectory_error=None,
        duration_seconds=1.0,
        nominal_duration=1.0,
    )

    assert factors.steadiness.value == pytest.approx(0.55)
    assert "multimodal_alignment (legacy_unverified_score)" in (
        factors.steadiness.limitation or ""
    )

    legacy_episode = _filter_episode(scores)
    legacy_stage = legacy_episode.stage_status["multimodal_alignment"].model_copy(
        update={"semantics_version": None}
    )
    legacy_episode = legacy_episode.model_copy(
        update={
            "stage_status": {
                **legacy_episode.stage_status,
                "multimodal_alignment": legacy_stage,
            }
        }
    )
    reader = StubReader(frames)
    legacy_result = EpisodeQualityScorer().score_episode(
        reader,
        0,
        1.0,
        1.0,
        CleaningConfig(),
        legacy_episode,
    )

    assert "multimodal_alignment" not in legacy_result.per_attribute_scores
    assert legacy_result.execution_factors is not None
    assert legacy_result.execution_factors.steadiness.value == pytest.approx(0.55)
    assert "multimodal_alignment (legacy_unverified_score)" in (
        legacy_result.execution_factors.steadiness.limitation or ""
    )

    verified_result = EpisodeQualityScorer().score_episode(
        reader,
        0,
        1.0,
        1.0,
        CleaningConfig(),
        _filter_episode(scores),
    )
    assert verified_result.per_attribute_scores["multimodal_alignment"] == 1.0
    assert verified_result.execution_factors is not None
    assert verified_result.execution_factors.steadiness.value == pytest.approx(
        (0.5 * 1.5 + 0.6 * 1.5 + 1.0) / 4.0
    )
    assert verified_result.execution_factors.steadiness.limitation is None
