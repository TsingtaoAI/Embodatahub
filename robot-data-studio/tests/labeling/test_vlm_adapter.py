from __future__ import annotations

import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from robot_data_studio.labeling.generator import StageAnchor, TrajectoryFrame
from robot_data_studio.labeling.instructions import InstructionDeclaration
from robot_data_studio.projects.labeling_vlm import LabelTimelineVlmAdapter
from robot_data_studio.quality.models import VlmSettings
from robot_data_studio.quality.vlm import SampledVideoFrame, VlmTaskSuccessEvaluator


def _anchors() -> tuple[StageAnchor, ...]:
    return (
        StageAnchor("approach", 0, 2, 0.0, 0.2, True, "deterministic anchor"),
        StageAnchor("grasp", 2, 4, 0.2, 0.4, True, "deterministic anchor"),
    )


def _frames() -> tuple[TrajectoryFrame, ...]:
    return tuple(
        TrajectoryFrame(index, index * 0.1, (float(index), 0.0, 0.0)) for index in range(6)
    )


def _declarations() -> tuple[InstructionDeclaration, ...]:
    return (InstructionDeclaration("task-0", "pick the cup"),)


def test_unconfigured_provider_reports_unavailable_without_producer() -> None:
    adapter = LabelTimelineVlmAdapter(
        object(), 0, VlmSettings(enabled=False), _anchors(), _frames(), _declarations()
    )

    result = adapter.analyze()

    assert result.available is False
    assert result.producer is None
    assert "not enabled" in (result.reason or "")


def test_configured_provider_produces_only_evidence_backed_semantics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = VlmSettings(
        enabled=True,
        provider="OpenAI",
        model="test-model",
        model_version="v1",
        api_key="key",
    )
    response = {
        "stage_names": [
            {"start_frame": 0, "end_frame": 2, "name": "reach", "confidence": 0.9},
            {"start_frame": 1, "end_frame": 5, "name": "invented", "confidence": 0.9},
        ],
        "instruction_verdicts": [
            {
                "reference": "task-0",
                "verdict": "match",
                "confidence": 0.85,
                "reason": "cup was grasped",
                "start_frame": 0,
                "end_frame": 2,
            }
        ],
        "mistakes": [
            {
                "type": "slip",
                "start_frame": 1,
                "end_frame": 2,
                "confidence": 0.8,
                "reason": "cup slipped",
                "recovery_start_frame": 2,
                "recovery_end_frame": 3,
            }
        ],
        "execution_score": {"value": 0.8, "reason": "task completed"},
    }
    monkeypatch.setattr(
        LabelTimelineVlmAdapter,
        "_call_provider",
        lambda self: json.dumps(response),
    )
    adapter = LabelTimelineVlmAdapter(
        object(), 0, settings, _anchors(), _frames(), _declarations()
    )

    result = adapter.analyze()

    assert result.available is True
    assert result.producer is not None
    assert result.producer.model == "test-model"
    assert result.producer.model_version == "v1"
    assert [proposal.name for proposal in result.stage_names] == ["reach"]
    assert result.verdicts["task-0"].verdict == "match"
    assert result.verdicts["task-0"].confidence == 0.85
    assert result.mistakes[0].type == "slip"
    assert result.mistakes[0].recovery is not None
    assert result.score == (0.8, "task completed")


def test_requested_dense_scopes_are_required_in_vlm_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = VlmSettings(
        enabled=True,
        provider="OpenAI",
        model="test-model",
        model_version="v1",
        api_key="key",
    )
    monkeypatch.setattr(
        LabelTimelineVlmAdapter,
        "_call_provider",
        lambda self: json.dumps({"object_states": [], "target_frames": []}),
    )
    adapter = LabelTimelineVlmAdapter(
        object(),
        0,
        settings,
        _anchors(),
        _frames(),
        _declarations(),
        ("object_states", "target_frames"),
    )

    result = adapter.analyze()
    prompt = json.loads(adapter._prompt())

    assert result.available is True
    assert result.object_states == ()
    assert result.target_frames == ()
    assert "object_states" in prompt["schema"]
    assert "target_frames" in prompt["schema"]


