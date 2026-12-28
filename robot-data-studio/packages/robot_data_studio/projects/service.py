from __future__ import annotations

import json
import hashlib
import io
import logging
import math
import threading
import zipfile
from collections.abc import Iterable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any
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
from robot_data_studio.audit import provenance
from robot_data_studio.formats import ExportResult, FormatRegistry
from robot_data_studio.formats.models import DatasetAdapter
from robot_data_studio.lerobot.reader import LeRobotDatasetReader
from robot_data_studio.identity import Actor
from robot_data_studio.lerobot.features import feature_dim_names
from robot_data_studio.quality import (
    BenefitReport,
    BudgetPausedError,
    CleaningConfig,
    CleaningRun,
    CleaningSummary,
    CostSettings,
    EpisodeDecisionRequest,
    EpisodeQualityResult,
    EpisodeQualityScorer,
    EpisodeReview,
    FieldRuleProfile,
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
from robot_data_studio.quality.artifact_reader import (
    ConvertedFinding,
    load_filter_summary_artifact,
)
from robot_data_studio.quality.audit_adapter import EventContext, converted_finding_to_dict
from robot_data_studio.quality.model_governance import GateConfigStore
from robot_data_studio.quality.motioncore_signals import MotionCoreSignalStore
from robot_data_studio.quality.field_dictionary import (
    DICTIONARY_REFERENCE_KEYS,
    FieldDictionary,
    FieldDictionaryResolution,
    FieldDictionaryStore,
    resolve_dictionary_reference,
)
from robot_data_studio.quality.filter_models import (
    FilterCheckReport,
    MultiModalAlignmentConfig,
    not_run_check_results,
)
from robot_data_studio.quality.check_run_reader import (
    CheckRunReadResult,
    load_check_run_artifact,
)
from robot_data_studio.quality.filter_service import (
    DatasetFilterService,
    ProgressCallback,
    infer_gripper_indices,
)
from robot_data_studio.quality.models import (
    BudgetContinuation,
    CleaningStatus,
    ReviewAction,
    utc_now,
)
from robot_data_studio.quality.multimodal_alignment import MultimodalAlignmentEvaluation
from robot_data_studio.quality.review_trace import (
    ReviewTraceParts,
    build_review_trace_parts,
    finding_matches_episode,
)
from robot_data_studio.quality.store import (
    BudgetContinuationStore,
    CleaningConfigVersionStore,
    CleaningStateStore,
    CostSettingsStore,
    VlmSettingsStore,
    build_summary,
    continuation_filename,
)
from robot_data_studio.quality.visual_quality import extract_video_frame_jpeg
from robot_data_studio.reports import ReportSignals, build_report_signals
from robot_data_studio.sidecar_notes import load_sidecar_notes

from . import decision_gate, provenance_boundary
from .archive_evidence import (
    ArchiveBundle,
    ArchiveEvidenceError,
    ArchiveEvidenceStore,
    assemble_archive_bundle,
    canonical_bytes,
    validate_archive_report,
    validate_bundle_manifest,
    validate_provenance_member,
)
from .archive_state import (
    ArchiveEntry,
    ArchiveState,
    ArchiveStateStore,
    ProjectMetaStore,
    archive_idempotent,
)
from .models import (
    ExportOptions,
    Project,
    SidecarIssue,
    SidecarNote,
    SidecarNotesResponse,
)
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

_EXPORT_REQUIRED_SIGNALS = ("observation.state", "action")


def _is_uuid(value: str) -> bool:
    try:
        UUID(value)
    except (AttributeError, TypeError, ValueError):
        return False
    return True


def _build_stage_decision(
    *,
    action: ReviewAction,
    actor: Actor,
    request: EpisodeDecisionRequest,
    trace: ReviewTraceParts | None,
    effective_status: CleaningStatus | None,
    gate_denial_reasons: tuple[str, ...],
) -> StageDecision:
    return StageDecision(
        action=action,
        actor=actor,
        at=utc_now(),
        note=request.note,
        basis_event_ids=list(trace.basis_event_ids) if trace else [],
        resolution_refs=list(request.resolution_refs or []),
        basis_events=list(trace.basis_events) if trace else [],
        producer_snapshots=list(trace.producer_snapshots) if trace else [],
        vlm_snapshot=trace.vlm_snapshot if trace else None,
        effective_status=effective_status,
        gate_denial_reasons=list(gate_denial_reasons),
    )


def _advance_review(
    current: EpisodeReview | None,
    request: EpisodeDecisionRequest,
    actor: Actor,
    *,
    trace: ReviewTraceParts | None = None,
    effective_status: CleaningStatus | None = None,
    gate_denial_reasons: tuple[str, ...] = (),
) -> EpisodeReview:
    review = current or EpisodeReview()
    if request.action is None:
        # 老接口: 一次直接裁决, 记进 manual 槽。"excluded" 以外的取值都算收下。
        decision = _build_stage_decision(
            action="reject" if request.status == "excluded" else "approve",
            actor=actor,
            request=request,
            trace=trace,
            effective_status=effective_status,
            gate_denial_reasons=gate_denial_reasons,
        )
        return review.model_copy(update={"manual": decision})

    stage = review.stage
    if request.action not in _ALLOWED_ACTIONS[stage]:
        raise ReviewTransitionError(f"Cannot {request.action} an episode under review {stage!r}")
    decision = _build_stage_decision(
        action=request.action,
        actor=actor,
        request=request,
        trace=trace,
        effective_status=effective_status,
        gate_denial_reasons=gate_denial_reasons,
    )
    if request.action == "verify":
        return review.model_copy(update={"verification": decision})
    if request.action == "approve":
        return review.model_copy(update={"approval": decision})
    # 驳回落在「走到哪一段才否掉的」那个槽位, 否则分不清是核验否掉还是批准否掉。
    slot = "verification" if stage == "pending" else "approval"
    return review.model_copy(update={slot: decision})


def _append_gate_reasons(note: str | None, reasons: tuple[str, ...]) -> str:
    """Add a compact gate explanation without dropping an existing review note."""
    detail = "passed gate denied: " + "; ".join(reasons)
    return f"{note}; {detail}" if note else detail


def _matches_review_selector(selector: Mapping[str, object], item: Mapping[str, object]) -> bool:
    kind = selector.get("kind")
    value = selector.get("value")
    resolved = selector.get("resolved")
    if not isinstance(resolved, Mapping):
        return False
    if kind == "event":
        return item.get("item_kind") == "event" and item.get("code") == resolved.get("code")
    if kind == "category":
        return item.get("item_kind") == "event" and item.get("category") == resolved.get("category")
    if kind == "severity":
        return item.get("item_kind") == "event" and item.get("severity") in resolved.get("matched_severities", [])
    if kind == "finding":
        return item.get("item_kind") == "finding" and item.get("type") == value
    if kind == "mistake":
        return item.get("item_kind") == "mistake" and item.get("type") == value
    return item.get("type") == value or item.get("code") == value


class ReviewAuthenticationError(Exception):
    """Raised when an unauthenticated caller attempts to change review state."""


def _normalize_filesystem_path(path: str) -> str:
    stripped = path.strip()
    if len(stripped) >= 2 and stripped[0] == stripped[-1] and stripped[0] in {"'", '"'}:
        return stripped[1:-1].strip()
    return stripped


def _optional_declaration_text(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


class ProjectService:
    def __init__(self, artifact_root: Path) -> None:
        self.artifact_root = artifact_root.resolve()
        self.artifact_root.mkdir(parents=True, exist_ok=True)
        self._projects: dict[str, tuple[Project, DatasetAdapter]] = {}
        self._project_uuids: dict[str, str] = {}  # rds_project_id → rslstudio_project_uuid
        self._nestjs_dataset_uuids: dict[str, str] = {}  # rds_project_id → nestjs_dataset_uuid
        self._artifact_project_ids: dict[str, str] = {}
        self._scorer = EpisodeQualityScorer()
        self._formats = FormatRegistry.default()
        # 一把项目锁盖住整批归档: 手点「归档」和后台 sweep 不会同时去传同一个
        # (文件名, mission) —— 那会撞主站的唯一索引, 也会互相删掉对方的行。
        self._archive_locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()
        self._timeline_summaries: dict[str, dict[int, dict]] = {}
        self._labeling: object | None = None
        # 预算暂停后的显式继续以磁盘记录为准; 这里的字典只是进程内快照, 便于兼容旧调用。
        self._budget_continuations: dict[str, dict[str, object]] = {}
        self._budget_continuation_locks: dict[str, threading.Lock] = {}

    def formats(self):
        return self._formats.list_formats()

    def probe_dataset(self, path: str) -> str | None:
        """Return the format ID if *path* is a valid dataset, else None."""
        return self._formats.probe_dataset(path)

    def create(
        self,
        path: str,
        format_hint: str | None = None,
        project_uuid: str | None = None,
        *,
        scene: str | None = None,
        task_version: str | None = None,
        generator_version: str | None = None,
        dataset_uuid: str | None = None,
        task_uuid: str | None = None,
        source_type: str | None = None,
        source_ref: dict[str, object] | None = None,
        artifact_project_id: str | None = None,
        archive_mission_uuid: str | None = None,
    ) -> Project:
        path = self._normalize_user_path(path)
        if not path:
            raise ValueError("Dataset path is required")
        # project_uuid 是从 query string 直接收进来的, 主站那边的 ``@IsUUID()`` 只认 36 位
        # 标准 uuid。非 uuid 的值(手输、脚本传了 RDS 自己的 id)会一路飘到 NestJS 吃一个 400,
        # 再被下面那个宽 except 吞成一行 warning —— 结果是项目建出来了、主站却没有对应的
        # dataset 行, 两边静默对不上。在门口拦住, ValueError 由 main.py 变成 400 带原话。
        if project_uuid and not _is_uuid(project_uuid):
            raise ValueError(f"project_uuid 不是合法的 uuid: {project_uuid!r}")
        if dataset_uuid and not _is_uuid(dataset_uuid):
            raise ValueError(f"dataset_uuid 不是合法的 uuid: {dataset_uuid!r}")
        if task_uuid and not _is_uuid(task_uuid):
            raise ValueError(f"task_uuid 不是合法的 uuid: {task_uuid!r}")
        if artifact_project_id and (
            "/" in artifact_project_id or "\\" in artifact_project_id
        ):
            raise ValueError("artifact_project_id must be a single path segment")
        reader = self._formats.open_dataset(path, format_hint=format_hint)
        project = Project(
            id=dataset_uuid or uuid4().hex[:12],
            dataset=reader.metadata(),
            scene=_optional_declaration_text(scene),
            task_version=_optional_declaration_text(task_version),
            generator_version=_optional_declaration_text(generator_version),
        )
        if artifact_project_id:
            self._artifact_project_ids[project.id] = artifact_project_id
        self.project_artifact_dir(project.id).mkdir(parents=True, exist_ok=True)
        if isinstance(reader, LeRobotDatasetReader):
            reader.configure_motioncore_signals(
                self.project_artifact_dir(project.id) / "motioncore-signals"
            )
        self._projects[project.id] = (project, reader)
        self._remember_filter_config(project.id, self.filter_config(project.id))
        # 上传时声明过的来源, 到这里才算真正落到项目上 —— 必须按路径认领, 而不是
        # 挂在某个占位作用域里等一个永远不会来的 project_id。
        self._adopt_upload_provenance(project.id, path)
        if project.generator_version is None:
            derived_generator_version = self._derived_generator_version(project.id)
            if derived_generator_version is not None:
                project = project.model_copy(
                    update={"generator_version": derived_generator_version}
                )
                self._projects[project.id] = (project, reader)

        dataset_name = Path(path).name or path
        # 这几个都得活得比这个进程久: 归档用的文件名由 dataset_name 派生(换成随机的
        # project_id 就等于在数据表里堆重复行), project_uuid 丢了就查不到项目归属。
        self._project_meta_store(project.id).update(
            dataset_name=dataset_name,
            project_uuid=project_uuid,
            scene=project.scene,
            task_version=project.task_version,
            generator_version=project.generator_version,
            dataset_path=path,
            format_hint=format_hint,
            dataset_uuid=dataset_uuid,
            task_uuid=task_uuid,
            source_type=source_type,
            source_ref=source_ref,
            artifact_project_id=artifact_project_id,
            archive_mission_uuid=archive_mission_uuid,
        )

        # 如果提供了 RSLStudio project_uuid，关联并写入 NestJS 数据库
        if dataset_uuid:
            self._nestjs_dataset_uuids[project.id] = dataset_uuid
        if project_uuid:
            self._project_uuids[project.id] = project_uuid
            dataset_provenance = self._dataset_provenance(project.id)
            if dataset_uuid:
                logger.info(
                    "Collection task already registered dataset %s; skipped duplicate NestJS create",
                    dataset_uuid,
                )
            elif dataset_provenance is None:
                # 主站 createDataset 对 dataset 来源同样是硬要求, 且不接受 unclassified。
                # 没声明来源时发出去必然 400, 再被下面这条 except 吞成一行 warning ——
                # 不如当场说清: 数据集未注册, 声明来源后重建项目才会注册。
                logger.warning(
                    "项目 %s 没有已声明的来源, 跳过 NestJS 数据集注册 "
                    "(主站拒绝 unclassified 的新写入)",
                    project.id,
                )
            else:
                try:
                    result = create_rds_dataset(
                        name=dataset_name,
                        path=path,
                        metadata=reader.metadata(),
                        project_uuid=project_uuid,
                        provenance=dataset_provenance,
                        scene=project.scene,
                        task_version=project.task_version,
                        generator_version=project.generator_version,
                    )
                    self._nestjs_dataset_uuids[project.id] = result.get("uuid", "")
                except Exception:
                    logger.warning(
                        "Failed to create dataset in NestJS for project %s",
                        project.id,
                        exc_info=True,
                    )

        return self.project(project.id)

    def project(self, project_id: str) -> Project:
        return self._entry(project_id)[0]

    def reader(self, project_id: str) -> DatasetAdapter:
        return self._entry(project_id)[1]

    def sidecar_notes(
        self, project_id: str, episode_index: int | None = None
    ) -> SidecarNotesResponse:
        reader = self.reader(project_id)
        if episode_index is not None:
            reader.episode(episode_index)
        result = load_sidecar_notes(reader.root, episode_index=episode_index)
        return SidecarNotesResponse(
            notes=[
                SidecarNote(
                    source_path=note.source_path,
                    source_sha256=note.source_sha256,
                    scope=note.scope,
                    episode_index=note.episode_index,
                    format=note.format,
                    text=note.text,
                    frame=note.frame,
                    start_seconds=note.start_seconds,
                    end_seconds=note.end_seconds,
                    camera=note.camera,
                    extra_fields=dict(note.extra_fields),
                )
                for note in result.notes
            ],
            issues=[
                SidecarIssue(
                    source_path=issue.source_path,
                    reason=issue.reason,
                    line=issue.line,
                )
                for issue in result.issues
            ],
        )

    def report_signals(self, project_id: str, episode_index: int) -> ReportSignals:
        return build_report_signals(self.reader(project_id), episode_index)

    def export_dataset(
        self,
        project_id: str,
        format_id: str,
        episode_indexes: list[int],
        output_dir: str | None = None,
        export_options: ExportOptions | None = None,
    ) -> ExportResult:
        output_base = self.artifact_root
        if output_dir and output_dir.strip():
            output_base = Path(_normalize_filesystem_path(output_dir)).expanduser().resolve()
            if output_base.exists() and not output_base.is_dir():
                raise ValueError("Export output directory must be a directory")

        output = output_base / f"{project_id}-{format_id}"
        if len(episode_indexes) == 1:
            output = output_base / f"{project_id}-episode-{episode_indexes[0]:06d}-{format_id}"

        options = export_options or ExportOptions()
        by_index = {
            record["episode_index"]: record for record in self.provenance_index(project_id)
        }
        episodes = [
            by_index[index]
            for index in sorted({int(value) for value in episode_indexes})
            if index in by_index
        ]
        decision = provenance_boundary.build_export_decision(
            episodes,
            _EXPORT_REQUIRED_SIGNALS,
            confirm_non_real=options.confirm_non_real_export,
            actor_id=options.actor_id,
            destination=str(output),
            artifact_root=self.artifact_root,
        )
        if not decision.allowed:
            raise ValueError("; ".join(decision.reasons))

        # Every selected episode keeps its own resolved provenance record. A single
        # episode can carry it verbatim at the root; a multi-episode export writes
        # each episode's origin/ref/hash onto its own file (act_hdf5) or demo group
        # (robomimic_hdf5), with an aggregate dataset origin at the root. It must
        # never silently become "no provenance at all".
        provenance_by_episode = {
            record["episode_index"]: record for record in episodes
        }
        single_provenance = episodes[0] if len(episodes) == 1 else None
        return self._formats.export_dataset(
            adapter=self.reader(project_id),
            target_format=format_id,
            episode_indexes=episode_indexes,
            output_root=output,
            provenance=single_provenance,
            provenance_by_episode=provenance_by_episode,
        )

    def project_artifact_dir(self, project_id: str) -> Path:
        artifact_id = self._artifact_project_ids.get(project_id, project_id)
        return self.artifact_root / "projects" / artifact_id

    def remember_timeline_summary(self, project_id: str, episode_index: int, summary: dict) -> None:
        """Keep a discriminator-tagged timeline summary for the subtasks JSONB channel."""
        self._timeline_summaries.setdefault(project_id, {})[episode_index] = summary

    def provenance_index(
        self, project_id: str, *, profile: str | None = None
    ) -> list[dict]:
        """Resolve stored provenance sidecars to the dataset's episodes.

        A legacy episode without a validated sidecar stays unclassified; no
        origin or signal derivation is inferred for it. ``profile`` is a
        validated read selector; v2 has no registered field mapping, so it
        never relabels legacy episodes and v1 sidecars stay v1.
        """
        provenance.normalize_provenance_profile(profile)
        self.project(project_id)
        sidecar_dir = self.project_artifact_dir(project_id) / "provenance"
        bindings: dict[str, provenance_boundary.ProvenanceBinding] = {}
        dataset_binding: provenance_boundary.ProvenanceBinding | None = None
        if sidecar_dir.is_dir():
            for path in sorted(sidecar_dir.glob("*.json")):
                binding = provenance_boundary.load_provenance_binding(path, path.stem)
                if binding is None:
                    continue
                if binding.document.get("asset_type") == "dataset":
                    # 上传声明是数据集级的: 它覆盖该数据集的所有 episode, 单集
                    # 工件仍然优先(见下面的查找顺序)。
                    if dataset_binding is None:
                        dataset_binding = binding
                    continue
                asset_id = binding.document.get("asset_id")
                if isinstance(asset_id, str) and asset_id:
                    bindings[asset_id] = binding

        records: list[dict] = []
        for episode in self.reader(project_id).list_episodes():
            episode_id = str(episode.episode_index)
            binding = bindings.get(episode_id)
            if binding is None and dataset_binding and dataset_binding.origin != "mixed":
                binding = dataset_binding
            if binding is None:
                records.append(
                    {
                        "episode_index": episode.episode_index,
                        "episode_id": episode_id,
                        "origin": "unclassified",
                        "provenance_sha256": None,
                        "signal_derivations": {},
                    }
                )
                continue
            derivations = {
                signal["signal"]: signal["derivation"]
                for signal in binding.document.get("signals", [])
                if isinstance(signal, dict)
                and isinstance(signal.get("signal"), str)
                and isinstance(signal.get("derivation"), str)
            }
            records.append(
                {
                    "episode_index": episode.episode_index,
                    "episode_id": episode_id,
                    "origin": binding.origin,
                    "provenance_sha256": binding.provenanceSha256,
                    "signal_derivations": derivations,
                    "provenance_ref": binding.provenanceRef,
                    "provenance_document": binding.document,
                }
            )
        return records

    def training_provenance(
        self, dataset_path: str, *, profile: str | None = None
    ) -> list[dict]:
        """Resolve all episodes for an open project with this exact dataset path."""
        target = Path(dataset_path).expanduser().resolve()
        matches = [
            project_id for project_id, (project, _) in self._projects.items()
            if Path(project.dataset.path).expanduser().resolve() == target
        ]
        if len(matches) != 1:
            return []
        return self.provenance_index(matches[0], profile=profile)

    def provenance_action_sources(
        self,
        project_id: str,
        *,
        action_signals: Iterable[str] | None = None,
    ) -> list[dict[str, object]]:
        """Build the read-only episode action-source summary view.

        Signal-level derivations stay authoritative and are copied verbatim;
        the summary is derived on demand and never written back to sidecars.
        """
        metadata = self.project(project_id).dataset
        if action_signals is None:
            signals = tuple(
                sorted(
                    key
                    for key in metadata.features
                    if isinstance(key, str)
                    and (key == "action" or key.endswith(".action"))
                )
            )
        else:
            if isinstance(action_signals, str):
                raise ValueError(
                    "action_signals must be an iterable of signal paths, not a string"
                )
            try:
                signals = tuple(action_signals)
            except TypeError as error:
                raise ValueError(
                    "action_signals must be an iterable of signal paths"
                ) from error

        view: list[dict[str, object]] = []
        for record in self.provenance_index(project_id):
            derivations = record.get("signal_derivations", {})
            if not isinstance(derivations, Mapping):
                derivations = {}
            normalized_derivations = {
                signal: derivation
                for signal, derivation in derivations.items()
                if isinstance(signal, str) and isinstance(derivation, str)
            }
            view.append(
                {
                    "episode_index": record["episode_index"],
                    "episode_id": record["episode_id"],
                    "origin": record["origin"],
                    "provenance_ref": record.get("provenance_ref"),
                    "provenance_sha256": record.get("provenance_sha256"),
                    "signal_derivations": normalized_derivations,
                    "action_signals": list(signals),
                    "action_source": provenance.summarize_action_source(
                        normalized_derivations,
                        action_signals=signals,
                    ),
                }
            )
        return view

    def _dataset_provenance(self, project_id: str) -> dict[str, object] | None:
        """Aggregate the project's episode declarations into a dataset declaration.

        ``None`` means the dataset has no declared origin (no sidecars, or any
        legacy ``unclassified`` episode): RDS cannot label it, and the main site
        rejects ``unclassified`` on new writes, so there is nothing to register.
        """
        records = self.provenance_index(project_id)
        origins = {record["origin"] for record in records}
        if not origins or "unclassified" in origins:
            return None
        origin = next(iter(origins)) if len(origins) == 1 else "mixed"
        pairs = {
            (record.get("provenance_ref"), record.get("provenance_sha256"))
            for record in records
        }
        ref: object = None
        sha256: object = None
        if len(pairs) == 1:
            ref, sha256 = next(iter(pairs))
        return {"origin": origin, "provenance_ref": ref, "provenance_sha256": sha256}

    def _derived_generator_version(self, project_id: str) -> str | None:
        """Derive one generator version from declared provenance; ambiguity stays unrecorded."""
        versions: set[str] = set()
        for record in self.provenance_index(project_id):
            document = record.get("provenance_document")
            if not isinstance(document, Mapping):
                continue
            generators = document.get("generators")
            if not isinstance(generators, list):
                continue
            for generator in generators:
                if not isinstance(generator, Mapping):
                    continue
                version = generator.get("version")
                if isinstance(version, str) and version.strip():
                    versions.add(version.strip())
        if len(versions) == 1:
            return next(iter(versions))
        return None

    def bind_upload_provenance(
        self,
        destination: str,
        origin: str,
        provenance_json: str | None = None,
        signals_json: str | None = None,
        *,
        asset_id: str | None = None,
    ) -> provenance_boundary.ProvenanceBinding:
        """Validate an upload declaration before the upload bytes are written.

        ``destination`` is the path the upload will actually live at (after any
        rename-on-collision), because that is the path the project is later
        created from.  Storing the declaration per destination is what lets
        :meth:`create` adopt it into the project's provenance scope; writing to a
        fixed placeholder scope made it unreadable by ``provenance_index``.
        """
        raw_destination = destination.strip() if isinstance(destination, str) else ""
        if not raw_destination:
            raise ValueError("destination: must be a filesystem path")
        target = Path(raw_destination).expanduser().resolve()
        binding = provenance_boundary.validate_upload_declaration(
            origin,
            provenance_json=provenance_json,
            signals_json=signals_json,
            asset_id=asset_id or target.name,
            artifact_dir=self._upload_provenance_dir(),
            document_ref=f"upload:{target}#provenance_json",
        )
        self._remember_upload_provenance(target, binding)
        return binding

    def _adopt_upload_provenance(self, project_id: str, dataset_path: str) -> None:
        """Move the declaration bound to this dataset path into the project scope."""
        entry = self._upload_provenance_entry(dataset_path)
        if entry is None:
            return
        loaded = provenance_boundary.load_provenance_binding(
            entry["provenance_ref"], entry["provenance_sha256"]
        )
        if loaded is None:
            logger.warning(
                "上传 provenance 工件已失效 (%s), 项目 %s 保持未分类",
                entry["provenance_ref"],
                project_id,
            )
            return
        try:
            provenance_boundary.persist_provenance_binding(
                loaded.document, self.project_artifact_dir(project_id) / "provenance"
            )
        except (OSError, ValueError) as error:
            logger.warning(
                "项目 %s 认领上传 provenance 失败: %s", project_id, error, exc_info=True
            )

    def _upload_provenance_dir(self) -> Path:
        return self.artifact_root / "uploads" / "provenance"

    def _upload_provenance_index(self) -> dict[str, dict[str, str]]:
        path = self._upload_provenance_dir() / "index.json"
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        if not isinstance(raw, dict):
            return {}
        return {
            str(destination): entry
            for destination, entry in raw.items()
            if isinstance(entry, dict)
            and isinstance(entry.get("provenance_ref"), str)
            and isinstance(entry.get("provenance_sha256"), str)
        }

    def _upload_provenance_entry(self, dataset_path: str) -> dict[str, str] | None:
        try:
            target = str(Path(dataset_path).expanduser().resolve())
        except (OSError, ValueError, TypeError):
            return None
        return self._upload_provenance_index().get(target)

    def _remember_upload_provenance(
        self, destination: Path, binding: provenance_boundary.ProvenanceBinding
    ) -> None:
        path = self._upload_provenance_dir() / "index.json"
        index = self._upload_provenance_index()
        index[str(destination)] = {
            "asset_id": str(binding.document.get("asset_id", destination.name)),
            "origin": binding.origin,
            "provenance_ref": binding.provenanceRef,
            "provenance_sha256": binding.provenanceSha256,
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(index, indent=2, sort_keys=True), encoding="utf-8"
        )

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

    def archive_mission_uuid(self, project_id: str) -> str | None:
        self.project(project_id)
        state = self._archive_store(project_id).load()
        if state and state.mission_uuid:
            return state.mission_uuid
        return self._project_meta_store(project_id).load().archive_mission_uuid

    def collection_task_uuid(self, project_id: str) -> str | None:
        self.project(project_id)
        return self._project_meta_store(project_id).load().task_uuid

    def set_archive_mission(self, project_id: str, mission_uuid: str) -> ArchiveState:
        """记住这次选的 mission —— 之后的 sweep 就认它, 不必每次重选。"""
        self.project(project_id)
        mission_uuid = mission_uuid.strip()
        if not mission_uuid:
            raise ValueError("mission_uuid is required")
        state = self._archive_store(project_id).load() or ArchiveState()
        self._project_meta_store(project_id).update(archive_mission_uuid=mission_uuid)
        return self._archive_store(project_id).save(
            state.model_copy(
                update={
                    "mission_uuid": mission_uuid,
                    "dataset_name": state.dataset_name or self.dataset_name(project_id),
                }
            )
        )

    def verify_archive_evidence(
        self, project_id: str, episode_index: int
    ) -> dict[str, object]:
        """Re-verify one archived episode's stored evidence bundle without mutation."""
        self.project(project_id)
        self.reader(project_id).episode(episode_index)
        state = self.archive_state(project_id)
        entry = state.entry_for(episode_index)
        if entry is None:
            raise KeyError(
                f"archive record not found for project {project_id} episode {episode_index}"
            )
        base: dict[str, object] = {
            "episode_index": episode_index,
            "bundle_status": entry.bundle_status,
            "bundle_ref": entry.bundle_ref,
            "bundle_sha256": entry.bundle_sha256,
            "manifest": None,
            "members": [],
        }
        if entry.bundle_status == "legacy_unverified":
            return {
                **base,
                "bundle_status": "legacy_unverified",
                "verification": {
                    "valid": False,
                    "errors": ["legacy archive record has no evidence bundle"],
                },
            }
        if entry.bundle_ref is None or entry.bundle_sha256 is None:
            message = (
                entry.bundle_error
                or entry.error
                or "archive record has no complete evidence bundle"
            )
            return {
                **base,
                "bundle_status": "incomplete",
                "verification": {"valid": False, "errors": [message]},
            }

        errors: list[str] = []
        if entry.status != "archived":
            errors.append("bundle: archive entry is not archived")
        for field_name in (
            "mission_uuid",
            "qualityVersion",
            "label_version",
            "label_package_ref",
            "provenanceSha256",
            "archived_at",
        ):
            if getattr(entry, field_name) in (None, ""):
                errors.append(f"bundle: archive context {field_name} is missing")
        episode_id = f"{project_id}/ep-{episode_index}"
        store = ArchiveEvidenceStore(self.artifact_root)
        manifest: dict[str, object] | None = None
        try:
            data = store.read_bytes(
                entry.bundle_ref,
                expected_sha256=entry.bundle_sha256,
                label="bundle manifest",
            )
            manifest = validate_bundle_manifest(
                data,
                expected_sha256=entry.bundle_sha256,
                project_id=project_id,
                episode_index=episode_index,
                episode_id=episode_id,
                mission_uuid=entry.mission_uuid,
                quality_version=entry.qualityVersion,
                label_version=entry.label_version,
                provenance_sha256=entry.provenanceSha256,
                archived_at=entry.archived_at,
            )
        except ArchiveEvidenceError as error:
            errors.append(str(error))

        member_results: list[dict[str, object]] = []
        if manifest is not None:
            members = manifest.get("members")
            if isinstance(members, Mapping):
                roles = ["audit_report", "label_package", "provenance"]
                if "motioncore" in members:
                    roles.append("motioncore")
                for role in roles:
                    raw_member = members.get(role)
                    member = raw_member if isinstance(raw_member, Mapping) else {}
                    if role == "audit_report":
                        member_errors = self._verify_audit_report_member(
                            store,
                            member,
                            project_id=project_id,
                            episode_index=episode_index,
                            episode_id=episode_id,
                            quality_version=entry.qualityVersion,
                        )
                    elif role == "label_package":
                        member_errors = self._verify_label_package_member(
                            member,
                            project_id=project_id,
                            episode_index=episode_index,
                            entry=entry,
                        )
                    elif role == "provenance":
                        member_errors = self._verify_provenance_member(store, member)
                    else:
                        member_errors = self._verify_motioncore_member(
                            store,
                            member,
                            episode_index=episode_index,
                        )
                    member_results.append(
                        {
                            "role": role,
                            "ref": member.get("ref"),
                            "sha256": member.get("sha256"),
                            "valid": not member_errors,
                            "errors": member_errors,
                        }
                    )
                    errors.extend(member_errors)

        valid = manifest is not None and not errors
        return {
            **base,
            "bundle_status": "complete" if valid else "incomplete",
            "manifest": manifest,
            "members": member_results,
            "verification": {"valid": valid, "errors": errors},
        }

    def download_archive_evidence(self, project_id: str, episode_index: int) -> bytes:
        verification = self.verify_archive_evidence(project_id, episode_index)
        if verification["bundle_status"] != "complete":
            raise ValueError(
                "; ".join(verification["verification"].get("errors", []))
                or "archive evidence bundle is not complete"
            )
        manifest = verification["manifest"]
        if not isinstance(manifest, Mapping):
            raise ValueError("archive evidence bundle manifest is missing")

        store = ArchiveEvidenceStore(self.artifact_root)
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr("manifest.json", canonical_bytes(manifest))
            members = manifest["members"]
            for role in ("audit_report", "provenance", "motioncore"):
                member = members.get(role)
                if not isinstance(member, Mapping):
                    continue
                content = store.read_bytes(
                    str(member["ref"]),
                    expected_sha256=str(member["sha256"]),
                    label=role,
                )
                bundle.writestr(f"{role}.json", content)

            label = members["label_package"]
            label_package = self._labeling_boundary()._packages.resolve(
                str(label["ref"])
            )
            label_bytes = canonical_bytes(label_package)
            if hashlib.sha256(label_bytes).hexdigest() != label["sha256"]:
                raise ArchiveEvidenceError("label_package: content hash mismatch")
            bundle.writestr("label_package.json", label_bytes)
        return output.getvalue()

    @staticmethod
    def _verify_motioncore_member(
        store: ArchiveEvidenceStore,
        member: Mapping[str, object],
        *,
        episode_index: int,
    ) -> list[str]:
        try:
            reference = member.get("ref")
            sha256 = member.get("sha256")
            if not isinstance(reference, str) or not isinstance(sha256, str):
                raise ArchiveEvidenceError("motioncore: member reference is invalid")
            data = store.read_bytes(reference, expected_sha256=sha256, label="motioncore")
            try:
                document = json.loads(data.decode("utf-8"))
            except (UnicodeDecodeError, ValueError) as error:
                raise ArchiveEvidenceError("motioncore: member is not valid JSON") from error
            if not isinstance(document, Mapping) or canonical_bytes(document) != data:
                raise ArchiveEvidenceError("motioncore: member must be a canonical object")
            lineage = document.get("lineage")
            if (
                document.get("episode_index") != episode_index
                or document.get("mode") != "production"
                or not isinstance(document.get("signals"), Mapping)
                or not document["signals"]
                or not isinstance(lineage, Mapping)
                or lineage.get("mode") != "production"
                or lineage.get("remote_task_id") != member.get("remote_task_id")
            ):
                raise ArchiveEvidenceError("motioncore: production lineage or episode scope is invalid")
        except (ArchiveEvidenceError, ValueError, TypeError) as error:
            return [str(error)]
        return []

    def _verify_audit_report_member(
        self,
        store: ArchiveEvidenceStore,
        member: Mapping[str, object],
        *,
        project_id: str,
        episode_index: int,
        episode_id: str,
        quality_version: str | None,
    ) -> list[str]:
        try:
            reference = member.get("ref")
            sha256 = member.get("sha256")
            if not isinstance(reference, str) or not isinstance(sha256, str):
                raise ArchiveEvidenceError("audit_report: member reference is invalid")
            data = store.read_bytes(
                reference, expected_sha256=sha256, label="audit_report"
            )
            validate_archive_report(
                data,
                expected_sha256=sha256,
                project_id=project_id,
                episode_index=episode_index,
                episode_id=episode_id,
                quality_version=quality_version,
            )
        except ArchiveEvidenceError as error:
            return [str(error)]
        return []

    def _verify_label_package_member(
        self,
        member: Mapping[str, object],
        *,
        project_id: str,
        episode_index: int,
        entry: ArchiveEntry,
    ) -> list[str]:
        try:
            reference = member.get("ref")
            sha256 = member.get("sha256")
            label_version = member.get("label_version")
            if not isinstance(reference, str) or not isinstance(sha256, str):
                raise ArchiveEvidenceError("label_package: member reference is invalid")
            expected_label_version = (
                label_version if isinstance(label_version, str) else None
            )
            evidence = self._labeling_boundary().verify_label_package(
                project_id,
                episode_index,
                reference,
                expected_sha256=sha256,
                label_version=expected_label_version,
            )
            if (
                entry.label_package_ref is not None
                and evidence.reference != entry.label_package_ref
            ):
                raise ValueError(
                    "label_package: reference does not match archive context"
                )
        except (KeyError, ValueError, OSError) as error:
            message = str(error)
            if not message.startswith("label_package:"):
                message = f"label_package: {message}"
            return [message]
        return []

    def _verify_provenance_member(
        self,
        store: ArchiveEvidenceStore,
        member: Mapping[str, object],
    ) -> list[str]:
        try:
            reference = member.get("ref")
            sha256 = member.get("sha256")
            if not isinstance(reference, str) or not isinstance(sha256, str):
                raise ArchiveEvidenceError("provenance: member reference is invalid")
            data = store.read_bytes(reference, expected_sha256=sha256, label="provenance")
            try:
                document = json.loads(data.decode("utf-8"))
            except (UnicodeDecodeError, ValueError) as error:
                raise ArchiveEvidenceError(
                    f"provenance: content is not valid UTF-8 JSON: {error}"
                ) from error
            if not isinstance(document, Mapping):
                raise ArchiveEvidenceError("provenance: content must be a JSON object")
            validate_provenance_member(document, expected_sha256=sha256)
        except (ArchiveEvidenceError, ValueError) as error:
            return [str(error)]
        return []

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
        provenance_by_index = {
            record["episode_index"]: record for record in self.provenance_index(project_id)
        }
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
                    scorer_version=summary.scorer_version,
                    provenance=provenance_by_index.get(index),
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
            metadata_mission = self._project_meta_store(project_id).load().archive_mission_uuid
            mission_uuid = state.mission_uuid if state and state.mission_uuid else metadata_mission
            if not mission_uuid:
                # 用户还没在界面上选过 mission。归到哪个任务下无从谈起, 静默跳过。
                return []
            summary = self.cleaning_summary(project_id)
            candidate_indexes = [
                result.episode_index for result in summary.results if result.status == "passed"
            ]
            if not candidate_indexes:
                return []
            allowed, denied = decision_gate.filter_archive_indexes(
                candidate_indexes,
                [
                    {"episode_index": result.episode_index, "status": result.status}
                    for result in summary.results
                ],
                self.provenance_index(project_id),
                relevant_signals=_EXPORT_REQUIRED_SIGNALS,
            )
            if denied:
                logger.warning(
                    "归档门禁拒绝 episodes (project=%s): %s",
                    project_id,
                    "; ".join(
                        f"{index}: {'; '.join(reasons)}"
                        for index, reasons in sorted(denied.items())
                    ),
                )
            if not allowed:
                return []
            return self.archive_episodes(
                project_id, allowed, mission_uuid=mission_uuid, token=token, force=force
            )
        except Exception:
            logger.warning("归档 sweep 失败 (project=%s)", project_id, exc_info=True)
            return []

    def _labeling_boundary(self):
        if self._labeling is None:
            from .labeling_service import LabelingBoundaryService

            self._labeling = LabelingBoundaryService(self, self.artifact_root)
        return self._labeling

    def produce_label_timeline(
        self,
        project_id: str,
        episode_index: int,
        *,
        execution_binding: Mapping[str, Any] | None = None,
        publish_current: bool = True,
    ) -> Any:
        """Run the configured labeling pipeline for one project episode."""
        self.project(project_id)
        return self._labeling_boundary().produce(
            project_id,
            episode_index,
            execution_binding=execution_binding,
            publish_current=publish_current,
        )

    def _assemble_episode_bundle(
        self,
        project_id: str,
        episode_index: int,
        *,
        mission_uuid: str,
        quality: EpisodeQualityResult,
        scorer_version: str,
        provenance: dict[str, object] | None,
        archived_at: datetime,
    ) -> ArchiveBundle:
        try:
            label = self._labeling_boundary().current_label_package(
                project_id, episode_index
            )
            if label is None:
                raise ArchiveEvidenceError(
                    "label_package: current label package is missing",
                    missing_members=("label_package",),
                )
            audit_events = [
                converted_finding_to_dict(finding)
                for finding in self.episode_normalized_events(project_id, episode_index)
            ]
            motioncore_store = MotionCoreSignalStore(
                self.project_artifact_dir(project_id)
            )
            motioncore_record = motioncore_store.episode(episode_index)
            has_motioncore_values = bool(motioncore_record.get("signals"))
            motioncore_mode = motioncore_record.get("mode")
            if has_motioncore_values and motioncore_mode not in {"mock", "production"}:
                raise ArchiveEvidenceError("motioncore: stored artifact mode is invalid")
            return assemble_archive_bundle(
                project_id=project_id,
                episode_index=episode_index,
                episode_id=f"{project_id}/ep-{episode_index}",
                mission_uuid=mission_uuid,
                quality_version=scorer_version,
                quality=quality,
                audit_events=audit_events,
                label_package_ref=label.reference,
                label_version=label.label_version,
                label_sha256=label.sha256,
                provenance_record=provenance,
                archived_at=archived_at,
                motioncore_record=(
                    motioncore_record if motioncore_mode == "production" else None
                ),
                motioncore_required=(has_motioncore_values and motioncore_mode == "mock"),
            )
        except ArchiveEvidenceError:
            raise
        except (KeyError, ValueError) as error:
            message = str(error)
            if not message.startswith(
                ("label_package:", "audit_report:", "provenance:", "bundle:")
            ):
                message = f"bundle: {message}"
            raise ArchiveEvidenceError(message) from error

    def _try_assemble_episode_bundle(
        self,
        project_id: str,
        episode_index: int,
        *,
        mission_uuid: str,
        quality: EpisodeQualityResult,
        scorer_version: str,
        provenance: dict[str, object] | None,
        archived_at: datetime,
    ) -> tuple[ArchiveBundle | None, str | None, tuple[str, ...]]:
        try:
            return (
                self._assemble_episode_bundle(
                    project_id,
                    episode_index,
                    mission_uuid=mission_uuid,
                    quality=quality,
                    scorer_version=scorer_version,
                    provenance=provenance,
                    archived_at=archived_at,
                ),
                None,
                (),
            )
        except ArchiveEvidenceError as error:
            logger.warning(
                "归档第 %s 集证据包校验失败: %s", episode_index, error
            )
            return None, str(error), error.missing_members
        except Exception as error:
            logger.warning(
                "归档第 %s 集证据包组装失败: %s",
                episode_index,
                error,
                exc_info=True,
            )
            return None, str(error) or error.__class__.__name__, ()

    @staticmethod
    def _bundle_result_fields(entry: ArchiveEntry) -> dict[str, object]:
        return {
            "bundle_ref": entry.bundle_ref,
            "bundle_sha256": entry.bundle_sha256,
            "bundle_status": entry.bundle_status,
            "bundle_error": entry.bundle_error,
            "missing_members": list(entry.missing_members),
            "label_version": entry.label_version,
            "label_package_ref": entry.label_package_ref,
        }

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
        scorer_version: str,
        provenance: dict[str, object] | None,
        force: bool,
    ) -> tuple[dict[str, object], ArchiveEntry | None]:
        filename = make_filename(dataset_name, episode_index)
        previous = state.entry_for(episode_index)
        if quality is None:
            return self._archive_failure(
                episode_index,
                filename,
                mission_uuid,
                "该集还没有质检结果",
                previous=previous,
                bundle_error="audit_report: quality result is missing",
                missing_members=("audit_report",),
            )

        provenance_hash = (
            provenance.get("provenance_sha256") if provenance is not None else None
        )
        origin = provenance.get("origin", "unclassified") if provenance else "unclassified"
        provisional_time = (
            previous.archived_at
            if previous is not None and previous.archived_at is not None
            else utc_now()
        )
        bundle, bundle_error, missing_members = self._try_assemble_episode_bundle(
            project_id,
            episode_index,
            mission_uuid=mission_uuid,
            quality=quality,
            scorer_version=scorer_version,
            provenance=provenance,
            archived_at=provisional_time,
        )
        if bundle is None:
            return self._archive_failure(
                episode_index,
                filename,
                mission_uuid,
                bundle_error or "bundle assembly failed",
                previous=previous,
                bundle_error=bundle_error,
                missing_members=missing_members,
            )
        current_archive = {
            "status": "archived",
            "mission_uuid": mission_uuid,
            "source_updated_at": quality.updated_at,
            "provenanceSha256": provenance_hash,
            "qualityVersion": scorer_version,
            "bundle_sha256": bundle.bundle_sha256,
        }
        if not force and archive_idempotent(
            previous.model_dump() if previous is not None else None, current_archive
        ):
            return (
                {
                    "episode_index": episode_index,
                    "status": "skipped",
                    "filename": previous.filename,
                    "file_uuid": previous.file_uuid,
                    "error": None,
                    **self._bundle_result_fields(previous),
                },
                None,
            )

        if previous is not None:
            archive_time = utc_now()
            bundle, bundle_error, missing_members = self._try_assemble_episode_bundle(
                project_id,
                episode_index,
                mission_uuid=mission_uuid,
                quality=quality,
                scorer_version=scorer_version,
                provenance=provenance,
                archived_at=archive_time,
            )
            if bundle is None:
                return self._archive_failure(
                    episode_index,
                    filename,
                    mission_uuid,
                    bundle_error or "bundle assembly failed",
                    previous=previous,
                    bundle_error=bundle_error,
                    missing_members=missing_members,
                )

        try:
            ArchiveEvidenceStore(self.artifact_root).persist(bundle)
        except ArchiveEvidenceError as error:
            return self._archive_failure(
                episode_index,
                filename,
                mission_uuid,
                str(error),
                previous=previous,
                bundle_error=str(error),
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
            archive_metadata = {
                "origin": origin,
                "provenance_ref": f"{file_uuid}#/attrs/provenance_json" if provenance_hash else None,
                "provenance_sha256": provenance_hash,
            }
            confirm_upload(file_uuid, md5, token, metadata=archive_metadata)
        except Exception as error:
            self._discard_orphan(file_uuid, mission_uuid, token)
            message = str(error) or error.__class__.__name__
            logger.warning("归档第 %s 集失败: %s", episode_index, message, exc_info=True)
            return self._archive_failure(
                episode_index,
                filename,
                mission_uuid,
                message,
                previous=previous,
                missing_members=(),
            )

        entry = ArchiveEntry(
            episode_index=episode_index,
            status="archived",
            filename=filename,
            mission_uuid=mission_uuid,
            file_uuid=file_uuid,
            md5=md5,
            source_updated_at=quality.updated_at,
            archived_at=bundle.archived_at,
            provenanceSha256=bundle.provenance_sha256,
            qualityVersion=scorer_version,
            bundle_ref=bundle.bundle_ref,
            bundle_sha256=bundle.bundle_sha256,
            bundle_status="complete",
            bundle_error=None,
            missing_members=[],
            label_version=bundle.label_version,
            label_package_ref=bundle.label_package_ref,
        )
        return (
            {
                "episode_index": episode_index,
                "status": "archived",
                "filename": filename,
                "file_uuid": file_uuid,
                "error": None,
                **self._bundle_result_fields(entry),
            },
            entry,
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

    def _archive_failure(
        self,
        episode_index: int,
        filename: str,
        mission_uuid: str,
        message: str,
        *,
        previous: ArchiveEntry | None = None,
        bundle_error: str | None = None,
        missing_members: tuple[str, ...] = (),
    ) -> tuple[dict[str, object], ArchiveEntry | None]:
        fields: dict[str, object] = {
            "episode_index": episode_index,
            "status": "failed",
            "filename": filename,
            "file_uuid": None,
            "error": message,
            "bundle_ref": None,
            "bundle_sha256": None,
            "bundle_status": "incomplete",
            "bundle_error": bundle_error,
            "missing_members": list(missing_members),
            "label_version": None,
            "label_package_ref": None,
        }
        if previous is not None and previous.status == "archived":
            return fields, None
        return (
            fields,
            ArchiveEntry(
                episode_index=episode_index,
                status="failed",
                filename=filename,
                mission_uuid=mission_uuid,
                error=message,
                archived_at=utc_now(),
                bundle_status="incomplete",
                bundle_error=bundle_error,
                missing_members=list(missing_members),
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

    def episode_cost_entry(self, project_id: str, episode_index: int) -> dict[str, object] | None:
        """Return a recorded cost entry for one episode, without estimating it."""
        summary = self._cleaning_store(project_id).load()
        if summary is None:
            return None
        result = next(
            (item for item in summary.results if item.episode_index == episode_index),
            None,
        )
        return result.cost.model_dump(mode="json") if result and result.cost else None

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

    def cost_table(self, project_id: str, fmt: str) -> str:
        """Generate a per-project cost table artifact and return its downloadable filename."""
        if fmt not in ("json", "csv"):
            raise ValueError("format must be json or csv")
        summary = self._cleaning_store(project_id).load()
        if summary is None:
            summary = build_summary(
                self.reader(project_id).list_episodes(),
                [],
                CleaningConfig(),
                self._scorer.scorer_version,
            )
        rows = [
            {
                "episode_index": result.episode_index,
                "image_count": result.cost.image_count if result.cost else 0,
                "duration_seconds": result.cost.duration_seconds if result.cost else 0.0,
                "input_tokens": result.cost.input_tokens if result.cost else 0,
                "output_tokens": result.cost.output_tokens if result.cost else 0,
                "cost": result.cost.cost if result.cost else 0.0,
                "cost_source": result.cost.cost_source if result.cost else "unrecorded",
            }
            for result in summary.results
        ]
        payload = {"project_id": project_id, "total_cost": summary.total_cost, "rows": rows}
        filename = f"cost-table-{project_id}.{fmt}"
        target = self.artifact_root / filename
        if fmt == "json":
            target.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        else:
            import csv

            columns = [
                "episode_index", "image_count", "duration_seconds", "input_tokens",
                "output_tokens", "cost", "cost_source",
            ]
            with target.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(columns)
                for row in rows:
                    writer.writerow([row[key] for key in columns])
                writer.writerow([])
                writer.writerow(["total_cost", summary.total_cost])
        return filename

    def cost_settings(self, project_id: str) -> CostSettings:
        self.project(project_id)
        return self._cost_settings_store(project_id).load()

    def update_cost_settings(self, project_id: str, settings: CostSettings) -> CostSettings:
        self.project(project_id)
        return self._cost_settings_store(project_id).save(settings)

    def attach_labeling_cost(
        self,
        project_id: str,
        episode_index: int,
        usage: Mapping[str, int] | None,
        *,
        prompt: str,
        image_count: int,
        duration_seconds: float,
    ) -> dict[str, object] | None:
        """Record a labeling-chain cost entry without rewriting an existing measured one.

        Both VLM paths cost money. A successful labeling call without usable usage still
        receives an explicitly estimated entry. Existing measured cost is left intact.
        """
        store = self._cleaning_store(project_id)
        settings = self.cost_settings(project_id)
        summary = store.load()
        if summary is None:
            summary = build_summary(
                self.reader(project_id).list_episodes(),
                [],
                CleaningConfig(cost=settings),
                self._scorer.scorer_version,
            )
        results = []
        changed = False
        cost_entry: dict[str, object] | None = None
        for result in summary.results:
            if result.episode_index != episode_index:
                results.append(result)
                continue
            if result.cost is not None and result.cost.cost_source == "measured":
                results.append(result)
                continue
            from robot_data_studio.quality.cost import build_cost_entry

            result = result.model_copy(
                update={
                    "cost": build_cost_entry(
                        episode_index=episode_index,
                        image_count=image_count,
                        duration_seconds=duration_seconds,
                        usage=usage,
                        settings=settings,
                        prompt=prompt,
                    )
                }
            )
            if result.cost is not None:
                cost_entry = result.cost.model_dump(mode="json")
            changed = True
            results.append(result)
        if not changed:
            return None
        updated = summary.model_copy(
            update={
                "results": results,
                "total_cost": round(sum(r.cost.cost for r in results if r.cost), 8),
            }
        )
        store.save(updated)
        return cost_entry

    def budget_preflight(
        self,
        project_id: str,
        config: CleaningConfig,
        *,
        consume_continuation: bool = True,
        episode_indexes: list[int] | None = None,
    ) -> dict[str, object]:
        """Estimate the actual selected batch before any model call.

        A persisted continuation from an explicit continue action lifts the pause
        once. Acceptance is consumed atomically only after it covers this estimate.
        """
        self.project(project_id)
        settings = self.cost_settings(project_id)
        vlm = config.vlm if "vlm" in config.model_fields_set else self.vlm_settings(project_id)
        if not vlm.enabled or settings.budget is None:
            return {"status": "ok", "estimated_cost": 0.0, "budget": settings.budget}
        from robot_data_studio.quality.cost import estimate_batch_cost

        episodes = self.reader(project_id).list_episodes()
        selected = (
            episode_indexes
            if episode_indexes is not None
            else getattr(config, "episode_indexes", None)
        )
        if selected:
            selected_indexes = set(selected)
            episodes = [
                episode for episode in episodes if episode.episode_index in selected_indexes
            ]
        estimate, _ = estimate_batch_cost(episodes=episodes, settings=settings, vlm=vlm)
        if estimate <= settings.budget:
            return {"status": "ok", "estimated_cost": estimate, "budget": settings.budget}

        store = self._budget_continuation_store(project_id)
        with self._budget_continuation_lock(project_id):
            if consume_continuation:
                record = store.consume_if_accepts(estimate)
            else:
                candidate = store.load()
                record = (
                    candidate
                    if candidate is not None and candidate.estimate >= estimate
                    else None
                )
            if record is not None:
                self._budget_continuations.pop(project_id, None)
                return {
                    "status": "continued",
                    "estimated_cost": estimate,
                    "budget": settings.budget,
                    "accepted_estimate": record.estimate,
                    "actor": record.actor.model_dump(mode="json"),
                    "accepted_at": record.accepted_at.isoformat(),
                }
        if consume_continuation:
            self._record_budget_event(
                project_id,
                {
                    "event": "paused",
                    "estimate": estimate,
                    "budget": settings.budget,
                    "at": utc_now().isoformat(),
                },
            )
        raise BudgetPausedError(estimate, settings.budget)

    def continue_budget(
        self, project_id: str, estimate: float, actor: Actor | None
    ) -> dict[str, object]:
        """Persist an explicit, attributed decision to accept an estimate once."""
        self.project(project_id)
        if isinstance(estimate, bool) or not isinstance(estimate, (int, float)):
            raise TypeError("estimate must be a finite positive number")
        accepted_estimate = float(estimate)
        if not math.isfinite(accepted_estimate) or accepted_estimate <= 0:
            raise ValueError("estimate must be a finite positive number")
        if not isinstance(actor, Actor) or actor.anonymous:
            raise ValueError("budget continuation requires an authenticated actor")

        record = BudgetContinuation(
            project_id=project_id,
            estimate=accepted_estimate,
            actor=actor,
            accepted_at=utc_now(),
        )
        with self._budget_continuation_lock(project_id):
            self._budget_continuation_store(project_id).save(record)
            self._record_budget_event(
                project_id,
                {
                    "event": "continued",
                    "estimate": accepted_estimate,
                    "actor": actor.model_dump(mode="json"),
                    "accepted_at": record.accepted_at.isoformat(),
                    "at": record.accepted_at.isoformat(),
                },
            )
            self._budget_continuations[project_id] = {
                "estimate": accepted_estimate,
                "actor": actor.model_dump(mode="json"),
                "accepted_at": record.accepted_at.isoformat(),
            }
        return {
            "status": "continuation_recorded",
            "estimate": accepted_estimate,
            "project_id": project_id,
            "actor": actor.model_dump(mode="json"),
            "accepted_at": record.accepted_at.isoformat(),
        }

    def budget_events(self, project_id: str) -> list[dict[str, object]]:
        self.project(project_id)
        path = self._budget_event_path(project_id)
        if not path.is_file():
            return []
        return [
            event
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
            for event in [json.loads(line)]
        ]

    def cost_calibration(self, project_id: str) -> dict[str, object]:
        """Return the latest project-scoped budget calibration state if recorded."""
        self.project(project_id)
        acceptance_root = self.artifact_root / "governance" / "acceptance"
        best: tuple[str, int, Mapping[str, Any]] | None = None
        if acceptance_root.is_dir():
            for acceptance_dir in sorted(acceptance_root.iterdir()):
                directory = acceptance_dir / "budget-calibration"
                if not directory.is_dir():
                    continue
                for path in directory.glob("v*.json"):
                    if not path.stem[1:].isdigit():
                        continue
                    try:
                        record = json.loads(path.read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        continue
                    payload = record.get("payload")
                    if (
                        not isinstance(payload, Mapping)
                        or payload.get("project_id") != project_id
                    ):
                        continue
                    created_at = record.get("created_at")
                    version = record.get("version")
                    if not isinstance(created_at, str) or not isinstance(version, int):
                        continue
                    key = (created_at, version)
                    if best is None or key > best[:2]:
                        best = (*key, payload)
        if best is None:
            return {
                "status": "uncalibrated",
                "calibration_version": None,
                "error_margin": None,
            }
        payload = best[2]
        status = payload.get("status")
        version = payload.get("calibration_version")
        margin = payload.get("error_margin")
        if (
            status != "calibrated"
            or not isinstance(version, str)
            or not version.strip()
            or isinstance(margin, bool)
            or not isinstance(margin, (int, float))
            or not math.isfinite(float(margin))
            or float(margin) < 0
        ):
            return {
                "status": "uncalibrated",
                "calibration_version": None,
                "error_margin": None,
            }
        return {
            "status": "calibrated",
            "calibration_version": version,
            "error_margin": float(margin),
        }

    def _record_budget_event(
        self, project_id: str, event: dict[str, object]
    ) -> None:
        path = self._budget_event_path(project_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, ensure_ascii=False) + "\n")

    def run_cleaning(
        self,
        project_id: str,
        config: CleaningConfig,
        on_progress: ProgressCallback | None = None,
        filter_summary: FilterSummary | None = None,
        *,
        episode_indexes: list[int] | None = None,
        fidelity_evidence_by_episode: Mapping[int, Mapping[str, object]] | None = None,
        _skip_budget_check: bool = False,
    ) -> CleaningRun:
        if episode_indexes is None:
            episode_indexes = getattr(config, "episode_indexes", None)
        if not _skip_budget_check:
            self.budget_preflight(project_id, config)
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
        scoring_config = scoring_config.model_copy(update={"cost": self.cost_settings(project_id)})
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
                _skip_budget_check=True,
            ).summary
        provenance_records = self.provenance_index(project_id)
        provenance_by_episode_id = {
            record["episode_id"]: record for record in provenance_records
        }
        signal_derivations_by_episode = {
            record["episode_index"]: record.get("signal_derivations", {})
            for record in provenance_records
        }
        results = self._scorer.score_dataset(
            reader,
            scoring_config,
            episode_indexes,
            on_progress=on_progress,
            filter_summary=filter_summary,
            signal_derivations_by_episode=signal_derivations_by_episode,
            fidelity_evidence_by_episode=fidelity_evidence_by_episode,
            field_rules=self.filter_config(project_id).field_rules,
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
        gated_results: list[EpisodeQualityResult] = []
        for result in results:
            status, reasons = decision_gate.gate_cleaning_result(
                {"status": result.status},
                provenance_by_episode_id.get(str(result.episode_index), {}),
                relevant_signals=_EXPORT_REQUIRED_SIGNALS,
            )
            review_reasons = self._review_gate_reasons(project_id, result)
            if status == "passed" and review_reasons:
                status = "review"
                reasons = (*reasons, *review_reasons)
            if status == result.status:
                gated_results.append(result)
                continue
            gated_results.append(
                result.model_copy(
                    update={
                        "status": status,
                        "review_note": _append_gate_reasons(result.review_note, reasons),
                    }
                )
            )
        results = gated_results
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
    ) -> tuple[CleaningRun, FilterRun, dict[str, object]]:
        episode_indexes = getattr(config, "episode_indexes", None)
        self.budget_preflight(project_id, config)
        filters = self.run_filters(
            project_id,
            on_progress=filters_progress,
            enabled_filter_stages=config.enabled_filter_stages,
            episode_indexes=episode_indexes,
            _skip_budget_check=True,
        )
        cleaning = self.run_cleaning(
            project_id,
            config,
            on_progress=cleaning_progress,
            filter_summary=filters.summary,
            _skip_budget_check=True,
        )

        # 结构化处理完成后，回写到 NestJS 数据库。回写状态随结果一起交出去 ——
        # 主站拒绝时调用方必须看得见, 而不是只剩日志里一行 warning。
        sync = self._persist_to_nestjs(project_id, cleaning, filters)

        return cleaning, filters, sync

    def update_episode_decision(
        self,
        project_id: str,
        episode_index: int,
        request: EpisodeDecisionRequest,
        actor: Actor | None = None,
        *,
        timeline_producer: dict[str, object] | None = None,
    ) -> EpisodeQualityResult:
        action = request.action or request.status or "unknown"
        if actor is None or actor.anonymous:
            reason = "review decisions require an authenticated actor"
            self.record_review_refusal(
                project_id,
                episode_index,
                attempted_action=action,
                reason=reason,
                actor=actor,
            )
            raise ReviewAuthenticationError(reason)
        reader = self.reader(project_id)
        reader.episode(episode_index)
        summary = self.cleaning_summary(project_id)
        by_index = {result.episode_index: result for result in summary.results}
        existing = by_index[episode_index]
        citation_ids = list(request.basis_event_ids or [])
        findings = (
            self.episode_normalized_events(project_id, episode_index)
            if citation_ids
            else []
        )
        try:
            trace = build_review_trace_parts(
                basis_event_ids=citation_ids,
                findings=findings,
                project_id=project_id,
                episode_index=episode_index,
                vlm_config=summary.config.vlm,
                timeline_producer=timeline_producer,
            )
        except ValueError as error:
            self.record_review_refusal(
                project_id,
                episode_index,
                attempted_action=action,
                reason=str(error),
                actor=actor,
                emit_alert=False,
            )
            raise
        # 核验不改 status: 它只是「我看过了」, 不构成对数据的裁决。真要改 status 的是
        # 批准(收下)和驳回(剔除) —— 这样一集原本 passed 的数据不会被核验降级回 review。
        status = request.status
        if request.action == "approve":
            status = "passed"
        elif request.action == "reject":
            status = "excluded"
        requested_status = status if status is not None else existing.status
        provenance_by_episode_id = {
            record["episode_id"]: record for record in self.provenance_index(project_id)
        }
        status, reasons = decision_gate.gate_cleaning_result(
            {"status": requested_status},
            provenance_by_episode_id.get(str(episode_index), {}),
            relevant_signals=_EXPORT_REQUIRED_SIGNALS,
        )
        if requested_status == "passed":
            result_version = existing.result_version or existing.updated_at.isoformat()
            cited_items = list(request.resolution_refs or [])
            prior_decisions = (
                (existing.review.verification, existing.review.approval, existing.review.manual)
                if existing.review is not None
                else ()
            )
            for prior in prior_decisions:
                if prior is None:
                    continue
                cited_items.extend(prior.resolution_refs)
                cited_items.extend(
                    f"event:{result_version}:{event_id}" for event_id in prior.basis_event_ids
                )
            cited_items.extend(
                f"event:{result_version}:{event_id}" for event_id in citation_ids
            )
            review_reasons = self._review_gate_reasons(
                project_id, existing, cited_items
            )
            if review_reasons:
                status = "review"
                reasons = (*reasons, *review_reasons)
                self.record_review_refusal(
                    project_id,
                    episode_index,
                    attempted_action=action,
                    reason="; ".join(review_reasons),
                    actor=actor,
                    emit_alert=False,
                )
        denial_reasons = tuple(reasons) if status != requested_status else ()
        try:
            review = _advance_review(
                existing.review,
                request,
                actor,
                trace=trace,
                effective_status=status,
                gate_denial_reasons=denial_reasons,
            )
        except ReviewTransitionError as error:
            self.record_review_refusal(
                project_id,
                episode_index,
                attempted_action=action,
                reason=str(error),
                actor=actor,
                emit_alert=False,
            )
            raise
        note = request.note
        if status != requested_status:
            note = _append_gate_reasons(note, reasons)
        updated = existing.model_copy(
            update={
                "status": status,
                "source": "manual",
                "review_note": note,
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

    def record_review_refusal(
        self,
        project_id: str,
        episode_index: int,
        *,
        attempted_action: str,
        reason: str,
        actor: Actor | None = None,
        emit_alert: bool = True,
    ) -> dict[str, object]:
        """Persist an authentication refusal without touching review state."""
        record: dict[str, object] = {
            "schema_version": 1,
            "event": "review_write_refused",
            "dataset_id": project_id,
            "episode_index": episode_index,
            "attempted_action": attempted_action,
            "reason": reason,
            "actor": actor.model_dump(mode="json") if actor is not None else {"anonymous": True},
            "at": utc_now().isoformat(),
        }
        directory = self.artifact_root / "review-refusals"
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{uuid4().hex}.json"
        path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        if emit_alert:
            alert = {
                **record,
                "alert_type": "unauthenticated_review_write",
                "status": "open",
            }
            alert_directory = self.artifact_root / "review-alerts"
            alert_directory.mkdir(parents=True, exist_ok=True)
            (alert_directory / f"{uuid4().hex}.json").write_text(
                json.dumps(alert, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        return record

    def review_refusals(
        self,
        project_id: str,
        *,
        episode_index: int | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, object]:
        """Read persisted authentication refusals for one project."""
        self.project(project_id)
        if episode_index is not None:
            self.reader(project_id).episode(episode_index)
        records = [
            json.loads(path.read_text(encoding="utf-8"))
            for path in (self.artifact_root / "review-refusals").glob("*.json")
        ] if (self.artifact_root / "review-refusals").exists() else []
        scoped = [
            record for record in records
            if record.get("dataset_id") == project_id
            and (episode_index is None or record.get("episode_index") == episode_index)
        ]
        scoped.sort(key=lambda record: str(record.get("at", "")), reverse=True)
        return {
            "items": scoped[offset : offset + limit],
            "total": len(scoped),
            "limit": limit,
            "offset": offset,
        }

    def review_alerts(
        self,
        project_id: str,
        *,
        episode_index: int | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, object]:
        """Read open authentication alerts for one project."""
        self.project(project_id)
        if episode_index is not None:
            self.reader(project_id).episode(episode_index)
        directory = self.artifact_root / "review-alerts"
        records = [
            json.loads(path.read_text(encoding="utf-8")) for path in directory.glob("*.json")
        ] if directory.exists() else []
        scoped = [
            record for record in records
            if record.get("dataset_id") == project_id
            and (episode_index is None or record.get("episode_index") == episode_index)
        ]
        scoped.sort(key=lambda record: str(record.get("at", "")), reverse=True)
        return {
            "items": scoped[offset : offset + limit],
            "total": len(scoped),
            "limit": limit,
            "offset": offset,
        }

    def run_filters(
        self,
        project_id: str,
        on_progress: ProgressCallback | None = None,
        enabled_filter_stages: list[str] | None = None,
        episode_indexes: list[int] | None = None,
        *,
        _skip_budget_check: bool = False,
    ) -> FilterRun:
        self.project(project_id)
        if not _skip_budget_check:
            self.budget_preflight(
                project_id,
                CleaningConfig(),
                episode_indexes=episode_indexes,
            )
        filter_config = self.filter_config(project_id)
        if enabled_filter_stages is not None:
            filter_config = filter_config.model_copy(
                update={"enabled_filter_stages": enabled_filter_stages}
            )
        service = DatasetFilterService(
            self.reader(project_id),
            filter_config,
            event_context=EventContext(
                project_id=project_id,
                run_id="",
                dataset_id=project_id,
                stage_id="visual_quality",
            ),
            check_store_root=self.project_artifact_dir(project_id) / "filters" / "runs",
            field_dictionary_store=self._field_dictionary_store(project_id),
        )
        result = service.run(
            on_progress=on_progress,
            episode_indexes=episode_indexes,
        )
        if filter_config.field_rules is not None:
            self._save_field_rules_snapshot(project_id, result.run_id, filter_config.field_rules)
        self._save_filter_checks_snapshot(project_id, result, service.check_events)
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
            document = json.loads(store.read_text(encoding="utf-8"))
            summary = FilterSummary.model_validate(document)
            if "checks" not in document:
                summary = summary.model_copy(update={"checks": not_run_check_results()})
            return summary
        return self._filter_service(project_id).summary()

    def filter_summary_normalized(self, project_id: str) -> list[ConvertedFinding]:
        self.project(project_id)
        findings = load_filter_summary_artifact(
            self._filter_summary_store(project_id),
            project_id=project_id,
            run_id="filter-summary",
            dataset_id=project_id,
        )
        return findings if findings is not None else []

    def cleaning_state_normalized(self, project_id: str) -> list[ConvertedFinding]:
        self.project(project_id)
        findings = self._cleaning_store(project_id).load_normalized(
            project_id=project_id,
            run_id="cleaning-state",
            dataset_id=project_id,
        )
        return findings if findings is not None else []

    def episode_normalized_events(
        self, project_id: str, episode_index: int
    ) -> list[ConvertedFinding]:
        self.project(project_id)
        self.reader(project_id).episode(episode_index)
        findings = [
            *self.filter_summary_normalized(project_id),
            *self.cleaning_state_normalized(project_id),
        ]
        return [
            finding
            for finding in findings
            if finding_matches_episode(finding, project_id, episode_index)
        ]

    def _review_gate_reasons(
        self,
        project_id: str,
        result: EpisodeQualityResult,
        resolution_refs: Iterable[str] = (),
    ) -> tuple[str, ...]:
        config = GateConfigStore(self.project_artifact_dir(project_id)).state(project_id)
        if config is None:
            config = GateConfigStore(self.artifact_root).state(project_id)
        selectors = (config or {}).get("current", {}).get("review_selector_snapshot", [])
        if not selectors:
            return ()

        version = result.result_version or result.updated_at.isoformat()
        items: list[dict[str, object]] = []
        for index, finding in enumerate(result.findings):
            items.append({
                "item_id": f"finding:{version}:{index}",
                "item_kind": "finding",
                "type": finding.code,
            })
        for finding in self.episode_normalized_events(project_id, result.episode_index):
            event = finding.event
            if not hasattr(event, "event_id"):
                continue
            items.append({
                "item_id": f"event:{version}:{event.event_id}",
                "item_kind": "event",
                "code": event.code,
                "category": event.category.value,
                "severity": event.severity.value,
            })
        try:
            timeline = self._labeling_boundary().read(project_id, result.episode_index)
        except KeyError:
            timeline = None
        if isinstance(timeline, Mapping):
            label_version = timeline.get("label_version")
            if isinstance(label_version, str):
                for index, mistake in enumerate(timeline.get("mistakes") or []):
                    if not isinstance(mistake, Mapping):
                        continue
                    mistake_id = mistake.get("id") or str(index)
                    items.append({
                        "item_id": f"mistake:{label_version}:{mistake_id}",
                        "item_kind": "mistake",
                        "type": mistake.get("type"),
                    })
        matched = [
            item for item in items
            if any(_matches_review_selector(selector, item) for selector in selectors)
        ]
        pending = decision_gate.pending_review_item_ids(matched, resolution_refs)
        return tuple(f"review item {item_id} requires a cited human resolution" for item_id in pending)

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

    def evaluate_multimodal_alignment(
        self,
        project_id: str,
        episode_index: int,
        config: MultiModalAlignmentConfig,
    ) -> MultimodalAlignmentEvaluation:
        """Evaluate cross-modal alignment from declared project evidence only."""
        self.project(project_id)
        self.reader(project_id).episode(episode_index)
        return self._filter_service(project_id).evaluate_multimodal_alignment(
            episode_index,
            config=config,
        )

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

    def register_field_dictionary(
        self,
        project_id: str,
        document: object,
    ) -> FieldDictionary:
        """Register one versioned field dictionary document for a project."""
        self.project(project_id)
        return self._field_dictionary_store(project_id).register(document)

    def resolve_field_dictionary(
        self,
        project_id: str,
        dictionary_id: str | None,
        dictionary_version: str | None,
        dictionary_digest: str | None,
    ) -> FieldDictionaryResolution:
        """Resolve a project's registered dictionary reference fail-closed."""
        self.project(project_id)
        return resolve_dictionary_reference(
            self._field_dictionary_store(project_id),
            dictionary_id,
            dictionary_version,
            dictionary_digest,
        )

    def register_cleaning_config(
        self,
        project_id: str,
        config_version: str,
        config: CleaningConfig,
    ) -> CleaningConfig:
        """Register one immutable cleaning configuration version for batch jobs."""
        self.project(project_id)
        return self._cleaning_config_store(project_id).save(config_version, config)

    def cleaning_config(self, project_id: str, config_version: str) -> CleaningConfig:
        """Resolve a registered cleaning configuration version fail-closed."""
        self.project(project_id)
        return self._cleaning_config_store(project_id).load(config_version)

    def _cleaning_config_store(self, project_id: str) -> CleaningConfigVersionStore:
        return CleaningConfigVersionStore(
            self.project_artifact_dir(project_id) / "cleaning-configs"
        )

    def _field_dictionary_store(self, project_id: str) -> FieldDictionaryStore:
        return FieldDictionaryStore(
            self.project_artifact_dir(project_id) / "field-dictionaries"
        )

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
        if patch.multimodal_alignment is not None:
            update["multimodal_alignment"] = config.multimodal_alignment.model_copy(
                update=patch.multimodal_alignment.model_dump(exclude_unset=True)
            )
        if patch.field_rules is not None:
            update["field_rules"] = patch.field_rules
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

    def persist_timeline_summary(
        self,
        project_id: str,
        episode_index: int,
        summary: dict,
    ) -> dict[str, object]:
        """Persist one produced timeline summary through the subtasks channel immediately."""
        return self._write_structured_result_summaries(
            project_id,
            self.cleaning_summary(project_id),
            self.filter_summary(project_id),
            {episode_index: summary},
        )

    def _persist_to_nestjs(
        self,
        project_id: str,
        cleaning: CleaningRun,
        filters: FilterRun,
    ) -> dict[str, object]:
        """回写结构化处理结果到 NestJS PostgreSQL 数据库。

        返回值会原样进 SSE 的 ``done`` 事件: 这条链路以前只有一行 warning, 主站 400
        了界面照样显示「完成」。现在失败以 ``status="failed"`` 出现在响应里, 不再
        只能翻日志。
        """
        return self._write_structured_results(
            project_id,
            cleaning,
            filters,
            self._timeline_summaries.get(project_id),
        )

    def _write_structured_results(
        self,
        project_id: str,
        cleaning: CleaningRun,
        filters: FilterRun,
        timeline_summaries: dict[int, dict] | None,
    ) -> dict[str, object]:
        return self._write_structured_result_summaries(
            project_id,
            cleaning.summary,
            filters.summary,
            timeline_summaries,
        )

    def sync_cleaning_results(self, project_id: str) -> dict[str, object]:
        """Synchronize the current cleaning summary and its review trace to RDS."""
        return self.sync_arbitration_slot(project_id, None, None)

    def sync_arbitration_slot(
        self,
        project_id: str,
        episode_index: int | None,
        slot: dict[str, object] | None,
    ) -> dict[str, object]:
        """Synchronize cleaning results, optionally carrying a new arbitration slot."""
        if not self._nestjs_dataset_uuids.get(project_id):
            return {"status": "skipped", "reason": "dataset is not registered in NestJS"}
        if not self.project_uuid(project_id):
            logger.warning(
                "项目 %s 没有主站 project_uuid, 跳过结构化结果回写", project_id
            )
            return {"status": "skipped", "reason": "project has no main-site project_uuid"}
        try:
            cleaning_summary = self.cleaning_summary(project_id)
            filter_summary = self.filter_summary(project_id)
        except Exception as error:
            logger.warning(
                "Failed to load structured results to sync for project %s",
                project_id,
                exc_info=True,
            )
            return {"status": "failed", "error": str(error) or error.__class__.__name__}
        arbitration_slots = (
            {episode_index: slot}
            if episode_index is not None and slot is not None
            else None
        )
        return self._write_structured_result_summaries(
            project_id,
            cleaning_summary,
            filter_summary,
            self._timeline_summaries.get(project_id),
            arbitration_slots=arbitration_slots,
        )

    def decide_episode(
        self,
        project_id: str,
        episode_index: int,
        request: EpisodeDecisionRequest,
        actor: Actor | None = None,
        *,
        timeline_producer: dict[str, object] | None = None,
    ) -> tuple[EpisodeQualityResult, dict[str, object]]:
        """Apply an accepted decision locally, then sync its trace to the main site."""
        updated = self.update_episode_decision(
            project_id,
            episode_index,
            request,
            actor,
            timeline_producer=timeline_producer,
        )
        return updated, self.sync_cleaning_results(project_id)

    def _write_structured_result_summaries(
        self,
        project_id: str,
        cleaning_summary: CleaningSummary,
        filter_summary: FilterSummary,
        timeline_summaries: dict[int, dict] | None,
        *,
        arbitration_slots: dict[int, dict] | None = None,
    ) -> dict[str, object]:
        nestjs_dataset_uuid = self._nestjs_dataset_uuids.get(project_id)
        if not nestjs_dataset_uuid:
            return {"status": "skipped", "reason": "dataset is not registered in NestJS"}

        # 回写体的 dataset.projectUuid 是必填 UUID。没有它这一趟注定 400, 与其发出去再
        # 被吞掉, 不如在这里就说明白。正常路径上它一定在(建项目时落过 project.json,
        # 重启也能读回来)。
        project_uuid = self.project_uuid(project_id)
        if not project_uuid:
            logger.warning(
                "项目 %s 没有主站 project_uuid, 跳过结构化结果回写", project_id
            )
            return {"status": "skipped", "reason": "project has no main-site project_uuid"}

        try:
            project = self.project(project_id)
            reader = self.reader(project_id)
            episodes = reader.list_episodes()
            save_kwargs = {
                "dataset_uuid": nestjs_dataset_uuid,
                "episodes": episodes,
                "cleaning_summary": cleaning_summary,
                "filter_summary": filter_summary,
                "project_uuid": project_uuid,
                "rds_project_id": project_id,
                # 主站 saveResults 对每一集强制要求 origin; 未声明来源的集会在
                # save_structured_results 里直接拒绝, 而不是发出去被 400 吞掉。
                "provenance_index": self.provenance_index(project_id),
                "timeline_summaries": timeline_summaries,
                "scene": project.scene,
                "task_version": project.task_version,
                "generator_version": project.generator_version,
            }
            if arbitration_slots is not None:
                save_kwargs["arbitration_slots"] = arbitration_slots
            save_structured_results(**save_kwargs)
        except Exception as error:
            logger.warning(
                "Failed to persist structured results to NestJS for project %s",
                project_id,
                exc_info=True,
            )
            return {"status": "failed", "error": str(error) or error.__class__.__name__}
        return {"status": "synced"}

    def _entry(self, project_id: str) -> tuple[Project, DatasetAdapter]:
        cached = self._projects.get(project_id)
        if cached is not None:
            return cached
        metadata_path = self._project_meta_store(project_id).path
        if not metadata_path.is_file():
            project_root = self.artifact_root / "projects"
            if project_root.is_dir():
                for directory in project_root.iterdir():
                    candidate = directory / "project.json"
                    if not candidate.is_file():
                        continue
                    metadata = ProjectMetaStore(candidate).load()
                    if metadata.dataset_uuid == project_id:
                        self._artifact_project_ids[project_id] = directory.name
                        metadata_path = candidate
                        break
        if not metadata_path.is_file():
            raise KeyError(f"Project or dataset {project_id!r} not found")
        meta = self._project_meta_store(project_id).load()
        if not meta.dataset_path:
            raise KeyError(f"Project {project_id!r} has no persisted dataset path")
        try:
            reader = self._formats.open_dataset(meta.dataset_path, format_hint=meta.format_hint)
        except (OSError, ValueError) as error:
            raise KeyError(
                f"Dataset for project {project_id!r} cannot be reopened: {error}"
            ) from error
        project = Project(
            id=project_id,
            dataset=reader.metadata(),
            scene=meta.scene,
            task_version=meta.task_version,
            generator_version=meta.generator_version,
        )
        if isinstance(reader, LeRobotDatasetReader):
            reader.configure_motioncore_signals(
                self.project_artifact_dir(project_id) / "motioncore-signals"
            )
        self._projects[project_id] = (project, reader)
        if meta.project_uuid:
            self._project_uuids[project_id] = meta.project_uuid
        if meta.dataset_uuid:
            self._nestjs_dataset_uuids[project_id] = meta.dataset_uuid
        self._remember_filter_config(project_id, self.filter_config(project_id))
        return project, reader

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

    def _budget_continuation_lock(self, project_id: str) -> threading.Lock:
        with self._locks_guard:
            return self._budget_continuation_locks.setdefault(project_id, threading.Lock())

    def _budget_continuation_store(self, project_id: str) -> BudgetContinuationStore:
        path = (
            self.project_artifact_dir(project_id)
            / "budget-continuations"
            / continuation_filename(project_id)
        )
        return BudgetContinuationStore(path)

    def _budget_event_path(self, project_id: str) -> Path:
        return (
            self.project_artifact_dir(project_id)
            / "budget-continuations"
            / f"{continuation_filename(project_id)}.events.jsonl"
        )

    def _vlm_settings_store(self, project_id: str) -> VlmSettingsStore:
        return VlmSettingsStore(self.project_artifact_dir(project_id) / "vlm_settings.json")

    def _cost_settings_store(self, project_id: str) -> CostSettingsStore:
        return CostSettingsStore(self.project_artifact_dir(project_id) / "cost_settings.json")

    def _filter_service(self, project_id: str) -> DatasetFilterService:
        return DatasetFilterService(
            self.reader(project_id),
            self.filter_config(project_id),
            field_dictionary_store=self._field_dictionary_store(project_id),
        )

    def _filter_config_store(self, project_id: str) -> Path:
        return self.project_artifact_dir(project_id) / "filter_config.json"

    def _filter_summary_store(self, project_id: str) -> Path:
        return self.project_artifact_dir(project_id) / "filter_summary.json"

    def _filter_run_dir(self, project_id: str, run_id: str) -> Path:
        return self.project_artifact_dir(project_id) / "filters" / "runs" / run_id

    def _save_field_rules_snapshot(
        self,
        project_id: str,
        run_id: str,
        profile: FieldRuleProfile,
    ) -> Path:
        path = self._filter_run_dir(project_id, run_id) / "field_rules.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        document = {
            "profile_id": profile.profile_id,
            "version": profile.version,
            "digest": profile.content_digest(),
            "dictionary_id": profile.dictionary_id,
            "dictionary_version": profile.dictionary_version,
            "dictionary_digest": profile.dictionary_digest,
            "profile": profile.model_dump(mode="json"),
        }
        path.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def field_rules_snapshot(self, project_id: str, run_id: str) -> dict[str, object] | None:
        """Return the rule profile applied by a completed filter run, if any."""
        self.project(project_id)
        path = self._filter_run_dir(project_id, run_id) / "field_rules.json"
        if not path.is_file():
            return None
        document = json.loads(path.read_text(encoding="utf-8"))
        for key in DICTIONARY_REFERENCE_KEYS:
            document.setdefault(key, None)
        return document

    def _save_filter_checks_snapshot(
        self,
        project_id: str,
        run: FilterRun,
        events: tuple[dict[str, object], ...],
    ) -> Path:
        path = self._filter_run_dir(project_id, run.run_id) / "checks.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        report = FilterCheckReport(
            run_id=run.run_id,
            checks=run.summary.checks,
            events=[dict(event) for event in events],
        )
        path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
        return path

    def filter_check_report(self, project_id: str, run_id: str) -> FilterCheckReport | None:
        """Return the deterministic check results and events for one run."""
        result = self.check_run_artifact(project_id, run_id)
        return result.artifact.report if result.artifact is not None else None

    def check_run_artifact(self, project_id: str, run_id: str) -> CheckRunReadResult:
        """Read one validated check artifact within the requested project."""
        self.project(project_id)
        return load_check_run_artifact(
            self._filter_run_dir(project_id, run_id) / "checks.json",
            project_id=project_id,
        )

    def check_run_artifacts(
        self,
        project_id: str,
        *,
        episode_index: int | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[int, list[tuple[str, CheckRunReadResult]]]:
        """List stored check runs, optionally retaining only runs with episode events."""
        self.project(project_id)
        if episode_index is not None:
            self.reader(project_id).episode(episode_index)

        runs_root = self.project_artifact_dir(project_id) / "filters" / "runs"
        if not runs_root.is_dir():
            return 0, []

        run_paths = sorted(
            (path for path in runs_root.iterdir() if path.is_dir()),
            key=lambda path: (-path.stat().st_mtime_ns, path.name),
        )
        matching: list[tuple[str, CheckRunReadResult]] = []
        for path in run_paths:
            result = load_check_run_artifact(path / "checks.json", project_id=project_id)
            if (
                episode_index is not None
                and result.artifact is not None
                and episode_index not in result.artifact.events_by_episode
            ):
                continue
            matching.append((path.name, result))

        total = len(matching)
        return total, matching[offset : offset + limit]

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
