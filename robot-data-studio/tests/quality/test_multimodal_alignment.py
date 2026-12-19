from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest
from robot_data_studio.lerobot.models import DatasetMetadata, EpisodeFrame, EpisodeSummary
from robot_data_studio.quality import filter_service as filter_service_module
from robot_data_studio.quality import multimodal_alignment as alignment_module
from robot_data_studio.quality.cross_modal_alignment import CrossModalResult
from robot_data_studio.quality.execution import derive_execution_factors
from robot_data_studio.quality.filter_models import (
    EpisodeFilterStageStatus,
    FilterConfig,
    FilterDetail,
    FilterSummary,
    MultiModalAlignmentConfig,
)
from robot_data_studio.quality.filter_service import DatasetFilterService
from robot_data_studio.quality.multimodal_alignment import (
    CLIP_MODEL_ID,
    SEMANTICS_VERSION,
    MultimodalAlignmentEvidence,
    TactileEvidence,
    VideoEvidence,
    build_video_alignment_timestamps,
    evaluate_multimodal_alignment,
)


def _result(pair: str, score: float, similarity: float | None = None) -> CrossModalResult:
    count = 4
    return CrossModalResult(
        modality_pair=pair,
        source_count=count,
        target_count=count,
        similarity_matrix=np.ones((count, count), dtype=np.float32),
        mean_similarity=score if similarity is None else similarity,
        alignment_score=score,
        matched_pairs=[{"source_idx": 0, "target_idx": 0, "similarity": score}],
    )


class StubAligner:
    def __init__(
        self,
        *,
        action_score: float = 0.95,
        action_similarity: float | None = None,
        vision_score: float = 0.95,
        vision_similarity: float | None = None,
        forbid_clip: bool = False,
    ) -> None:
        self.action_score = action_score
        self.action_similarity = action_similarity
        self.vision_score = vision_score
        self.vision_similarity = vision_similarity
        self.forbid_clip = forbid_clip
        self.action_calls: list[tuple[int, int, int]] = []
        self.vision_calls: list[tuple[int, int, int, int]] = []

    @property
    def clip_encoder(self):
        if self.forbid_clip:
            raise AssertionError("CLIP encoder must not be touched for action-vision")
        raise AssertionError("clip_encoder accessed unexpectedly")

    def align_action_vision(self, joint_positions, video_timestamps, joint_timestamps):
        self.action_calls.append(
            (len(joint_positions), len(video_timestamps), len(joint_timestamps))
        )
        return _result("action_vision", self.action_score, self.action_similarity)

    def align_vision_tactile(
        self,
        video_frames,
        tactile_frames,
        video_timestamps,
        tactile_timestamps,
    ):
        self.vision_calls.append(
            (
                len(video_frames),
                len(tactile_frames),
                len(video_timestamps),
                len(tactile_timestamps),
            )
        )
        return _result("vision_tactile", self.vision_score, self.vision_similarity)


class FakeModelCache:
    def __init__(self, cached: bool = False) -> None:
        self.cached = cached
        self.is_cached_calls: list[str] = []
        self.download_calls: list[tuple[Any, ...]] = []

    def is_cached(self, model_id: str) -> bool:
        self.is_cached_calls.append(model_id)
        return self.cached

    def download(self, *args: Any, **kwargs: Any) -> Path:
        self.download_calls.append(args)
        raise AssertionError("alignment evaluation must never download models")


def _action_config(**overrides: Any) -> MultiModalAlignmentConfig:
    values: dict[str, Any] = {
        "enable_cross_modal": True,
        "enable_vision_tactile": False,
        "enable_action_vision": True,
        "enable_audio_text": False,
    }
    values.update(overrides)
    return MultiModalAlignmentConfig(**values)


def _vision_config(**overrides: Any) -> MultiModalAlignmentConfig:
    values: dict[str, Any] = {
        "enable_cross_modal": True,
        "enable_vision_tactile": True,
        "enable_action_vision": False,
        "enable_audio_text": False,
    }
    values.update(overrides)
    return MultiModalAlignmentConfig(**values)


def _video_frames(count: int = 4) -> np.ndarray:
    return np.zeros((count, 8, 8, 3), dtype=np.uint8)


def _action_evidence() -> MultimodalAlignmentEvidence:
    return MultimodalAlignmentEvidence(
        episode_index=2,
        frame_timestamps=(0.0, 0.1, 0.2, 0.3),
        joint_positions=np.asarray(
            [[0.0, 0.0], [1.0, 0.0], [2.0, 0.0], [3.0, 0.0]],
            dtype=np.float64,
        ),
        video_streams=(
            VideoEvidence(
                camera="cam_a",
                frames=_video_frames(),
                timestamps=(0.0, 0.1, 0.2, 0.3),
            ),
        ),
        declared_video_cameras=("cam_a",),
    )


