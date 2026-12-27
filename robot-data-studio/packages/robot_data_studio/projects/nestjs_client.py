"""
HTTP client for calling the RSLStudio NestJS backend to persist
RDS dataset metadata, cleaning results, and filter results.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Mapping
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from robot_data_studio.lerobot.models import DatasetMetadata, EpisodeSummary
from robot_data_studio.quality import CleaningSummary, FilterSummary

logger = logging.getLogger(__name__)

RSLSTUDIO_API_URL = os.environ.get(
    "RSLSTUDIO_API_URL", "http://localhost:3000"
).rstrip("/")

# NestJS ``saveResults`` requires every episode to declare one of these origins
# (DTO ``@IsIn``), so a write-back without them is rejected with 400.
_WRITE_ORIGINS = frozenset({"real", "synthetic", "mixed"})


def _post_json(
    path: str,
    payload: dict[str, Any],
    *,
    headers: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """POST JSON to the NestJS backend and return the JSON response."""
    url = f"{RSLSTUDIO_API_URL}{path}"
    data = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
    request_headers = {"Content-Type": "application/json"}
    if headers:
        request_headers.update(headers)
    req = Request(
        url,
        data=data,
        headers=request_headers,
        method="POST",
    )
    try:
        with urlopen(req, timeout=30) as resp:
            body = resp.read().decode("utf-8")
            return json.loads(body) if body else {}
    except HTTPError as exc:
        logger.error(
            "NestJS API error %s %s: %s",
            exc.code,
            path,
            exc.read().decode("utf-8", errors="replace")[:500],
        )
        raise
    except URLError as exc:
        logger.error("NestJS API unreachable %s: %s", path, exc)
        raise


def _get_json(path: str) -> dict[str, Any]:
    """GET JSON from the NestJS backend."""
    url = f"{RSLSTUDIO_API_URL}{path}"
    req = Request(url, headers={"Accept": "application/json"}, method="GET")
    try:
        with urlopen(req, timeout=30) as resp:
            body = resp.read().decode("utf-8")
            return json.loads(body) if body else {}
    except HTTPError as exc:
        logger.error(
            "NestJS API error %s %s: %s",
            exc.code,
            path,
            exc.read().decode("utf-8", errors="replace")[:500],
        )
        raise
    except URLError as exc:
        logger.error("NestJS API unreachable %s: %s", path, exc)
        raise


def _set_optional_text(payload: dict[str, Any], key: str, value: object) -> None:
    if isinstance(value, str):
        stripped = value.strip()
        if stripped:
            payload[key] = stripped


def create_rds_dataset(
    name: str,
    path: str,
    metadata: DatasetMetadata,
    project_uuid: str,
    provenance: Mapping[str, object] | None = None,
    *,
    scene: str | None = None,
    task_version: str | None = None,
    generator_version: str | None = None,
    rds_project_id: str | None = None,
) -> dict[str, Any]:
    """Create a dataset record in the NestJS database, linked to a project.

    NestJS ``createDataset`` requires a declared dataset origin, and it rejects
    ``unclassified`` on new writes. A caller without a declared provenance must
    not send this request at all instead of letting it turn into a 400.
    """
    payload: dict[str, Any] = {
        "name": name,
        "path": path,
        "format": metadata.format,
        "version": metadata.version,
        "totalEpisodes": metadata.total_episodes,
        "totalFrames": metadata.total_frames,
        "fps": metadata.fps,
        "robotType": metadata.robot_type,
        "videoKeys": metadata.video_keys,
        "features": metadata.features,
        "projectUuid": project_uuid,
    }
    if provenance is not None:
        origin = provenance.get("origin")
        if origin not in _WRITE_ORIGINS:
            raise ValueError(
                "cannot create a NestJS dataset without a declared "
                f"real/synthetic/mixed origin (got {origin!r})"
            )
        payload["origin"] = origin
        ref = provenance.get("provenance_ref")
        if isinstance(ref, str) and ref:
            payload["provenanceRef"] = ref
        sha256 = provenance.get("provenance_sha256")
        if isinstance(sha256, str) and sha256:
            payload["provenanceSha256"] = sha256
    _set_optional_text(payload, "scene", scene)
    _set_optional_text(payload, "taskVersion", task_version)
    _set_optional_text(payload, "generatorVersion", generator_version)
    return _post_json("/rds/datasets", payload)


def save_structured_results(
    dataset_uuid: str,
    episodes: list[EpisodeSummary],
    cleaning_summary: CleaningSummary,
    filter_summary: FilterSummary,
    project_uuid: str | None = None,
    provenance_index: list[dict[str, Any]] | None = None,
    timeline_summaries: dict[int, dict[str, Any]] | None = None,
    arbitration_slots: dict[int, dict[str, Any]] | None = None,
    *,
    scene: str | None = None,
    task_version: str | None = None,
    generator_version: str | None = None,
    rds_project_id: str | None = None,
) -> dict[str, Any]:
    """Save the complete structured processing results to NestJS.

    Args:
        dataset_uuid: UUID of the dataset in NestJS
        episodes: List of episode summaries from the reader
        cleaning_summary: Complete cleaning summary with per-episode results
        filter_summary: Complete filter summary with per-episode-per-stage results
        project_uuid: 主站 project_uuid。``SaveRdsResultsDto.dataset`` 收的是整个
            ``CreateRdsDatasetDto``, 其中 ``projectUuid`` 带 ``@IsUUID()`` —— 给空串
            会被 NestJS 判 400 ``dataset.projectUuid must be a UUID``, 整条回写就没了
            (调用方是宽 except, 只会留一行 warning, 从外面完全看不出来)。
        provenance_index: ``ProjectService.provenance_index`` 的结果。NestJS
            ``saveResults`` 对每个 episode 强制要求 ``origin``, 缺声明必然 400;
            这里补来源并拒绝发送未声明的 episode, 而不是静默失败。
        timeline_summaries: discriminator-tagged LabelTimeline summaries written
            through the existing subtasks JSONB channel; legacy subtask items are
            copied unchanged and are never rewritten into v1 timelines.
    """
    provenance_by_index = {
        record["episode_index"]: record
        for record in (provenance_index or [])
        if isinstance(record, dict) and isinstance(record.get("episode_index"), int)
    }
    episode_payloads = []
    undeclared: list[int] = []
    sent_records: list[dict[str, Any]] = []
    for ep in episodes:
        record = provenance_by_index.get(ep.episode_index, {})
        sent_records.append(record)
        origin = record.get("origin")
        if origin not in _WRITE_ORIGINS:
            undeclared.append(ep.episode_index)
            origin = None
        episode_payloads.append(
            {
                "episodeIndex": ep.episode_index,
                "durationSeconds": ep.duration_seconds,
                "length": ep.length,
                "tasks": ep.tasks,
                "subtasks": [
                    subtask.model_dump(mode="json") for subtask in (ep.subtasks or [])
                ]
                + (
                    [timeline_summaries[ep.episode_index]]
                    if timeline_summaries and ep.episode_index in timeline_summaries
                    else []
                ),
                "dataFile": ep.data_file,
                "videoFiles": ep.video_files,
                "origin": origin,
                "provenanceRef": record.get("provenance_ref"),
                "provenanceSha256": record.get("provenance_sha256"),
            }
        )
    if undeclared:
        raise ValueError(
            "cannot write back episodes without a declared real/synthetic/mixed "
            f"origin: {undeclared}; declare provenance before syncing to NestJS"
        )

    declared_origins = {
        record["origin"]
        for record in sent_records
        if record.get("origin") in _WRITE_ORIGINS
    }
    if declared_origins == {"real"}:
        dataset_origin = "real"
    elif declared_origins == {"synthetic"}:
        dataset_origin = "synthetic"
    elif declared_origins:
        dataset_origin = "mixed"
    else:
        dataset_origin = None

    # dataset 块的 provenanceRef/Sha256 只在**每一集都指向同一份工件**时才有意义;
    # 不一致时留空, 让后端保留原值, 而不是挑一份冒充整个数据集。
    provenance_pairs = {
        (record.get("provenance_ref"), record.get("provenance_sha256"))
        for record in sent_records
    }
    dataset_provenance_ref: str | None = None
    dataset_provenance_sha256: str | None = None
    if len(provenance_pairs) == 1:
        dataset_provenance_ref, dataset_provenance_sha256 = next(iter(provenance_pairs))
        if not isinstance(dataset_provenance_ref, str):
            dataset_provenance_ref = None
        if not isinstance(dataset_provenance_sha256, str):
            dataset_provenance_sha256 = None

    cleaning_payloads = []
    for result in cleaning_summary.results:
        cleaning_payload = {
            "episodeIndex": result.episode_index,
            "score": result.score,
            "status": result.status,
            "source": result.source,
            "perAttributeScores": result.per_attribute_scores,
            "findings": [
                finding.model_dump(mode="json")
                for finding in (result.findings or [])
            ],
            "reviewNote": result.review_note,
            "reviewTrace": (
                result.review.model_dump(
                    mode="json",
                    exclude={"stage", "rejected_at"},
                )
                if result.review is not None
                else None
            ),
            "cost": (
                {
                    "episodeIndex": result.cost.episode_index,
                    "imageCount": result.cost.image_count,
                    "durationSeconds": result.cost.duration_seconds,
                    "inputTokens": result.cost.input_tokens,
                    "outputTokens": result.cost.output_tokens,
                    "inputPricePerMillion": result.cost.input_price_per_million,
                    "outputPricePerMillion": result.cost.output_price_per_million,
                    "cost": result.cost.cost,
                    "costSource": result.cost.cost_source,
                }
                if result.cost is not None
                else None
            ),
            "scorerVersion": cleaning_summary.scorer_version,
        }
        provenance_record = provenance_by_index.get(result.episode_index, {})
        if isinstance(provenance_record.get("provenance_document"), dict):
            cleaning_payload["provenanceDocument"] = provenance_record["provenance_document"]
        if arbitration_slots and result.episode_index in arbitration_slots:
            cleaning_payload["arbitration"] = arbitration_slots[result.episode_index]
        cleaning_payloads.append(cleaning_payload)

    filter_payloads = []
    if filter_summary and filter_summary.episodes:
        for episode_filter in filter_summary.episodes:
            for stage_id, status in episode_filter.stage_status.items():
                filter_payloads.append({
                    "episodeIndex": episode_filter.episode_index,
                    "stageId": stage_id,
                    "count": status.count,
                    "skippedReason": status.skipped_reason or "",
                    # EpisodeFilterStageStatus 没有 findings 字段 —— 逐阶段的 findings
                    # 根本不存在, 只有整集的 critical_findings。以前这里读 status.findings
                    # 会抛 AttributeError, 而调用方是宽 except, 于是「结构化结果回写」整条
                    # 链路静默失效(连 cleaningResults 都一起没写)。留空数组, 不编造。
                    "findings": [],
                })

    dataset_payload: dict[str, Any] = {
        "name": "",
        "path": "",
        "format": "",
        "version": "",
        "totalEpisodes": len(episodes),
        "totalFrames": sum(ep.length for ep in episodes),
        "fps": 0,
        "robotType": "",
        # 只有 projectUuid 是**被校验**的(其余空串过得了 @IsString, 而且 saveResults
        # 只读 totalEpisodes/totalFrames/fps, 不看它们) —— 所以这里是唯一不能留空的一个。
        "projectUuid": project_uuid or "",
    }
    if rds_project_id:
        dataset_payload["rdsProjectId"] = rds_project_id
    # ``origin`` 一旦出现就是被声明的值: 传 null 会被 validateRdsOriginDeclaration
    # 判成非法枚举, 所以不确定时**整个键都不发**。
    if dataset_origin is not None:
        dataset_payload["origin"] = dataset_origin
    if dataset_provenance_ref is not None:
        dataset_payload["provenanceRef"] = dataset_provenance_ref
    if dataset_provenance_sha256 is not None:
        dataset_payload["provenanceSha256"] = dataset_provenance_sha256
    _set_optional_text(dataset_payload, "scene", scene)
    _set_optional_text(dataset_payload, "taskVersion", task_version)
    _set_optional_text(dataset_payload, "generatorVersion", generator_version)

    payload = {
        "dataset": dataset_payload,
        "episodes": episode_payloads,
        "cleaningResults": cleaning_payloads,
        "filterResults": filter_payloads,
    }

    return _post_json(f"/rds/datasets/{dataset_uuid}/results", payload)


def get_rds_datasets(project_uuid: str) -> list[dict[str, Any]]:
    """Get all datasets for a project."""
    return _get_json(f"/rds/projects/{project_uuid}/datasets")


def set_project_authorization_grade(
    project_uuid: str,
    grade: str,
    cookie_header: str,
) -> None:
    """Synchronize the RDS project's active source grade to the main site."""
    if grade not in {"real_only", "synthetic_only"}:
        raise ValueError("grade must be real_only or synthetic_only")
    _post_json(
        f"/rds/projects/{project_uuid}/authorization-grade",
        {"grade": grade},
        headers={"Cookie": cookie_header},
    )
