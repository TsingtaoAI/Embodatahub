from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from robot_data_studio.lerobot.models import DatasetMetadata, EpisodeFrame, EpisodeSummary
from robot_data_studio.quality.field_rules import FieldRuleProfile
from robot_data_studio.quality.models import (
    CleaningConfig,
    EpisodeQualityResult,
    VlmEvaluation,
    VlmSettings,
)
from robot_data_studio.quality.scorer import EpisodeQualityScorer
from robot_data_studio.quality.vlm import VlmEvaluationError, VlmTaskSuccessEvaluator


class FakeReader:
    root = Path("/tmp/fake-dataset")

    def metadata(self) -> DatasetMetadata:
        return DatasetMetadata(
            path=str(self.root),
            format="lerobot",
            version="v3.0",
            robot_type="test",
            total_episodes=1,
            total_frames=3,
            fps=10,
            video_keys=["observation.image"],
            scalar_keys=["observation.state", "action"],
            features={},
        )

    def list_episodes(self, limit: int | None = None) -> list[EpisodeSummary]:
        return [self.episode(0)]

    def episode(self, episode_index: int) -> EpisodeSummary:
        return EpisodeSummary(
            episode_index=episode_index,
            length=3,
            duration_seconds=0.3,
            tasks=["push the block to the target"],
            data_file="data.parquet",
            video_files={"observation.image": "videos/episode.mp4"},
            video_start_seconds={"observation.image": 0.0},
            video_end_seconds={"observation.image": 0.3},
        )

    def read_episode_frames(self, episode_index: int) -> list[EpisodeFrame]:
        return [
            EpisodeFrame(frame_index=0, timestamp=0.0, observation_state=[0.0, 0.0], action=[0.0, 0.0]),
            EpisodeFrame(frame_index=1, timestamp=0.1, observation_state=[1.0, 0.0], action=[1.0, 0.0]),
            EpisodeFrame(frame_index=2, timestamp=0.2, observation_state=[2.0, 0.0], action=[2.0, 0.0]),
        ]


class FakeVlmEvaluator:
    def evaluate(self, reader, episode_index: int, settings: VlmSettings) -> VlmEvaluation:
        assert settings.prompt == "Judge task: {task}"
        assert episode_index == 0
        return VlmEvaluation(success=False, score=0.2, reason="The block never reached the target.")


class InefficientPathReader(FakeReader):
    def read_episode_frames(self, episode_index: int) -> list[EpisodeFrame]:
        return [
            EpisodeFrame(frame_index=0, timestamp=0.0, observation_state=[0.0, 0.0], action=[0.0, 0.0]),
            EpisodeFrame(frame_index=1, timestamp=0.1, observation_state=[1.0, 0.0], action=[1.0, 0.0]),
            EpisodeFrame(frame_index=2, timestamp=0.2, observation_state=[0.0, 0.0], action=[0.0, 0.0]),
        ]


def test_legacy_quality_result_uses_score_as_data_quality_score() -> None:
    result = EpisodeQualityResult.model_validate(
        {
            "episode_index": 7,
            "score": 0.72,
            "status": "review",
            "source": "auto",
            "per_attribute_scores": {"sudden_change": 0.72},
            "findings": [],
            "updated_at": "2026-06-27T00:00:00Z",
        }
    )

    assert result.data_quality_score == 0.72
    assert result.task_success_score is None


def test_unconfigured_kinematic_consistency_finding_is_not_reported_as_low_score() -> None:
    scorer = EpisodeQualityScorer()

    result = scorer.score_episode(InefficientPathReader(), 0, 0.3, 0.3, CleaningConfig())

    assert "kinematic_consistency" not in result.per_attribute_scores
    assert "orientation_alignment" not in result.per_attribute_scores
    messages = [finding.message for finding in result.findings]
    assert "Kinematic consistency score is low." not in messages
    assert "Kinematic Consistency score is low (0.00)." not in messages
    assert any(
        finding.code == "kinematic_consistency_unconfigured"
        and "Kinematic consistency is not configured" in finding.message
        for finding in result.findings
    )


def test_vlm_task_success_is_kept_separate_from_data_quality_dimensions() -> None:
    scorer = EpisodeQualityScorer(vlm_evaluator=FakeVlmEvaluator())
    config = CleaningConfig(vlm=VlmSettings(enabled=True, prompt="Judge task: {task}"))

    result = scorer.score_episode(FakeReader(), 0, 0.3, 0.3, config)

    assert "task_success" not in result.per_attribute_scores
    assert result.task_success_score == 0.2
    assert any(finding.code == "vlm_failed" for finding in result.findings)
    assert any("never reached" in finding.message for finding in result.findings)


