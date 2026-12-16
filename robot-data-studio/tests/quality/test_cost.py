from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError
from robot_data_studio.lerobot.models import EpisodeSummary
from robot_data_studio.quality.cost import (
    build_cost_entry,
    estimate_batch_cost,
    estimate_token_usage,
    extract_token_usage,
    planned_image_count,
)
from robot_data_studio.quality.models import (
    CleaningConfig,
    CleaningSummary,
    CostSettings,
    EpisodeQualityResult,
    VlmSettings,
    utc_now,
)
from robot_data_studio.quality.store import CostSettingsStore


def _settings() -> CostSettings:
    return CostSettings(
        input_price_per_million=1.0,
        output_price_per_million=2.0,
        budget=100.0,
    )


def test_legacy_records_decode_with_unrecorded_cost() -> None:
    result = EpisodeQualityResult.model_validate(
        {
            "episode_index": 0,
            "score": 0.5,
            "status": "review",
            "source": "auto",
            "per_attribute_scores": {},
            "findings": [],
            "updated_at": "2026-01-01T00:00:00Z",
        }
    )
    assert result.cost is None


def test_cost_settings_validation_rejects_negative_and_zero_budget() -> None:
    with pytest.raises(ValidationError):
        CostSettings(input_price_per_million=-1)
    with pytest.raises(ValidationError):
        CostSettings(budget=0)
    assert CostSettings().budget is None


@pytest.mark.parametrize("field_name", ["input_price_per_million", "output_price_per_million"])
@pytest.mark.parametrize("value", [float("inf"), float("-inf"), float("nan")])
def test_cost_settings_reject_non_finite_prices(field_name: str, value: float) -> None:
    with pytest.raises(ValidationError):
        CostSettings(**{field_name: value})


@pytest.mark.parametrize("value", [float("inf"), float("-inf"), float("nan")])
def test_cost_settings_reject_non_finite_budget(value: float) -> None:
    with pytest.raises(ValidationError):
        CostSettings(budget=value)


def test_cost_settings_store_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "cost.json"
    store = CostSettingsStore(path)
    assert store.load() == CostSettings()
    store.save(_settings())
    assert store.load() == _settings()
    assert "api_key" not in path.read_text()


def test_extract_token_usage_from_openai_usage() -> None:
    assert extract_token_usage(
        {"usage": {"prompt_tokens": 100, "completion_tokens": 20}}
    ) == {"input_tokens": 100, "output_tokens": 20}
    assert extract_token_usage({"usage": {"input_tokens": 5, "output_tokens": 3}}) == {
        "input_tokens": 5,
        "output_tokens": 3,
    }
    assert extract_token_usage({"choices": []}) is None
    assert extract_token_usage(None) is None
    assert extract_token_usage({"usage": {"prompt_tokens": "x", "completion_tokens": 2}}) is None


def test_extract_token_usage_from_gemini_usage_metadata() -> None:
    assert extract_token_usage(
        {
            "usage_metadata": {
                "promptTokenCount": 128,
                "candidatesTokenCount": 32,
            }
        }
    ) == {"input_tokens": 128, "output_tokens": 32}
    assert extract_token_usage(
        {
            "usage_metadata": {
                "prompt_token_count": 64,
                "candidates_token_count": 16,
            }
        }
    ) == {"input_tokens": 64, "output_tokens": 16}


def test_measured_cost_uses_reported_usage_and_prices() -> None:
    entry = build_cost_entry(
        episode_index=3,
        image_count=6,
        duration_seconds=4.0,
        usage={"input_tokens": 1_000_000, "output_tokens": 500_000},
        settings=_settings(),
        prompt="judge",
    )
    assert entry.cost_source == "measured"
    assert entry.image_count == 6
    assert entry.cost == pytest.approx(1.0 * 1 + 0.5 * 2)
    assert entry.input_price_per_million == 1.0


