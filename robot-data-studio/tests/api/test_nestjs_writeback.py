"""结构化结果回写主站的请求体。

这条链路以前是**静默失效**的: ``save_structured_results`` 把
``dataset.projectUuid`` 写成空串, 而主站 ``SaveRdsResultsDto`` 里那个字段带
``@IsUUID()`` ⇒ 每次都是 400, 再被调用方的宽 except 吞成一行 warning。从外面看
「质检结果回写了」和「压根没写」长得一模一样, 所以这里直接盯住 payload 本身。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from robot_data_studio.lerobot.models import EpisodeSummary
from robot_data_studio.projects import nestjs_client
from robot_data_studio.quality.filter_models import FilterSummary
from robot_data_studio.quality.models import (
    CleaningConfig,
    CleaningSummary,
    EpisodeQualityResult,
)

PROJECT_UUID = "6d1a5b3c-9f2e-4a71-8c04-2b7e5f0a1d38"


def _episodes() -> list[EpisodeSummary]:
    return [
        EpisodeSummary(
            episode_index=0,
            length=74,
            duration_seconds=2.4,
            tasks=["click the bell"],
            data_file="data/chunk-000/episode_000000.parquet",
            video_files={"cam_high": "videos/cam_high/episode_000000.mp4"},
            video_start_seconds={"cam_high": 0.0},
            video_end_seconds={"cam_high": 2.4},
        )
    ]


def _cleaning() -> CleaningSummary:
    return CleaningSummary(
        total=1,
        passed_count=0,
        review_count=0,
        excluded_count=1,
        unscored_count=0,
        results=[
            EpisodeQualityResult(
                episode_index=0,
                score=0.52,
                status="excluded",
                source="auto",
                per_attribute_scores={"smoothness": 0.5},
                findings=[],
                updated_at="2026-09-26T00:00:00Z",
            )
        ],
        config=CleaningConfig(),
        scorer_version="test",
    )


def _capture(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any]]]:
    sent: list[tuple[str, dict[str, Any]]] = []

    def fake_post_json(path: str, payload: dict[str, Any]) -> dict[str, Any]:
        sent.append((path, payload))
        return {}

    monkeypatch.setattr(nestjs_client, "_post_json", fake_post_json)
    return sent


def test_the_dataset_block_carries_a_real_project_uuid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent = _capture(monkeypatch)

    nestjs_client.save_structured_results(
        dataset_uuid="dataset-uuid",
        episodes=_episodes(),
        cleaning_summary=_cleaning(),
        filter_summary=FilterSummary(
            dataset_path="", total_episodes=1, total_frames=74, stages=[], episodes=[]
        ),
        project_uuid=PROJECT_UUID,
    )

    assert len(sent) == 1
    path, payload = sent[0]
    assert path == "/rds/datasets/dataset-uuid/results"
    # 主站拿 @IsUUID() 校验这一个字段, 空串/缺失都是 400。
    assert payload["dataset"]["projectUuid"] == PROJECT_UUID
    assert payload["cleaningResults"][0]["episodeIndex"] == 0


def test_a_missing_project_uuid_is_still_sent_as_an_empty_string(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """没给 uuid 时不要编一个假的。拦住它是**调用方**的责任(见 ``_persist_to_nestjs``
    里那段先查 ``self.project_uuid(...)`` 的短路), 这里只锁住「不会凭空空转成别的值」。"""
    sent = _capture(monkeypatch)

    nestjs_client.save_structured_results(
        dataset_uuid="dataset-uuid",
        episodes=_episodes(),
        cleaning_summary=_cleaning(),
        filter_summary=FilterSummary(
            dataset_path="", total_episodes=1, total_frames=74, stages=[], episodes=[]
        ),
    )

    assert sent[0][1]["dataset"]["projectUuid"] == ""


# ── 服务层: 那一趟请求到底有没有带对 uuid ────────────────────────────────


def _service_with_one_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """建一个真项目(合成数据), 并假装它已经在主站注册过 dataset。"""
    from robot_data_studio.projects import service as service_module
    from robot_data_studio.projects.service import ProjectService
    from tests.lerobot.test_reader import write_agibot_v2_episode_fixture

    sample = write_agibot_v2_episode_fixture(tmp_path / "one-episode")
    service = ProjectService(tmp_path / "artifacts")
    project = service.create(str(sample), format_hint="lerobot_v2_1", project_uuid=PROJECT_UUID)
    service._nestjs_dataset_uuids[project.id] = "dataset-uuid"

    sent: list[dict[str, Any]] = []
    # 必须打在 service 模块上: 它是 ``from .nestjs_client import save_structured_results``,
    # 改 nestjs_client 那边的属性对这里没有影响 —— 第一版就是这么假绿的(真发出去了)。
    monkeypatch.setattr(
        service_module,
        "save_structured_results",
        lambda **kwargs: sent.append(kwargs) or {},
    )
    return service, project, sent


def _pipeline_results():
    from robot_data_studio.quality.filter_models import FilterRun
    from robot_data_studio.quality.models import CleaningRun

    summary = _cleaning()
    return (
        CleaningRun(run_id="r1", status="succeeded", summary=summary),
        FilterRun(
            run_id="f1",
            status="succeeded",
            summary=FilterSummary(
                dataset_path="", total_episodes=1, total_frames=74, stages=[], episodes=[]
            ),
        ),
    )


def test_persisting_results_hands_the_project_uuid_to_the_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, project, sent = _service_with_one_project(tmp_path, monkeypatch)
    cleaning, filters = _pipeline_results()

    service._persist_to_nestjs(project.id, cleaning, filters)

    assert len(sent) == 1
    assert sent[0]["project_uuid"] == PROJECT_UUID
    assert sent[0]["dataset_uuid"] == "dataset-uuid"


def test_persisting_results_skips_the_call_when_the_project_uuid_is_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """没有 project_uuid 时**不要发那一趟注定 400 的请求** —— 发出去只会被宽 except
    吞成一行 warning, 让人以为回写过了。"""
    service, project, sent = _service_with_one_project(tmp_path, monkeypatch)
    service._project_uuids.pop(project.id, None)
    service._project_meta_store(project.id).update(project_uuid=None)
    cleaning, filters = _pipeline_results()

    service._persist_to_nestjs(project.id, cleaning, filters)

    assert sent == []


# ── 建项目那一趟: 非 uuid 的 project_uuid 不要发出去 ──────────────────────


def test_a_non_uuid_project_uuid_is_refused_before_anything_is_created(
    tmp_path: Path,
) -> None:
    """``project_uuid`` 是从 query string 原样收进来的。主站 ``@IsUUID()`` 只认 36 位标准
    uuid, 别的值会让 ``POST /rds/datasets`` 吃 400, 再被 ``create`` 里那个宽 except 吞成
    一行 warning —— 项目建出来了、主站却没有对应的 dataset 行, 两边静默对不上(线上日志里
    已有一次实证)。这个用例锁住的是「在门口就拒掉」, 不是「发出去再吞掉」。"""
    from robot_data_studio.projects.service import ProjectService
    from tests.lerobot.test_reader import write_agibot_v2_episode_fixture

    sample = write_agibot_v2_episode_fixture(tmp_path / "one-episode")
    service = ProjectService(tmp_path / "artifacts")

    with pytest.raises(ValueError, match="uuid"):
        service.create(
            str(sample), format_hint="lerobot_v2_1", project_uuid="rds-project-1b06f3243a35"
        )

    assert service._projects == {}