def _vision_evidence(
    *,
    tactile_frames: np.ndarray | None = None,
    tactile_timestamps: tuple[float, ...] = (0.0, 0.1, 0.2, 0.3),
) -> MultimodalAlignmentEvidence:
    tactile = (
        TactileEvidence(
            frames=_video_frames(4) if tactile_frames is None else tactile_frames,
            timestamps=tactile_timestamps,
        )
        if tactile_frames is not None or tactile_timestamps
        else None
    )
    return MultimodalAlignmentEvidence(
        episode_index=1,
        frame_timestamps=(0.0, 0.1, 0.2, 0.3),
        video_streams=(
            VideoEvidence(
                camera="cam_a",
                frames=_video_frames(),
                timestamps=(0.0, 0.1, 0.2, 0.3),
            ),
        ),
        declared_video_cameras=("cam_a",),
        tactile=tactile,
    )


def test_evaluator_uses_real_evidence_and_computes_scores() -> None:
    created: list[StubAligner] = []

    def factory(_config):
        aligner = StubAligner(action_score=0.95, action_similarity=0.95)
        created.append(aligner)
        return aligner

    evaluation = evaluate_multimodal_alignment(
        _action_evidence(),
        _action_config(),
        aligner_factory=factory,
    )

    assert evaluation.status == "passed"
    assert evaluation.score == pytest.approx(0.98)
    assert evaluation.skipped_reason is None
    assert evaluation.limitation_reason is None
    assert evaluation.series["temporal_score"] == [pytest.approx(1.0)]
    assert evaluation.series["action_vision_score"] == [0.95]
    assert evaluation.series["cross_modal_score"] == [0.95]
    assert evaluation.available_checks == [
        "video_streams",
        "temporal_alignment",
        "action_vision",
    ]
    assert evaluation.unavailable_checks == {}
    assert evaluation.parameters["evidence_status"] == "complete"
    assert evaluation.parameters["model_ready"] is None
    assert created[0].action_calls == [(4, 4, 4)]
    assert len(evaluation.findings) == 0


def test_evaluator_keeps_actual_input_counts_instead_of_target_fps() -> None:
    created: list[StubAligner] = []

    def factory(_config):
        aligner = StubAligner()
        created.append(aligner)
        return aligner

    for target_fps in (12.0, 30.0):
        evaluation = evaluate_multimodal_alignment(
            _action_evidence(),
            _action_config(target_fps=target_fps),
            aligner_factory=factory,
        )
        assert evaluation.status == "passed"
        assert created[-1].action_calls == [(4, 4, 4)]
        assert evaluation.table_rows[0]["sensor"] == "robot_state"


def test_action_vision_never_loads_clip_or_checks_model_cache() -> None:
    cache = FakeModelCache(cached=False)
    created: list[StubAligner] = []

    def factory(_config):
        aligner = StubAligner(forbid_clip=True)
        created.append(aligner)
        return aligner

    evaluation = evaluate_multimodal_alignment(
        _action_evidence(),
        _action_config(),
        aligner_factory=factory,
        model_cache=cache,
    )

    assert evaluation.status == "passed"
    assert evaluation.score == pytest.approx(0.98)
    assert cache.is_cached_calls == []
    assert cache.download_calls == []
    assert created[0].action_calls == [(4, 4, 4)]


def test_no_alignment_evidence_is_skipped_without_default_score() -> None:
    evaluation = evaluate_multimodal_alignment(
        MultimodalAlignmentEvidence(episode_index=0, frame_timestamps=()),
        _action_config(),
    )

    assert evaluation.status == "skipped"
    assert evaluation.score is None
    assert evaluation.skipped_reason == "no_alignment_evidence"
    assert evaluation.limitation_reason is None
    assert evaluation.series == {}
    assert evaluation.findings
    assert "cross_modal_score" not in evaluation.series


def test_missing_action_evidence_is_review_with_limitation_not_skipped() -> None:
    evidence = MultimodalAlignmentEvidence(
        episode_index=0,
        frame_timestamps=(0.0, 0.1, 0.2),
        joint_positions=None,
        video_streams=(
            VideoEvidence(
                camera="cam_a",
                frames=_video_frames(3),
                timestamps=(0.0, 0.1, 0.2),
            ),
        ),
        declared_video_cameras=("cam_a",),
    )

    evaluation = evaluate_multimodal_alignment(
        evidence,
        _action_config(),
        aligner_factory=lambda _config: StubAligner(),
    )

    assert evaluation.status == "review"
    assert evaluation.status != "skipped"
    assert evaluation.score is None
    assert evaluation.skipped_reason is None
    assert evaluation.limitation_reason == "action_vision_evidence_unavailable"
    assert "temporal_score" in evaluation.series
    assert "action_vision_score" not in evaluation.series
    assert "cross_modal_score" not in evaluation.series