def test_vlm_task_failure_is_separate_and_prevents_auto_pass() -> None:
    scorer = EpisodeQualityScorer(vlm_evaluator=FakeVlmEvaluator())
    config = CleaningConfig(
        pass_threshold=0.8,
        review_threshold=0.6,
        vlm=VlmSettings(enabled=True, prompt="Judge task: {task}"),
        quality_weights={"task_success": 3.0},
    )

    result = scorer.score_episode(FakeReader(), 0, 0.3, 0.3, config)

    assert result.data_quality_score == pytest.approx(1.0)
    assert result.task_success_score == pytest.approx(0.2)
    assert result.score == pytest.approx(0.76)
    assert result.status == "review"
    assert any(finding.code == "vlm_failed" for finding in result.findings)


def test_openai_compatible_requests_include_mimo_api_key_header(monkeypatch) -> None:
    captured_headers = {}

    def fake_sample_frames(self, video_path, duration_seconds, sample_frames, sample_times=None):
        return [b"jpeg bytes"]

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def read(self):
            return (
                b'{"choices":[{"message":{"content":'
                b'"{\\"success\\":true,\\"score\\":1,\\"reason\\":\\"ok\\"}"}}]}'
            )

    def fake_urlopen(request, timeout):
        captured_headers.update(dict(request.header_items()))
        return FakeResponse()

    monkeypatch.setattr(VlmTaskSuccessEvaluator, "_sample_video_frames", fake_sample_frames)
    monkeypatch.setattr("robot_data_studio.quality.vlm.urlrequest.urlopen", fake_urlopen)

    result = VlmTaskSuccessEvaluator()._evaluate_openai_compatible(
        Path("episode.mp4"),
        "make coffee",
        1.0,
        VlmSettings(api_key="tp-secret", model="mimo-v2.5"),
    )

    assert result.success is True
    assert captured_headers["Authorization"] == "Bearer tp-secret"
    assert captured_headers["Api-key"] == "tp-secret"


def test_ffmpeg_path_falls_back_to_imageio_ffmpeg(monkeypatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: None)

    class FakeImageioFfmpeg:
        @staticmethod
        def get_ffmpeg_exe():
            return "/tmp/imageio-ffmpeg"

    monkeypatch.setattr(
        "robot_data_studio.quality.vlm._import_imageio_ffmpeg",
        lambda: FakeImageioFfmpeg,
    )

    assert VlmTaskSuccessEvaluator()._ffmpeg_path() == "/tmp/imageio-ffmpeg"


def test_evaluator_prefers_high_camera_and_passes_trajectory_frames(tmp_path, monkeypatch) -> None:
    (tmp_path / "videos").mkdir()
    (tmp_path / "videos" / "left.mp4").write_bytes(b"left")
    (tmp_path / "videos" / "high.mp4").write_bytes(b"high")
    (tmp_path / "videos" / "low.mp4").write_bytes(b"low")
    captured = {}

    class MultiCameraReader(FakeReader):
        root = tmp_path

        def episode(self, episode_index: int) -> EpisodeSummary:
            episode = super().episode(episode_index)
            return episode.model_copy(
                update={
                    "video_files": {
                        "observation.images.cam_left_wrist": "videos/left.mp4",
                        "observation.images.cam_high": "videos/high.mp4",
                        "observation.images.cam_low": "videos/low.mp4",
                    }
                }
            )

    def fake_evaluate_openai(
        self,
        video_path,
        task,
        duration_seconds,
        settings,
        trajectory_frames=None,
        supplemental_video_paths=None,
        field_rules=None,
    ):
        captured["video_path"] = video_path
        captured["trajectory_frames"] = trajectory_frames
        captured["supplemental_video_paths"] = supplemental_video_paths
        return VlmEvaluation(success=True, score=1.0, reason="ok")

    monkeypatch.setattr(
        VlmTaskSuccessEvaluator,
        "_evaluate_openai_compatible",
        fake_evaluate_openai,
    )

    VlmTaskSuccessEvaluator().evaluate(MultiCameraReader(), 0, VlmSettings(enabled=True))

    assert captured["video_path"] == tmp_path / "videos" / "high.mp4"
    assert captured["supplemental_video_paths"] == [
        ("observation.images.cam_low", tmp_path / "videos" / "low.mp4"),
        ("observation.images.cam_left_wrist", tmp_path / "videos" / "left.mp4"),
    ]
    assert len(captured["trajectory_frames"]) == 3


