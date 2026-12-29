import asyncio
import base64
from dataclasses import asdict
import hashlib
import hmac
import json
import logging
import math
import os
import shutil
import tarfile
import time
import zipfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path, PurePosixPath
from typing import Annotated
from uuid import UUID
from urllib.error import HTTPError, URLError

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Body,
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Header,
    Query,
    Request,
    UploadFile,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from robot_data_studio import episode_media, identity
from robot_data_studio.api_auth import (
    build_admin_guard,
    build_dataset_authorizer,
    build_graded_access_guard,
    build_login_guard,
    build_project_guard,
)
from robot_data_studio.collection import (
    CollectionSourceRegistry,
    CollectionTaskCoordinator,
    OpenDatasetSourceAdapter,
    ServerPathSourceAdapter,
    UploadSourceAdapter,
    compare_manifests,
)
from robot_data_studio.formats import (
    HDF5FieldMapping,
    HDF5Structure,
    MappedHDF5DatasetAdapter,
    UnsupportedDatasetFormat,
    describe_hdf5,
    fieldmap_path,
    load_field_mapping,
    save_field_mapping,
)
from robot_data_studio.fs_browse import FsListing, list_directory, roots_from_env
from robot_data_studio.governance.annotation import AnnotationGovernanceService
from robot_data_studio.governance.delivery import DeliveryGovernanceService
from robot_data_studio.identity import Actor, resolve_actor, token_from_cookies
from robot_data_studio.metadata_scan import MetadataScanner, ScanResult
from robot_data_studio.open_datasets import OpenDatasetService
from robot_data_studio.ownership import registry_for
from robot_data_studio.projects.archive_state import archive_completeness_summary
from robot_data_studio.projects.labeling_service import LabelingBoundaryService
from robot_data_studio.projects.models import (
    ArchiveMissionRequest,
    ArchiveRequest,
    CleaningRunRequest,
    CreateProjectRequest,
    ExportRequest,
    Project,
    ProvenanceView,
    SidecarNotesResponse,
)
from robot_data_studio.projects.service import (
    ProjectService,
    ReviewAuthenticationError,
    _normalize_filesystem_path,
)
from robot_data_studio.quality import (
    BenefitReport,
    BudgetPausedError,
    CleaningConfig,
    CleaningRun,
    CleaningSummary,
    CostSettings,
    CrossModalConfig,
    EpisodeDecisionRequest,
    EpisodeDecisionResponse,
    FilterConfig,
    FilterConfigPatch,
    FilterDetail,
    FilterRun,
    FilterSummary,
    MultiModalAlignmentConfig,
    ReviewTransitionError,
    SensorStream,
    TemporalAlignmentConfig,
    VlmSettings,
    align_timeline,
)
from robot_data_studio.quality.audit_adapter import converted_finding_to_dict
from robot_data_studio.quality.check_run_reader import CheckRunReadResult
from robot_data_studio.quality.multimodal_alignment import MultimodalAlignmentEvaluation
from robot_data_studio.quality.motioncore_contract import validate_task_request
from robot_data_studio.quality.motioncore_http import MotionCoreHttpAdapter, MotionCoreRequestError
from robot_data_studio.quality.motioncore_runtime import (
    MotionCoreTaskStore,
    configured_motioncore_runtime,
)
from robot_data_studio.quality.motioncore_signals import MotionCoreSignalStore
from robot_data_studio.quality.store import CleaningConfigConflictError
from robot_data_studio.reports import MontageError, ReportSignals, create_episode_montage
from robot_data_studio.retention import sweep_expired_recordings
from robot_data_studio.training.gpu import GpuUnavailableError
from robot_data_studio.training.launcher import TrainingLauncher
from robot_data_studio.training.models import (
    ConfigInfo,
    CreateTrainingJobRequest,
    GpuInfo,
    TrainingConflictError,
    TrainingJob,
    TrainingTransitionError,
)
from robot_data_studio.training.reconciler import TrainingReconciler
from robot_data_studio.training.service import TrainingService
from robot_data_studio.video_inspection import (
    VideoArchiveRequest,
    VideoArchiveService,
    VideoInspectionService,
    VideoItemView,
)
from robot_data_studio.viewer import create_episode_recording

from .governance_routes import register_governance_routes

ARTIFACT_URL_TTL_SECONDS = 6 * 3600


class ScanRequest(BaseModel):
    path: str
    limit: int | None = 500


class CollectionPrepareRequest(BaseModel):
    source_type: str
    source_ref: dict[str, object]


class FieldMapRequest(BaseModel):
    path: str
    mapping: HDF5FieldMapping


class OwnershipRequest(BaseModel):
    """给数据集打归属标签。只有管理员能用, 见 /api/ownership。"""

    path: str
    owner_uuid: str | None = None
    owner_email: str | None = None
    visibility: str = "shared"


class CrossModalAlignmentRequestConfig(MultiModalAlignmentConfig):
    model_config = ConfigDict(extra="forbid")


class CrossModalAlignmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(min_length=1)
    episode_index: int = Field(ge=0, strict=True)
    config: CrossModalAlignmentRequestConfig = Field(
        default_factory=CrossModalAlignmentRequestConfig
    )

    @field_validator("project_id")
    @classmethod
    def validate_project_id(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("project_id must not be blank")
        return normalized


def _cross_modal_alignment_response(
    request: CrossModalAlignmentRequest,
    config: MultiModalAlignmentConfig,
    evaluation: MultimodalAlignmentEvaluation,
) -> dict:
    enabled_supported: list[str] = []
    if config.enable_cross_modal:
        if config.enable_action_vision:
            enabled_supported.append("action_vision")
        if config.enable_vision_tactile:
            enabled_supported.append("vision_tactile")
    enabled_checks = list(enabled_supported)
    if config.enable_cross_modal and config.enable_audio_text:
        enabled_checks.append("audio_text")

    available_pairs = [
        pair
        for pair in enabled_supported
        if (outcome := evaluation.pair_outcomes.get(pair)) is not None
        and outcome.available
    ]
    results: dict[str, dict] = {}
    for pair in available_pairs:
        outcome = evaluation.pair_outcomes[pair]
        result = outcome.result
        if result is None:
            continue
        results[pair] = {
            "source_count": result.source_count,
            "target_count": result.target_count,
            "mean_similarity": outcome.mean_similarity,
            "alignment_score": outcome.score,
            "matched_pairs": result.matched_pairs[:20],
            "video_camera": outcome.video_camera,
        }
    modality_pairs = [pair for pair in available_pairs if pair in results]
    unavailable_pairs = [pair for pair in enabled_checks if pair not in modality_pairs]

    if not config.enable_cross_modal or not enabled_checks:
        status = "unavailable"
    elif not unavailable_pairs:
        status = "success"
    elif modality_pairs:
        status = "partial"
    else:
        status = "unavailable"

    overall_score: float | None = None
    if status == "success" and modality_pairs:
        scores = [
            evaluation.pair_outcomes[pair].score
            for pair in modality_pairs
            if evaluation.pair_outcomes[pair].score is not None
        ]
        if len(scores) == len(modality_pairs):
            overall_score = round(sum(scores) / len(scores), 4)

    reasons = list(dict.fromkeys(evaluation.reasons))
    limitations = list(evaluation.limitations)
    issues = list(dict.fromkeys(finding.message for finding in evaluation.findings))
    if not config.enable_cross_modal:
        if "cross_modal_disabled" not in reasons:
            reasons.append("cross_modal_disabled")
        message = "Cross-modal alignment is disabled in the request config."
        if message not in issues:
            issues.append(message)
        if message not in limitations:
            limitations.append(message)
    elif not enabled_checks and "no_cross_modal_pairs" not in reasons:
        reasons.append("no_cross_modal_pairs")

    recommendations: list[str] = []
    if not config.enable_cross_modal:
        recommendations.append(
            "Enable enable_cross_modal and at least one supported modality pair "
            "to evaluate cross-modal alignment."
        )
    if config.enable_audio_text and "audio_text_unsupported" in reasons:
        recommendations.append(
            "Audio-text alignment is not implemented; disable enable_audio_text."
        )
    if "model_not_available" in reasons:
        recommendations.append(
            "Download and cache the CLIP ONNX model from the alignment models page; "
            "uncached models are never downloaded automatically."
        )
    if "missing_dependency" in reasons:
        recommendations.append(
            "Install the missing runtime dependency (onnxruntime for vision-tactile "
            "or scipy for action-vision) before rerunning."
        )
    if "tactile_evidence_unavailable" in reasons:
        recommendations.append(
            "Provide real tactile frames and timestamps through a dataset adapter "
            "implementing read_alignment_tactile_evidence."
        )
    if any(
        reason
        in {
            "video_evidence_unavailable",
            "video_missing",
            "video_timing_unavailable",
            "decode_failed",
            "invalid_alignment_evidence",
        }
        for reason in reasons
    ):
        recommendations.append(
            "Declare decodable video files with video_start_seconds/video_end_seconds "
            "and provide finite, monotonic real evidence."
        )

    return {
        "status": status,
        "project_id": request.project_id,
        "episode_index": request.episode_index,
        "modality_pairs": modality_pairs,
        "enabled_pairs": enabled_checks,
        "unavailable_pairs": unavailable_pairs,
        "results": results,
        "overall_score": overall_score,
        "issues": issues,
        "recommendations": recommendations,
        "limitations": list(dict.fromkeys(limitations)),
        "reasons": reasons,
        "available_checks": evaluation.available_checks,
        "unavailable_checks": evaluation.unavailable_checks,
        "parameters": evaluation.parameters,
    }


class StartOpenDatasetRequest(BaseModel):
    repo_id: str
    revision: str = "main"
    mirror: str = "hf-mirror"
    data_only: bool = False


def _safe_upload_name(name: str) -> str:
    """上传文件名只允许是「一个文件名」。

    ``UploadFile.filename`` 是客户端说了算的, 可以直接是 ``../../etc/x`` 或带目录分隔的名字,
    拼进 upload_dir 就写到了数据目录外面。剥到只剩最后一段, 再拒掉 ``.``/``..`` 这种没有
    实际名字的情况。
    """
    base = Path(name.replace("\\", "/")).name.strip()
    if not base or base in {".", ".."}:
        raise HTTPException(status_code=400, detail=f"非法文件名: {name!r}")
    return base


def _safe_relative_path(rel: str) -> str:
    """上传目录树里的相对路径: 允许子目录, 不允许往上跳。"""
    parts = [part for part in rel.replace("\\", "/").split("/") if part not in {"", "."}]
    if any(part == ".." for part in parts):
        raise HTTPException(status_code=400, detail=f"非法相对路径: {rel!r}")
    return "/".join(parts)


def _assert_safe_archive(archive: Path) -> None:
    """解包前检查归档**内部**的成员路径。

    只洗上传的文件名挡不住 zip-slip —— 压缩包里的成员名同样可以写 ``../``, 而
    ``shutil.unpack_archive`` 会照着写出去。
    """
    names: list[str] = []
    try:
        if zipfile.is_zipfile(archive):
            with zipfile.ZipFile(archive) as bundle:
                names = bundle.namelist()
        elif tarfile.is_tarfile(archive):
            with tarfile.open(archive) as bundle:
                names = [member.name for member in bundle.getmembers()]
    except (OSError, ValueError) as error:
        raise HTTPException(status_code=400, detail=f"归档文件读不了: {error}") from error

    for name in names:
        member = PurePosixPath(name.replace("\\", "/"))
        if member.is_absolute() or ".." in member.parts:
            raise HTTPException(status_code=400, detail=f"归档里含越界路径: {name!r}")


def _load_sign_secret(artifact_root: Path) -> bytes:
    """签名密钥: 优先环境变量 RDS_SIGN_SECRET,否则落盘持久化(重启后旧链接不失效)。

    刻意放在产物目录之外 —— 产物目录会被打包进备份,不想再多一份密钥进去。
    """
    env = os.environ.get("RDS_SIGN_SECRET")
    if env:
        return env.encode()
    secret_file = Path(artifact_root).parent / ".rds-sign-secret"
    if secret_file.is_file():
        return secret_file.read_bytes().strip()
    secret = os.urandom(32).hex().encode()
    secret_file.write_bytes(secret)
    secret_file.chmod(0o600)
    return secret


def _enable_retention_logging() -> None:
    """让产物清理的 INFO 真的落进日志。

    uvicorn 只配置自己的 logger, root 停在 WARNING 且没有 handler —— 模块级 INFO 会被
    静默丢掉(2026-09-23 实测: 清理确实跑了, 但 grep 不到任何日志)。清理是"删文件"这种
    要留痕的操作, 不能不留痕。
    """
    logger = logging.getLogger("robot_data_studio.retention")
    if logger.handlers:
        return
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(levelname)s:     %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False  # 免得日后 root 配了 handler 变成打两遍


def _build_training_launcher() -> TrainingLauncher | None:
    """要不要真的能把训练拉起来。

    **默认关**, 由 ``RDS_TRAINING_LAUNCHER=1`` 打开。这不是保守 —— 这台机器的 GPU 是共享
    的, 一次误触就是抢了别人跑了几天的卡。而且整个 P2 的前提是「10/16 竞赛训练停机、GPU1/2
    腾出来」, 在那之前平台上多存在一个能占卡的功能本身就是风险。所以让它显式打开。

    没打开时平台仍然完整可用, 只是新任务停在 ``pending``(不占卡、不写盘、不起进程)。
    """
    if os.environ.get("RDS_TRAINING_LAUNCHER", "").strip() not in {"1", "true", "yes"}:
        return None
    return TrainingLauncher()


async def _reconcile_forever(reconciler: TrainingReconciler) -> None:
    """对账循环。

    它必须是个**循环**而不是「有人看的时候才算」: 并发额度只有 1, 如果训练在凌晨挂了而没
    人对账, 那个任务就会一直显示 running 占着额度, 用户第二天建不出新任务, 而且看不出为什么。
    """
    while True:
        try:
            await asyncio.to_thread(reconciler.reconcile)
        except asyncio.CancelledError:
            raise
        except Exception:
            logging.getLogger("robot_data_studio.training").exception("训练状态对账失败")
        await asyncio.sleep(reconciler.interval)


async def _resume_pending_video_inspections(service: VideoInspectionService) -> None:
    """Requeue inspections that were interrupted by an API process restart."""
    try:
        pending = await asyncio.to_thread(service.recover_pending_inspections)
        for item_id, run_id in pending:
            await asyncio.to_thread(service.inspect, item_id, run_id)
    except asyncio.CancelledError:
        raise
    except Exception:
        logging.getLogger("robot_data_studio.video_inspection").exception(
            "恢复待处理的视频质检失败"
        )


def create_app(
    artifact_root: str | Path = ".rds-artifacts",
    samples_dir: str | Path | None = None,
) -> FastAPI:
    # lifespan 必须建在 FastAPI() 之前, 而它要用的对账器得等 artifact_root 到手才能建。
    # 用一行可变容器把先后顺序解开, 而不是为了这个把整个 create_app 重排。
    training_runtime: dict[str, object] = {}
    video_runtime: dict[str, VideoInspectionService] = {}

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        reconciler = training_runtime.get("reconciler")
        task: asyncio.Task | None = None
        video_task: asyncio.Task | None = None
        if isinstance(reconciler, TrainingReconciler):
            # 先对一遍再进循环: 后端重启后用户第一次打开页面看到的必须是真状态,
            # 而不是重启前那份过期的 jobs.json(那上面可能写着「running」而进程早没了)。
            await asyncio.to_thread(reconciler.reconcile)
            task = asyncio.create_task(_reconcile_forever(reconciler))
        video_service = video_runtime.get("service")
        if video_service is not None:
            video_task = asyncio.create_task(_resume_pending_video_inspections(video_service))
        try:
            yield
        finally:
            if task is not None:
                task.cancel()
            if video_task is not None:
                video_task.cancel()

    app = FastAPI(title="Robot Data Studio API", lifespan=lifespan)

    # CORS: allow the main TsingtaoAI frontend to embed RDS in an iframe
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            os.environ.get("RDS_CORS_ORIGIN", "http://localhost:8003"),
            "http://localhost:5173",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    service = ProjectService(Path(artifact_root))
    labeling = LabelingBoundaryService(service, Path(artifact_root))
    annotation = AnnotationGovernanceService(service, labeling=labeling)
    # 训练任务注册表也落在 artifact_root 下, 但产物(25G/ckpt)不进这里 —— 见 out_root。
    training_launcher = _build_training_launcher()
    training = TrainingService(
        Path(artifact_root), launcher=training_launcher,
        provenance_resolver=service.training_provenance,
    )
    training_reconciler = (
        TrainingReconciler(training, training_launcher) if training_launcher else None
    )
    training_runtime["reconciler"] = training_reconciler
    scanner = MetadataScanner()
    _enable_retention_logging()

    # 产物目录没有别的 GC 机制, 只在启动 + 录制时顺手清一次。.rrd 只可能由录制产生,
    # 所以这两个点覆盖了全部增长来源(没人录 = 没增长 = 不用清), 不必加后台定时任务。
    sweep_expired_recordings(service.artifact_root)

    # ── .rrd 产物签名 ──────────────────────────────────────────────────
    # ⚠️ Rerun 的 WASM viewer 在内部自己 fetch .rrd,不携带 cookie(实测: 同一时刻
    #    其它请求 200/201、唯独它 401),所以过不了 nginx 的 auth_request。
    #    改由后端签发限时签名 URL,nginx 对 /rds-app/api/artifacts/ 放行,后端校验。
    sign_secret = _load_sign_secret(Path(artifact_root))

    def _artifact_signature(filename: str, expires: int) -> str:
        return hmac.new(
            sign_secret, f"{filename}\n{expires}".encode(), hashlib.sha256
        ).hexdigest()

    def _artifact_url(filename: str) -> str:
        expires = int(time.time()) + ARTIFACT_URL_TTL_SECONDS
        return (
            f"/api/artifacts/{filename}"
            f"?exp={expires}&sig={_artifact_signature(filename, expires)}"
        )

    def _episode_video_url(
        project_id: str, episode_index: int, camera: str
    ) -> tuple[str, int]:
        return episode_media.build_media_url(
            sign_secret, project_id, episode_index, camera
        )

    # ── 归档 sweep 的后台任务 ───────────────────────────────────────────
    # asyncio 对任务只持弱引用, 不自己抓住的话它可能跑到一半被 GC 掉(而且不报错)。
    # 这个 set 挂在 create_app 的闭包里, 与 app 同生命周期。
    archive_tasks: set[asyncio.Task] = set()

    def _schedule_archive(project_id: str, token: str | None) -> None:
        """SSE 流用: BackgroundTasks 在 StreamingResponse 之后不可靠, 只能自己起任务。"""
        if not token:
            return
        task = asyncio.create_task(
            asyncio.to_thread(service.archive_passed, project_id, token=token)
        )
        archive_tasks.add(task)
        task.add_done_callback(archive_tasks.discard)

    samples_dir = Path(
        samples_dir
        if samples_dir is not None
        else os.environ.get(
            "RDS_SAMPLES_DIR",
            str(Path(__file__).resolve().parent.parent.parent / "data" / "samples"),
        )
    )
    upload_dir = Path(samples_dir) / ".uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    video_inspection = VideoInspectionService(Path(artifact_root) / "video-inspection")
    video_runtime["service"] = video_inspection
    video_archive = VideoArchiveService(video_inspection.store, video_inspection.item_path)

    # 浏览端点的白名单: 见 fs_browse.FsRoots —— 不配 RDS_FS_ROOTS 时退回数据目录本身。
    fs_roots = roots_from_env(samples_dir, os.environ.get("RDS_ARTIFACT_DIR", ""))
    open_datasets = OpenDatasetService(samples_dir, service.artifact_root)
    collection_sources = CollectionSourceRegistry()
    collection_tasks = CollectionTaskCoordinator()
    collection_adapters = {
        "upload": UploadSourceAdapter(),
        "server_path": ServerPathSourceAdapter(),
        "open_dataset": OpenDatasetSourceAdapter(open_datasets),
    }

    # 归属登记: 谁的数据谁能碰。未登记按 RDS_DEFAULT_VISIBILITY(默认共享, 与现状一致)。
    ownership = registry_for(service.artifact_root)
    authorize_dataset_path = build_dataset_authorizer(fs_roots, ownership)
    require_login = build_login_guard()
    require_admin = build_admin_guard()

    delivery_governance = DeliveryGovernanceService(service)
    require_project_access = build_project_guard(service, ownership)
    require_graded_access = build_graded_access_guard(delivery_governance)
    # 项目级端点整族挂依赖 —— 新增端点自动被覆盖, 不用记得另外补一行。
    # 分级授权在既有 ACL/归属检查之后叠加，未配置等级时保持既有可读行为。
    project_router = APIRouter(
        dependencies=[
            Depends(require_project_access),
            Depends(require_graded_access),
        ]
    )

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/formats")
    def formats():
        return service.formats()

    @app.get("/api/dataset-paths")
    def dataset_paths(actor: Annotated[Actor, Depends(require_login)]) -> list[str]:
        root = Path(samples_dir).expanduser().resolve()
        if not root.is_dir():
            return []
        paths: list[str] = []
        try:
            for entry in sorted(root.iterdir()):
                if not (entry.is_dir() or entry.is_symlink()):
                    continue
                # 登记成私有的数据集不出现在别人的下拉里 —— 否则列表本身就泄露了它的存在。
                if not ownership.visible_to(entry, actor):
                    continue
                if service.probe_dataset(str(entry)):
                    paths.append(str(entry.resolve()))
        except PermissionError:
            pass
        return paths

    @app.get("/api/ownership", dependencies=[Depends(require_admin)])
    def list_ownership() -> dict:
        """列出所有登记过的数据集归属(管理员)。"""
        return {"datasets": [entry.model_dump() for entry in ownership.entries()]}

    @app.post("/api/ownership", dependencies=[Depends(require_admin)])
    def set_ownership(payload: OwnershipRequest) -> dict:
        """给数据集打归属标签(管理员)。路径必须在可浏览的白名单内。"""
        try:
            resolved = fs_roots.resolve(payload.path)
        except PermissionError as error:
            raise HTTPException(status_code=403, detail=str(error)) from error
        try:
            entry = ownership.assign(
                resolved,
                owner_uuid=payload.owner_uuid,
                owner_email=payload.owner_email,
                visibility=payload.visibility,
            )
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return entry.model_dump()

    @app.delete("/api/ownership", dependencies=[Depends(require_admin)])
    def release_ownership(path: str = Query(...)) -> dict:
        """撤销登记: 该数据集回到默认可见性(管理员)。"""
        return {"released": ownership.release(path), "path": path}

    @app.post("/api/datasets/scan", response_model=ScanResult)
    def scan_datasets(request: ScanRequest, http_request: Request) -> ScanResult:
        """批量元数据扫描: 不 import 成项目也能先摸清一批数据的规模和健康度。"""
        authorize_dataset_path(request.path, http_request.cookies)
        try:
            return scanner.scan(request.path, limit=request.limit)
        except FileNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @app.get("/api/datasets/inspect", response_model=HDF5Structure)
    def inspect_dataset(http_request: Request, path: str = Query(...)) -> HDF5Structure:
        authorize_dataset_path(path, http_request.cookies)
        try:
            return describe_hdf5(path)
        except FileNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @app.get("/api/datasets/fieldmap", response_model=HDF5FieldMapping)
    def read_fieldmap(http_request: Request, path: str = Query(...)) -> HDF5FieldMapping:
        authorize_dataset_path(path, http_request.cookies)
        mapping = load_field_mapping(path)
        if mapping is None:
            raise HTTPException(status_code=404, detail=f"No field map at {fieldmap_path(path)}")
        return mapping

    @app.put("/api/datasets/fieldmap")
    def write_fieldmap(request: FieldMapRequest, http_request: Request) -> dict[str, str | int]:
        authorize_dataset_path(request.path, http_request.cookies)
        # 先拿这份映射真读一遍, 读不通就不落盘 —— 免得给用户留下一份坏 sidecar。
        try:
            episode_count = len(
                MappedHDF5DatasetAdapter(request.path, mapping=request.mapping).list_episodes()
            )
        except Exception as error:
            raise HTTPException(
                status_code=400, detail=f"Field map cannot read this dataset: {error}"
            ) from error
        written = save_field_mapping(request.path, request.mapping)
        return {"fieldmap_path": str(written), "episode_count": episode_count}

    @app.get("/api/fs/list", response_model=FsListing)
    def browse_filesystem(
        actor: Annotated[Actor, Depends(require_login)],
        path: str | None = Query(default=None),
    ) -> FsListing:
        """列目录名供前端点选路径; 不传 path 时从 samples 目录开始。"""
        target = path or samples_dir
        try:
            listing = list_directory(target, fs_roots)
            # 别人的私有数据集连名字都不该看见; 白名单管的是「出不出得去」, 这里管「看不看得见」。
            listing.entries = [
                entry for entry in listing.entries if ownership.visible_to(entry.path, actor)
            ]
            return listing
        except PermissionError as error:
            raise HTTPException(status_code=403, detail=str(error)) from error
        except FileNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except NotADirectoryError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @app.post("/api/datasets/upload")
    async def upload_dataset(
        file: Annotated[UploadFile, File()],
        origin: Annotated[str, Form()],
        provenance_json: Annotated[str | None, Form()] = None,
        signals_json: Annotated[str | None, Form()] = None,
    ):
        if not file.filename:
            raise HTTPException(status_code=400, detail="未选择文件")

        # 允许的扩展名
        allowed = {".zip", ".tar.gz", ".tgz", ".hdf5", ".h5", ".zarr.zip", ".mcap"}
        name_lower = file.filename.lower()
        is_archive = any(name_lower.endswith(ext) for ext in (".zip", ".tar.gz", ".tgz", ".zarr.zip"))
        is_single = any(name_lower.endswith(ext) for ext in (".hdf5", ".h5", ".mcap"))
        if not (is_archive or is_single):
            raise HTTPException(
                status_code=400,
                detail=f"不支持的文件类型。支持: {', '.join(sorted(allowed))}",
            )

        # filename 是客户端说了算的, 先剥成「一个文件名」再拼路径。
        filename = _safe_upload_name(file.filename)

        # 去重：文件名已存在则加时间戳
        dest = upload_dir / filename
        if dest.exists():
            stem, ext = os.path.splitext(filename)
            dest = upload_dir / f"{stem}_{int(time.time())}{ext}"

        # 归档会被解压成数据集目录, 单文件就留在原处 —— provenance 必须绑到**用户
        # 之后真正打开的那个路径**。绑到固定占位符上, 项目创建时按项目目录去读根本
        # 读不到; asset_id 仍用原始文件名, 所以去重改名不会让声明校验失败。
        dataset_path = dest
        if is_archive:
            dataset_name = dest.stem
            dataset_name = dataset_name.removesuffix(".tar")
            dataset_name = dataset_name.removesuffix(".zarr")
            dataset_path = Path(samples_dir).expanduser().resolve() / dataset_name

        try:
            service.bind_upload_provenance(
                str(dataset_path),
                origin,
                provenance_json,
                signals_json,
                asset_id=filename,
            )
        except ValueError as error:
            raise HTTPException(
                status_code=400, detail=f"Provenance declaration rejected: {error}"
            ) from error

        # 写入上传文件
        try:
            content = await file.read()
            dest.write_bytes(content)
        except OSError as error:
            raise HTTPException(status_code=500, detail=f"保存文件失败: {error}") from error

        # 如果是归档文件，解压到 samples_dir
        if is_archive:
            extract_to = dataset_path
            _assert_safe_archive(dest)
            try:
                shutil.unpack_archive(str(dest), str(extract_to))
            except (shutil.ReadError, ValueError, OSError) as error:
                raise HTTPException(
                    status_code=400,
                    detail=f"归档文件无法解压: {error}",
                ) from error
            return {
                "path": str(extract_to.resolve()),
                "filename": filename,
                "extracted": True,
                "format_hint": None,
            }

        # 单文件直接使用
        return {
            "path": str(dest.resolve()),
            "filename": filename,
            "extracted": False,
            "format_hint": None,
        }

    def _schedule_video_inspection(background: BackgroundTasks, item_id: str) -> None:
        run = video_inspection.queue_inspection(item_id)
        background.add_task(video_inspection.inspect, item_id, run.id)

    def _create_video_batch(display_name: str, request: Request):
        actor = resolve_actor(token_from_cookies(request.cookies))
        return video_inspection.create_batch(
            display_name,
            uploaded_by=actor.label,
            uploader_uuid=actor.uuid,
        )

    async def _save_video_upload(
        upload: UploadFile,
        batch_id: str,
        relative_path: str,
        *,
        archive_project_uuid: str | None = None,
        archive_mission_uuid: str | None = None,
    ):
        filename = Path(relative_path).name
        if Path(filename).suffix.lower() not in {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}:
            video_inspection.record_file_issue(
                batch_id, relative_path, "skipped", "不支持的视频格式"
            )
            return None
        item_id, destination = video_inspection.new_item_path(filename)
        digest = hashlib.sha256()
        size = 0
        try:
            with destination.open("wb") as output:
                while chunk := await upload.read(1024 * 1024):
                    output.write(chunk)
                    digest.update(chunk)
                    size += len(chunk)
        except OSError as error:
            destination.unlink(missing_ok=True)
            video_inspection.record_file_issue(batch_id, relative_path, "failed", str(error))
            return None
        finally:
            await upload.close()
        try:
            if bool(archive_project_uuid) != bool(archive_mission_uuid):
                raise ValueError("项目和任务必须同时指定")
            return video_inspection.register_item(
                batch_id=batch_id,
                item_id=item_id,
                display_name=filename,
                relative_path=relative_path,
                storage_path=destination,
                size_bytes=size,
                content_sha256=digest.hexdigest(),
                archive_project_uuid=archive_project_uuid,
                archive_mission_uuid=archive_mission_uuid,
            )
        except ValueError as error:
            destination.unlink(missing_ok=True)
            video_inspection.record_file_issue(batch_id, relative_path, "failed", str(error))
            return None

    @app.post("/api/videos/upload")
    async def upload_video(
        request: Request,
        background: BackgroundTasks,
        file: Annotated[UploadFile, File()],
        archive_project_uuid: Annotated[str, Form()],
        archive_mission_uuid: Annotated[str, Form()],
    ):
        if not file.filename:
            raise HTTPException(status_code=400, detail="未选择视频")
        filename = _safe_upload_name(file.filename)
        batch = _create_video_batch(filename, request)
        state = await _save_video_upload(
            file,
            batch.id,
            filename,
            archive_project_uuid=archive_project_uuid,
            archive_mission_uuid=archive_mission_uuid,
        )
        if state is None:
            raise HTTPException(status_code=400, detail="文件不是受支持的视频格式")
        _schedule_video_inspection(background, state.item.id)
        saved_batch, _ = video_inspection.batch(batch.id)
        return {
            "batch": saved_batch,
            "item": VideoItemView.from_state(video_inspection.item(state.item.id)),
        }

    @app.post("/api/video-batches")
    def create_video_batch(
        request: Request,
        display_name: str = Query(default="video-batch"),
    ):
        return _create_video_batch(_safe_upload_name(display_name), request)

    @app.post("/api/video-batches/{batch_id}/items")
    async def upload_video_batch_item(
        batch_id: str,
        background: BackgroundTasks,
        file: Annotated[UploadFile, File()],
        relative_path: str = Query(default=""),
        archive_project_uuid: str = Query(...),
        archive_mission_uuid: str = Query(...),
    ):
        try:
            video_inspection.store.get_batch(batch_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        if not file.filename:
            raise HTTPException(status_code=400, detail="未选择视频")
        safe_relative = _safe_relative_path(relative_path or _safe_upload_name(file.filename))
        state = await _save_video_upload(
            file,
            batch_id,
            safe_relative,
            archive_project_uuid=archive_project_uuid,
            archive_mission_uuid=archive_mission_uuid,
        )
        if state is None:
            raise HTTPException(status_code=400, detail="视频格式不支持或文件无法解码")
        _schedule_video_inspection(background, state.item.id)
        return VideoItemView.from_state(video_inspection.item(state.item.id))

    @app.post("/api/videos/upload-folder")
    async def upload_video_folder(
        request: Request,
        background: BackgroundTasks,
        files: Annotated[list[UploadFile], File()],
        archive_project_uuid: Annotated[str, Form()],
        archive_mission_uuid: Annotated[str, Form()],
    ):
        if not files:
            raise HTTPException(status_code=400, detail="未选择文件夹")
        first_name = (files[0].filename or "video-batch").replace("\\", "/")
        batch_name = _safe_upload_name(first_name.split("/")[0])
        batch = _create_video_batch(batch_name, request)
        for upload in files:
            raw_name = (upload.filename or "").replace("\\", "/")
            parts = raw_name.split("/")
            relative = "/".join(parts[1:]) if len(parts) > 1 and parts[0] == batch_name else raw_name
            try:
                relative = _safe_relative_path(relative)
            except HTTPException as error:
                video_inspection.record_file_issue(batch.id, raw_name, "failed", str(error.detail))
                await upload.close()
                continue
            if not relative:
                video_inspection.record_file_issue(batch.id, raw_name, "skipped", "空文件路径")
                await upload.close()
                continue
            state = await _save_video_upload(
                upload,
                batch.id,
                relative,
                archive_project_uuid=archive_project_uuid,
                archive_mission_uuid=archive_mission_uuid,
            )
            if state is not None:
                _schedule_video_inspection(background, state.item.id)
        saved_batch, states = video_inspection.batch(batch.id)
        return {
            "batch": saved_batch,
            "items": [VideoItemView.from_state(state) for state in states],
        }

    @app.get("/api/video-batches/{batch_id}")
    def get_video_batch(
        batch_id: str,
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=100, ge=1, le=500),
    ):
        try:
            batch, states = video_inspection.batch(batch_id, offset=offset, limit=limit)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        return {
            "batch": batch,
            "items": [VideoItemView.from_state(state) for state in states],
        }

    @app.get("/api/video-batches")
    def list_video_batches(
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=100, ge=1, le=500),
    ):
        batches = video_inspection.list_batches(offset=offset, limit=limit)
        summaries = []
        for batch in batches:
            counts = {"queued": 0, "running": 0, "completed": 0, "failed": 0}
            outcomes = {"passed": 0, "review": 0, "excluded": 0}
            item_offset = 0
            while item_offset < len(batch.item_ids):
                page = video_inspection.store.list_states(batch.id, offset=item_offset, limit=500)
                if not page:
                    break
                for state in page:
                    run = state.latest_run
                    status = run.status if run else "queued"
                    counts[status] += 1
                    if run and run.outcome:
                        outcomes[run.outcome] += 1
                item_offset += len(page)
            summaries.append({
                "batch": batch,
                "item_count": len(batch.item_ids),
                "file_issue_count": len(batch.file_issues),
                "inspection_counts": counts,
                "outcome_counts": outcomes,
            })
        return {"batches": summaries}

    @app.post("/api/video-items/{item_id}/inspections")
    def inspect_video_item(item_id: str, background: BackgroundTasks):
        try:
            run = video_inspection.queue_inspection(item_id)
            background.add_task(video_inspection.inspect, item_id, run.id)
            return VideoItemView.from_state(video_inspection.item(item_id))
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @app.get("/api/video-archive/projects")
    def video_archive_projects(http_request: Request):
        token = token_from_cookies(http_request.cookies)
        if not token:
            raise HTTPException(status_code=401, detail="缺少 authtoken cookie")
        try:
            from robot_data_studio.archive_client import list_projects

            return {"projects": list_projects(token)}
        except HTTPError as error:
            if error.code == 401:
                raise HTTPException(
                    status_code=401, detail="主站登录已过期，请重试"
                ) from error
            raise HTTPException(
                status_code=502, detail=f"主站项目列表拉取失败: {error}"
            ) from error
        except (URLError, OSError) as error:
            raise HTTPException(status_code=502, detail=f"主站项目列表拉取失败: {error}") from error

    @app.get("/api/video-archive/projects/{project_uuid}/missions")
    def video_archive_missions(project_uuid: str, http_request: Request):
        token = token_from_cookies(http_request.cookies)
        if not token:
            raise HTTPException(status_code=401, detail="缺少 authtoken cookie")
        try:
            from robot_data_studio.archive_client import list_missions

            return {"missions": list_missions(project_uuid, token)}
        except HTTPError as error:
            if error.code == 401:
                raise HTTPException(
                    status_code=401, detail="主站登录已过期，请重试"
                ) from error
            raise HTTPException(
                status_code=502, detail=f"主站任务列表拉取失败: {error}"
            ) from error
        except (URLError, OSError) as error:
            raise HTTPException(status_code=502, detail=f"主站任务列表拉取失败: {error}") from error

    @app.post("/api/video-archive")
    def archive_video_items(request: VideoArchiveRequest, http_request: Request):
        token = token_from_cookies(http_request.cookies)
        if not token:
            raise HTTPException(status_code=401, detail="缺少 authtoken cookie")
        try:
            outcomes = video_archive.archive_bound_items(request.item_ids, token=token)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        except HTTPError as error:
            if error.code == 401:
                raise HTTPException(
                    status_code=401, detail="主站登录已过期，请重试"
                ) from error
            raise HTTPException(
                status_code=502, detail=f"主站归档服务不可用: {error}"
            ) from error
        except (URLError, OSError) as error:
            raise HTTPException(status_code=502, detail=f"主站归档服务不可用: {error}") from error
        results = [
            ({"item_id": item.item_id, **item.model_dump(mode="json")}
             if hasattr(item, "model_dump") else item)
            for item in outcomes
        ]
        return {"results": results}

    @app.post("/api/datasets/upload-folder")
    async def upload_folder(
        files: Annotated[list[UploadFile], File()],
        origin: Annotated[str, Form()],
        provenance_json: Annotated[str | None, Form()] = None,
        signals_json: Annotated[str | None, Form()] = None,
    ):
        if not files or all(not f.filename for f in files):
            raise HTTPException(status_code=400, detail="未选择文件或文件夹")

        # 第一个文件的顶级目录名作为数据集名
        first_path = files[0].filename or "dataset"
        top_name = _safe_upload_name(first_path.split("/")[0])

        # 去重优先, 因为 provenance 要绑到**最终**落盘路径上: 目录被改名后仍然
        # 按用户拿着去建项目的那条路径认领得到。
        dest_root = Path(samples_dir).expanduser().resolve() / top_name
        if dest_root.exists():
            dest_root = Path(samples_dir).expanduser().resolve() / f"{top_name}_{int(time.time())}"

        try:
            service.bind_upload_provenance(
                str(dest_root),
                origin,
                provenance_json,
                signals_json,
                asset_id=top_name,
            )
        except ValueError as error:
            raise HTTPException(
                status_code=400, detail=f"Provenance declaration rejected: {error}"
            ) from error

        # 先把每个文件的相对路径都算完再落盘: 中途碰上一个 ../ 就整个请求失败,
        # 不留一个「一半成员写进去了」的数据集。
        planned: list[tuple[UploadFile, str, Path]] = []
        for f in files:
            if not f.filename:
                continue
            # filename 形如 "topFolder/subdir/file.txt" — 去掉顶级前缀
            parts = f.filename.split("/")
            rel = "/".join(parts[1:]) if len(parts) > 1 and parts[0] == top_name else f.filename
            rel = _safe_relative_path(rel)
            planned.append((f, rel, dest_root / rel if rel else dest_root))

        errors: list[str] = []
        saved = 0
        for f, rel, file_dest in planned:
            file_dest.parent.mkdir(parents=True, exist_ok=True)
            try:
                content = await f.read()
                file_dest.write_bytes(content)
                saved += 1
            except OSError as error:
                errors.append(f"{rel}: {error}")

        if errors and saved == 0:
            raise HTTPException(status_code=500, detail=f"所有文件写入失败: {'; '.join(errors[:3])}")

        return {
            "path": str(dest_root.resolve()),
            "filename": top_name,
            "extracted": False,
            "folder": True,
            "files_saved": saved,
            "errors": errors if errors else None,
        }

    # ================= 开源数据集接入 =================
    # 下载在后台线程跑, 这里只负责建任务/查进度/把下载好的目录接到项目上。
    @app.get("/api/open-datasets/catalog", dependencies=[Depends(require_login)])
    def open_dataset_catalog():
        return open_datasets.catalog()

    @app.get("/api/collection/source-types", dependencies=[Depends(require_login)])
    def collection_source_types():
        return [asdict(source) for source in collection_sources.list_enabled()]

    @app.post("/api/collection/prepare", dependencies=[Depends(require_login)])
    def prepare_collection_source(request: CollectionPrepareRequest, http_request: Request):
        try:
            collection_sources.resolve(request.source_type)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        adapter = collection_adapters.get(request.source_type)
        if adapter is None:
            raise HTTPException(status_code=400, detail="Collection source adapter is unavailable")

        path = request.source_ref.get("path")
        if request.source_type == "open_dataset":
            job_id = request.source_ref.get("job_id") or request.source_ref.get("jobUuid")
            if not isinstance(job_id, str):
                raise HTTPException(status_code=400, detail="open_dataset requires job_id")
            try:
                job = open_datasets.job(job_id)
            except KeyError as error:
                raise HTTPException(status_code=404, detail=f"Open dataset job does not exist: {job_id}") from error
            if job.get("status") != "succeeded" or not isinstance(job.get("path"), str):
                raise HTTPException(status_code=400, detail=f"Open dataset job is not complete: {job_id}")
            path = job["path"]
        if not isinstance(path, str) or not path:
            raise HTTPException(status_code=400, detail="Collection source requires a path")
        authorize_dataset_path(path, http_request.cookies)
        source_ref = dict(request.source_ref)
        if request.source_type == "open_dataset":
            source_ref["path"] = path
        try:
            return adapter.prepare(source_ref)
        except (OSError, ValueError, UnsupportedDatasetFormat) as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @app.post("/api/collection-tasks", dependencies=[Depends(require_login)])
    def initialize_collection_task(
        http_request: Request,
        payload: dict[str, object] = Body(...),
        request_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> dict[str, object]:
        source_type = payload.get("sourceType")
        if not isinstance(source_type, str):
            raise HTTPException(status_code=400, detail="sourceType is required")
        try:
            collection_sources.resolve(source_type)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        token = token_from_cookies(http_request.cookies)
        if not token:
            raise HTTPException(status_code=401, detail="Authentication required")
        try:
            return collection_tasks.initialize(payload, token, request_key or "")
        except HTTPError as error:
            raise HTTPException(status_code=error.code, detail=error.reason) from error
        except URLError as error:
            raise HTTPException(status_code=503, detail=f"Main site unavailable: {error}") from error

    @app.post("/api/collection-tasks/{task_uuid}/upload-session", dependencies=[Depends(require_login)])
    def create_collection_upload_session(task_uuid: str, http_request: Request) -> dict[str, object]:
        token = token_from_cookies(http_request.cookies)
        if not token:
            raise HTTPException(status_code=401, detail="Authentication required")
        try:
            return collection_tasks.create_upload_session(task_uuid, token)
        except HTTPError as error:
            raise HTTPException(status_code=error.code, detail=error.reason) from error
        except URLError as error:
            raise HTTPException(status_code=503, detail=f"Main site unavailable: {error}") from error

    @app.post("/api/collection-tasks/{task_uuid}/prepare-upload", dependencies=[Depends(require_login)])
    def prepare_uploaded_collection(
        task_uuid: str,
        payload: dict[str, object] = Body(...),
    ) -> dict[str, object]:
        try:
            task_uuid = str(UUID(task_uuid))
        except ValueError as error:
            raise HTTPException(status_code=400, detail="Invalid collection task UUID") from error
        files = payload.get("files")
        expected_manifest = payload.get("manifest")
        endpoint = payload.get("endpoint")
        bucket = payload.get("bucket")
        region = payload.get("region")
        if not isinstance(files, list) or not all(isinstance(item, dict) for item in files):
            raise HTTPException(status_code=400, detail="Upload session files are required")
        if not isinstance(expected_manifest, list) or not all(
            isinstance(item, dict) for item in expected_manifest
        ):
            raise HTTPException(status_code=400, detail="Selected manifest is required")
        if not all(isinstance(value, str) and value for value in (endpoint, bucket, region)):
            raise HTTPException(status_code=400, detail="Upload storage location is incomplete")
        destination = service.artifact_root / "collection-tasks" / task_uuid
        try:
            from robot_data_studio.archive_client import resolve_s3_endpoint

            prepared = collection_adapters["upload"].materialize(
                files,
                endpoint=resolve_s3_endpoint(),
                bucket=bucket,
                region=region,
                destination=destination,
            )
            normalized_manifest = [
                {
                    "path": entry.get("relativePath"),
                    "size": entry.get("size"),
                    "sha256": entry.get("sha256"),
                }
                for entry in expected_manifest
            ]
            differences = compare_manifests(normalized_manifest, prepared["manifest"])
            if differences:
                raise ValueError(f"Uploaded data does not match the selection: {differences}")
            return prepared
        except (OSError, ValueError, UnsupportedDatasetFormat) as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @app.patch("/api/collection-tasks/{task_uuid}/upload-progress", dependencies=[Depends(require_login)])
    def record_collection_upload_progress(
        task_uuid: str,
        http_request: Request,
        payload: dict[str, object] = Body(...),
    ) -> dict[str, object]:
        token = token_from_cookies(http_request.cookies)
        if not token:
            raise HTTPException(status_code=401, detail="Authentication required")
        try:
            return collection_tasks.record_upload_progress(task_uuid, payload, token)
        except HTTPError as error:
            raise HTTPException(status_code=error.code, detail=error.reason) from error
        except URLError as error:
            raise HTTPException(status_code=503, detail=f"Main site unavailable: {error}") from error

    @app.post("/api/collection-tasks/{task_uuid}/{action}", dependencies=[Depends(require_login)])
    def collection_upload_action(
        task_uuid: str, action: str, http_request: Request
    ) -> dict[str, object] | None:
        token = token_from_cookies(http_request.cookies)
        if not token:
            raise HTTPException(status_code=401, detail="Authentication required")
        try:
            return collection_tasks.upload_action(task_uuid, action, token)
        except ValueError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except HTTPError as error:
            raise HTTPException(status_code=error.code, detail=error.reason) from error
        except URLError as error:
            raise HTTPException(status_code=503, detail=f"Main site unavailable: {error}") from error

    @app.post("/api/collection-tasks/{task_uuid}/finalize", dependencies=[Depends(require_login)])
    def finalize_collection_task(
        task_uuid: str,
        http_request: Request,
        payload: dict[str, object] = Body(...),
    ) -> dict[str, object]:
        token = token_from_cookies(http_request.cookies)
        if not token:
            raise HTTPException(status_code=401, detail="Authentication required")
        try:
            result = collection_tasks.finalize(task_uuid, payload, token)
            task = collection_tasks.get_task(task_uuid, token)
            source_ref = task.get("sourceRef")
            if task.get("sourceType") == "open_dataset" and isinstance(source_ref, dict):
                job_id = source_ref.get("jobUuid") or source_ref.get("job_id")
                if isinstance(job_id, str) and job_id:
                    open_datasets.mark_imported(job_id, str(task.get("projectUuid", "")))
            return result
        except HTTPError as error:
            raise HTTPException(status_code=error.code, detail=error.reason) from error
        except URLError as error:
            raise HTTPException(status_code=503, detail=f"Main site unavailable: {error}") from error

    @app.get("/api/datasets/{dataset_uuid}/context", dependencies=[Depends(require_login)])
    def load_dataset_context(dataset_uuid: str, http_request: Request) -> Project:
        token = token_from_cookies(http_request.cookies)
        if not token:
            raise HTTPException(status_code=401, detail="Authentication required")
        try:
            dataset = collection_tasks.get_dataset(dataset_uuid, token)
        except HTTPError as error:
            raise HTTPException(status_code=error.code, detail=error.reason) from error
        except URLError as error:
            raise HTTPException(status_code=503, detail=f"Main site unavailable: {error}") from error
        return open_registered_dataset_context(dataset_uuid, dataset, http_request)

    @app.get("/api/collection-tasks/{task_uuid}/context", dependencies=[Depends(require_login)])
    def load_collection_task_context(task_uuid: str, http_request: Request) -> Project:
        token = token_from_cookies(http_request.cookies)
        if not token:
            raise HTTPException(status_code=401, detail="Authentication required")
        try:
            task = collection_tasks.get_task(task_uuid, token)
        except HTTPError as error:
            raise HTTPException(status_code=error.code, detail=error.reason) from error
        except URLError as error:
            raise HTTPException(status_code=503, detail=f"Main site unavailable: {error}") from error
        dataset = task.get("dataset")
        if not isinstance(dataset, dict):
            raise HTTPException(status_code=404, detail=f"Task {task_uuid} has no Dataset")
        dataset = {
            **dataset,
            "status": task.get("datasetStatus"),
            "projectUuid": task.get("projectUuid"),
            "collectionTaskUuid": task.get("taskUuid"),
            "archiveMissionUuid": task.get("missionUuid"),
            "sourceType": task.get("sourceType"),
        }
        return open_registered_dataset_context(str(task.get("datasetUuid", "")), dataset, http_request)

    def open_registered_dataset_context(
        dataset_uuid: str, dataset: dict[str, object], http_request: Request
    ) -> Project:
        if dataset.get("status") != "ready":
            raise HTTPException(status_code=409, detail=f"Dataset {dataset_uuid} is not ready")
        path = dataset.get("path")
        if not isinstance(path, str) or not path:
            raise HTTPException(status_code=404, detail=f"Dataset {dataset_uuid} has no readable path")
        authorize_dataset_path(path, http_request.cookies)
        try:
            project = service.project(dataset_uuid)
        except KeyError:
            try:
                project = service.create(
                    path,
                    format_hint=dataset.get("format") if isinstance(dataset.get("format"), str) else None,
                    project_uuid=dataset.get("projectUuid") if isinstance(dataset.get("projectUuid"), str) else None,
                    dataset_uuid=dataset_uuid,
                    task_uuid=dataset.get("collectionTaskUuid") if isinstance(dataset.get("collectionTaskUuid"), str) else None,
                    source_type=dataset.get("sourceType") if isinstance(dataset.get("sourceType"), str) else "legacy",
                    source_ref=dataset.get("sourceRef") if isinstance(dataset.get("sourceRef"), dict) else None,
                    artifact_project_id=dataset.get("rdsProjectId") if isinstance(dataset.get("rdsProjectId"), str) else None,
                    archive_mission_uuid=dataset.get("archiveMissionUuid") if isinstance(dataset.get("archiveMissionUuid"), str) else None,
                )
            except (UnsupportedDatasetFormat, ValueError, OSError) as error:
                raise HTTPException(status_code=400, detail=str(error)) from error

        task_uuid = dataset.get("collectionTaskUuid")
        if isinstance(task_uuid, str) and not isinstance(
            dataset.get("archiveMissionUuid"), str
        ):
            token = token_from_cookies(http_request.cookies)
            if not token:
                raise HTTPException(status_code=401, detail="Authentication required")
            legacy_mission_uuid = service.archive_mission_uuid(project.id)
            try:
                binding = collection_tasks.ensure_archive_mission(
                    task_uuid, token, legacy_mission_uuid
                )
            except HTTPError as error:
                raise HTTPException(status_code=error.code, detail=error.reason) from error
            except URLError as error:
                raise HTTPException(
                    status_code=503, detail=f"Main site unavailable: {error}"
                ) from error
            mission_uuid = binding.get("missionUuid")
            if not isinstance(mission_uuid, str) or not mission_uuid:
                raise HTTPException(
                    status_code=502,
                    detail=f"Main site did not bind an archive Mission for task {task_uuid}",
                )
            service.set_archive_mission(project.id, mission_uuid)
        return project

    @app.get("/api/open-datasets/jobs", dependencies=[Depends(require_login)])
    def open_dataset_jobs():
        return open_datasets.jobs()

    @app.post(
        "/api/open-datasets/jobs",
        status_code=202,
        dependencies=[Depends(require_login)],
    )
    def start_open_dataset_job(request: StartOpenDatasetRequest):
        try:
            return open_datasets.start(
                request.repo_id,
                request.revision,
                request.mirror,
                request.data_only,
            )
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @app.get(
        "/api/open-datasets/jobs/{job_id}",
        dependencies=[Depends(require_login)],
    )
    def get_open_dataset_job(job_id: str):
        try:
            return open_datasets.job(job_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=f"任务不存在: {job_id}") from error

    @app.post(
        "/api/open-datasets/jobs/{job_id}/import",
        status_code=201,
        response_model=Project,
        dependencies=[Depends(require_login)],
    )
    def import_open_dataset(
        job_id: str,
        http_request: Request,
        project_uuid: str | None = Query(default=None),
    ) -> Project:
        try:
            job = open_datasets.job(job_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=f"任务不存在: {job_id}") from error
        if job["status"] != "succeeded" or not job.get("path"):
            raise HTTPException(status_code=400, detail="下载尚未完成, 不能导入")
        path = str(job["path"])
        authorize_dataset_path(path, http_request.cookies)
        try:
            project = service.create(path, project_uuid=project_uuid)
        except (UnsupportedDatasetFormat, ValueError, OSError) as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        open_datasets.mark_imported(job_id, project.id)
        return project

    @app.post("/api/projects", status_code=201, response_model=Project)
    def create_project(
        request: CreateProjectRequest,
        http_request: Request,
        project_uuid: str | None = Query(default=None),
    ) -> Project:
        authorize_dataset_path(request.path, http_request.cookies)
        try:
            return service.create(
                request.path,
                request.format_hint,
                project_uuid=project_uuid,
                scene=request.scene,
                task_version=request.task_version,
                generator_version=request.generator_version,
                dataset_uuid=request.dataset_uuid,
                task_uuid=request.task_uuid,
                source_type=request.source_type,
                source_ref=request.source_ref,
                artifact_project_id=request.artifact_project_id,
            )
        except (UnsupportedDatasetFormat, ValueError, OSError) as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @project_router.get("/api/projects/{project_id}", response_model=Project)
    def get_project(project_id: str) -> Project:
        try:
            return service.project(project_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @project_router.get(
        "/api/projects/{project_id}/provenance",
        response_model=ProvenanceView,
    )
    def project_provenance(project_id: str) -> ProvenanceView:
        try:
            episodes = service.provenance_action_sources(project_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return ProvenanceView(project_id=project_id, episodes=episodes)

    @project_router.get("/api/projects/{project_id}/episodes")
    def episodes(project_id: str, limit: int | None = Query(default=100, ge=1, le=1000)):
        try:
            return service.reader(project_id).list_episodes(limit=limit)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @project_router.get(
        "/api/projects/{project_id}/sidecar-notes",
        response_model=SidecarNotesResponse,
    )
    def project_sidecar_notes(project_id: str) -> SidecarNotesResponse:
        try:
            return service.sidecar_notes(project_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @project_router.get(
        "/api/projects/{project_id}/episodes/{episode_index}/sidecar-notes",
        response_model=SidecarNotesResponse,
    )
    def episode_sidecar_notes(
        project_id: str, episode_index: int
    ) -> SidecarNotesResponse:
        try:
            return service.sidecar_notes(project_id, episode_index=episode_index)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @project_router.get(
        "/api/projects/{project_id}/episodes/{episode_index}/video-url",
        response_model=episode_media.VideoUrlResponse,
    )
    def episode_video_url(
        project_id: str,
        episode_index: int,
        camera: str = Query(min_length=1),
    ) -> episode_media.VideoUrlResponse:
        try:
            episode_media.resolve_video(
                service.reader(project_id), episode_index, camera, fs_roots
            )
        except FileNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except PermissionError as error:
            raise HTTPException(status_code=403, detail=str(error)) from error
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        url, expires = _episode_video_url(project_id, episode_index, camera)
        return episode_media.VideoUrlResponse(
            url=url,
            camera=camera,
            expires_at=expires,
            boundary=episode_media.SHARED_FILE_BOUNDARY,
        )

    @project_router.get("/api/projects/{project_id}/episodes/{episode_index}/frames")
    def frames(project_id: str, episode_index: int):
        try:
            return service.reader(project_id).read_episode_frames(episode_index)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    def motioncore_runtime_config():
        try:
            return configured_motioncore_runtime(os.environ)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    def motioncore_adapter(config):
        if config.mode.mode == "mock":
            raise HTTPException(status_code=409, detail="mock mode has no production task API")
        if config.mode.status != "ready":
            raise HTTPException(
                status_code=503,
                detail={"status": "unavailable", "reason": config.mode.reason},
            )
        return MotionCoreHttpAdapter(
            config.endpoint or "", config.credential or "", protocol_confirmed=True
        )

    def motioncore_record(
        client_task_id: str, task: dict[str, object]
    ) -> dict[str, object]:
        return {
            "client_task_id": client_task_id,
            "task_id": task.get("task_id"),
            "state": task.get("state"),
            "progress": task.get("progress"),
            "error": task.get("error"),
            "artifacts": task.get("artifacts", []),
            "mode": task.get("mode", "production"),
            "cancellation": None,
            "transport_error": None,
        }

    def motioncore_request_failure(error: MotionCoreRequestError) -> HTTPException:
        return HTTPException(
            status_code=502,
            detail={"status": "failed", "kind": error.kind, "message": str(error)},
        )

    @project_router.get("/api/projects/{project_id}/motioncore/runtime")
    def motioncore_runtime(project_id: str) -> dict[str, object]:
        try:
            service.project(project_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        config = motioncore_runtime_config()
        store = MotionCoreTaskStore(service.project_artifact_dir(project_id))
        return {**config.status(), "tasks": store.list()}

    @project_router.post("/api/projects/{project_id}/motioncore/tasks", status_code=201)
    def submit_motioncore_task(
        project_id: str, payload: dict[str, object]
    ) -> dict[str, object]:
        try:
            service.project(project_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        config = motioncore_runtime_config()
        adapter = motioncore_adapter(config)
        try:
            task_request = validate_task_request(payload)
        except ValueError as error:
            adapter.close()
            raise HTTPException(status_code=400, detail=str(error)) from error
        store = MotionCoreTaskStore(service.project_artifact_dir(project_id))
        client_task_id = task_request["client_task_id"]
        try:
            task = dict(adapter.submit_task(task_request))
        except MotionCoreRequestError as error:
            record = motioncore_record(
                client_task_id, {"state": "failed", "mode": config.mode.mode}
            )
            record["transport_error"] = {"kind": error.kind, "message": str(error)}
            store.save(record)
            raise motioncore_request_failure(error) from error
        finally:
            adapter.close()
        record = motioncore_record(client_task_id, task)
        store.save(record)
        return record

    @project_router.get("/api/projects/{project_id}/motioncore/tasks/{client_task_id}")
    def read_motioncore_task(project_id: str, client_task_id: str) -> dict[str, object]:
        try:
            service.project(project_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        store = MotionCoreTaskStore(service.project_artifact_dir(project_id))
        record = store.get(client_task_id)
        if record is None:
            raise HTTPException(status_code=404, detail="MotionCore task not found")
        config = motioncore_runtime_config()
        task_id = record.get("task_id")
        if (
            config.mode.mode == "production"
            and config.mode.status == "ready"
            and isinstance(task_id, str)
            and task_id
            and record.get("state") not in {"succeeded", "failed", "cancelled"}
        ):
            adapter = motioncore_adapter(config)
            try:
                task = dict(adapter.get_task(task_id))
            except MotionCoreRequestError as error:
                record["transport_error"] = {"kind": error.kind, "message": str(error)}
                store.save(record)
                raise motioncore_request_failure(error) from error
            finally:
                adapter.close()
            record = {
                **record,
                **{
                    key: task.get(key)
                    for key in ("task_id", "state", "progress", "error", "artifacts", "mode")
                },
                "transport_error": None,
            }
            store.save(record)
        return record

    @project_router.post(
        "/api/projects/{project_id}/motioncore/tasks/{client_task_id}/cancel"
    )
    def cancel_motioncore_task(
        project_id: str, client_task_id: str, payload: dict[str, object]
    ) -> dict[str, object]:
        try:
            service.project(project_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        store = MotionCoreTaskStore(service.project_artifact_dir(project_id))
        record = store.get(client_task_id)
        if record is None:
            raise HTTPException(status_code=404, detail="MotionCore task not found")
        config = motioncore_runtime_config()
        adapter = motioncore_adapter(config)
        task_id = record.get("task_id")
        actor = payload.get("actor")
        reason = payload.get("reason")
        try:
            if not isinstance(task_id, str) or not task_id:
                raise HTTPException(
                    status_code=409, detail="MotionCore task has no remote task_id"
                )
            if (
                not isinstance(actor, str)
                or not actor.strip()
                or not isinstance(reason, str)
                or not reason.strip()
            ):
                raise HTTPException(
                    status_code=400, detail="cancel actor and reason are required"
                )
            cancelled = dict(adapter.cancel_task(task_id, actor=actor, reason=reason))
        except MotionCoreRequestError as error:
            record["transport_error"] = {"kind": error.kind, "message": str(error)}
            store.save(record)
            raise motioncore_request_failure(error) from error
        finally:
            adapter.close()
        updated = {
            **record,
            "task_id": cancelled.get("task_id", task_id),
            "state": cancelled.get("state"),
            "cancellation": cancelled.get("cancellation"),
            "mode": cancelled.get("mode", config.mode.mode),
            "transport_error": None,
        }
        store.save(updated)
        return updated

    @project_router.get(
        "/api/projects/{project_id}/motioncore/tasks/{client_task_id}"
        "/artifacts/{artifact_id}"
    )
    def read_motioncore_artifact(
        project_id: str, client_task_id: str, artifact_id: str
    ) -> dict[str, object]:
        try:
            service.project(project_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        store = MotionCoreTaskStore(service.project_artifact_dir(project_id))
        record = store.get(client_task_id)
        if record is None:
            raise HTTPException(status_code=404, detail="MotionCore task not found")
        task_id = record.get("task_id")
        if not isinstance(task_id, str) or not task_id:
            raise HTTPException(
                status_code=409, detail="MotionCore task has no remote task_id"
            )
        config = motioncore_runtime_config()
        adapter = motioncore_adapter(config)
        try:
            artifact = dict(adapter.get_artifact(task_id, artifact_id))
        except MotionCoreRequestError as error:
            raise motioncore_request_failure(error) from error
        finally:
            adapter.close()
        return {
            "task_id": artifact["task_id"],
            "artifact_id": artifact["artifact_id"],
            "sha256": artifact["sha256"],
            "mode": artifact["mode"],
            "lineage": artifact["lineage"],
            "cancellation": artifact.get("cancellation"),
            "disposition": artifact["disposition"],
            "content_base64": base64.b64encode(artifact["content"]).decode("ascii"),
        }

    @project_router.get("/api/projects/{project_id}/motioncore/signals")
    def list_motioncore_signals(project_id: str) -> dict[str, object]:
        try:
            service.project(project_id)
            registry = MotionCoreSignalStore(service.project_artifact_dir(project_id))
            return {"signals": registry.list_registered()}
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @project_router.post(
        "/api/projects/{project_id}/motioncore/signals", status_code=201
    )
    def register_motioncore_signal(
        project_id: str, payload: dict[str, object]
    ) -> dict[str, str]:
        try:
            service.project(project_id)
            registry = MotionCoreSignalStore(service.project_artifact_dir(project_id))
            return registry.register(
                payload.get("name"),
                value_type=payload.get("value_type"),
                derivation=payload.get("derivation"),
            )
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @project_router.post("/api/projects/{project_id}/motioncore/signals/import", status_code=201)
    def import_motioncore_signals(
        project_id: str, payload: dict[str, object]
    ) -> dict[str, object]:
        try:
            reader = service.reader(project_id)
            episode_index = payload.get("episode_index")
            if not isinstance(episode_index, int) or isinstance(episode_index, bool):
                raise ValueError("episode_index must be an integer")
            reader.episode(episode_index)
            frame_count = len(reader.read_episode_frames(episode_index))
            registry = MotionCoreSignalStore(service.project_artifact_dir(project_id))
            return registry.import_episode(
                episode_index,
                frame_count=frame_count,
                signals=payload.get("signals"),
                lineage=payload.get("lineage"),
            )
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @project_router.get(
        "/api/projects/{project_id}/episodes/{episode_index}/motioncore/signals"
    )
    def read_motioncore_signals(project_id: str, episode_index: int) -> dict[str, object]:
        try:
            service.reader(project_id).episode(episode_index)
            registry = MotionCoreSignalStore(service.project_artifact_dir(project_id))
            return registry.episode(episode_index)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @project_router.get(
        "/api/projects/{project_id}/report-signals",
        response_model=ReportSignals,
    )
    def report_signals(
        project_id: str,
        episode_index: int = Query(ge=0),
    ) -> ReportSignals:
        try:
            return service.report_signals(project_id, episode_index)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @project_router.get(
        "/api/projects/{project_id}/episodes/{episode_index}/visual-quality/frame",
        response_class=Response,
    )
    def visual_quality_frame(
        project_id: str,
        episode_index: int,
        camera: str = Query(min_length=1),
        frame: int = Query(ge=0),
        width: int = Query(default=640, ge=160, le=1600),
    ) -> Response:
        try:
            content = service.visual_quality_frame(
                project_id,
                episode_index,
                camera,
                frame,
                width,
            )
            return Response(
                content=content,
                media_type="image/jpeg",
                headers={"Cache-Control": "private, max-age=3600"},
            )
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        except RuntimeError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @project_router.post(
        "/api/projects/{project_id}/episodes/{episode_index}/recording",
        status_code=201,
    )
    def recording(project_id: str, episode_index: int) -> dict[str, str]:
        try:
            filename = f"{project_id}-episode-{episode_index:06d}.rrd"
            output = service.artifact_root / filename
            sweep_expired_recordings(service.artifact_root)
            create_episode_recording(service.reader(project_id), episode_index, output)
            return {"recording_url": _artifact_url(filename)}
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @project_router.post("/api/projects/{project_id}/episodes/{episode_index}/recording/warm")
    def warm_recording(project_id: str, episode_index: int) -> dict[str, str]:
        try:
            service.reader(project_id).episode(episode_index)
            return {"status": "warmed"}
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @project_router.post(
        "/api/projects/{project_id}/episodes/{episode_index}/montage",
        status_code=201,
    )
    def montage(project_id: str, episode_index: int) -> dict[str, str]:
        """一集的「多路相机 + 状态/动作曲线」概览视频。

        产物走和 .rrd 同一条签名 URL 流程: <video> 标签不会带 cookie, 过不了 auth_request。
        """
        try:
            output = create_episode_montage(
                service.reader(project_id),
                episode_index,
                service.artifact_root,
                name_prefix=f"{project_id}-episode-{episode_index:06d}-montage",
            )
            return {"montage_url": _artifact_url(output.name)}
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except MontageError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @project_router.post("/api/projects/{project_id}/exports", status_code=201)
    def export(project_id: str, request: ExportRequest) -> dict[str, str | int]:
        # output_dir 是用户随手填的, 以前是「哪都能写」——收进白名单, 否则这就是个任意写。
        # 归一化后再比: 用户会连引号一起粘进来, service 落盘时也会剥引号, 两边得看同一个路径。
        if request.options.output_dir:
            try:
                fs_roots.resolve(_normalize_filesystem_path(request.options.output_dir))
            except PermissionError as error:
                raise HTTPException(status_code=400, detail=str(error)) from error
        try:
            output = service.export_dataset(
                project_id,
                request.format,
                request.episode_indexes,
                request.options.output_dir,
                export_options=request.options,
            )
            return {
                "output_path": str(output.output_path),
                "report_path": str(output.report_path),
                "format": output.format,
                "episode_count": output.episode_count,
            }
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except (UnsupportedDatasetFormat, ValueError) as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    # ── 归档: 质检通过的集 → 主站数据表 ────────────────────────────────
    # 身份就是转发出去的 authtoken cookie —— 不另建一套凭证。

    @project_router.get("/api/projects/{project_id}/missions")
    def missions(
        project_id: str,
        http_request: Request,
        project_uuid: str | None = Query(default=None),
    ) -> dict[str, object]:
        token = token_from_cookies(http_request.cookies)
        if not token:
            raise HTTPException(status_code=401, detail="缺少 authtoken cookie")
        try:
            found = service.missions(project_id, project_uuid, token)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        except (HTTPError, URLError, OSError) as error:
            raise HTTPException(status_code=502, detail=f"主站 mission 列表拉取失败: {error}") from error
        return {
            "project_uuid": project_uuid or service.project_uuid(project_id),
            "missions": found,
        }

    @project_router.post("/api/projects/{project_id}/archive", status_code=201)
    def archive(project_id: str, request: ArchiveRequest, http_request: Request) -> dict[str, object]:
        token = token_from_cookies(http_request.cookies)
        if not token:
            raise HTTPException(status_code=401, detail="缺少 authtoken cookie")
        task_uuid = service.collection_task_uuid(project_id)
        mission_uuid = service.archive_mission_uuid(project_id)
        if task_uuid:
            try:
                binding = collection_tasks.ensure_archive_mission(
                    task_uuid, token, mission_uuid
                )
                mission_uuid = str(binding.get("missionUuid") or "")
                if not mission_uuid:
                    raise HTTPException(
                        status_code=502,
                        detail=f"Main site did not return the bound archive Mission for task {task_uuid}",
                    )
                service.set_archive_mission(project_id, mission_uuid)
            except HTTPError as error:
                raise HTTPException(status_code=error.code, detail=error.reason) from error
            except URLError as error:
                raise HTTPException(
                    status_code=503, detail=f"Main site unavailable: {error}"
                ) from error
            if request.mission_uuid and request.mission_uuid != mission_uuid:
                raise HTTPException(
                    status_code=409,
                    detail="Archive Mission is bound to the collection task and cannot be changed",
                )
        elif request.mission_uuid:
            mission_uuid = request.mission_uuid
        if not mission_uuid:
            raise HTTPException(status_code=409, detail="Dataset has no archive Mission bound")
        try:
            results = service.archive_episodes(
                project_id,
                request.episode_indexes,
                mission_uuid=mission_uuid,
                token=token,
                project_uuid=request.project_uuid,
                force=request.force,
            )
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return {"mission_uuid": mission_uuid, "results": results}

    @project_router.get("/api/projects/{project_id}/archive")
    def archive_state(project_id: str) -> dict[str, object]:
        try:
            state = service.archive_state(project_id)
            summary = service.cleaning_summary(project_id)
            dataset_name = state.dataset_name or service.dataset_name(project_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        return {
            "mission_uuid": service.archive_mission_uuid(project_id),
            "dataset_name": dataset_name,
            "items": [item.model_dump(mode="json") for item in state.items],
            "summary": {
                "archived": sum(1 for item in state.items if item.status == "archived"),
                "failed": sum(1 for item in state.items if item.status == "failed"),
                "passed": sum(1 for result in summary.results if result.status == "passed"),
                **archive_completeness_summary(state.items),
            },
        }

    @project_router.get("/api/projects/{project_id}/costs/budget-events")
    def budget_cost_events(project_id: str) -> dict[str, object]:
        try:
            return {
                "events": service.budget_events(project_id),
                "calibration": service.cost_calibration(project_id),
            }
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @project_router.get("/api/projects/{project_id}/archive/evidence/{episode_index}")
    def archive_evidence(project_id: str, episode_index: int) -> dict[str, object]:
        try:
            return service.verify_archive_evidence(project_id, episode_index)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @project_router.get("/api/projects/{project_id}/archive/{episode_index}/download")
    def download_archive_evidence(project_id: str, episode_index: int) -> Response:
        try:
            content = service.download_archive_evidence(project_id, episode_index)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        return Response(
            content=content,
            media_type="application/zip",
            headers={
                "Content-Disposition": (
                    f'attachment; filename="archive-bundle-{episode_index}.zip"'
                )
            },
        )

    @app.put("/api/projects/{project_id}/archive/config")
    def set_archive_mission(project_id: str, request: ArchiveMissionRequest) -> dict[str, object]:
        try:
            state = service.set_archive_mission(project_id, request.mission_uuid)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return {"mission_uuid": state.mission_uuid, "dataset_name": state.dataset_name}

    @project_router.post(
        "/api/projects/{project_id}/cleaning/runs",
        status_code=201,
        response_model=CleaningRun,
    )
    def run_cleaning(
        project_id: str,
        request: CleaningRunRequest,
        http_request: Request,
        background: BackgroundTasks,
    ) -> CleaningRun:
        try:
            run = service.run_cleaning(project_id, request)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except BudgetPausedError as error:
            raise HTTPException(
                status_code=409,
                detail={
                    "message": str(error),
                    "estimated_cost": error.estimate,
                    "budget": error.budget,
                },
            ) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        # 自动评分跑完顺手 sweep 一遍。挂后台: 上传慢或挂在半路, 都不该拖住这次评分。
        background.add_task(
            service.archive_passed, project_id, token=token_from_cookies(http_request.cookies)
        )
        return run

    @project_router.get("/api/projects/{project_id}/cleaning", response_model=CleaningSummary)
    def cleaning(project_id: str) -> CleaningSummary:
        try:
            return service.cleaning_summary(project_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @project_router.get(
        "/api/projects/{project_id}/cleaning/configs/{config_version}",
        response_model=CleaningConfig,
    )
    def get_cleaning_config(project_id: str, config_version: str) -> CleaningConfig:
        try:
            return service.cleaning_config(project_id, config_version)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @project_router.put(
        "/api/projects/{project_id}/cleaning/configs/{config_version}",
        response_model=CleaningConfig,
    )
    def put_cleaning_config(
        project_id: str,
        config_version: str,
        request: CleaningConfig,
    ) -> CleaningConfig:
        try:
            return service.register_cleaning_config(
                project_id, config_version, request
            )
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except CleaningConfigConflictError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @project_router.get("/api/projects/{project_id}/benefit", response_model=BenefitReport)
    def benefit(project_id: str) -> BenefitReport:
        try:
            return service.benefit_report(project_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @project_router.post(
        "/api/projects/{project_id}/filters/runs",
        status_code=201,
        response_model=FilterRun,
    )
    def run_filters(project_id: str) -> FilterRun:
        try:
            return service.run_filters(project_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    def check_run_view(
        run_id: str,
        result: CheckRunReadResult,
        episode_index: int | None = None,
    ) -> dict[str, object]:
        artifact = result.artifact
        if artifact is None:
            return {
                "run_id": run_id,
                "status": "unavailable",
                "reason": result.reason,
                "checks": [],
                "events": [],
            }
        if episode_index is None:
            event_documents = artifact.report.events
        else:
            event_documents = list(artifact.events_by_episode.get(episode_index, ()))
        return {
            "run_id": artifact.report.run_id,
            "status": "available",
            "reason": None,
            "checks": [check.model_dump(mode="json") for check in artifact.report.checks],
            "events": event_documents,
        }

    @project_router.get("/api/projects/{project_id}/check-runs")
    def check_runs(
        project_id: str,
        episode_index: int | None = Query(default=None, ge=0),
        limit: int = Query(default=100, ge=1, le=1000),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, object]:
        try:
            total, runs = service.check_run_artifacts(
                project_id,
                episode_index=episode_index,
                limit=limit,
                offset=offset,
            )
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return {
            "project_id": project_id,
            "episode_index": episode_index,
            "runs": [check_run_view(run_id, result, episode_index) for run_id, result in runs],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @project_router.get(
        "/api/projects/{project_id}/episodes/{episode_index}/check-runs"
    )
    def episode_check_runs(
        project_id: str,
        episode_index: int,
        limit: int = Query(default=100, ge=1, le=1000),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, object]:
        try:
            total, runs = service.check_run_artifacts(
                project_id,
                episode_index=episode_index,
                limit=limit,
                offset=offset,
            )
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return {
            "project_id": project_id,
            "episode_index": episode_index,
            "episode_id": f"{project_id}/ep-{episode_index}",
            "runs": [check_run_view(run_id, result, episode_index) for run_id, result in runs],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @project_router.post("/api/projects/{project_id}/pipeline/runs/stream")
    async def stream_pipeline(
        project_id: str, request: CleaningRunRequest, http_request: Request
    ) -> StreamingResponse:
        try:
            service.project(project_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

        async def event_generator():
            queue: asyncio.Queue[dict] = asyncio.Queue()
            loop = asyncio.get_running_loop()

            def emit(payload: dict) -> None:
                loop.call_soon_threadsafe(queue.put_nowait, payload)

            def cleaning_progress(completed: int, total: int) -> None:
                emit({"event": "progress", "phase": "cleaning", "completed": completed, "total": total})

            def filters_progress(completed: int, total: int) -> None:
                emit({"event": "progress", "phase": "filters", "completed": completed, "total": total})

            async def run_work() -> None:
                try:
                    cleaning, filters, rds_sync = await asyncio.to_thread(
                        service.run_pipeline,
                        project_id,
                        request,
                        cleaning_progress,
                        filters_progress,
                    )
                    emit(
                        {
                            "event": "done",
                            "cleaning": cleaning.model_dump(mode="json"),
                            "filters": filters.model_dump(mode="json"),
                            # 主站回写的结果必须是响应的一部分: 失败时前端能看到
                            # status=failed + error, 而不是只知道本地跑完了。
                            "rdsSync": rds_sync,
                        }
                    )
                except BudgetPausedError as error:
                    emit(
                        {
                            "event": "budget_paused",
                            "message": str(error),
                            "estimated_cost": error.estimate,
                            "budget": error.budget,
                        }
                    )
                except Exception as error:  # noqa: BLE001 - surfaced to client via SSE
                    emit({"event": "error", "message": str(error)})

            task = asyncio.create_task(run_work())
            try:
                while True:
                    payload = await queue.get()
                    event_name = payload.get("event", "message")
                    data = json.dumps(payload, ensure_ascii=False)
                    yield f"event: {event_name}\ndata: {data}\n\n"
                    if event_name == "done":
                        # 流已经收尾, 但进程还活着 —— 归档 sweep 就在这里交出去。
                        _schedule_archive(project_id, token_from_cookies(http_request.cookies))
                    if event_name in ("done", "error", "budget_paused"):
                        break
            finally:
                if not task.done():
                    task.cancel()

        return StreamingResponse(event_generator(), media_type="text/event-stream")

    @project_router.get("/api/projects/{project_id}/filters", response_model=FilterSummary)
    def filters(project_id: str) -> FilterSummary:
        try:
            return service.filter_summary(project_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @project_router.get("/api/projects/{project_id}/filters/normalized")
    def filters_normalized(project_id: str) -> list[dict[str, object]]:
        """Normalized v1 audit events (and legacy views) for the filter summary."""
        try:
            findings = service.filter_summary_normalized(project_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        return [converted_finding_to_dict(finding) for finding in findings]

    @project_router.get(
        "/api/projects/{project_id}/episodes/{episode_index}/normalized-events"
    )
    def episode_normalized_events(
        project_id: str, episode_index: int
    ) -> list[dict[str, object]]:
        """Merged current-episode filter and cleaning-result normalized findings."""
        try:
            findings = service.episode_normalized_events(project_id, episode_index)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        return [converted_finding_to_dict(finding) for finding in findings]

    class TimelineReplayRequest(BaseModel):
        reference: str | None = None
        model: str | None = None
        model_version: str | None = None
        prompt_version: str | None = None
        taxonomy_version: str | None = None

    class TimelineProduceRequest(BaseModel):
        dense_scopes: list[str] = Field(default_factory=list)

    @project_router.post(
        "/api/projects/{project_id}/episodes/{episode_index}/label-timeline",
        status_code=201,
    )
    def produce_label_timeline(
        project_id: str,
        episode_index: int,
        request: TimelineProduceRequest | None = None,
    ) -> dict[str, object]:
        """Produce a validated v1 timeline; handlers only delegate to the service."""
        try:
            return labeling.produce(
                project_id,
                episode_index,
                dense_scopes=tuple(request.dense_scopes) if request else (),
            ).as_dict()
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @project_router.get(
        "/api/projects/{project_id}/episodes/{episode_index}/label-timeline"
    )
    def read_label_timeline(project_id: str, episode_index: int) -> dict[str, object]:
        try:
            return annotation.read_timeline(project_id, episode_index)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @project_router.get(
        "/api/projects/{project_id}/episodes/{episode_index}/label-timeline/export"
    )
    def export_label_timeline(
        project_id: str,
        episode_index: int,
        format: str = "json",
        reference: str | None = None,
    ) -> Response:
        """Export a validated label timeline; handlers only delegate to the service."""
        try:
            artifact = labeling.export(
                project_id,
                episode_index,
                format=format,
                reference=reference,
            )
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return Response(
            content=artifact.content,
            media_type=artifact.media_type,
            headers={
                "Content-Disposition": f'attachment; filename="{artifact.filename}"'
            },
        )

    @project_router.post(
        "/api/projects/{project_id}/episodes/{episode_index}/label-timeline/replay"
    )
    def replay_label_timeline(
        project_id: str,
        episode_index: int,
        request: TimelineReplayRequest | None = None,
    ) -> dict[str, object]:
        try:
            producer_version = None
            if request:
                producer_version = {
                    key: value
                    for key, value in {
                        "model": request.model,
                        "model_version": request.model_version,
                        "prompt_version": request.prompt_version,
                        "taxonomy_version": request.taxonomy_version,
                    }.items()
                    if value is not None
                }
            return labeling.replay(
                project_id,
                episode_index,
                reference=request.reference if request else None,
                producer_version=producer_version,
            )
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @project_router.get(
        "/api/projects/{project_id}/episodes/{episode_index}/subtasks/legacy"
    )
    def legacy_subtasks(project_id: str, episode_index: int) -> dict[str, object]:
        try:
            return labeling.legacy_view(project_id, episode_index)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @project_router.get(
        "/api/projects/{project_id}/episodes/{episode_index}/evidence/artifact",
        response_class=Response,
    )
    def evidence_artifact(
        project_id: str,
        episode_index: int,
        reference: str = Query(min_length=1),
    ) -> Response:
        """Serve one episode-scoped evidence image recorded by a timeline or audit event."""
        try:
            artifact = labeling.evidence_artifact(project_id, episode_index, reference)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return Response(
            content=artifact.content,
            media_type=artifact.media_type,
            headers={"Cache-Control": "private, max-age=3600"},
        )

    @project_router.get(
        "/api/projects/{project_id}/filters/{stage_id}/episodes/{episode_index}",
        response_model=FilterDetail,
    )
    def filter_detail(project_id: str, stage_id: str, episode_index: int) -> FilterDetail:
        try:
            return service.filter_detail(project_id, stage_id, episode_index)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @project_router.patch("/api/projects/{project_id}/filters/config", response_model=FilterConfig)
    def update_filter_config(project_id: str, request: FilterConfigPatch) -> FilterConfig:
        try:
            return service.update_filter_config(project_id, request)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @project_router.post("/api/projects/{project_id}/filters/kinematics/urdf", status_code=201)
    async def upload_filter_urdf(
        project_id: str,
        request: Request,
        filename: str = Query(default="robot.urdf"),
    ) -> dict[str, str]:
        try:
            return service.save_filter_urdf(project_id, filename, await request.body())
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @project_router.get("/api/projects/{project_id}/vlm-settings", response_model=VlmSettings)
    def vlm_settings(project_id: str) -> VlmSettings:
        try:
            return service.vlm_settings(project_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @project_router.patch("/api/projects/{project_id}/vlm-settings", response_model=VlmSettings)
    def update_vlm_settings(project_id: str, request: VlmSettings) -> VlmSettings:
        try:
            return service.update_vlm_settings(project_id, request)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @project_router.get("/api/projects/{project_id}/cost-settings", response_model=CostSettings)
    def cost_settings(project_id: str) -> CostSettings:
        try:
            return service.cost_settings(project_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @project_router.patch("/api/projects/{project_id}/cost-settings", response_model=CostSettings)
    def update_cost_settings(project_id: str, request: dict[str, object]) -> CostSettings:
        try:
            settings = CostSettings.model_validate(request)
        except ValidationError as error:
            messages = [str(item.get("msg", "invalid value")) for item in error.errors()]
            raise HTTPException(
                status_code=400,
                detail="invalid cost settings: " + "; ".join(messages),
            ) from error
        try:
            return service.update_cost_settings(project_id, settings)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @project_router.post("/api/projects/{project_id}/cost-continue")
    def cost_continue(
        project_id: str, request: dict[str, float], http_request: Request
    ) -> dict[str, object]:
        """Explicitly accept an over-budget estimate and allow one batch run to proceed."""
        estimate = request.get("estimate")
        if (
            isinstance(estimate, bool)
            or not isinstance(estimate, (int, float))
            or not math.isfinite(float(estimate))
            or estimate <= 0
        ):
            raise HTTPException(
                status_code=400, detail="estimate must be a finite positive number"
            )
        try:
            # 预算放行是一次授权, 匿名/认证服务不可用都不能悄悄放行。
            actor = identity.require_actor(http_request.cookies)
            return service.continue_budget(project_id, float(estimate), actor)
        except identity.Unauthenticated as error:
            raise HTTPException(status_code=401, detail=str(error)) from error
        except identity.IdentityUnavailable as error:
            raise HTTPException(status_code=503, detail=str(error)) from error
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except (TypeError, ValueError) as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @project_router.get("/api/projects/{project_id}/cost-table")
    def cost_table(project_id: str, format: str = "json") -> dict[str, str]:
        try:
            filename = service.cost_table(project_id, format)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return {"format": format, "url": _artifact_url(filename)}

    @app.patch(
        "/api/projects/{project_id}/episodes/{episode_index}/decision",
        response_model=EpisodeDecisionResponse,
    )
    def decision(
        project_id: str,
        episode_index: int,
        request: EpisodeDecisionRequest,
        http_request: Request,
        background: BackgroundTasks,
    ) -> EpisodeDecisionResponse:
        try:
            actor = identity.require_actor(http_request.cookies)
            try:
                require_project_access(project_id, http_request)
                require_graded_access(project_id, http_request)
            except HTTPException as error:
                if error.status_code in (401, 403):
                    service.record_review_refusal(
                        project_id,
                        episode_index,
                        attempted_action=request.action or request.status or "unknown",
                        reason=str(error.detail),
                        actor=actor,
                    )
                raise
            timeline_producer = labeling.current_producer_snapshot(project_id, episode_index)
            updated, review_sync = service.decide_episode(
                project_id,
                episode_index,
                request,
                actor,
                timeline_producer=timeline_producer,
            )
        except identity.Unauthenticated as error:
            service.record_review_refusal(
                project_id,
                episode_index,
                attempted_action=request.action or request.status or "unknown",
                reason=str(error),
            )
            raise HTTPException(status_code=401, detail=str(error)) from error
        except identity.IdentityUnavailable as error:
            service.record_review_refusal(
                project_id,
                episode_index,
                attempted_action=request.action or request.status or "unknown",
                reason=str(error),
                emit_alert=True,
            )
            raise HTTPException(status_code=401, detail=str(error)) from error
        except ReviewAuthenticationError as error:
            raise HTTPException(status_code=401, detail=str(error)) from error
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ReviewTransitionError as error:
            # 409 而不是 400: 请求本身没写错, 是它和当前审核状态冲突了。
            raise HTTPException(status_code=409, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        if updated.status == "passed":
            # 「通过即传」。挂后台: 一次 approve 该秒回, 不该等几十兆的导出上传。
            background.add_task(
                service.archive_passed,
                project_id,
                token=token_from_cookies(http_request.cookies),
            )
        return EpisodeDecisionResponse(
            **updated.model_dump(),
            review_sync=review_sync,  # type: ignore[arg-type]
        )

    @project_router.get("/api/projects/{project_id}/review-refusals")
    def review_refusals(
        project_id: str,
        episode_index: int | None = Query(default=None, ge=0),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, object]:
        try:
            return service.review_refusals(
                project_id,
                episode_index=episode_index,
                limit=limit,
                offset=offset,
            )
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @project_router.get("/api/projects/{project_id}/review-alerts")
    def review_alerts(
        project_id: str,
        episode_index: int | None = Query(default=None, ge=0),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, object]:
        try:
            return service.review_alerts(
                project_id,
                episode_index=episode_index,
                limit=limit,
                offset=offset,
            )
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @app.get("/api/episode-media")
    def episode_media_stream(
        request: Request,
        project_id: str = Query(min_length=1),
        episode_index: int = Query(ge=0),
        camera: str = Query(min_length=1),
        exp: int = 0,
        sig: str = "",
    ) -> StreamingResponse:
        if not episode_media.verify_signature(
            sign_secret, project_id, episode_index, camera, exp, sig
        ):
            raise HTTPException(status_code=403, detail="媒体链接无效或已过期")
        try:
            resolved = episode_media.resolve_video(
                service.reader(project_id), episode_index, camera, fs_roots
            )
        except FileNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except PermissionError as error:
            raise HTTPException(status_code=403, detail=str(error)) from error
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

        size = resolved.path.stat().st_size
        try:
            byte_range = episode_media.parse_byte_range(request.headers.get("range"), size)
        except ValueError as error:
            raise HTTPException(
                status_code=416,
                detail=str(error),
                headers={"Content-Range": f"bytes */{size}"},
            ) from error
        length = size if byte_range is None else byte_range.length
        headers = {
            "Accept-Ranges": "bytes",
            "Content-Length": str(length),
            "Cache-Control": "private, no-store",
        }
        status_code = 200
        if byte_range is not None:
            headers["Content-Range"] = f"bytes {byte_range.start}-{byte_range.end}/{size}"
            status_code = 206
        return StreamingResponse(
            episode_media.iter_video_bytes(resolved.path, byte_range),
            status_code=status_code,
            media_type=episode_media.media_type(resolved.path),
            headers=headers,
        )

    @app.get("/api/artifacts/{filename}")
    def artifact(filename: str, exp: int = 0, sig: str = "") -> FileResponse:
        name = Path(filename).name
        if not exp or exp < int(time.time()) or not hmac.compare_digest(
            _artifact_signature(name, exp), sig
        ):
            raise HTTPException(status_code=403, detail="下载链接无效或已过期")
        path = service.artifact_root / name
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Artifact not found")
        return FileResponse(path)

    # ── 多模态对齐 API ─────────────────────────────────────────────────

    @app.get("/api/alignment/models")
    def list_alignment_models() -> dict:
        """列出所有可用的对齐模型及其安装状态"""
        from robot_data_studio.quality.multimodal_models.model_cache import (
            get_model_status,
        )
        return {"models": get_model_status()}

    @app.post("/api/alignment/models/{model_id}/download")
    def download_alignment_model(model_id: str) -> dict:
        """下载指定的对齐模型"""
        from robot_data_studio.quality.multimodal_models.model_cache import (
            ModelCache,
        )
        cache = ModelCache()
        if cache.is_cached(model_id):
            return {"status": "already_cached", "model_id": model_id}
        try:
            path = cache.download(model_id)
            return {"status": "downloaded", "model_id": model_id, "path": str(path)}
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.post("/api/alignment/models/{model_id}/remove")
    def remove_alignment_model(model_id: str) -> dict:
        """删除本地缓存的模型"""
        from robot_data_studio.quality.multimodal_models.model_cache import (
            ModelCache,
        )
        cache = ModelCache()
        try:
            cache.remove(model_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"status": "removed", "model_id": model_id}

    @app.post("/api/alignment/temporal")
    def run_temporal_alignment(request: dict) -> dict:
        """运行时序对齐

        请求体:
        {
            "streams": [
                {"name": "joints", "timestamps": [...], "modality": "joint"},
                {"name": "camera", "timestamps": [...], "modality": "vision"},
                ...
            ],
            "config": { "target_fps": 30, "interpolation": "linear" }
        }
        """
        config_dict = request.get("config", {})
        config = TemporalAlignmentConfig(**config_dict)

        streams = [
            SensorStream(
                name=s["name"],
                timestamps=s["timestamps"],
                modality=s.get("modality", "other"),
            )
            for s in request.get("streams", [])
        ]

        result = align_timeline(streams, config)
        return {
            "target_fps": result.target_fps,
            "total_duration_s": result.total_duration_s,
            "aligned_frame_count": result.aligned_frame_count,
            "sensor_stats": {
                name: {
                    "native_fps": s.native_fps,
                    "sample_count": s.sample_count,
                    "coverage_ratio": s.coverage_ratio,
                    "max_gap_ms": s.max_gap_ms,
                    "avg_jitter_ms": s.avg_jitter_ms,
                    "resample_ratio": s.resample_ratio,
                }
                for name, s in result.sensor_stats.items()
            },
            "unified_timeline": result.unified_timeline[:100],  # 截断避免过大
            "issues": [
                {"sensor": i.sensor_name, "type": i.issue_type, "detail": i.detail, "severity": i.severity}
                for i in result.issues
            ],
            "alignment_score": result.alignment_score,
        }

    @app.post("/api/alignment/cross-modal")
    def run_cross_modal_alignment(request: CrossModalAlignmentRequest) -> dict:
        """Evaluate cross-modal alignment from a project's declared real evidence.

        请求体:
        {
            "project_id": "<project id>",
            "episode_index": 0,
            "config": { "enable_vision_tactile": true, ... }
        }

        Unknown fields, undeclared paths and invalid config values are rejected
        with validation errors before evaluation. The response has an explicit
        ``status`` of ``"success"`` (all enabled checks computed from real
        evidence), ``"partial"`` (some enabled pairs computed and reported with
        limitations/reasons for the rest) or ``"unavailable"`` (no enabled check
        could run, cross-modal alignment is disabled, or no pair is enabled).
        ``overall_score`` is only present when ``status`` is ``"success"``.
        """
        config = MultiModalAlignmentConfig(**request.config.model_dump())
        try:
            evaluation = service.evaluate_multimodal_alignment(
                request.project_id,
                request.episode_index,
                config,
            )
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        return _cross_modal_alignment_response(request, config, evaluation)

    @app.get("/api/alignment/config")
    def get_alignment_config() -> dict:
        """获取默认对齐配置"""
        return {
            "temporal": TemporalAlignmentConfig().__dict__,
            "cross_modal": CrossModalConfig().__dict__,
            "multimodal": MultiModalAlignmentConfig().model_dump(),
        }

    # ── 训练 ────────────────────────────────────────────────────────────
    #
    # 挂在顶层而不是 /api/projects/{id}/training: 训练吃的是整个语料, 一个 job 可能同时
    # 喂几个 project 的数据 —— project_ids 只是血缘记录, 不是归属。
    #
    # 训练进程不在这个进程里, 而是宿主上的 setsid 进程(见 training/launcher.py)。所以这里
    # 的 404/409 都是「注册表里查得到但状态不对」, 不是「进程没了」。

    @app.get("/api/training/gpus", response_model=list[GpuInfo])
    def list_training_gpus() -> list[GpuInfo]:
        try:
            return training.gpus()
        except GpuUnavailableError as error:
            raise HTTPException(status_code=502, detail=str(error)) from error

    @app.get("/api/training/configs", response_model=list[ConfigInfo])
    def list_training_configs() -> list[ConfigInfo]:
        return training.configs()

    @app.get("/api/training/jobs", response_model=list[TrainingJob])
    def list_training_jobs() -> list[TrainingJob]:
        return training.jobs()

    @app.post(
        "/api/training/jobs",
        status_code=201,
        response_model=TrainingJob,
        dependencies=[Depends(require_admin)],
    )
    def create_training_job(request: CreateTrainingJobRequest) -> TrainingJob:
        try:
            return training.create(request)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except TrainingConflictError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except (ValueError, TrainingTransitionError) as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @app.get("/api/training/jobs/{job_id}", response_model=TrainingJob)
    def get_training_job(job_id: str) -> TrainingJob:
        try:
            return training.job(job_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @app.get("/api/training/jobs/{job_id}/logs")
    def get_training_logs(job_id: str, offset: int = Query(default=0, ge=0)) -> dict:
        try:
            text, next_offset = training.read_logs(job_id, offset=offset)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        return {"text": text, "offset": next_offset}

    @app.post(
        "/api/training/jobs/{job_id}/stop",
        response_model=TrainingJob,
        dependencies=[Depends(require_admin)],
    )
    def stop_training_job(job_id: str) -> TrainingJob:
        try:
            return training.stop(job_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except TrainingConflictError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except TrainingTransitionError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error

    @app.delete(
        "/api/training/jobs/{job_id}",
        status_code=204,
        dependencies=[Depends(require_admin)],
    )
    def delete_training_job(job_id: str) -> Response:
        try:
            training.delete(job_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except TrainingConflictError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        return Response(status_code=204)

    register_governance_routes(
        app,
        project_router,
        service=service,
        require_login=require_login,
        require_admin=require_admin,
        delivery_service=delivery_governance,
        annotation_service=annotation,
    )

    # 必须在这里 include: FastAPI 是「include 时快照已有路由」, 早于路由定义调用就一条都挂不上。
    app.include_router(project_router)

    return app


app = create_app(
    artifact_root=os.environ.get("RDS_ARTIFACT_DIR", ".rds-artifacts"),
)