def test_missing_tactile_evidence_is_partial_review_distinct_from_skipped() -> None:
    evidence = MultimodalAlignmentEvidence(
        episode_index=1,
        frame_timestamps=(0.0, 0.1, 0.2, 0.3),
        video_streams=(
            VideoEvidence(
                camera="cam_a",
                frames=_video_frames(),
                timestamps=(0.0, 0.1, 0.2, 0.3),
            ),
        ),
        declared_video_cameras=("cam_a",),
        tactile=None,
        tactile_issue="tactile_evidence_unavailable",
    )

    evaluation = evaluate_multimodal_alignment(
        evidence,
        _vision_config(),
        aligner_factory=lambda _config: StubAligner(),
    )

    assert evaluation.status == "review"
    assert evaluation.score is None
    assert evaluation.skipped_reason is None
    assert evaluation.limitation_reason == "tactile_evidence_unavailable"
    assert evaluation.pair_outcomes["vision_tactile"].reason == "tactile_evidence_unavailable"
    assert any(
        finding.code == "multimodal_alignment"
        and "tactile" in finding.message.lower()
        for finding in evaluation.findings
    )
    assert evaluation.limitations


def test_uncached_model_or_missing_runtime_is_explicit_and_not_passing() -> None:
    created: list[StubAligner] = []

    def factory(_config):
        aligner = StubAligner()
        created.append(aligner)
        return aligner

    cache = FakeModelCache(cached=False)
    uncached = evaluate_multimodal_alignment(
        _vision_evidence(),
        _vision_config(),
        aligner_factory=factory,
        model_cache=cache,
        clip_runtime_available=lambda: True,
    )
    assert uncached.status == "review"
    assert uncached.score is None
    assert uncached.limitation_reason == "model_not_available"
    assert uncached.pair_outcomes["vision_tactile"].reason == "model_not_available"
    assert any(finding.code == "model_not_available" for finding in uncached.findings)
    assert cache.is_cached_calls == [CLIP_MODEL_ID]
    assert cache.download_calls == []
    assert created == []

    cached = FakeModelCache(cached=True)
    missing = evaluate_multimodal_alignment(
        _vision_evidence(),
        _vision_config(),
        aligner_factory=factory,
        model_cache=cached,
        clip_runtime_available=lambda: False,
    )
    assert missing.status == "review"
    assert missing.score is None
    assert missing.limitation_reason == "missing_dependency"
    assert missing.pair_outcomes["vision_tactile"].reason == "missing_dependency"
    assert any(finding.code == "model_not_available" for finding in missing.findings)
    assert created == []


def test_vision_tactile_success_requires_cached_model_and_runtime() -> None:
    created: list[StubAligner] = []

    def factory(_config):
        aligner = StubAligner(vision_score=0.95, vision_similarity=0.95)
        created.append(aligner)
        return aligner

    cache = FakeModelCache(cached=True)
    evaluation = evaluate_multimodal_alignment(
        _vision_evidence(),
        _vision_config(),
        aligner_factory=factory,
        model_cache=cache,
        clip_runtime_available=lambda: True,
    )

    assert evaluation.status == "passed"
    assert evaluation.score == pytest.approx(0.98)
    assert evaluation.series["vision_tactile_score"] == [0.95]
    assert evaluation.parameters["model_ready"] is True
    assert evaluation.available_checks == [
        "video_streams",
        "temporal_alignment",
        "vision_tactile",
    ]
    assert created[0].vision_calls == [(4, 4, 4, 4)]


def test_invalid_evidence_is_unavailable_without_fake_scores() -> None:
    created: list[StubAligner] = []

    def factory(_config):
        aligner = StubAligner()
        created.append(aligner)
        return aligner

    non_monotonic = MultimodalAlignmentEvidence(
        episode_index=0,
        frame_timestamps=(0.0, 0.2, 0.1),
    )
    temporal = evaluate_multimodal_alignment(
        non_monotonic,
        _action_config(enable_cross_modal=False),
        aligner_factory=factory,
    )
    assert temporal.status == "skipped"
    assert temporal.score is None
    assert temporal.skipped_reason == "invalid_alignment_evidence"
    assert temporal.series == {}

    invalid_video = MultimodalAlignmentEvidence(
        episode_index=0,
        frame_timestamps=(0.0, 0.1, 0.2),
        joint_positions=np.zeros((3, 2), dtype=np.float64),
        video_streams=(
            VideoEvidence(
                camera="cam_a",
                frames=np.zeros((1, 8, 8, 3), dtype=np.uint8),
                timestamps=(0.0,),
            ),
        ),
        declared_video_cameras=("cam_a",),
    )
    video = evaluate_multimodal_alignment(
        invalid_video,
        _action_config(),
        aligner_factory=factory,
    )
    assert video.status == "review"
    assert video.score is None
    assert video.limitation_reason == "invalid_alignment_evidence"
    assert video.pair_outcomes["action_vision"].reason == "video_evidence_unavailable"
    assert created == []

    invalid_joint = MultimodalAlignmentEvidence(
        episode_index=0,
        frame_timestamps=(0.0, 0.1, 0.2),
        joint_positions=np.asarray([[0.0, 0.0], [np.nan, 0.0], [2.0, 0.0]]),
        video_streams=(
            VideoEvidence(
                camera="cam_a",
                frames=_video_frames(3),
                timestamps=(0.0, 0.1, 0.2),
            ),
        ),
        declared_video_cameras=("cam_a",),
    )
    joint = evaluate_multimodal_alignment(
        invalid_joint,
        _action_config(),
        aligner_factory=factory,
    )
    assert joint.status == "review"
    assert joint.score is None
    assert joint.limitation_reason == "invalid_alignment_evidence"
    assert joint.pair_outcomes["action_vision"].reason == "invalid_alignment_evidence"
    assert created == []

    invalid_tactile = evaluate_multimodal_alignment(
        _vision_evidence(
            tactile_frames=_video_frames(3),
            tactile_timestamps=(0.0, 0.1),
        ),
        _vision_config(),
        aligner_factory=factory,
        model_cache=FakeModelCache(cached=True),
        clip_runtime_available=lambda: True,
    )
    assert invalid_tactile.status == "review"
    assert invalid_tactile.score is None
    assert invalid_tactile.limitation_reason == "invalid_alignment_evidence"
    assert (
        invalid_tactile.pair_outcomes["vision_tactile"].reason
        == "invalid_alignment_evidence"
    )
    assert created == []


