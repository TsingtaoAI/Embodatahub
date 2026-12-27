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
from robot_data_studio.lerobot.models import DatasetMetadata, EpisodeSummary
from robot_data_studio.projects import nestjs_client
from robot_data_studio.quality.filter_models import FilterSummary
from robot_data_studio.quality.models import (
    CleaningConfig,
    CleaningSummary,
    EpisodeQualityResult,
    EpisodeReview,
    ReviewBasisEvent,
    ReviewProducerSnapshot,
    ReviewVlmSnapshot,
    StageDecision,
)

PROJECT_UUID = "6d1a5b3c-9f2e-4a71-8c04-2b7e5f0a1d38"
HASH_A = "a" * 64


def _episodes(count: int = 1) -> list[EpisodeSummary]:
    return [
        EpisodeSummary(
            episode_index=index,
            length=74,
            duration_seconds=2.4,
            tasks=["click the bell"],
            data_file=f"data/chunk-000/episode_{index:06d}.parquet",
            video_files={"cam_high": f"videos/cam_high/episode_{index:06d}.mp4"},
            video_start_seconds={"cam_high": 0.0},
            video_end_seconds={"cam_high": 2.4},
        )
        for index in range(count)
    ]


def _provenance(indexes: list[int], origin: str, sha256: str = HASH_A) -> list[dict[str, Any]]:
    return [
        {
            "episode_index": index,
            "episode_id": str(index),
            "origin": origin,
            "provenance_ref": f"provenance/{sha256}.json",
            "provenance_sha256": sha256,
            "signal_derivations": {"observation.state": "recorded", "action": "recorded"},
        }
        for index in indexes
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
        rds_project_id="rds-project-1",
        provenance_index=_provenance([0], "real"),
    )

    assert len(sent) == 1
    path, payload = sent[0]
    assert path == "/rds/datasets/dataset-uuid/results"
    # 主站拿 @IsUUID() 校验这一个字段, 空串/缺失都是 400。
    assert payload["dataset"]["projectUuid"] == PROJECT_UUID
    assert payload["dataset"]["rdsProjectId"] == "rds-project-1"
    assert payload["cleaningResults"][0]["episodeIndex"] == 0


def test_signal_provenance_document_is_written_with_its_cleaning_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent = _capture(monkeypatch)
    provenance = _provenance([0], "real")
    provenance[0]["provenance_document"] = {
        "schema_version": "1.0",
        "asset_type": "episode",
        "asset_id": "0",
        "source": "real",
        "signals": [
            {"signal": "observation.state", "derivation": "recorded"},
        ],
    }

    nestjs_client.save_structured_results(
        dataset_uuid="dataset-uuid",
        episodes=_episodes(),
        cleaning_summary=_cleaning(),
        filter_summary=FilterSummary(
            dataset_path="", total_episodes=1, total_frames=74, stages=[], episodes=[]
        ),
        project_uuid=PROJECT_UUID,
        provenance_index=provenance,
    )

    assert sent[0][1]["cleaningResults"][0]["provenanceDocument"] == provenance[0][
        "provenance_document"
    ]


