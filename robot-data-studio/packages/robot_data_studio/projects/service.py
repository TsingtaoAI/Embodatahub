from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from uuid import UUID, uuid4

from robot_data_studio.archive_client import (
    ArchiveTransportError,
    TemporaryAccess,
    cancel_upload,
    confirm_upload,
    delete_files,
    find_file_uuid,
    list_missions,
    make_filename,
    put_object,
    request_temporary_access,
)
from robot_data_studio.formats import ExportResult, FormatRegistry
from robot_data_studio.formats.models import DatasetAdapter
from robot_data_studio.identity import ANONYMOUS, Actor
from robot_data_studio.lerobot.features import feature_dim_names
from robot_data_studio.quality import (
    BenefitReport,
    CleaningConfig,
    CleaningRun,
    CleaningSummary,
    EpisodeDecisionRequest,
    EpisodeQualityScorer,
    EpisodeQualityResult,
    EpisodeReview,
    FilterConfig,
    FilterConfigPatch,
    FilterDetail,
    FilterKinematicsConfig,
    FilterRun,
    FilterSummary,
    ReviewTransitionError,
    StageDecision,
    VlmSettings,
    build_benefit_report,
)
from robot_data_studio.quality.filter_service import (
    DatasetFilterService,
    ProgressCallback,
    infer_gripper_indices,
)
from robot_data_studio.quality.models import utc_now
from robot_data_studio.quality.store import CleaningStateStore, VlmSettingsStore, build_summary
from robot_data_studio.quality.visual_quality import extract_video_frame_jpeg
from robot_data_studio.reports import ReportSignals, build_report_signals

from .archive_state import (
    ArchiveEntry,
    ArchiveState,
    ArchiveStateStore,
    ProjectMetaStore,
)
from .models import Project
from .nestjs_client import (
    create_rds_dataset,
    save_structured_results,
)

logger = logging.getLogger(__name__)


# 允许的跃迁。核验只能从 pending 起步; 批准必须先核验过 —— 这正是「两段式」的全部意义。
# 终态不再接受任何动作: 要改就重跑一遍, 而不是在同一集上反复盖章, 把留痕搅成谁也读不懂
# 的一团。撞上非法跃迁抛 ReviewTransitionError, 由 main.py 变成 409。
_ALLOWED_ACTIONS: dict[str, set[str]] = {
    "pending": {"verify", "reject"},
    "verified": {"approve", "reject"},
    "approved": set(),
    "rejected": set(),
}


def _is_uuid(value: str) -> bool:
    try:
        UUID(value)
    except (AttributeError, TypeError, ValueError):
        return False
    return True


def _advance_review(
    current: EpisodeReview | None,
    request: EpisodeDecisionRequest,
    actor: Actor,
) -> EpisodeReview:
    review = current or EpisodeReview()
    if request.action is None:
        # 老接口: 一次直接裁决, 记进 manual 槽。"excluded" 以外的取值都算收下。
        decision = StageDecision(
            action="reject" if request.status == "excluded" else "approve",
            actor=actor,
            at=utc_now(),
            note=request.note,
        )
        return review.model_copy(update={"manual": decision})

    stage = review.stage
    if request.action not in _ALLOWED_ACTIONS[stage]:
        raise ReviewTransitionError(f"Cannot {request.action} an episode under review {stage!r}")
    decision = StageDecision(
        action=request.action, actor=actor, at=utc_now(), note=request.note
    )
    if request.action == "verify":
        return review.model_copy(update={"verification": decision})
    if request.action == "approve":
        return review.model_copy(update={"approval": decision})
    # 驳回落在「走到哪一段才否掉的」那个槽位, 否则分不清是核验否掉还是批准否掉。
    slot = "verification" if stage == "pending" else "approval"
    return review.model_copy(update={slot: decision})


def _normalize_filesystem_path(path: str) -> str:
    stripped = path.strip()
    if len(stripped) >= 2 and stripped[0] == stripped[-1] and stripped[0] in {"'", '"'}:
        return stripped[1:-1].strip()
    return stripped