def _gripper_profile(
    *,
    path: str = "observation.state",
    indices: list[int] | None = None,
    closed_threshold: float | None = 0.5,
) -> FieldRuleProfile:
    rule: dict[str, object] = {
        "path": path,
        "semantics": "gripper",
        "indices": indices or [6, 13],
        "position_tolerance": 0.01,
        "freeze_duration_seconds": 0.5,
        "command_path": "action",
        "command_delta": 0.5,
    }
    if closed_threshold is not None:
        rule["closed_threshold"] = closed_threshold
    return FieldRuleProfile.model_validate(
        {
            "profile_id": "test-profile",
            "version": "1",
            "signals": [
                rule,
                {
                    "path": "action",
                    "indices": [0],
                    "semantics": "gripper_command",
                },
            ],
        }
    )


def _gripper_frames() -> list[EpisodeFrame]:
    frames = []
    for index in range(1100):
        state = [0.0] * 14
        state[6] = 0.1
        state[13] = 0.1
        if index >= 606:
            state[6] = 0.7
        if index >= 1035:
            state[13] = 0.6
        frames.append(
            EpisodeFrame(
                frame_index=index,
                timestamp=index / 50,
                observation_state=state,
                action=state,
            )
        )
    return frames


def test_keyframe_times_include_profile_gripper_events_and_final_frame() -> None:
    times = VlmTaskSuccessEvaluator()._keyframe_times(
        _gripper_frames(),
        sample_frames=4,
        field_rules=_gripper_profile(),
    )

    assert times == pytest.approx([0.0, 12.12, 20.7, 21.98], abs=0.02)


def test_keyframe_times_do_not_guess_gripper_indices_without_profile() -> None:
    times = VlmTaskSuccessEvaluator()._keyframe_times(
        _gripper_frames(),
        sample_frames=4,
    )

    assert 12.12 not in times
    assert 20.7 not in times
    assert times == pytest.approx([0.0, 14.653, 21.98], abs=0.02)


def test_keyframe_times_require_declared_gripper_threshold() -> None:
    times = VlmTaskSuccessEvaluator()._keyframe_times(
        _gripper_frames(),
        sample_frames=4,
        field_rules=_gripper_profile(closed_threshold=None),
    )

    assert 12.12 not in times
    assert 20.7 not in times


def test_keyframe_times_use_dictionary_declared_signal_path() -> None:
    frames = [
        SimpleNamespace(
            timestamp=index * 0.1,
            signals={"robot.grip": (0.1 if index < 3 else 0.9,)},
        )
        for index in range(6)
    ]

    times = VlmTaskSuccessEvaluator()._keyframe_times(
        frames,
        sample_frames=3,
        field_rules=_gripper_profile(path="robot.grip", indices=[0]),
    )

    assert times == pytest.approx([0.0, 0.3, 0.5])


class CapturingFieldRulesEvaluator:
    def __init__(self) -> None:
        self.field_rules = None

    def evaluate(
        self,
        reader,
        episode_index: int,
        settings: VlmSettings,
        *,
        field_rules: FieldRuleProfile | None = None,
    ) -> VlmEvaluation:
        self.field_rules = field_rules
        return VlmEvaluation(success=True, score=1.0, reason="ok")


def test_scorer_forwards_field_rules_to_vlm_evaluator() -> None:
    evaluator = CapturingFieldRulesEvaluator()
    profile = _gripper_profile()
    result = EpisodeQualityScorer(vlm_evaluator=evaluator).score_episode(
        FakeReader(),
        0,
        0.3,
        0.3,
        CleaningConfig(vlm=VlmSettings(enabled=True, provider="OpenAI")),
        field_rules=profile,
    )

    assert result.task_success_score == 1.0
    assert evaluator.field_rules is profile


class RaisingVlmEvaluator:
    def evaluate(self, reader, episode_index: int, settings: VlmSettings) -> VlmEvaluation:
        raise VlmEvaluationError("provider failed")