def test_project_authorization_grade_sync_uses_main_site_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent: list[tuple[str, dict[str, Any], dict[str, str] | None]] = []

    def fake_post_json(
        path: str,
        payload: dict[str, Any],
        *,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        sent.append((path, payload, headers))
        return {}

    monkeypatch.setattr(nestjs_client, "_post_json", fake_post_json)

    nestjs_client.set_project_authorization_grade(
        PROJECT_UUID,
        "real_only",
        "authtoken=session",
    )

    assert sent == [
        (
            f"/rds/projects/{PROJECT_UUID}/authorization-grade",
            {"grade": "real_only"},
            {"Cookie": "authtoken=session"},
        )
    ]


def test_writeback_carries_unified_score_stage_scores_and_scorer_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from robot_data_studio.quality.models import (
        ExecutionFactors,
        ExecutionFactorValue,
    )

    sent = _capture(monkeypatch)
    cleaning = _cleaning()
    result = cleaning.results[0].model_copy(
        update={
            "score": 0.76,
            "data_quality_score": 1.0,
            "task_success_score": 0.2,
            "per_attribute_scores": {"sudden_change": 1.0},
            "execution_factors": ExecutionFactors(
                cleanliness=ExecutionFactorValue(value=1.0),
                steadiness=ExecutionFactorValue(value=1.0),
                efficiency=ExecutionFactorValue(value=1.0),
            ),
        }
    )
    cleaning = cleaning.model_copy(
        update={
            "results": [result],
            "scorer_version": "quality-rules-v3",
        }
    )

    nestjs_client.save_structured_results(
        dataset_uuid="dataset-uuid",
        episodes=_episodes(),
        cleaning_summary=cleaning,
        filter_summary=FilterSummary(
            dataset_path="", total_episodes=1, total_frames=74, stages=[], episodes=[]
        ),
        project_uuid=PROJECT_UUID,
        provenance_index=_provenance([0], "real"),
    )

    payload = sent[0][1]["cleaningResults"][0]
    assert payload["score"] == pytest.approx(0.76)
    assert payload["perAttributeScores"] == {"sudden_change": 1.0}
    assert payload["scorerVersion"] == "quality-rules-v3"
    assert "executionFactors" not in payload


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
        provenance_index=_provenance([0], "real"),
    )

    assert sent[0][1]["dataset"]["projectUuid"] == ""


def test_every_episode_and_the_dataset_declare_their_origin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """主站 saveResults 对每一集强制要求 origin, 数据集块也要有来源与工件引用。"""
    sent = _capture(monkeypatch)

    nestjs_client.save_structured_results(
        dataset_uuid="dataset-uuid",
        episodes=_episodes(),
        cleaning_summary=_cleaning(),
        filter_summary=FilterSummary(
            dataset_path="", total_episodes=1, total_frames=74, stages=[], episodes=[]
        ),
        project_uuid=PROJECT_UUID,
        provenance_index=_provenance([0], "real"),
    )

    payload = sent[0][1]
    episode = payload["episodes"][0]
    assert episode["origin"] == "real"
    assert episode["provenanceRef"] == f"provenance/{HASH_A}.json"
    assert episode["provenanceSha256"] == HASH_A
    assert payload["dataset"]["origin"] == "real"
    assert payload["dataset"]["provenanceSha256"] == HASH_A


def test_differing_episode_origins_make_the_dataset_mixed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent = _capture(monkeypatch)

    nestjs_client.save_structured_results(
        dataset_uuid="dataset-uuid",
        episodes=_episodes(2),
        cleaning_summary=_cleaning(),
        filter_summary=FilterSummary(
            dataset_path="", total_episodes=2, total_frames=148, stages=[], episodes=[]
        ),
        project_uuid=PROJECT_UUID,
        provenance_index=_provenance([0], "real") + _provenance([1], "synthetic", "b" * 64),
    )

    dataset = sent[0][1]["dataset"]
    assert dataset["origin"] == "mixed"
    # 不同集指向不同工件 —— 没有哪一份能代表整个数据集, 所以不写引用。
    assert "provenanceRef" not in dataset
    assert "provenanceSha256" not in dataset


