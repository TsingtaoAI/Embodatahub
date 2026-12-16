"""Token usage extraction and per-episode cost accounting.

All cost numbers are derived server-side. When a provider reports valid token usage,
the entry is ``measured``; otherwise a deterministic estimate from the stored request
shape is recorded and explicitly marked ``estimated``.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping

from robot_data_studio.lerobot.models import EpisodeSummary

from .models import CostEntry, CostSettings, VlmSettings

# Deterministic estimation constants, aligned with a high-detail image request
# and a typical structured JSON response. They are documented in USER_GUIDE.
ESTIMATED_TOKENS_PER_IMAGE = 765
ESTIMATED_OUTPUT_TOKENS = 256
CHARS_PER_TOKEN = 4

_INPUT_TOKEN_KEYS = (
    "prompt_tokens",
    "input_tokens",
    "prompt_token_count",
    "promptTokenCount",
)
_OUTPUT_TOKEN_KEYS = (
    "completion_tokens",
    "output_tokens",
    "candidates_token_count",
    "candidatesTokenCount",
)


def _nonnegative_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _first_token_count(source: Mapping[str, object], keys: tuple[str, ...]) -> int | None:
    for key in keys:
        if key not in source:
            continue
        count = _nonnegative_int(source[key])
        if count is not None:
            return count
    return None


def normalize_token_usage(value: object) -> dict[str, int] | None:
    """Validate a token-usage mapping without trusting provider field types."""
    if not isinstance(value, Mapping):
        return None
    input_tokens = _first_token_count(value, _INPUT_TOKEN_KEYS)
    output_tokens = _first_token_count(value, _OUTPUT_TOKEN_KEYS)
    if input_tokens is None or output_tokens is None:
        return None
    return {"input_tokens": input_tokens, "output_tokens": output_tokens}


def extract_token_usage(raw_response: object) -> dict[str, int] | None:
    """Read OpenAI- or Gemini-compatible usage from a retained provider response.

    Malformed, missing, negative, boolean or string counts are rejected instead of
    being coerced. Callers must treat ``None`` as "not measured" and fall back to an
    explicit estimate only when a billable call actually succeeded.
    """
    if not isinstance(raw_response, Mapping):
        return None
    sources: list[Mapping[str, object]] = [raw_response]
    for key in ("usage", "usage_metadata"):
        nested = raw_response.get(key)
        if isinstance(nested, Mapping):
            sources.append(nested)
    for source in sources:
        usage = normalize_token_usage(source)
        if usage is not None:
            return usage
    return None


def _safe_attr(value: object, name: str) -> object | None:
    try:
        return getattr(value, name)
    except (AttributeError, TypeError, ValueError):
        return None


def normalize_provider_response(response: object) -> dict[str, object]:
    """Turn a provider response object into a mapping usable by ``extract_token_usage``."""
    if isinstance(response, Mapping):
        return dict(response)
    raw: dict[str, object] = {}
    text = _safe_attr(response, "text")
    if text is not None:
        raw["text"] = text

    usage_metadata: object | None = None
    for name in ("usage_metadata", "usageMetadata"):
        usage_metadata = _safe_attr(response, name)
        if usage_metadata is not None:
            break
    if usage_metadata is None:
        return raw

    if isinstance(usage_metadata, Mapping):
        raw["usage_metadata"] = dict(usage_metadata)
        return raw

    def first_attr(names: tuple[str, ...]) -> object | None:
        for name in names:
            value = _safe_attr(usage_metadata, name)
            if value is not None:
                return value
        return None

    raw["usage_metadata"] = {
        "prompt_tokens": first_attr(
            ("prompt_tokens", "prompt_token_count", "promptTokenCount")
        ),
        "completion_tokens": first_attr(
            (
                "completion_tokens",
                "output_tokens",
                "candidates_token_count",
                "candidatesTokenCount",
            )
        ),
    }
    return raw


def estimate_token_usage(
    *, prompt: str, image_count: int, settings: CostSettings
) -> dict[str, int]:
    """Deterministically estimate usage from the planned request inputs."""
    del settings  # estimation is provider-agnostic today
    prompt_text = prompt if isinstance(prompt, str) else ""
    images = _nonnegative_int(image_count) or 0
    input_tokens = len(prompt_text) // CHARS_PER_TOKEN + images * ESTIMATED_TOKENS_PER_IMAGE
    return {"input_tokens": input_tokens, "output_tokens": ESTIMATED_OUTPUT_TOKENS}


def _finite_nonnegative_float(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    number = float(value)
    if not math.isfinite(number) or number < 0:
        return 0.0
    return number


def compute_cost(usage: Mapping[str, object], settings: CostSettings) -> float:
    """Compute a cost from validated token counts and configured unit prices."""
    valid_usage = normalize_token_usage(usage) or {"input_tokens": 0, "output_tokens": 0}
    input_cost = (
        valid_usage["input_tokens"] * _finite_nonnegative_float(settings.input_price_per_million)
        / 1_000_000
    )
    output_cost = (
        valid_usage["output_tokens"] * _finite_nonnegative_float(settings.output_price_per_million)
        / 1_000_000
    )
    return round(input_cost + output_cost, 8)


def build_cost_entry(
    *,
    episode_index: int,
    image_count: int,
    duration_seconds: float,
    usage: Mapping[str, object] | None,
    settings: CostSettings,
    prompt: str,
) -> CostEntry:
    """Build a cost entry from validated usage, falling back to an estimate."""
    validated = extract_token_usage(usage) if usage is not None else None
    if validated is None:
        validated = estimate_token_usage(prompt=prompt, image_count=image_count, settings=settings)
        source = "estimated"
    else:
        source = "measured"
    duration = (
        float(duration_seconds)
        if isinstance(duration_seconds, (int, float))
        and not isinstance(duration_seconds, bool)
        and math.isfinite(float(duration_seconds))
        and duration_seconds >= 0
        else 0.0
    )
    return CostEntry(
        episode_index=episode_index,
        image_count=_nonnegative_int(image_count) or 0,
        duration_seconds=duration,
        input_tokens=validated["input_tokens"],
        output_tokens=validated["output_tokens"],
        input_price_per_million=settings.input_price_per_million,
        output_price_per_million=settings.output_price_per_million,
        cost=compute_cost(validated, settings),
        cost_source=source,
    )


def planned_image_count(settings: VlmSettings, camera_count: int = 1) -> int:
    """Images planned per episode: sampled main frames + one frame per extra camera."""
    cameras = _nonnegative_int(camera_count) or 0
    return (_nonnegative_int(settings.sample_frames) or 0) + max(0, cameras - 1)


def estimate_batch_cost(
    *, episodes: Iterable[EpisodeSummary], settings: CostSettings, vlm: VlmSettings
) -> tuple[float, list[CostEntry]]:
    """Preflight estimate for a batch, before any model call is made."""
    prompt = vlm.prompt
    entries: list[CostEntry] = []
    for episode in episodes:
        image_count = planned_image_count(vlm, len(episode.video_files))
        entry = build_cost_entry(
            episode_index=episode.episode_index,
            image_count=image_count,
            duration_seconds=episode.duration_seconds,
            usage=None,
            settings=settings,
            prompt=prompt,
        )
        entries.append(entry)
    return round(sum(entry.cost for entry in entries), 8), entries