def test_low_score_review_keeps_real_score_and_threshold_finding() -> None:
    evaluation = evaluate_multimodal_alignment(
        _action_evidence(),
        _action_config(similarity_threshold=0.6),
        aligner_factory=lambda _config: StubAligner(
            action_score=0.2,
            action_similarity=0.2,
        ),
    )

    assert evaluation.status == "review"
    assert evaluation.score == pytest.approx(0.68)
    assert evaluation.skipped_reason is None
    assert evaluation.limitation_reason is None
    assert evaluation.series["cross_modal_score"] == [0.2]
    assert any("below threshold" in finding.message for finding in evaluation.findings)


def test_unsupported_audio_text_is_explicit_and_not_passing() -> None:
    evaluation = evaluate_multimodal_alignment(
        MultimodalAlignmentEvidence(
            episode_index=0,
            frame_timestamps=(0.0, 0.1, 0.2),
        ),
        MultiModalAlignmentConfig(
            enable_cross_modal=True,
            enable_vision_tactile=False,
            enable_action_vision=False,
            enable_audio_text=True,
        ),
    )

    assert evaluation.status == "review"
    assert evaluation.score is None
    assert evaluation.skipped_reason is None
    assert evaluation.limitation_reason == "audio_text_unsupported"
    assert evaluation.reasons == ["audio_text_unsupported"]
    assert evaluation.pair_outcomes == {}


def test_disabled_cross_modal_evaluates_temporal_only() -> None:
    created: list[StubAligner] = []

    def factory(_config):
        aligner = StubAligner()
        created.append(aligner)
        return aligner

    evaluation = evaluate_multimodal_alignment(
        _action_evidence(),
        _action_config(enable_cross_modal=False),
        aligner_factory=factory,
        model_cache=FakeModelCache(cached=False),
    )

    assert evaluation.status == "passed"
    assert evaluation.score == pytest.approx(1.0)
    assert evaluation.series == {"temporal_score": [1.0]}
    assert evaluation.parameters["cross_modal_enabled"] is False
    assert evaluation.parameters["evidence_status"] == "complete"
    assert created == []


def test_video_timestamps_require_declared_timing_and_actual_frames() -> None:
    assert build_video_alignment_timestamps(
        start_seconds=5.0,
        end_seconds=6.0,
        frame_count=2,
        sample_fps=2.0,
    )[0] == [5.0, 5.5]
    invalid_timing = build_video_alignment_timestamps(
        start_seconds=2.0,
        end_seconds=2.0,
        frame_count=4,
        sample_fps=2.0,
    )
    assert invalid_timing == (None, "video_timing_unavailable")
    missing_frames = build_video_alignment_timestamps(
        start_seconds=0.0,
        end_seconds=1.0,
        frame_count=1,
        sample_fps=2.0,
    )
    assert missing_frames == (None, "decode_failed")
    out_of_range = build_video_alignment_timestamps(
        start_seconds=0.0,
        end_seconds=0.5,
        frame_count=4,
        sample_fps=2.0,
    )
    assert out_of_range == (None, "video_timing_unavailable")


class ExtractorReader:
    def __init__(
        self,
        root: Path,
        *,
        episode_count: int = 1,
        video_files: dict[str, str] | None = None,
        start_seconds: dict[str, float] | None = None,
        end_seconds: dict[str, float] | None = None,
        length: int = 10,
    ) -> None:
        self.root = root
        self.episode_count = episode_count
        self.video_files = dict(video_files or {})
        self.start_seconds = dict(start_seconds or {})
        self.end_seconds = dict(end_seconds or {})
        self.length = length

    def metadata(self) -> DatasetMetadata:
        return DatasetMetadata(
            path=str(self.root),
            format="lerobot",
            version="v3.0",
            robot_type="test",
            total_episodes=self.episode_count,
            total_frames=self.length * self.episode_count,
            fps=10.0,
            video_keys=list(self.video_files),
            scalar_keys=["observation.state", "action"],
            features={
                "observation.state": {"shape": [2]},
                "action": {"shape": [2]},
            },
        )

    def list_episodes(self, limit: int | None = None) -> list[EpisodeSummary]:
        episodes = [self.episode(index) for index in range(self.episode_count)]
        return episodes[:limit] if limit is not None else episodes

    def episode(self, episode_index: int) -> EpisodeSummary:
        video_files = self._episode_video_files(episode_index)
        return EpisodeSummary(
            episode_index=episode_index,
            length=self.length,
            duration_seconds=self.length / 10.0,
            tasks=["test"],
            data_file="data.parquet",
            video_files=video_files,
            video_start_seconds=dict(self.start_seconds),
            video_end_seconds=dict(self.end_seconds),
        )

    def _episode_video_files(self, episode_index: int) -> dict[str, str]:
        del episode_index
        return dict(self.video_files)

    def read_episode_frames(self, episode_index: int) -> list[EpisodeFrame]:
        del episode_index
        return _episode_frames(self.length)


