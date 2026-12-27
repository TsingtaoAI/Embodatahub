from __future__ import annotations

from pathlib import Path

import pytest
from robot_data_studio.lerobot.models import DatasetMetadata, EpisodeFrame, EpisodeSummary
from robot_data_studio.quality.filter_models import FilterConfig
from robot_data_studio.quality.filter_service import DatasetFilterService


class SignalFreeReader:
    root = Path("/tmp/signal-free")

    def __init__(
        self,
        *,
        features: dict | None = None,
        mutate_frames=None,
        episode_count: int = 1,
    ) -> None:
        self.features = features or {}
        self.mutate_frames = mutate_frames
        self.episode_count = episode_count

    def metadata(self) -> DatasetMetadata:
        return DatasetMetadata(
            path=str(self.root),
            format="video_directory",
            version="1.0",
            robot_type="unknown",
            total_episodes=self.episode_count,
            total_frames=10 * self.episode_count,
            fps=10.0,
            video_keys=[],
            scalar_keys=[],
            features=self.features,
        )

    def list_episodes(self, limit: int | None = None) -> list[EpisodeSummary]:
        episodes = [self.episode(index) for index in range(self.episode_count)]
        return episodes[:limit] if limit is not None else episodes

    def episode(self, episode_index: int) -> EpisodeSummary:
        return EpisodeSummary(
            episode_index=episode_index,
            length=10,
            duration_seconds=1.0,
            tasks=["task"],
            data_file="",
            video_files={},
            video_start_seconds={},
            video_end_seconds={},
        )

    def read_episode_frames(self, episode_index: int) -> list[EpisodeFrame]:
        frames = [
            EpisodeFrame(
                frame_index=index,
                timestamp=index / 10.0,
                observation_state=[],
                action=[],
            )
            for index in range(10)
        ]
        if self.mutate_frames is not None:
            frames = self.mutate_frames(episode_index, frames)
        return frames


def test_consistent_empty_signals_pass_integrity_and_skip_non_visual_stages() -> None:
    service = DatasetFilterService(SignalFreeReader(), FilterConfig())

    summary = service.summary()

    episode = summary.episodes[0]
    assert episode.critical_findings == []
    status = episode.stage_status
    assert status["visual_quality"].status == "skipped"
    assert status["visual_quality"].skipped_reason == "video_missing"
    for stage_id in (
        "sudden_change",
        "state_action_alignment",
        "extreme_value",
        "kinematic_consistency",
        "orientation_alignment",
        "metadata_completeness",
        "multimodal_alignment",
    ):
        assert status[stage_id].status == "skipped"
        assert status[stage_id].skipped_reason == "no_state_action_signals"
    stages = {stage.id: stage for stage in summary.stages}
    for stage_id in (
        "sudden_change",
        "state_action_alignment",
        "extreme_value",
        "kinematic_consistency",
        "orientation_alignment",
        "metadata_completeness",
        "multimodal_alignment",
    ):
        assert stages[stage_id].status == "skipped"
        assert stages[stage_id].skipped_reason == "no_state_action_signals"


def test_signal_free_stage_subset_keeps_disabled_status() -> None:
    config = FilterConfig(enabled_filter_stages=["visual_quality"])
    summary = DatasetFilterService(SignalFreeReader(), config).summary()

    status = summary.episodes[0].stage_status
    assert status["visual_quality"].skipped_reason == "video_missing"
    for stage_id, item in status.items():
        if stage_id == "visual_quality":
            continue
        assert item.status == "disabled"
        assert item.skipped_reason == "disabled"


def test_partial_signals_remain_a_critical_integrity_finding() -> None:
    def mutate(episode_index: int, frames: list[EpisodeFrame]) -> list[EpisodeFrame]:
        del episode_index
        frames[3] = frames[3].model_copy(update={"observation_state": [0.5]})
        return frames

    summary = DatasetFilterService(
        SignalFreeReader(mutate_frames=mutate),
        FilterConfig(),
    ).summary()

    episode = summary.episodes[0]
    assert any(finding.code == "dimension_mismatch" for finding in episode.critical_findings)
    assert all(
        item.skipped_reason == "integrity_failure"
        for stage_id, item in episode.stage_status.items()
        if stage_id != "metadata_completeness"
    )