class ProjectService:
    def __init__(self, artifact_root: Path) -> None:
        self.artifact_root = artifact_root.resolve()
        self.artifact_root.mkdir(parents=True, exist_ok=True)
        self._projects: dict[str, tuple[Project, DatasetAdapter]] = {}
        self._project_uuids: dict[str, str] = {}  # rds_project_id → rslstudio_project_uuid
        self._nestjs_dataset_uuids: dict[str, str] = {}  # rds_project_id → nestjs_dataset_uuid
        self._scorer = EpisodeQualityScorer()
        self._formats = FormatRegistry.default()
        # 一把项目锁盖住整批归档: 手点「归档」和后台 sweep 不会同时去传同一个
        # (文件名, mission) —— 那会撞主站的唯一索引, 也会互相删掉对方的行。
        self._archive_locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()

    def formats(self):
        return self._formats.list_formats()

    def probe_dataset(self, path: str) -> str | None:
        """Return the format ID if *path* is a valid dataset, else None."""
        return self._formats.probe_dataset(path)

    def create(self, path: str, format_hint: str | None = None, project_uuid: str | None = None) -> Project:
        path = self._normalize_user_path(path)
        if not path:
            raise ValueError("Dataset path is required")
        # project_uuid 是从 query string 直接收进来的, 主站那边的 ``@IsUUID()`` 只认 36 位
        # 标准 uuid。非 uuid 的值(手输、脚本传了 RDS 自己的 id)会一路飘到 NestJS 吃一个 400,
        # 再被下面那个宽 except 吞成一行 warning —— 结果是项目建出来了、主站却没有对应的
        # dataset 行, 两边静默对不上。在门口拦住, ValueError 由 main.py 变成 400 带原话。
        if project_uuid and not _is_uuid(project_uuid):
            raise ValueError(f"project_uuid 不是合法的 uuid: {project_uuid!r}")
        reader = self._formats.open_dataset(path, format_hint=format_hint)
        project = Project(id=uuid4().hex[:12], dataset=reader.metadata())
        self.project_artifact_dir(project.id).mkdir(parents=True, exist_ok=True)
        self._projects[project.id] = (project, reader)
        self._remember_filter_config(project.id, self.filter_config(project.id))

        dataset_name = Path(path).name or path
        # 这两个都得活得比这个进程久: 归档用的文件名由 dataset_name 派生(换成随机的
        # project_id 就等于在数据表里堆重复行), project_uuid 丢了就查不到项目归属。
        self._project_meta_store(project.id).update(
            dataset_name=dataset_name, project_uuid=project_uuid
        )

        # 如果提供了 RSLStudio project_uuid，关联并写入 NestJS 数据库
        if project_uuid:
            self._project_uuids[project.id] = project_uuid
            try:
                result = create_rds_dataset(
                    name=dataset_name,
                    path=path,
                    metadata=reader.metadata(),
                    project_uuid=project_uuid,
                )
                self._nestjs_dataset_uuids[project.id] = result.get("uuid", "")
            except Exception:
                import logging
                logging.getLogger(__name__).warning(
                    "Failed to create dataset in NestJS for project %s", project.id,
                    exc_info=True,
                )

        return self.project(project.id)

    def project(self, project_id: str) -> Project:
        return self._entry(project_id)[0]

    def reader(self, project_id: str) -> DatasetAdapter:
        return self._entry(project_id)[1]

    def report_signals(self, project_id: str, episode_index: int) -> ReportSignals:
        return build_report_signals(self.reader(project_id), episode_index)

    def export_dataset(
        self,
        project_id: str,
        format_id: str,
        episode_indexes: list[int],
        output_dir: str | None = None,
    ) -> ExportResult:
        output_base = self.artifact_root
        if output_dir and output_dir.strip():
            output_base = Path(_normalize_filesystem_path(output_dir)).expanduser().resolve()
            if output_base.exists() and not output_base.is_dir():
                raise ValueError("Export output directory must be a directory")

        output = output_base / f"{project_id}-{format_id}"
        if len(episode_indexes) == 1:
            output = output_base / f"{project_id}-episode-{episode_indexes[0]:06d}-{format_id}"
        return self._formats.export_dataset(
            adapter=self.reader(project_id),
            target_format=format_id,
            episode_indexes=episode_indexes,
            output_root=output,
        )

    def project_artifact_dir(self, project_id: str) -> Path:
        return self.artifact_root / "projects" / project_id

    # ── 归档: 质检通过的集 → 主站「数据表」里的一等文件 ────────────────
    #
    # 全走主站现成的上传链路 (temporaryAccess → PUT → upload/confirm), 而不是另开一条
    # 写入路径 —— 这样审计、权限、清理、归属全都是白拿的。代价是每集都得有一个
    # (文件名, mission) 唯一行, 所以文件名必须稳定: 见 archive_client.make_filename。

    def project_uuid(self, project_id: str) -> str | None:
        """主站 project_uuid。内存里没有就读 project.json —— 重启之后全靠它。"""
        self.project(project_id)
        known = self._project_uuids.get(project_id)
        if known:
            return known
        stored = self._project_meta_store(project_id).load().project_uuid
        if stored:
            self._project_uuids[project_id] = stored
        return stored

    def dataset_name(self, project_id: str) -> str:
        raw = self.project(project_id).dataset.path
        name = Path(raw).name if raw else ""
        if name:
            return name
        return self._project_meta_store(project_id).load().dataset_name or project_id

    def archive_state(self, project_id: str) -> ArchiveState:
        self.project(project_id)
        state = self._archive_store(project_id).load()
        return state or ArchiveState(dataset_name=self.dataset_name(project_id))

    def set_archive_mission(self, project_id: str, mission_uuid: str) -> ArchiveState:
        """记住这次选的 mission —— 之后的 sweep 就认它, 不必每次重选。"""
        self.project(project_id)
        mission_uuid = mission_uuid.strip()
        if not mission_uuid:
            raise ValueError("mission_uuid is required")
        state = self._archive_store(project_id).load() or ArchiveState()
        return self._archive_store(project_id).save(
            state.model_copy(
                update={
                    "mission_uuid": mission_uuid,
                    "dataset_name": state.dataset_name or self.dataset_name(project_id),
                }
            )
        )

    def missions(
        self, project_id: str, project_uuid: str | None, token: str
    ) -> list[dict[str, str]]:
        resolved = project_uuid or self.project_uuid(project_id)
        if not resolved:
            raise ValueError("RDS 未关联 RSLStudio 项目")
        return list_missions(resolved, token)

    def export_episode_file(self, project_id: str, episode_index: int) -> Path:
        """单集导出成一个 HDF5。``act_hdf5`` 只存 action/qpos/timestamp, 不含图像。"""
        return self.export_dataset(project_id, "act_hdf5", [episode_index]).output_path

    def archive_episodes(
        self,
        project_id: str,
        episode_indexes: list[int],
        *,
        mission_uuid: str,
        token: str,
        project_uuid: str | None = None,
        force: bool = False,
    ) -> list[dict[str, object]]:
        """归档给定的集。逐集返回 ``{episode_index, status, filename, file_uuid, error}``。

        status ∈ archived / failed / skipped。**逐集失败不抛异常**: 一集传不上去, 不该把
        同批其它集带下水, 更不该让发起它的那次质检操作跟着失败 —— 调用方只需面对一种形状。
        """
        self.project(project_id)
        indexes = sorted({int(index) for index in episode_indexes})
        if not indexes:
            return []
        mission_uuid = mission_uuid.strip()
        if not mission_uuid:
            raise ValueError("mission_uuid is required")
        if project_uuid:
            self._project_uuids[project_id] = project_uuid
            self._project_meta_store(project_id).update(project_uuid=project_uuid)

        summary = self.cleaning_summary(project_id)
        by_index = {result.episode_index: result for result in summary.results}
        dataset_name = self.dataset_name(project_id)

        with self._archive_lock(project_id):
            state = (
                self._archive_store(project_id).load() or ArchiveState()
            ).model_copy(update={"mission_uuid": mission_uuid, "dataset_name": dataset_name})
            results: list[dict[str, object]] = []
            for index in indexes:
                payload, entry = self._archive_one(
                    project_id,
                    index,
                    state,
                    by_index.get(index),
                    mission_uuid=mission_uuid,
                    token=token,
                    dataset_name=dataset_name,
                    force=force,
                )
                if entry is not None:
                    state = state.with_entry(entry)
                    self._archive_store(project_id).save(state)
                results.append(payload)
            return results

    def archive_passed(
        self,
        project_id: str,
        *,
        token: str | None,
        force: bool = False,
    ) -> list[dict[str, object]]:
        """「通过即传」的 sweep: 扫一遍所有 passed 的集, 传那些没传过或结果变过的。

        幂等靠 :attr:`ArchiveEntry.source_updated_at` ⇒ 连着调用不会重复上传。
        它挂在 approve / 自动评分的返回路径上, 所以**绝不抛**: 失败只记一条 warning。
        """
        try:
            if not token:
                # 没有 cookie 时 temporaryAccess 本来也会 401 —— 与其记一屋子 failed,
                # 不如根本不开始。
                return []
            state = self._archive_store(project_id).load()
            mission_uuid = state.mission_uuid if state else None
            if not mission_uuid:
                # 用户还没在界面上选过 mission。归到哪个任务下无从谈起, 静默跳过。
                return []
            summary = self.cleaning_summary(project_id)
            indexes = [result.episode_index for result in summary.results if result.status == "passed"]
            if not indexes:
                return []
            return self.archive_episodes(
                project_id, indexes, mission_uuid=mission_uuid, token=token, force=force
            )
        except Exception:
            logger.warning("归档 sweep 失败 (project=%s)", project_id, exc_info=True)
            return []

    def _archive_one(
        self,
        project_id: str,
        episode_index: int,
        state: ArchiveState,
        quality: EpisodeQualityResult | None,
        *,
        mission_uuid: str,
        token: str,
        dataset_name: str,
        force: bool,
    ) -> tuple[dict[str, object], ArchiveEntry | None]:
        filename = make_filename(dataset_name, episode_index)
        if quality is None:
            return self._archive_failure(episode_index, filename, mission_uuid, "该集还没有质检结果")

        previous = state.entry_for(episode_index)
        if (
            not force
            and previous is not None
            and previous.status == "archived"
            and previous.mission_uuid == mission_uuid
            and previous.source_updated_at == quality.updated_at
        ):
            return (
                {
                    "episode_index": episode_index,
                    "status": "skipped",
                    "filename": previous.filename,
                    "file_uuid": previous.file_uuid,
                    "error": None,
                },
                None,
            )

        # 文件名是稳定的 ⇒ 重传前先软删上一次的行, 把 (filename, missionUuid) 唯一索引腾出来。
        # 只在 mission 没变时删: 换了 mission 就是「再加一份到别处」, 原来那份不该动。
        # 删不掉也往下走 —— 真撞上了还有 _reclaim_filename 兜底。
        if (
            previous is not None
            and previous.file_uuid
            and previous.mission_uuid == mission_uuid
        ):
            try:
                delete_files([previous.file_uuid], mission_uuid, token)
            except Exception:
                logger.warning(
                    "归档: 软删旧文件 %s 失败, 继续重传", previous.file_uuid, exc_info=True
                )

        file_uuid: str | None = None
        try:
            local_path = self.export_episode_file(project_id, episode_index)
            access = request_temporary_access([filename], mission_uuid, token).get(filename)
            if not isinstance(access, TemporaryAccess):
                access = self._reclaim_filename(filename, mission_uuid, token) or access
            if not isinstance(access, TemporaryAccess):
                raise ArchiveTransportError(str(access or "temporaryAccess 未返回该项结果"))
            file_uuid = access.file_uuid
            md5 = put_object(local_path, access)
            confirm_upload(file_uuid, md5, token)
        except Exception as error:
            self._discard_orphan(file_uuid, mission_uuid, token)
            message = str(error) or error.__class__.__name__
            logger.warning("归档第 %s 集失败: %s", episode_index, message, exc_info=True)
            return self._archive_failure(episode_index, filename, mission_uuid, message)

        return (
            {
                "episode_index": episode_index,
                "status": "archived",
                "filename": filename,
                "file_uuid": file_uuid,
                "error": None,
            },
            ArchiveEntry(
                episode_index=episode_index,
                status="archived",
                filename=filename,
                mission_uuid=mission_uuid,
                file_uuid=file_uuid,
                md5=md5,
                source_updated_at=quality.updated_at,
                archived_at=utc_now(),
            ),
        )

    @staticmethod
    def _reclaim_filename(
        filename: str, mission_uuid: str, token: str
    ) -> TemporaryAccess | None:
        """撞 (filename, mission) 唯一索引时的兜底: 按名字找回旧行软删, 再换一次凭证。

        正常路径用不上 —— 重传前都按 archive_state 里的 uuid 删过了。这里兜的是
        「状态文件丢了」或「别人传过同名文件」: 宁可多一个来回, 也不要一集就此卡死。
        """
        try:
            stale = find_file_uuid(mission_uuid, filename, token)
            if not stale:
                return None
            delete_files([stale], mission_uuid, token)
            access = request_temporary_access([filename], mission_uuid, token).get(filename)
            return access if isinstance(access, TemporaryAccess) else None
        except Exception:
            logger.warning("归档: 回收同名旧文件 %s 失败", filename, exc_info=True)
            return None

    @staticmethod
    def _archive_failure(
        episode_index: int, filename: str, mission_uuid: str, message: str
    ) -> tuple[dict[str, object], ArchiveEntry]:
        return (
            {
                "episode_index": episode_index,
                "status": "failed",
                "filename": filename,
                "file_uuid": None,
                "error": message,
            },
            ArchiveEntry(
                episode_index=episode_index,
                status="failed",
                filename=filename,
                mission_uuid=mission_uuid,
                error=message,
                archived_at=utc_now(),
            ),
        )

    @staticmethod
    def _discard_orphan(file_uuid: str | None, mission_uuid: str, token: str) -> None:
        """PUT 挂在半路会留下一条 state=UPLOADING 的行 —— 它占着唯一索引, 顺手收拾掉。"""
        if not file_uuid:
            return
        try:
            cancel_upload([file_uuid], mission_uuid, token)
        except Exception:
            logger.warning("归档: 清理 UPLOADING 孤儿行 %s 失败", file_uuid, exc_info=True)

    def cleaning_summary(self, project_id: str) -> CleaningSummary:
        reader = self.reader(project_id)
        episodes = reader.list_episodes()
        existing = self._cleaning_store(project_id).load()
        if existing is not None and existing.scorer_version == self._scorer.scorer_version:
            return existing
        summary = build_summary(
            episodes,
            [],
            CleaningConfig(),
            self._scorer.scorer_version,
        )
        if existing is not None:
            return summary.model_copy(
                update={
                    "requires_rerun": True,
                    "previous_scorer_version": existing.scorer_version,
                }
            )
        return summary

    def benefit_report(self, project_id: str) -> BenefitReport:
        """修复收益只是 findings 的一个视图, 每次现算, 不落盘也不改 scorer_version。"""
        summary = self.cleaning_summary(project_id)
        return build_benefit_report(summary.results, total_episodes=summary.total)

    def vlm_settings(self, project_id: str) -> VlmSettings:
        self.project(project_id)
        return self._vlm_settings_store(project_id).load()

    def update_vlm_settings(self, project_id: str, settings: VlmSettings) -> VlmSettings:
        self.project(project_id)
        if "api_key" not in settings.model_fields_set:
            existing = self._vlm_settings_store(project_id).load()
            settings = settings.model_copy(update={"api_key": existing.api_key})
        return self._vlm_settings_store(project_id).save(settings)

    def run_cleaning(
        self,
        project_id: str,
        config: CleaningConfig,
        on_progress: ProgressCallback | None = None,
        filter_summary: FilterSummary | None = None,
    ) -> CleaningRun:
        episode_indexes = getattr(config, "episode_indexes", None)
        scoring_config = CleaningConfig.model_validate(
            config.model_dump(exclude={"episode_indexes"})
        )
        if config.review_threshold > config.pass_threshold:
            raise ValueError("review_threshold must be less than or equal to pass_threshold")
        if "vlm" in config.model_fields_set:
            scoring_config = scoring_config.model_copy(
                update={"vlm": self.update_vlm_settings(project_id, config.vlm)}
            )
        else:
            scoring_config = scoring_config.model_copy(update={"vlm": self.vlm_settings(project_id)})
        reader = self.reader(project_id)
        episodes = reader.list_episodes()
        if episode_indexes is not None:
            valid_indexes = {episode.episode_index for episode in episodes}
            invalid_indexes = sorted(set(episode_indexes) - valid_indexes)
            if invalid_indexes:
                raise ValueError(f"Episode indexes not found: {invalid_indexes}")
        previous = self._cleaning_store(project_id).load()
        previous_manual = {
            result.episode_index: result
            for result in (previous.results if previous else [])
            if result.source == "manual"
        }
        if filter_summary is None:
            filter_summary = self.run_filters(
                project_id,
                enabled_filter_stages=scoring_config.enabled_filter_stages,
            ).summary
        results = self._scorer.score_dataset(
            reader,
            scoring_config,
            episode_indexes,
            on_progress=on_progress,
            filter_summary=filter_summary,
        )
        if not config.overwrite_manual:
            results = [
                result.model_copy(
                    update={
                        "status": previous_manual[result.episode_index].status,
                        "source": "manual",
                        "review_note": previous_manual[result.episode_index].review_note,
                        # 留痕必须一起带过来: 它只存在于老结果里, 漏掉这一项, 重跑一次
                        # 「谁核验过、谁批的」就永久蒸发了 —— 而且悄无声息。
                        "review": previous_manual[result.episode_index].review,
                        "updated_at": previous_manual[result.episode_index].updated_at,
                    }
                )
                if result.episode_index in previous_manual
                else result
                for result in results
            ]
        if episode_indexes is not None and previous is not None:
            by_index = {result.episode_index: result for result in previous.results}
            by_index.update({result.episode_index: result for result in results})
            results = list(by_index.values())
        summary = build_summary(episodes, results, scoring_config, self._scorer.scorer_version)
        self._cleaning_store(project_id).save(summary)
        return CleaningRun(run_id=uuid4().hex[:12], status="succeeded", summary=summary)

    def run_pipeline(
        self,
        project_id: str,
        config: CleaningConfig,
        cleaning_progress: ProgressCallback | None = None,
        filters_progress: ProgressCallback | None = None,
    ) -> tuple[CleaningRun, FilterRun]:
        episode_indexes = getattr(config, "episode_indexes", None)
        filters = self.run_filters(
            project_id,
            on_progress=filters_progress,
            enabled_filter_stages=config.enabled_filter_stages,
            episode_indexes=episode_indexes,
        )
        cleaning = self.run_cleaning(
            project_id,
            config,
            on_progress=cleaning_progress,
            filter_summary=filters.summary,
        )

        # 结构化处理完成后，回写到 NestJS 数据库
        self._persist_to_nestjs(project_id, cleaning, filters)

        return cleaning, filters

    def update_episode_decision(
        self,
        project_id: str,
        episode_index: int,
        request: EpisodeDecisionRequest,
        actor: Actor | None = None,
    ) -> EpisodeQualityResult:
        reader = self.reader(project_id)
        reader.episode(episode_index)
        summary = self.cleaning_summary(project_id)
        by_index = {result.episode_index: result for result in summary.results}
        existing = by_index[episode_index]
        actor = actor or ANONYMOUS
        review = _advance_review(existing.review, request, actor)
        # 核验不改 status: 它只是「我看过了」, 不构成对数据的裁决。真要改 status 的是
        # 批准(收下)和驳回(剔除) —— 这样一集原本 passed 的数据不会被核验降级回 review。
        status = request.status
        if request.action == "approve":
            status = "passed"
        elif request.action == "reject":
            status = "excluded"
        updated = existing.model_copy(
            update={
                "status": status if status is not None else existing.status,
                "source": "manual",
                "review_note": request.note,
                "review": review,
                "updated_at": utc_now(),
            }
        )
        by_index[episode_index] = updated
        new_summary = build_summary(
            reader.list_episodes(),
            list(by_index.values()),
            summary.config,
            summary.scorer_version,
        )
        self._cleaning_store(project_id).save(new_summary)
        return updated

    def run_filters(
        self,
        project_id: str,
        on_progress: ProgressCallback | None = None,
        enabled_filter_stages: list[str] | None = None,
        episode_indexes: list[int] | None = None,
    ) -> FilterRun:
        self.project(project_id)
        filter_config = self.filter_config(project_id)
        if enabled_filter_stages is not None:
            filter_config = filter_config.model_copy(
                update={"enabled_filter_stages": enabled_filter_stages}
            )
        result = DatasetFilterService(self.reader(project_id), filter_config).run(
            on_progress=on_progress,
            episode_indexes=episode_indexes,
        )
        if episode_indexes is None:
            self._filter_summary_store(project_id).write_text(
                result.summary.model_dump_json(indent=2),
                encoding="utf-8",
            )
        return result

    def filter_summary(self, project_id: str) -> FilterSummary:
        self.project(project_id)
        store = self._filter_summary_store(project_id)
        if store.is_file():
            return FilterSummary.model_validate_json(store.read_text())
        return self._filter_service(project_id).summary()

    def filter_detail(self, project_id: str, stage_id: str, episode_index: int) -> FilterDetail:
        self.reader(project_id).episode(episode_index)
        allowed = {
            "visual_quality",
            "sudden_change",
            "state_action_alignment",
            "extreme_value",
            "kinematic_consistency",
            "orientation_alignment",
            "metadata_completeness",
            "multimodal_alignment",
        }
        if stage_id not in allowed:
            raise KeyError(f"Filter stage {stage_id!r} not found")
        return self._filter_service(project_id).detail(stage_id, episode_index)  # type: ignore[arg-type]

    def visual_quality_frame(
        self,
        project_id: str,
        episode_index: int,
        camera: str,
        frame: int,
        width: int,
    ) -> bytes:
        reader = self.reader(project_id)
        episode = reader.episode(episode_index)
        if camera not in episode.video_files:
            raise KeyError(f"Camera {camera!r} not found")
        if frame < 0 or frame >= episode.length:
            raise ValueError(
                f"Frame {frame} is outside episode range 0-{max(episode.length - 1, 0)}"
            )
        video_path = reader.root / episode.video_files[camera]
        if not video_path.is_file():
            raise KeyError(f"Video for camera {camera!r} not found")
        timestamp = float(episode.video_start_seconds.get(camera, 0.0))
        timestamp += frame / float(reader.metadata().fps)
        return extract_video_frame_jpeg(video_path, timestamp, width)

    def filter_config(self, project_id: str) -> FilterConfig:
        self.project(project_id)
        store = self._filter_config_store(project_id)
        if store.is_file():
            return FilterConfig.model_validate_json(store.read_text())
        config = FilterConfig(
            gripper_indices=infer_gripper_indices(self.reader(project_id)),
            kinematics=self._infer_kinematics_config(project_id),
        )
        self._save_filter_config(project_id, config)
        return config

    def update_filter_config(self, project_id: str, patch: FilterConfigPatch) -> FilterConfig:
        config = self.filter_config(project_id)
        update = {}
        if patch.gripper_indices is not None:
            update["gripper_indices"] = patch.gripper_indices
        if patch.kinematics is not None:
            update["kinematics"] = config.kinematics.model_copy(
                update=patch.kinematics.model_dump(exclude_unset=True)
            )
        if patch.visual_quality is not None:
            update["visual_quality"] = config.visual_quality.model_copy(
                update=patch.visual_quality.model_dump(exclude_unset=True)
            )
        if patch.time_sync is not None:
            update["time_sync"] = config.time_sync.model_copy(
                update=patch.time_sync.model_dump(exclude_unset=True)
            )
        if patch.metadata_completeness is not None:
            update["metadata_completeness"] = config.metadata_completeness.model_copy(
                update=patch.metadata_completeness.model_dump(exclude_unset=True)
            )
        updated = config.model_copy(update=update)
        self._save_filter_config(project_id, updated)
        self._remember_filter_config(project_id, updated)
        return updated

    def save_filter_urdf(self, project_id: str, filename: str, content: bytes) -> dict[str, str]:
        self.project(project_id)
        safe_name = Path(filename).name or "robot.urdf"
        if not safe_name.endswith(".urdf"):
            raise ValueError("URDF filename must end with .urdf")
        output = self.project_artifact_dir(project_id) / "filters" / "urdf" / safe_name
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(content)
        config = self.filter_config(project_id)
        updated_kinematics = config.kinematics.model_copy(update={"urdf_path": str(output)})
        updated = config.model_copy(update={"kinematics": updated_kinematics})
        self._save_filter_config(project_id, updated)
        self._remember_filter_config(project_id, updated)
        return {"filename": safe_name, "path": str(output)}

    def _persist_to_nestjs(
        self,
        project_id: str,
        cleaning: CleaningRun,
        filters: FilterRun,
    ) -> None:
        """回写结构化处理结果到 NestJS PostgreSQL 数据库。"""
        nestjs_dataset_uuid = self._nestjs_dataset_uuids.get(project_id)
        if not nestjs_dataset_uuid:
            return

        # 回写体的 dataset.projectUuid 是必填 UUID。没有它这一趟注定 400, 与其发出去再
        # 被宽 except 吞掉, 不如在这里就说明白。正常路径上它一定在(建项目时落过
        # project.json, 重启也能读回来)。
        project_uuid = self.project_uuid(project_id)
        if not project_uuid:
            logger.warning(
                "项目 %s 没有主站 project_uuid, 跳过结构化结果回写", project_id
            )
            return

        try:
            reader = self.reader(project_id)
            episodes = reader.list_episodes()
            save_structured_results(
                dataset_uuid=nestjs_dataset_uuid,
                episodes=episodes,
                cleaning_summary=cleaning.summary,
                filter_summary=filters.summary,
                project_uuid=project_uuid,
            )
        except Exception:
            import logging
            logging.getLogger(__name__).warning(
                "Failed to persist structured results to NestJS for project %s",
                project_id,
                exc_info=True,
            )

    def _entry(self, project_id: str) -> tuple[Project, DatasetAdapter]:
        try:
            return self._projects[project_id]
        except KeyError as error:
            raise KeyError(f"Project {project_id!r} not found") from error

    @staticmethod
    def _normalize_user_path(path: str) -> str:
        normalized = path.strip()
        if len(normalized) >= 2 and normalized[0] == normalized[-1] and normalized[0] in {"'", '"'}:
            normalized = normalized[1:-1].strip()
        return normalized

    def _cleaning_store(self, project_id: str) -> CleaningStateStore:
        return CleaningStateStore(self.project_artifact_dir(project_id) / "cleaning_state.json")

    def _archive_store(self, project_id: str) -> ArchiveStateStore:
        return ArchiveStateStore(self.project_artifact_dir(project_id) / "archive_state.json")

    def _project_meta_store(self, project_id: str) -> ProjectMetaStore:
        return ProjectMetaStore(self.project_artifact_dir(project_id) / "project.json")

    def _archive_lock(self, project_id: str) -> threading.Lock:
        with self._locks_guard:
            return self._archive_locks.setdefault(project_id, threading.Lock())

    def _vlm_settings_store(self, project_id: str) -> VlmSettingsStore:
        return VlmSettingsStore(self.project_artifact_dir(project_id) / "vlm_settings.json")

    def _filter_service(self, project_id: str) -> DatasetFilterService:
        return DatasetFilterService(self.reader(project_id), self.filter_config(project_id))

    def _filter_config_store(self, project_id: str) -> Path:
        return self.project_artifact_dir(project_id) / "filter_config.json"

    def _filter_summary_store(self, project_id: str) -> Path:
        return self.project_artifact_dir(project_id) / "filter_summary.json"

    def _infer_kinematics_config(self, project_id: str) -> FilterKinematicsConfig:
        metadata = self.project(project_id).dataset
        motor_names = feature_dim_names(metadata.features, "observation.state")
        if (
            metadata.format == "robomimic_hdf5"
            and metadata.robot_type.lower() == "panda"
            and len(motor_names) >= 10
            and motor_names[:7] == [f"panda_joint{index}" for index in range(1, 8)]
        ):
            urdf_path = Path(__file__).resolve().parents[3] / "data" / "urdf" / "panda_bullet.urdf"
            if urdf_path.is_file():
                return FilterKinematicsConfig(
                    urdf_path=str(urdf_path),
                    end_effector_link="panda_grasptarget",
                    joint_names=[f"panda_joint{index}" for index in range(1, 8)],
                    joint_state_indices=list(range(7)),
                    eef_position_indices=[7, 8, 9],
                    position_tolerance=0.02,
                    resolve_tcp_offset=True,
                )
        return FilterKinematicsConfig()

    def _save_filter_config(self, project_id: str, config: FilterConfig) -> None:
        path = self._filter_config_store(project_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(config.model_dump(mode="json"), indent=2), encoding="utf-8")

    def _remember_filter_config(self, project_id: str, config: FilterConfig) -> None:
        project, reader = self._entry(project_id)
        self._projects[project_id] = (project.model_copy(update={"filter_config": config}), reader)