def _episode_frames(count: int) -> list[EpisodeFrame]:
    return [
        EpisodeFrame(
            frame_index=index,
            timestamp=index / 10.0,
            observation_state=[float(index), 0.0],
            action=[float(index), 0.0],
        )
        for index in range(count)
    ]


def test_extractor_uses_decoded_frames_anchored_to_declared_timing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    video = tmp_path / "videos" / "cam.mp4"
    video.parent.mkdir()
    video.write_bytes(b"video")
    reader = ExtractorReader(
        tmp_path,
        video_files={"cam": "videos/cam.mp4"},
        start_seconds={"cam": 5.0},
        end_seconds={"cam": 6.0},
    )
    monkeypatch.setattr(
        filter_service_module,
        "sample_video_frames",
        lambda *_args, **_kwargs: [_video_frames(1)[0], _video_frames(1)[0]],
    )
    service = DatasetFilterService(reader, FilterConfig())
    frames = reader.read_episode_frames(0)
    episode = reader.episode(0)

    evidence = service._multimodal_alignment_evidence(episode, frames)

    assert evidence.frame_timestamps == tuple(index / 10.0 for index in range(10))
    assert evidence.joint_positions is not None
    assert evidence.joint_positions.shape == (10, 2)
    assert evidence.joint_issue is None
    assert evidence.declared_video_cameras == ("cam",)
    assert evidence.video_issues == ()
    assert len(evidence.video_streams) == 1
    stream = evidence.video_streams[0]
    assert stream.camera == "cam"
    assert list(stream.timestamps) == [5.0, 5.5]
    assert len(stream.frames) == 2
    assert evidence.tactile is None
    assert evidence.tactile_issue == "tactile_evidence_unavailable"


def test_extractor_reports_missing_timing_missing_file_and_decode_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    video = tmp_path / "videos" / "cam.mp4"
    video.parent.mkdir()
    video.write_bytes(b"video")
    frames = _episode_frames(10)

    missing_timing_reader = ExtractorReader(
        tmp_path,
        video_files={"cam": "videos/cam.mp4"},
    )
    missing_timing = DatasetFilterService(
        missing_timing_reader,
        FilterConfig(),
    )._multimodal_alignment_evidence(
        missing_timing_reader.episode(0),
        frames,
    )
    assert missing_timing.video_streams == ()
    assert missing_timing.video_issues == (("cam", "video_timing_unavailable"),)

    missing_file_reader = ExtractorReader(
        tmp_path,
        video_files={"cam": "videos/missing.mp4"},
        start_seconds={"cam": 0.0},
        end_seconds={"cam": 1.0},
    )
    missing_file = DatasetFilterService(
        missing_file_reader,
        FilterConfig(),
    )._multimodal_alignment_evidence(
        missing_file_reader.episode(0),
        frames,
    )
    assert missing_file.video_streams == ()
    assert missing_file.video_issues == (("cam", "video_missing"),)

    decode_reader = ExtractorReader(
        tmp_path,
        video_files={"cam": "videos/cam.mp4"},
        start_seconds={"cam": 0.0},
        end_seconds={"cam": 1.0},
    )
    monkeypatch.setattr(
        filter_service_module,
        "sample_video_frames",
        lambda *_args, **_kwargs: [],
    )
    decoded = DatasetFilterService(
        decode_reader,
        FilterConfig(),
    )._multimodal_alignment_evidence(
        decode_reader.episode(0),
        frames,
    )
    assert decoded.video_streams == ()
    assert decoded.video_issues == (("cam", "decode_failed"),)