def test_metadata_declaring_signals_still_requires_signal_dimensions() -> None:
    reader = SignalFreeReader(features={"observation.state": {"shape": [2]}})

    summary = DatasetFilterService(reader, FilterConfig()).summary()

    assert any(
        finding.code == "dimension_mismatch"
        for finding in summary.episodes[0].critical_findings
    )


def test_timestamp_defects_remain_integrity_findings_for_signal_free_dataset() -> None:
    def mutate(episode_index: int, frames: list[EpisodeFrame]) -> list[EpisodeFrame]:
        del episode_index
        frames[5] = frames[5].model_copy(update={"timestamp": 0.1})
        return frames

    summary = DatasetFilterService(
        SignalFreeReader(mutate_frames=mutate),
        FilterConfig(),
    ).summary()

    findings = summary.episodes[0].critical_findings
    assert [finding.code for finding in findings] == ["non_monotonic_timestamp"]


class VideoSignalFreeReader(SignalFreeReader):
    def __init__(self, root: Path, video_files: dict[str, str]) -> None:
        super().__init__(
            features={
                key: {"dtype": "video", "shape": [120, 160, 3]}
                for key in video_files
            }
        )
        self.root = root
        self.video_files = video_files

    def episode(self, episode_index: int) -> EpisodeSummary:
        return super().episode(episode_index).model_copy(
            update={
                "video_files": dict(self.video_files),
                "video_start_seconds": {key: 0.0 for key in self.video_files},
                "video_end_seconds": {key: 1.0 for key in self.video_files},
            }
        )


def test_signal_free_stage_details_are_explicit_skips() -> None:
    service = DatasetFilterService(SignalFreeReader(), FilterConfig())

    for stage_id in (
        "sudden_change",
        "state_action_alignment",
        "extreme_value",
        "kinematic_consistency",
        "orientation_alignment",
        "metadata_completeness",
        "multimodal_alignment",
    ):
        detail = service.detail(stage_id, 0)
        assert detail.status == "skipped"
        assert detail.skipped_reason == "no_state_action_signals"
        assert detail.series == {}