def test_an_episode_without_a_declared_origin_is_refused_before_sending(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent = _capture(monkeypatch)

    with pytest.raises(ValueError, match="declared real/synthetic/mixed origin"):
        nestjs_client.save_structured_results(
            dataset_uuid="dataset-uuid",
            episodes=_episodes(),
            cleaning_summary=_cleaning(),
            filter_summary=FilterSummary(
                dataset_path="", total_episodes=1, total_frames=74, stages=[], episodes=[]
            ),
            project_uuid=PROJECT_UUID,
            provenance_index=_provenance([0], "unclassified"),
        )

    assert sent == []


# ── 服务层: 那一趟请求到底有没有带对 uuid ────────────────────────────────


def _service_with_one_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """建一个真项目(合成数据), 并假装它已经在主站注册过 dataset。"""
    from robot_data_studio.projects import service as service_module
    from robot_data_studio.projects.service import ProjectService

    from tests.lerobot.test_reader import write_agibot_v2_episode_fixture

    sample = write_agibot_v2_episode_fixture(tmp_path / "one-episode")
    service = ProjectService(tmp_path / "artifacts")
    # 上传边界声明来源, 建项目时按路径认领 —— 没有 origin 的集主站必拒。
    service.bind_upload_provenance(
        str(sample),
        "real",
        signals_json='{"observation.state": "recorded", "action": "recorded"}',
        asset_id=sample.name,
    )
    # 建项目那趟注册数据集也别真的连主站。
    monkeypatch.setattr(
        service_module,
        "create_rds_dataset",
        lambda **_kwargs: {"uuid": "dataset-uuid"},
    )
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
    # 回写必须带上解析出来的来源; 否则主站对每一集都判 400。
    assert [record["origin"] for record in sent[0]["provenance_index"]] == ["real"]


def test_persisting_results_skips_the_call_when_the_project_uuid_is_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """没有 project_uuid 时**不要发那一趟注定 400 的请求** —— 发出去只会被宽 except
    吞成一行 warning, 让人以为回写过了。"""
    service, project, sent = _service_with_one_project(tmp_path, monkeypatch)
    service._project_uuids.pop(project.id, None)
    service._project_meta_store(project.id).update(project_uuid=None)
    cleaning, filters = _pipeline_results()

    status = service._persist_to_nestjs(project.id, cleaning, filters)

    assert sent == []
    assert status["status"] == "skipped"


def test_a_failed_writeback_is_reported_instead_of_swallowed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """主站 400 时调用方必须拿得到失败, 而不是只剩日志里一行 warning。"""
    from robot_data_studio.projects import service as service_module

    service, project, _sent = _service_with_one_project(tmp_path, monkeypatch)

    def explode(**_kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("HTTP Error 400: Bad Request")

    monkeypatch.setattr(service_module, "save_structured_results", explode)
    cleaning, filters = _pipeline_results()

    status = service._persist_to_nestjs(project.id, cleaning, filters)

    assert status == {"status": "failed", "error": "HTTP Error 400: Bad Request"}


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


# ── 建数据集那一趟: dataset 来源同样是硬要求 ─────────────────────────────


def test_the_create_dataset_request_declares_origin_and_provenance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent = _capture(monkeypatch)
    metadata = DatasetMetadata(
        path="/data/ds",
        format="lerobot_v2.1",
        version="v2.1",
        robot_type="panda",
        total_episodes=1,
        total_frames=74,
        fps=30.0,
        video_keys=[],
        scalar_keys=["observation.state", "action"],
        features={},
    )

    nestjs_client.create_rds_dataset(
        name="ds",
        path="/data/ds",
        metadata=metadata,
        project_uuid=PROJECT_UUID,
        provenance={
            "origin": "real",
            "provenance_ref": f"provenance/{HASH_A}.json",
            "provenance_sha256": HASH_A,
        },
    )

    payload = sent[0][1]
    assert payload["origin"] == "real"
    assert payload["provenanceSha256"] == HASH_A
    assert payload["projectUuid"] == PROJECT_UUID


def test_creating_a_dataset_registers_the_aggregated_provenance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from robot_data_studio.projects import service as service_module
    from robot_data_studio.projects.service import ProjectService

    from tests.lerobot.test_reader import write_agibot_v2_episode_fixture

    sample = write_agibot_v2_episode_fixture(tmp_path / "one-episode")
    service = ProjectService(tmp_path / "artifacts")
    service.bind_upload_provenance(
        str(sample),
        "real",
        signals_json='{"observation.state": "recorded", "action": "recorded"}',
        asset_id=sample.name,
    )
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        service_module,
        "create_rds_dataset",
        lambda **kwargs: calls.append(kwargs) or {"uuid": "dataset-uuid"},
    )

    project = service.create(str(sample), format_hint="lerobot_v2_1", project_uuid=PROJECT_UUID)

    assert len(calls) == 1
    assert calls[0]["provenance"]["origin"] == "real"
    assert calls[0]["provenance"]["provenance_sha256"]
    assert service._nestjs_dataset_uuids[project.id] == "dataset-uuid"


def test_an_undeclared_dataset_is_not_registered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """没有声明来源就没有可写的主站值 —— 不发那趟必然 400 的请求。"""
    from robot_data_studio.projects import service as service_module
    from robot_data_studio.projects.service import ProjectService

    from tests.lerobot.test_reader import write_agibot_v2_episode_fixture

    sample = write_agibot_v2_episode_fixture(tmp_path / "one-episode")
    service = ProjectService(tmp_path / "artifacts")
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        service_module,
        "create_rds_dataset",
        lambda **kwargs: calls.append(kwargs) or {"uuid": "dataset-uuid"},
    )

    project = service.create(str(sample), format_hint="lerobot_v2_1", project_uuid=PROJECT_UUID)

    assert calls == []
    assert service._nestjs_dataset_uuids.get(project.id) is None