def test_signal_free_stage_remains_skipped_with_reason(tmp_path: Path) -> None:
    class SignalFreeExtractorReader(ExtractorReader):
        def metadata(self) -> DatasetMetadata:
            return DatasetMetadata(
                path=str(tmp_path),
                format="lerobot",
                version="v3.0",
                robot_type="test",
                total_episodes=1,
                total_frames=10,
                fps=10.0,
                video_keys=[],
                scalar_keys=[],
                features={},
            )

        def read_episode_frames(self, episode_index: int) -> list[EpisodeFrame]:
            del episode_index
            return [
                EpisodeFrame(
                    frame_index=index,
                    timestamp=index / 10.0,
                    observation_state=[],
                    action=[],
                )
                for index in range(10)
            ]

    reader = SignalFreeExtractorReader(tmp_path)
    summary = DatasetFilterService(reader, FilterConfig()).summary()

    stage = summary.episodes[0].stage_status["multimodal_alignment"]
    assert stage.status == "skipped"
    assert stage.skipped_reason == "no_state_action_signals"
    assert stage.score is None
    stage_summary = {
        item.id: item for item in summary.stages
    }["multimodal_alignment"]
    assert stage_summary.status == "skipped"
    assert stage_summary.skipped_reason == "no_state_action_signals"


class TactileProtocolReader(ExtractorReader):
    def __init__(self, root: Path, tactile: TactileEvidence | None) -> None:
        super().__init__(
            root,
            video_files={"cam": "videos/cam.mp4"},
            start_seconds={"cam": 0.0},
            end_seconds={"cam": 0.4},
            length=4,
        )
        self.tactile = tactile

    def read_alignment_tactile_evidence(
        self,
        episode_index: int,
    ) -> TactileEvidence | None:
        del episode_index
        return self.tactile