@pytest.mark.parametrize(
    "usage",
    [
        {"prompt_tokens": "100", "completion_tokens": "20"},
        {"input_tokens": -1, "output_tokens": 20},
        {"input_tokens": True, "output_tokens": 20},
        {"input_tokens": 10},
        "not-a-mapping",
    ],
)
def test_malformed_usage_falls_back_to_estimated_without_crashing(usage: object) -> None:
    entry = build_cost_entry(
        episode_index=0,
        image_count=4,
        duration_seconds=1.0,
        usage=usage,
        settings=_settings(),
        prompt="judge",
    )
    assert entry.cost_source == "estimated"
    assert entry.input_tokens == estimate_token_usage(
        prompt="judge", image_count=4, settings=_settings()
    )["input_tokens"]


def test_estimated_cost_is_deterministic_and_marked() -> None:
    entry = build_cost_entry(
        episode_index=0,
        image_count=4,
        duration_seconds=2.0,
        usage=None,
        settings=_settings(),
        prompt="judge the task",
    )
    assert entry.cost_source == "estimated"
    assert entry.input_tokens == estimate_token_usage(
        prompt="judge the task", image_count=4, settings=_settings()
    )["input_tokens"]
    assert entry.output_tokens > 0
    assert entry.cost > 0


def test_image_count_reflects_actual_submitted_frames() -> None:
    vlm = VlmSettings(sample_frames=4)
    assert planned_image_count(vlm, camera_count=1) == 4
    assert planned_image_count(vlm, camera_count=3) == 6


def test_preflight_estimate_summarizes_episodes() -> None:
    episodes = [
        EpisodeSummary(
            episode_index=index,
            length=10,
            duration_seconds=1.0,
            tasks=[],
            data_file="data.parquet",
            video_files={"observation.image": "v.mp4"},
            video_start_seconds={},
            video_end_seconds={},
        )
        for index in range(2)
    ]
    total, entries = estimate_batch_cost(
        episodes=episodes, settings=_settings(), vlm=VlmSettings(sample_frames=2)
    )
    assert len(entries) == 2
    assert total == pytest.approx(sum(entry.cost for entry in entries))
    assert all(entry.cost_source == "estimated" for entry in entries)


def test_estimate_error_below_twenty_percent_on_independent_usage_sample() -> None:
    """Fixture numbers recorded from a provider response, not generated by the estimator."""
    settings = _settings()
    prompt = "judge the task from these frames"
    image_count = 4
    provider_usage = {"input_tokens": 3120, "output_tokens": 260}
    estimate = build_cost_entry(
        episode_index=0,
        image_count=image_count,
        duration_seconds=2.0,
        usage=None,
        settings=settings,
        prompt=prompt,
    )
    measured = build_cost_entry(
        episode_index=0,
        image_count=image_count,
        duration_seconds=2.0,
        usage=provider_usage,
        settings=settings,
        prompt=prompt,
    )
    assert measured.cost_source == "measured"
    assert abs(estimate.cost - measured.cost) / measured.cost < 0.2


def test_summary_cost_is_derived_without_rewriting_entries() -> None:
    result = EpisodeQualityResult(
        episode_index=0,
        score=0.5,
        status="review",
        source="auto",
        per_attribute_scores={},
        findings=[],
        updated_at=utc_now(),
        cost=build_cost_entry(
            episode_index=0,
            image_count=2,
            duration_seconds=1.0,
            usage={"input_tokens": 100, "output_tokens": 10},
            settings=_settings(),
            prompt="x",
        ),
    )
    original_cost = result.cost.model_dump()
    summary = CleaningSummary(
        total=1,
        passed_count=0,
        review_count=1,
        excluded_count=0,
        unscored_count=0,
        results=[result],
        config=CleaningConfig(),
        scorer_version="v1",
        total_cost=result.cost.cost,
    )
    assert summary.total_cost == result.cost.cost
    assert summary.cost_count == 1
    assert result.cost.model_dump() == original_cost