def test_label_timeline_summary_uses_the_existing_subtasks_channel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from robot_data_studio.lerobot.models import EpisodeSubtask

    sent = _capture(monkeypatch)
    summary = {
        "view": "label-timeline-summary",
        "reference": "artifacts/label-timeline/label-" + "c" * 64 + ".json",
        "label_version": "c" * 64,
        "episode_id": "proj/ep-0",
        "evidence_paths": [],
    }
    episodes = _episodes()
    episodes[0].subtasks = [
        EpisodeSubtask(
            start_frame=0,
            end_frame=10,
            start_seconds=0.0,
            end_seconds=1.0,
            prompt="click the bell",
        )
    ]

    nestjs_client.save_structured_results(
        dataset_uuid="dataset-uuid",
        episodes=episodes,
        cleaning_summary=_cleaning(),
        filter_summary=FilterSummary(
            dataset_path="", total_episodes=1, total_frames=74, stages=[], episodes=[]
        ),
        project_uuid=PROJECT_UUID,
        provenance_index=_provenance([0], "real"),
        timeline_summaries={0: summary},
    )

    subtasks = sent[0][1]["episodes"][0]["subtasks"]
    assert subtasks[-1] == summary
    assert subtasks[0]["prompt"] == "click the bell"


def _review_with_trace() -> EpisodeReview:
    producer = ReviewProducerSnapshot(
        source="audit_event",
        kind="vlm",
        name="vlm-checker",
        version="2.0",
        model_name="gpt-4o-mini",
        model_version="2026-01",
        prompt_version="prompt-v3",
    )
    decision = StageDecision(
        action="verify",
        actor={
            "uuid": "u-1",
            "name": "Reviewer",
            "email": "reviewer@example.com",
            "role": "USER",
            "anonymous": False,
        },
        at="2026-01-02T03:04:05Z",
        note="checked",
        basis_event_ids=["evt-1"],
        basis_events=[
            ReviewBasisEvent(
                event_id="evt-1",
                code="state_action_alignment",
                severity="warn",
                summary="drift",
                start_seconds=1.0,
                end_seconds=2.0,
                producer=producer,
            )
        ],
        producer_snapshots=[producer],
        vlm_snapshot=ReviewVlmSnapshot(
            provider="OpenAI",
            model="gpt-4o-mini",
            model_version="2026-01",
            prompt_version="sha256:" + "a" * 64,
        ),
        effective_status="review",
        gate_denial_reasons=[],
    )
    return EpisodeReview(verification=decision)