def test_optional_tactile_provider_protocol_is_used_when_implemented(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    video = tmp_path / "videos" / "cam.mp4"
    video.parent.mkdir()
    video.write_bytes(b"video")
    tactile = TactileEvidence(
        frames=np.zeros((4, 6, 6, 3), dtype=np.uint8),
        timestamps=(0.0, 0.1, 0.2, 0.3),
    )
    reader = TactileProtocolReader(tmp_path, tactile)
    monkeypatch.setattr(
        filter_service_module,
        "sample_video_frames",
        lambda *_args, **_kwargs: [_video_frames(1)[0] for _ in range(4)],
    )
    monkeypatch.setattr(
        alignment_module,
        "ModelCache",
        lambda *_a, **_k: FakeModelCache(True),
    )
    captured: list[tuple[int, int, int, int]] = []

    def fake_align(self, video_frames, tactile_frames, video_ts, tactile_ts):
        captured.append(
            (len(video_frames), len(tactile_frames), len(video_ts), len(tactile_ts))
        )
        return _result("vision_tactile", 0.95, 0.95)

    monkeypatch.setattr(
        "robot_data_studio.quality.cross_modal_alignment.CrossModalAligner.align_vision_tactile",
        fake_align,
    )
    config = FilterConfig(
        multimodal_alignment=MultiModalAlignmentConfig(
            enable_cross_modal=True,
            enable_vision_tactile=True,
            enable_action_vision=False,
        ),
        visual_quality=FilterConfig().visual_quality.model_copy(
            update={"sample_fps": 10.0}
        ),
    )
    service = DatasetFilterService(reader, config)
    monkeypatch.setattr(alignment_module, "_clip_runtime_available", lambda: True)

    evaluation = service.evaluate_multimodal_alignment(0)

    assert evaluation.status == "passed"
    assert evaluation.score == pytest.approx(0.98)
    assert captured == [(4, 4, 4, 4)]
    assert evaluation.series["vision_tactile_score"] == [0.95]


def test_summary_and_detail_agree_for_passed_and_partial_review(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    video = tmp_path / "videos" / "cam.mp4"
    video.parent.mkdir()
    video.write_bytes(b"video")

    class TwoEpisodeReader(ExtractorReader):
        def __init__(self) -> None:
            super().__init__(
                tmp_path,
                episode_count=2,
                start_seconds={"cam": 0.0},
                end_seconds={"cam": 1.0},
            )

        def _episode_video_files(self, episode_index: int) -> dict[str, str]:
            if episode_index == 0:
                return {"cam": "videos/cam.mp4"}
            return {}

    reader = TwoEpisodeReader()
    monkeypatch.setattr(
        filter_service_module,
        "sample_video_frames",
        lambda *_args, **_kwargs: [_video_frames(1)[0] for _ in range(10)],
    )

    def fake_action(self, joint_positions, video_timestamps, joint_timestamps):
        del self, joint_positions, video_timestamps, joint_timestamps
        return _result("action_vision", 0.95, 0.95)

    monkeypatch.setattr(
        "robot_data_studio.quality.cross_modal_alignment.CrossModalAligner.align_action_vision",
        fake_action,
    )
    config = FilterConfig(
        enabled_filter_stages=["multimodal_alignment"],
        multimodal_alignment=_action_config(),
        visual_quality=FilterConfig().visual_quality.model_copy(
            update={"sample_fps": 10.0}
        ),
    )
    service = DatasetFilterService(reader, config)
    summary = service.summary()

    episode0 = summary.episodes[0].stage_status["multimodal_alignment"]
    episode1 = summary.episodes[1].stage_status["multimodal_alignment"]
    assert episode0.status == "passed"
    assert episode0.score == pytest.approx(0.98)
    assert episode0.semantics_version == SEMANTICS_VERSION
    assert episode1.status == "review"
    assert episode1.score is None
    assert episode1.skipped_reason is None
    assert episode1.limitation_reason == "video_evidence_unavailable"
    assert episode1.semantics_version == SEMANTICS_VERSION

    stage_summary = {item.id: item for item in summary.stages}["multimodal_alignment"]
    assert stage_summary.status == "review"
    assert stage_summary.count == 1
    assert stage_summary.skipped_reason is None
    assert stage_summary.limitation_reason == "video_evidence_unavailable"

    detail0 = service.detail("multimodal_alignment", 0)
    assert detail0.status == episode0.status
    assert detail0.skipped_reason is None
    assert detail0.limitation_reason is None
    assert detail0.series["cross_modal_score"] == [0.95]
    assert detail0.limitations == []

    detail1 = service.detail("multimodal_alignment", 1)
    assert detail1.status == episode1.status
    assert detail1.skipped_reason is None
    assert detail1.limitation_reason == episode1.limitation_reason
    assert "cross_modal_score" not in detail1.series
    assert detail1.limitations
    assert all(
        finding.code in {
            "multimodal_alignment",
            "model_not_available",
            "not_configured",
        }
        for finding in detail1.findings
    )


def test_config_drives_filter_evaluation_and_disabled_cross_modal_passes_temporal(
    tmp_path: Path,
) -> None:
    reader = ExtractorReader(tmp_path)
    config = FilterConfig(
        enabled_filter_stages=["multimodal_alignment"],
        multimodal_alignment=MultiModalAlignmentConfig(
            enable_cross_modal=False,
            target_fps=24.0,
        ),
    )
    service = DatasetFilterService(reader, config)

    summary = service.summary()
    detail = service.detail("multimodal_alignment", 0)
    stage = summary.episodes[0].stage_status["multimodal_alignment"]

    assert stage.status == "passed"
    assert stage.score == pytest.approx(1.0)
    assert detail.status == "passed"
    assert detail.parameters["target_fps"] == 24.0
    assert detail.parameters["cross_modal_enabled"] is False
    assert "cross_modal_score" not in detail.series
    stage_summary = {item.id: item for item in summary.stages}["multimodal_alignment"]
    assert stage_summary.status == "passed"
    assert stage_summary.skipped_reason is None
    assert stage_summary.limitation_reason is None


def test_historical_filter_records_remain_readable_without_rewrite(tmp_path: Path) -> None:
    legacy_detail = {
        "stage_id": "multimodal_alignment",
        "episode_index": 0,
        "title": "Multi-modal alignment",
        "status": "passed",
        "series": {"temporal_score": [1.0], "cross_modal_score": [1.0]},
        "thresholds": {"alignment_score": {"pass": 0.9, "review": 0.6}},
        "table_rows": [],
        "parameters": {"model_ready": True},
        "findings": [],
        "skipped_reason": None,
    }
    detail = FilterDetail.model_validate(legacy_detail)
    assert detail.series == legacy_detail["series"]
    assert detail.limitation_reason is None
    assert detail.limitations == []

    legacy_summary = {
        "dataset_path": str(tmp_path),
        "total_episodes": 1,
        "total_frames": 10,
        "stages": [
            {
                "id": "multimodal_alignment",
                "label": "Multi-modal alignment",
                "count": 0,
                "status": "passed",
                "skipped_reason": None,
            }
        ],
        "episodes": [
            {
                "episode_index": 0,
                "stage_status": {
                    "multimodal_alignment": {
                        "count": 0,
                        "status": "passed",
                        "score": 1.0,
                        "severity": "none",
                        "skipped_reason": None,
                    }
                },
                "critical_findings": [],
            }
        ],
    }
    summary = FilterSummary.model_validate(legacy_summary)
    assert summary.episodes[0].stage_status["multimodal_alignment"].score == 1.0
    assert summary.episodes[0].stage_status["multimodal_alignment"].status == "passed"
    assert (
        summary.episodes[0].stage_status["multimodal_alignment"].semantics_version
        is None
    )
    assert summary.stages[0].limitation_reason is None
    assert legacy_summary["episodes"][0]["stage_status"]["multimodal_alignment"]["score"] == 1.0


def test_unavailable_multimodal_stage_is_excluded_from_steadiness_with_reason() -> None:
    stage_status = {
        "sudden_change": EpisodeFilterStageStatus(
            count=0, status="passed", score=0.6, severity="none"
        ),
        "state_action_alignment": EpisodeFilterStageStatus(
            count=0, status="passed", score=0.8, severity="none"
        ),
        "multimodal_alignment": EpisodeFilterStageStatus(
            count=1,
            status="review",
            score=None,
            severity="warning",
            limitation_reason="tactile_evidence_unavailable",
        ),
    }
    factors = derive_execution_factors(
        per_attribute_scores={
            "sudden_change": 0.6,
            "state_action_alignment": 0.8,
        },
        stage_status=stage_status,
        quality_weights={"sudden_change": 1.0, "state_action_alignment": 1.0},
        frames=_episode_frames(4),
        trajectory_error=None,
        duration_seconds=0.4,
        nominal_duration=0.4,
    )

    assert factors.steadiness.value == pytest.approx(0.7)
    assert factors.steadiness.limitation is not None
    assert "multimodal_alignment (tactile_evidence_unavailable)" in factors.steadiness.limitation

    complete_status = {
        **stage_status,
        "multimodal_alignment": EpisodeFilterStageStatus(
            count=0,
            status="passed",
            score=0.9,
            severity="none",
            semantics_version=SEMANTICS_VERSION,
        ),
    }
    complete = derive_execution_factors(
        per_attribute_scores={
            "sudden_change": 0.6,
            "state_action_alignment": 0.8,
            "multimodal_alignment": 0.9,
        },
        stage_status=complete_status,
        quality_weights={
            "sudden_change": 1.0,
            "state_action_alignment": 1.0,
            "multimodal_alignment": 1.0,
        },
        frames=_episode_frames(4),
        trajectory_error=None,
        duration_seconds=0.4,
        nominal_duration=0.4,
    )
    assert complete.steadiness.value == pytest.approx((0.6 + 0.8 + 0.9) / 3)
    assert complete.steadiness.limitation is None


def test_vision_tactile_invalid_result_reports_alignment_failed() -> None:
    class InvalidScoreAligner:
        def align_vision_tactile(self, *args):
            del args
            return CrossModalResult(
                modality_pair="vision_tactile",
                source_count=4,
                target_count=4,
                similarity_matrix=np.ones((4, 4), dtype=np.float32),
                mean_similarity=float("nan"),
                alignment_score=-1.0,
            )

    evaluation = evaluate_multimodal_alignment(
        _vision_evidence(),
        _vision_config(),
        aligner_factory=lambda _config: InvalidScoreAligner(),
        model_cache=FakeModelCache(cached=True),
        clip_runtime_available=lambda: True,
    )

    assert evaluation.status == "review"
    assert evaluation.score is None
    assert evaluation.skipped_reason is None
    assert evaluation.limitation_reason == "alignment_failed"
    assert evaluation.pair_outcomes["vision_tactile"].reason == "alignment_failed"
    assert not any(
        finding.code == "model_not_available" for finding in evaluation.findings
    )


def test_vision_tactile_model_load_failure_stays_model_not_available() -> None:
    class BrokenModelAligner:
        def align_vision_tactile(self, *args):
            del args
            raise OSError("model file is unreadable")

    evaluation = evaluate_multimodal_alignment(
        _vision_evidence(),
        _vision_config(),
        aligner_factory=lambda _config: BrokenModelAligner(),
        model_cache=FakeModelCache(cached=True),
        clip_runtime_available=lambda: True,
    )

    assert evaluation.status == "review"
    assert evaluation.score is None
    assert evaluation.limitation_reason == "model_not_available"
    assert evaluation.pair_outcomes["vision_tactile"].reason == "model_not_available"
    assert any(finding.code == "model_not_available" for finding in evaluation.findings)


def test_audio_text_enabled_is_explicit_even_when_cross_modal_disabled() -> None:
    evaluation = evaluate_multimodal_alignment(
        MultimodalAlignmentEvidence(
            episode_index=0,
            frame_timestamps=(0.0, 0.1, 0.2),
        ),
        MultiModalAlignmentConfig(
            enable_cross_modal=False,
            enable_audio_text=True,
        ),
    )

    assert evaluation.status == "review"
    assert evaluation.score is None
    assert evaluation.skipped_reason is None
    assert evaluation.limitation_reason == "audio_text_unsupported"
    assert "audio_text_unsupported" in evaluation.reasons
    assert "audio_text" in evaluation.unavailable_checks


def test_stage_summary_keeps_reasons_when_mixed_with_low_score_review() -> None:
    mixed = DatasetFilterService._multimodal_alignment_stage_summary(
        "Multi-modal alignment",
        1,
        [
            EpisodeFilterStageStatus(
                count=0,
                status="review",
                score=0.4,
                severity="warning",
                semantics_version=SEMANTICS_VERSION,
            ),
            EpisodeFilterStageStatus(
                count=0,
                status="skipped",
                severity="none",
                skipped_reason="no_alignment_evidence",
                semantics_version=SEMANTICS_VERSION,
            ),
        ],
    )

    assert mixed.status == "review"
    assert mixed.skipped_reason is None
    assert mixed.limitation_reason == "no_alignment_evidence"

    partial = DatasetFilterService._multimodal_alignment_stage_summary(
        "Multi-modal alignment",
        1,
        [
            EpisodeFilterStageStatus(
                count=1,
                status="review",
                score=None,
                severity="warning",
                limitation_reason="tactile_evidence_unavailable",
                semantics_version=SEMANTICS_VERSION,
            ),
            EpisodeFilterStageStatus(
                count=0,
                status="skipped",
                severity="none",
                skipped_reason="no_alignment_evidence",
                semantics_version=SEMANTICS_VERSION,
            ),
        ],
    )

    assert partial.status == "review"
    assert partial.skipped_reason is None
    assert partial.limitation_reason == "tactile_evidence_unavailable"