class UsageVlmEvaluator:
    def __init__(self, image_count: int | None = 4) -> None:
        self.image_count = image_count

    def evaluate(self, reader, episode_index: int, settings: VlmSettings) -> VlmEvaluation:
        return VlmEvaluation(
            success=True,
            score=1.0,
            reason="ok",
            token_usage={"input_tokens": 100, "output_tokens": 20},
            image_count=self.image_count,
        )


def test_failed_or_local_vlm_calls_do_not_create_cost() -> None:
    reader = FakeReader()
    openai_config = CleaningConfig(vlm=VlmSettings(enabled=True, provider="OpenAI"))
    failed = EpisodeQualityScorer(vlm_evaluator=RaisingVlmEvaluator()).score_episode(
        reader, 0, 0.3, 0.3, openai_config
    )
    assert failed.cost is None
    assert any(finding.code == "vlm_unavailable" for finding in failed.findings)

    local_config = CleaningConfig(vlm=VlmSettings(enabled=True, provider="Local"))
    local = EpisodeQualityScorer(vlm_evaluator=UsageVlmEvaluator()).score_episode(
        reader, 0, 0.3, 0.3, local_config
    )
    assert local.cost is None


def test_scorer_cost_uses_evaluator_reported_image_count() -> None:
    config = CleaningConfig(vlm=VlmSettings(enabled=True, provider="OpenAI"))
    result = EpisodeQualityScorer(vlm_evaluator=UsageVlmEvaluator(3)).score_episode(
        FakeReader(), 0, 0.3, 0.3, config
    )

    assert result.cost is not None
    assert result.cost.image_count == 3
    assert result.cost.cost_source == "measured"


def test_openai_evaluator_reports_actual_image_count_and_usage(monkeypatch) -> None:
    captured_payload: dict = {}

    def fake_sample_frames(self, video_path, duration_seconds, sample_frames, sample_times=None):
        from robot_data_studio.quality.vlm import SampledVideoFrame

        return [
            SampledVideoFrame(b"first", 0.0, "start frame"),
            SampledVideoFrame(b"second", 0.1, "final frame"),
        ]

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def read(self):
            return json.dumps(
                {
                    "choices": [
                        {
                            "message": {
                                "content": '{"success":true,"score":1,"reason":"ok"}'
                            }
                        }
                    ],
                    "usage": {"prompt_tokens": 99, "completion_tokens": 11},
                }
            ).encode("utf-8")

    def fake_urlopen(request, timeout):
        captured_payload.update(json.loads(request.data))
        return FakeResponse()

    monkeypatch.setattr(VlmTaskSuccessEvaluator, "_sample_video_frames", fake_sample_frames)
    monkeypatch.setattr("robot_data_studio.quality.vlm.urlrequest.urlopen", fake_urlopen)

    result = VlmTaskSuccessEvaluator()._evaluate_openai_compatible(
        Path("episode.mp4"),
        "push the block",
        1.0,
        VlmSettings(api_key="key", model="test-model", sample_frames=2),
    )

    content = captured_payload["messages"][1]["content"]
    assert sum(1 for item in content if item["type"] == "image_url") == 2
    assert result.image_count == 2
    assert result.token_usage == {"input_tokens": 99, "output_tokens": 11}


def test_gemini_evaluator_extracts_usage_metadata(tmp_path: Path, monkeypatch) -> None:
    class FakeUsage:
        prompt_token_count = 123
        candidates_token_count = 45

    class FakeResponse:
        text = '{"success":true,"score":0.9,"reason":"ok"}'
        usage_metadata = FakeUsage()

    class FakeModel:
        def generate_content(self, contents, generation_config=None):
            assert isinstance(contents, list)
            return FakeResponse()

    class FakeGenai:
        @staticmethod
        def configure(api_key: str) -> None:
            assert api_key == "gemini-key"

        @staticmethod
        def GenerativeModel(model: str) -> FakeModel:
            assert model == "gemini-test"
            return FakeModel()

    google_module = ModuleType("google")
    google_module.generativeai = FakeGenai  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "google", google_module)
    monkeypatch.setitem(sys.modules, "google.generativeai", FakeGenai)
    video_path = tmp_path / "episode.mp4"
    video_path.write_bytes(b"video")

    result = VlmTaskSuccessEvaluator()._evaluate_gemini(
        video_path,
        "push the block",
        VlmSettings(
            enabled=True,
            provider="Gemini",
            model="gemini-test",
            api_key="gemini-key",
        ),
    )

    assert result.token_usage == {"input_tokens": 123, "output_tokens": 45}
    assert result.image_count == 1
    assert result.success is True
