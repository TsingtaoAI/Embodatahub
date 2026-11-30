from __future__ import annotations

import math

from pydantic import BaseModel, Field

from robot_data_studio.formats.models import DatasetAdapter
from robot_data_studio.lerobot.features import feature_dim_names


class SignalPoint(BaseModel):
    timestamp: float
    value: float


class GripperSeries(BaseModel):
    label: str
    dimension_index: int
    points: list[SignalPoint] = Field(default_factory=list)


class EpisodeDurationRow(BaseModel):
    episode_index: int
    duration_seconds: float


class ReportSignals(BaseModel):
    episode_index: int
    gripper_series: list[GripperSeries] = Field(default_factory=list)
    episode_durations: list[EpisodeDurationRow] = Field(default_factory=list)
    mean_episode_duration_seconds: float
    gripper_unavailable_reason: str | None = None


def build_report_signals(
    adapter: DatasetAdapter,
    episode_index: int,
) -> ReportSignals:
    adapter.episode(episode_index)
    episodes = sorted(adapter.list_episodes(), key=lambda episode: episode.episode_index)
    duration_rows = [
        EpisodeDurationRow(
            episode_index=episode.episode_index,
            duration_seconds=episode.duration_seconds,
        )
        for episode in episodes
    ]
    mean_duration = (
        sum(row.duration_seconds for row in duration_rows) / len(duration_rows)
        if duration_rows
        else 0.0
    )
    dimensions = _find_named_dimensions(
        adapter.metadata().features,
        feature_key="action",
        token="gripper",
    )
    if not dimensions:
        return ReportSignals(
            episode_index=episode_index,
            episode_durations=duration_rows,
            mean_episode_duration_seconds=mean_duration,
            gripper_unavailable_reason="no_named_gripper_dimensions",
        )

    frames = adapter.read_episode_frames(episode_index)
    series = [
        GripperSeries(
            label=label,
            dimension_index=dimension_index,
            points=[
                SignalPoint(
                    timestamp=float(frame.timestamp),
                    value=float(frame.action[dimension_index]),
                )
                for frame in frames
                if len(frame.action) > dimension_index
                and math.isfinite(float(frame.timestamp))
                and math.isfinite(float(frame.action[dimension_index]))
            ],
        )
        for dimension_index, label in dimensions
    ]
    if not any(item.points for item in series):
        return ReportSignals(
            episode_index=episode_index,
            episode_durations=duration_rows,
            mean_episode_duration_seconds=mean_duration,
            gripper_unavailable_reason="no_gripper_samples",
        )
    return ReportSignals(
        episode_index=episode_index,
        gripper_series=series,
        episode_durations=duration_rows,
        mean_episode_duration_seconds=mean_duration,
    )


def _find_named_dimensions(
    features: dict[str, dict],
    feature_key: str,
    token: str,
) -> list[tuple[int, str]]:
    """(向量下标, 名字)。下标必须是**全量维度位置**, 调用方拿它去索引 action。

    按分组分别 enumerate 会把每组的下标都从 0 数起(右臂串到左臂上),
    所以这里统一走 feature_dim_names 的全量顺序。名字取不到就返回空,
    调用方据此给 gripper_unavailable_reason。
    """
    normalized_token = token.lower()
    return [
        (index, name)
        for index, name in enumerate(feature_dim_names(features, feature_key))
        if normalized_token in name.lower()
    ]