def test_missing_requested_dense_scope_makes_vlm_result_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = VlmSettings(
        enabled=True,
        provider="OpenAI",
        model="test-model",
        model_version="v1",
        api_key="key",
    )
    monkeypatch.setattr(
        LabelTimelineVlmAdapter,
        "_call_provider",
        lambda self: json.dumps({"object_states": []}),
    )
    adapter = LabelTimelineVlmAdapter(
        object(), 0, settings, _anchors(), _frames(), _declarations(), ("target_frames",)
    )

    result = adapter.analyze()

    assert result.available is False
    assert "target_frames" in (result.reason or "")


def test_model_indeterminate_verdict_is_not_treated_as_produced(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = VlmSettings(
        enabled=True,
        provider="OpenAI",
        model="test-model",
        model_version="v1",
        api_key="key",
    )
    response = {
        "instruction_verdicts": [
            {"reference": "task-0", "verdict": "indeterminate", "confidence": 0.9}
        ]
    }
    monkeypatch.setattr(
        LabelTimelineVlmAdapter,
        "_call_provider",
        lambda self: json.dumps(response),
    )
    adapter = LabelTimelineVlmAdapter(
        object(), 0, settings, _anchors(), _frames(), _declarations()
    )

    result = adapter.analyze()

    verdict = result.verdicts["task-0"]
    assert verdict.available is False
    assert verdict.verdict == "indeterminate"
    assert verdict.confidence is None


def _video_reader(tmp_path: Path):
    (tmp_path / "episode.mp4").write_bytes(b"video")
    return SimpleNamespace(
        root=tmp_path,
        episode=lambda _index: SimpleNamespace(
            video_files={"observation.image": "episode.mp4"},
            duration_seconds=1.0,
        ),
    )


def test_gemini_adapter_extracts_usage_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class FakeUsage:
        promptTokenCount = 222
        candidatesTokenCount = 44

    class FakeResponse:
        text = "{}"
        usage_metadata = FakeUsage()

    class FakeModel:
        def generate_content(self, contents, generation_config=None):
            return FakeResponse()

    class FakeGenai:
        @staticmethod
        def configure(api_key: str) -> None:
            assert api_key == "gemini-key"

        @staticmethod
        def GenerativeModel(model: str) -> FakeModel:
            return FakeModel()

    google_module = ModuleType("google")
    google_module.generativeai = FakeGenai  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "google", google_module)
    monkeypatch.setitem(sys.modules, "google.generativeai", FakeGenai)
    settings = VlmSettings(
        enabled=True,
        provider="Gemini",
        model="gemini-test",
        model_version="v1",
        api_key="gemini-key",
    )
    adapter = LabelTimelineVlmAdapter(
        _video_reader(tmp_path), 0, settings, _anchors(), _frames(), _declarations()
    )

    result = adapter.analyze()

    assert result.available is True
    assert result.token_usage == {"input_tokens": 222, "output_tokens": 44}
    assert result.image_count == 1


def test_openai_adapter_rejects_malformed_usage_and_records_actual_image_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured_payload: dict = {}

    def fake_sample_frames(self, video_path, duration_seconds, sample_frames, sample_times=None):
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
                    "choices": [{"message": {"content": "{}"}}],
                    "usage": {"prompt_tokens": "99", "completion_tokens": 11},
                }
            ).encode("utf-8")

    def fake_urlopen(request, timeout):
        captured_payload.update(json.loads(request.data))
        return FakeResponse()

    monkeypatch.setattr(VlmTaskSuccessEvaluator, "_sample_video_frames", fake_sample_frames)
    monkeypatch.setattr("robot_data_studio.projects.labeling_vlm.urlrequest.urlopen", fake_urlopen)
    settings = VlmSettings(
        enabled=True,
        provider="OpenAI",
        model="test-model",
        model_version="v1",
        api_key="key",
        sample_frames=2,
    )
    adapter = LabelTimelineVlmAdapter(
        _video_reader(tmp_path), 0, settings, _anchors(), _frames(), _declarations()
    )

    result = adapter.analyze()

    assert result.available is True
    assert result.token_usage is None
    assert result.image_count == 2
    content = captured_payload["messages"][1]["content"]
    assert sum(1 for item in content if item["type"] == "image_url") == 2