def test_writeback_serializes_review_trace_without_overloading_review_note(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent = _capture(monkeypatch)
    cleaning = _cleaning()
    result = cleaning.results[0].model_copy(
        update={"review": _review_with_trace(), "review_note": "keep me"}
    )
    cleaning = cleaning.model_copy(update={"results": [result]})

    nestjs_client.save_structured_results(
        dataset_uuid="dataset-uuid",
        episodes=_episodes(),
        cleaning_summary=cleaning,
        filter_summary=FilterSummary(
            dataset_path="", total_episodes=1, total_frames=74, stages=[], episodes=[]
        ),
        project_uuid=PROJECT_UUID,
        provenance_index=_provenance([0], "real"),
    )

    payload = sent[0][1]["cleaningResults"][0]
    assert payload["reviewNote"] == "keep me"
    trace = payload["reviewTrace"]
    assert set(trace) == {"verification", "approval", "manual"}
    assert trace["verification"]["action"] == "verify"
    assert trace["verification"]["effective_status"] == "review"
    assert trace["verification"]["basis_events"][0]["producer"]["model_version"] == "2026-01"
    assert trace["verification"]["vlm_snapshot"]["prompt_version"] == "sha256:" + "a" * 64
    assert trace["approval"] is None
    assert trace["manual"] is None


def test_writeback_serializes_cost_without_touching_review_note(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from robot_data_studio.quality.models import CostEntry

    sent = _capture(monkeypatch)
    cleaning = _cleaning()
    result = cleaning.results[0].model_copy(
        update={
            "review_note": "keep me",
            "cost": CostEntry(
                episode_index=0,
                image_count=4,
                duration_seconds=2.5,
                input_tokens=1000,
                output_tokens=200,
                input_price_per_million=1.5,
                output_price_per_million=3.0,
                cost=0.0021,
                cost_source="measured",
            ),
        }
    )
    cleaning = cleaning.model_copy(update={"results": [result]})

    nestjs_client.save_structured_results(
        dataset_uuid="dataset-uuid",
        episodes=_episodes(),
        cleaning_summary=cleaning,
        filter_summary=FilterSummary(
            dataset_path="", total_episodes=1, total_frames=74, stages=[], episodes=[]
        ),
        project_uuid=PROJECT_UUID,
        provenance_index=_provenance([0], "real"),
    )

    payload = sent[0][1]["cleaningResults"][0]
    assert payload["reviewNote"] == "keep me"
    assert payload["cost"]["costSource"] == "measured"
    assert payload["cost"]["imageCount"] == 4
    assert payload["cost"]["cost"] == pytest.approx(0.0021)


def test_decision_sync_sends_updated_trace_and_reports_synced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from robot_data_studio.identity import Actor
    from robot_data_studio.quality.models import EpisodeDecisionRequest
    from robot_data_studio.quality.store import build_summary

    service, project, sent = _service_with_one_project(tmp_path, monkeypatch)
    filter_summary = FilterSummary(
        dataset_path="", total_episodes=1, total_frames=74, stages=[], episodes=[]
    )
    service._filter_summary_store(project.id).write_text(
        filter_summary.model_dump_json(), encoding="utf-8"
    )
    reader = service.reader(project.id)
    seed = EpisodeQualityResult(
        episode_index=0,
        score=0.5,
        status="review",
        source="auto",
        per_attribute_scores={},
        findings=[],
        updated_at="2026-01-01T00:00:00Z",
    )
    service._cleaning_store(project.id).save(
        build_summary(
            reader.list_episodes(),
            [seed],
            CleaningConfig(),
            service._scorer.scorer_version,
        )
    )
    actor = Actor(uuid="u-1", name="Reviewer", anonymous=False)

    updated, sync = service.decide_episode(
        project.id,
        0,
        EpisodeDecisionRequest(action="verify", note="checked"),
        actor,
    )

    assert sync == {"status": "synced"}
    assert updated.review is not None
    assert updated.review.verification is not None
    assert updated.review.verification.effective_status == "review"
    assert len(sent) == 1
    sent_result = sent[0]["cleaning_summary"].results[0]
    assert sent_result.review is not None
    assert sent_result.review.verification is not None
    assert sent_result.review.verification.actor == actor


def test_decision_sync_failure_keeps_local_trace_and_can_retry_later(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from robot_data_studio.identity import Actor
    from robot_data_studio.projects import service as service_module
    from robot_data_studio.quality.models import EpisodeDecisionRequest
    from robot_data_studio.quality.store import build_summary

    service, project, sent = _service_with_one_project(tmp_path, monkeypatch)
    filter_summary = FilterSummary(
        dataset_path="", total_episodes=1, total_frames=74, stages=[], episodes=[]
    )
    service._filter_summary_store(project.id).write_text(
        filter_summary.model_dump_json(), encoding="utf-8"
    )
    reader = service.reader(project.id)
    service._cleaning_store(project.id).save(
        build_summary(
            reader.list_episodes(),
            [
                EpisodeQualityResult(
                    episode_index=0,
                    score=0.5,
                    status="review",
                    source="auto",
                    per_attribute_scores={},
                    findings=[],
                    updated_at="2026-01-01T00:00:00Z",
                )
            ],
            CleaningConfig(),
            service._scorer.scorer_version,
        )
    )

    def fail(**_kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("main site unavailable")

    monkeypatch.setattr(service_module, "save_structured_results", fail)
    actor = Actor(uuid="u-1", name="Reviewer", anonymous=False)
    updated, sync = service.decide_episode(
        project.id,
        0,
        EpisodeDecisionRequest(action="verify", note="checked"),
        actor,
    )
    assert sync == {"status": "failed", "error": "main site unavailable"}
    assert updated.review is not None and updated.review.verification is not None

    persisted = service.cleaning_summary(project.id).results[0]
    assert persisted.review is not None and persisted.review.verification is not None
    assert persisted.review.verification.note == "checked"

    monkeypatch.setattr(
        service_module,
        "save_structured_results",
        lambda **kwargs: sent.append(kwargs) or {},
    )
    retried = service.sync_cleaning_results(project.id)
    assert retried == {"status": "synced"}
    assert len(sent) == 1
    retried_review = sent[0]["cleaning_summary"].results[0].review
    assert retried_review is not None and retried_review.verification is not None


def test_unregistered_project_reports_skipped_sync_without_upload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from robot_data_studio.identity import Actor
    from robot_data_studio.quality.models import EpisodeDecisionRequest
    from robot_data_studio.quality.store import build_summary

    service, project, sent = _service_with_one_project(tmp_path, monkeypatch)
    service._nestjs_dataset_uuids.pop(project.id, None)
    reader = service.reader(project.id)
    service._cleaning_store(project.id).save(
        build_summary(
            reader.list_episodes(),
            [
                EpisodeQualityResult(
                    episode_index=0,
                    score=0.5,
                    status="review",
                    source="auto",
                    per_attribute_scores={},
                    findings=[],
                    updated_at="2026-01-01T00:00:00Z",
                )
            ],
            CleaningConfig(),
            service._scorer.scorer_version,
        )
    )
    updated, sync = service.decide_episode(
        project.id,
        0,
        EpisodeDecisionRequest(action="verify"),
        Actor(uuid="u-1", anonymous=False),
    )
    assert sync["status"] == "skipped"
    assert sent == []
    assert updated.review is not None


def test_create_dataset_request_carries_optional_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from robot_data_studio.lerobot.models import DatasetMetadata

    sent = _capture(monkeypatch)
    metadata = DatasetMetadata(
        path="/data/ds",
        format="lerobot_v2.1",
        version="v2.1",
        robot_type="panda",
        total_episodes=1,
        total_frames=74,
        fps=30.0,
        video_keys=[],
        scalar_keys=["observation.state", "action"],
        features={},
    )

    nestjs_client.create_rds_dataset(
        name="ds",
        path="/data/ds",
        metadata=metadata,
        project_uuid=PROJECT_UUID,
        provenance={
            "origin": "real",
            "provenance_ref": f"provenance/{HASH_A}.json",
            "provenance_sha256": HASH_A,
        },
        scene=" kitchen ",
        task_version="task-v1",
        generator_version="generator-1.2.3",
    )

    payload = sent[0][1]
    assert payload["scene"] == "kitchen"
    assert payload["taskVersion"] == "task-v1"
    assert payload["generatorVersion"] == "generator-1.2.3"


def test_create_dataset_request_omits_unrecorded_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from robot_data_studio.lerobot.models import DatasetMetadata

    sent = _capture(monkeypatch)
    metadata = DatasetMetadata(
        path="/data/ds",
        format="lerobot_v2.1",
        version="v2.1",
        robot_type="panda",
        total_episodes=1,
        total_frames=74,
        fps=30.0,
        video_keys=[],
        scalar_keys=["observation.state", "action"],
        features={},
    )

    nestjs_client.create_rds_dataset(
        name="ds",
        path="/data/ds",
        metadata=metadata,
        project_uuid=PROJECT_UUID,
        provenance={
            "origin": "real",
            "provenance_ref": f"provenance/{HASH_A}.json",
            "provenance_sha256": HASH_A,
        },
        scene="   ",
        task_version=None,
    )

    payload = sent[0][1]
    assert "scene" not in payload
    assert "taskVersion" not in payload
    assert "generatorVersion" not in payload


def test_writeback_dataset_block_carries_optional_metadata(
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
        provenance_index=_provenance([0], "real"),
        scene="kitchen",
        task_version="task-v1",
        generator_version="generator-1.2.3",
    )

    dataset = sent[0][1]["dataset"]
    assert dataset["scene"] == "kitchen"
    assert dataset["taskVersion"] == "task-v1"
    assert dataset["generatorVersion"] == "generator-1.2.3"


def test_writeback_dataset_block_omits_unrecorded_metadata(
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
        provenance_index=_provenance([0], "real"),
    )

    dataset = sent[0][1]["dataset"]
    assert "scene" not in dataset
    assert "taskVersion" not in dataset
    assert "generatorVersion" not in dataset


def test_project_create_forwards_metadata_to_main_site(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from robot_data_studio.projects import service as service_module
    from robot_data_studio.projects.service import ProjectService

    from tests.lerobot.test_reader import write_agibot_v2_episode_fixture

    sample = write_agibot_v2_episode_fixture(tmp_path / "one-episode")
    service = ProjectService(tmp_path / "artifacts")
    service.bind_upload_provenance(
        str(sample),
        "real",
        signals_json='{"observation.state": "recorded", "action": "recorded"}',
        asset_id=sample.name,
    )
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        service_module,
        "create_rds_dataset",
        lambda **kwargs: calls.append(kwargs) or {"uuid": "dataset-uuid"},
    )

    project = service.create(
        str(sample),
        format_hint="lerobot_v2_1",
        project_uuid=PROJECT_UUID,
        scene=" kitchen ",
        task_version="task-v1",
        generator_version="generator-1.2.3",
    )

    assert project.scene == "kitchen"
    assert project.task_version == "task-v1"
    assert project.generator_version == "generator-1.2.3"
    assert calls[0]["scene"] == "kitchen"
    assert calls[0]["task_version"] == "task-v1"
    assert calls[0]["generator_version"] == "generator-1.2.3"


def test_derived_generator_version_requires_one_unambiguous_version(
    tmp_path: Path,
) -> None:
    from robot_data_studio.projects.service import ProjectService

    service = ProjectService(tmp_path / "artifacts")
    service.provenance_index = lambda _project_id: [  # type: ignore[method-assign]
        {
            "provenance_document": {
                "generators": [{"name": "sim", "version": "1.2.3"}]
            }
        },
        {
            "provenance_document": {
                "generators": [{"name": "sim", "version": "1.2.3"}]
            }
        },
    ]
    assert service._derived_generator_version("project") == "1.2.3"

    service.provenance_index = lambda _project_id: [  # type: ignore[method-assign]
        {"provenance_document": {"generators": [{"name": "sim", "version": "1.2.3"}]}},
        {"provenance_document": {"generators": [{"name": "sim", "version": "2.0.0"}]}},
    ]
    assert service._derived_generator_version("project") is None
