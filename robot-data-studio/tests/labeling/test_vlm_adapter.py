from __future__ import annotations

import json

import pytest
from robot_data_studio.labeling.generator import StageAnchor, TrajectoryFrame
from robot_data_studio.labeling.instructions import InstructionDeclaration
from robot_data_studio.projects.labeling_vlm import LabelTimelineVlmAdapter
from robot_data_studio.quality.models import VlmSettings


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