def test_visual_detail_uses_real_video_and_records_motion_limitation(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import numpy as np
    from robot_data_studio.quality import filter_service as filter_module

    video = tmp_path / "videos" / "front.mp4"
    video.parent.mkdir(parents=True)
    video.write_bytes(b"video")
    reader = VideoSignalFreeReader(tmp_path, {"observation.images.front": "videos/front.mp4"})
    dark_frame = np.zeros((120, 160, 3), dtype=np.uint8)
    monkeypatch.setattr(
        filter_module,
        "sample_video_frames",
        lambda *_args, **_kwargs: [dark_frame.copy()],
    )

    service = DatasetFilterService(reader, FilterConfig())
    summary = service.summary()
    stage = summary.episodes[0].stage_status["visual_quality"]
    assert stage.status == "review"
    assert stage.count >= 1

    detail = service.detail("visual_quality", 0)
    assert detail.stage_id == "visual_quality"
    assert detail.status == "review"
    assert detail.table_rows
    assert detail.visual_quality is not None
    assert detail.visual_quality.sampled_frame_count == 1
    assert detail.visual_quality.camera_count == 1
    assert detail.visual_quality.limitations
    assert "Freeze checks require robot motion evidence" in detail.visual_quality.limitations[0]


def test_missing_or_undecodable_video_is_not_reported_as_passed(
    tmp_path: Path,
    monkeypatch,
) -> None:
    from robot_data_studio.quality import filter_service as filter_module

    missing_reader = VideoSignalFreeReader(
        tmp_path,
        {"observation.images.front": "videos/missing.mp4"},
    )
    missing_service = DatasetFilterService(missing_reader, FilterConfig())
    missing_summary = missing_service.summary()
    missing_stage = missing_summary.episodes[0].stage_status["visual_quality"]
    assert missing_stage.status == "skipped"
    assert missing_stage.skipped_reason == "video_missing"
    missing_detail = missing_service.detail("visual_quality", 0)
    assert missing_detail.status == "skipped"
    assert missing_detail.skipped_reason == "video_missing"

    video = tmp_path / "videos" / "broken.mp4"
    video.parent.mkdir(parents=True, exist_ok=True)
    video.write_bytes(b"broken")
    broken_reader = VideoSignalFreeReader(
        tmp_path,
        {"observation.images.front": "videos/broken.mp4"},
    )
    monkeypatch.setattr(
        filter_module,
        "sample_video_frames",
        lambda *_args, **_kwargs: [],
    )
    broken_service = DatasetFilterService(broken_reader, FilterConfig())
    broken_summary = broken_service.summary()
    broken_stage = broken_summary.episodes[0].stage_status["visual_quality"]
    assert broken_stage.status == "review"
    assert broken_stage.count == 1
    broken_detail = broken_service.detail("visual_quality", 0)
    assert broken_detail.status == "review"
    assert any(row["issue"] == "decode_failed" for row in broken_detail.table_rows)


def test_signal_free_deterministic_signal_checks_are_unavailable_without_errors() -> None:
    from robot_data_studio.quality.field_rules import FieldRuleProfile

    from tests.quality.test_check_integration import integration_profile

    document = integration_profile().model_dump()
    document["metadata"] = [
        {"path": "observation.state", "range": {"min": -1.0, "max": 1.0}}
    ]
    profile = FieldRuleProfile.model_validate(document)
    service = DatasetFilterService(
        SignalFreeReader(),
        FilterConfig(field_rules=profile),
    )

    summary = service.summary()

    checks = {check.check_id: check for check in summary.checks}
    for check_id in ("signal_integrity", "field_metadata"):
        check = checks[check_id]
        assert check.status in {"unavailable", "indeterminate"}
        assert check.reason
        assert check.evaluated == 0
        assert check.total > 0
        assert "could not run" not in check.reason
        assert check.event_ids == []
        assert check.limitations


def test_signal_free_scoring_and_cleaning_keep_limitations_without_fabricating_data(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import numpy as np
    from robot_data_studio.quality import filter_service as filter_module
    from robot_data_studio.quality.execution import aggregate_execution_score
    from robot_data_studio.quality.models import CleaningConfig
    from robot_data_studio.quality.scorer import EpisodeQualityScorer

    video = tmp_path / "videos" / "front.mp4"
    video.parent.mkdir(parents=True)
    video.write_bytes(b"video")
    reader = VideoSignalFreeReader(
        tmp_path,
        {"observation.images.front": "videos/front.mp4"},
    )
    pattern = (np.indices((120, 160)).sum(axis=0) % 2 * 255).astype(np.uint8)
    frame = np.repeat(pattern[:, :, None], 3, axis=2)
    monkeypatch.setattr(
        filter_module,
        "sample_video_frames",
        lambda *_args, **_kwargs: [frame.copy()],
    )
    config = CleaningConfig()
    filter_summary = DatasetFilterService(
        reader,
        FilterConfig(enabled_filter_stages=config.enabled_filter_stages),
    ).summary()

    result = EpisodeQualityScorer().score_dataset(
        reader,
        config,
        filter_summary=filter_summary,
    )[0]

    assert set(result.per_attribute_scores) == {"visual_quality"}
    assert result.per_attribute_scores["visual_quality"] == pytest.approx(1.0)
    assert result.execution_factors is not None
    factors = result.execution_factors
    assert factors.cleanliness.value is not None
    assert factors.cleanliness.limitation
    assert "no_state_action_signals" in factors.cleanliness.limitation
    assert factors.steadiness.value is None
    assert factors.steadiness.limitation
    assert "no_state_action_signals" in factors.steadiness.limitation
    assert factors.efficiency.limitation
    assert "observation.state is unavailable" in factors.efficiency.limitation
    assert result.data_quality_score == pytest.approx(
        aggregate_execution_score(factors, config.execution_weights)
    )
    assert result.score == result.data_quality_score
    assert result.status == "passed"
    assert result.findings == []
    assert not any(
        finding.code in {"kinematic_consistency_unconfigured", "orientation_alignment_unconfigured"}
        for finding in result.findings
    )
    assert not any(
        "is not configured" in finding.message for finding in result.findings
    )


def test_signal_free_report_signals_use_durations_without_invented_series() -> None:
    from robot_data_studio.reports import build_report_signals

    reader = SignalFreeReader()

    signals = build_report_signals(reader, 0)

    assert signals.gripper_series == []
    assert signals.gripper_unavailable_reason == "no_named_gripper_dimensions"
    assert [row.episode_index for row in signals.episode_durations] == [0]
    assert signals.mean_episode_duration_seconds == 1.0
