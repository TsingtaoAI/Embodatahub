"""训练模块的用例层 —— 照 :class:`~robot_data_studio.projects.service.ProjectService` 分层。

控制面在 RDS, 执行体是宿主上的一个 setsid 进程(见 ``launcher.py``)。所以这里的职责是
「校验 + 记账 + 选卡」, 真正把进程拉起来/杀掉/对账交给注入进来的 launcher ——
没有 launcher 时(比如没装 torch 的开发机)服务仍然可用, 只是任务停在 ``pending``。
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Mapping
from pathlib import Path
from uuid import uuid4

from robot_data_studio.audit import provenance as provenance_module

from . import gpu as gpu_module
from . import manifest as manifest_module
from . import rundir
from .configs import (
    config_root as default_config_root,
)
from .configs import list_configs, resolve_config_id, resolve_config_path, validate_run_name
from .launcher import TrainingLauncher
from .models import (
    ConfigInfo,
    CreateTrainingJobRequest,
    GpuInfo,
    TrainingConflictError,
    TrainingJob,
    TrainingSpec,
)
from .store import TrainingJobStore, transition

# 一次只跑一个: 这台机器的卡是共享的, 平台没有资格开第二个。
MAX_CONCURRENT_JOBS = 1
MAX_GPUS_PER_JOB = 4
MAX_STEPS_LIMIT = 200_000
DEFAULT_OUT_ROOT = "/data/mashideng/lbvla_out"
LOG_READ_LIMIT = 64 * 1024


def _dataset_provenance_records(dataset_path: str) -> list[dict[str, object]]:
    """Read dataset-local provenance declarations when a project is not open.

    A dataset root commonly contains one provenance.json per episode directory.
    Every declaration is read in a stable order so the manifest digest does not
    depend on directory iteration order. An invalid or non-asset declaration is
    retained as an ``unclassified`` record instead of being dropped, so the
    real-only gate fails closed rather than inventing a real origin.
    """
    root = Path(dataset_path).expanduser().resolve()
    paths = (
        sorted(root.rglob("provenance.json"), key=lambda item: item.relative_to(root).as_posix())
        if root.is_dir()
        else []
    )
    records: list[dict[str, object]] = []
    for path in paths:
        relative_path = path.relative_to(root).as_posix()
        typed: provenance_module.AssetProvenance | provenance_module.MixedExportAudit | None
        try:
            raw_bytes = path.read_bytes()
            typed = provenance_module.parse_provenance_document(
                json.loads(raw_bytes.decode("utf-8"))
            )
        except (OSError, UnicodeDecodeError, ValueError, TypeError):
            typed = None
        if not isinstance(typed, provenance_module.AssetProvenance):
            records.append(
                {
                    "episode_id": relative_path,
                    "origin": "unclassified",
                    "provenance_sha256": "",
                    "signal_derivations": {
                        signal: "unknown" for signal in manifest_module.DEFAULT_REQUIRED_SIGNALS
                    },
                }
            )
            continue
        records.append(
            {
                "episode_id": typed.asset_id or relative_path,
                "origin": typed.source.value,
                "provenance_sha256": hashlib.sha256(raw_bytes).hexdigest(),
                "signal_derivations": {
                    signal.signal: signal.derivation.value for signal in typed.signals
                },
            }
        )
    return records


class TrainingService:
    def __init__(
        self,
        artifact_root: Path,
        *,
        out_root: str | Path | None = None,
        config_root: str | Path | None = None,
        launcher=None,
        runner=None,
        provenance_resolver=None,
    ) -> None:
        self.artifact_root = Path(artifact_root).resolve()
        self.artifact_root.mkdir(parents=True, exist_ok=True)
        self.store = TrainingJobStore(self.artifact_root / "training" / "jobs.json")
        self.out_root = Path(
            out_root or os.environ.get("RDS_TRAINING_OUT_ROOT") or DEFAULT_OUT_ROOT
        )
        self.config_root = Path(config_root) if config_root else default_config_root()
        # 真拉起训练的组件。P0 阶段没有, 任务就停在 pending; P1 才注入。
        self.launcher = launcher
        # 只为测试注入的 nvidia-smi 替身。
        self._runner = runner
        # 解析实际数据集 provenance 的适配器; 缺省时从 provenance.json 读取。
        self.provenance_resolver = provenance_resolver

    # ── GPU / 配置 ────────────────────────────────────────────────────

    def gpus(self) -> list[GpuInfo]:
        """盘点可用卡。**已被本模块任务占着的卡不算可用** —— 否则两个任务会选到同一张。"""
        reserved: dict[int, str] = {}
        for job in self.active_jobs():
            for index in job.spec.gpu_indexes:
                reserved[index] = job.id
        return gpu_module.inventory(reserved=reserved, runner=self._runner)

    def configs(self) -> list[ConfigInfo]:
        return list_configs(self.config_root)

    # ── 任务注册表 ────────────────────────────────────────────────────

    def jobs(self) -> list[TrainingJob]:
        return sorted(self.store.load(), key=lambda job: job.created_at, reverse=True)

    def active_jobs(self) -> list[TrainingJob]:
        return [job for job in self.store.load() if job.is_active]

    def job(self, job_id: str) -> TrainingJob:
        found = self.store.get(job_id)
        if found is None:
            raise KeyError(f"Training job {job_id!r} not found")
        return found

    def _resolve_provenance(self, dataset_path: str) -> list[dict[str, object]]:
        records: list[dict[str, object]] = []
        if self.provenance_resolver is not None:
            resolved = self.provenance_resolver(dataset_path)
            if isinstance(resolved, Mapping):
                records = [dict(resolved)]
            elif isinstance(resolved, (list, tuple)):
                records = [dict(item) for item in resolved if isinstance(item, Mapping)]
        if not records:
            records = _dataset_provenance_records(dataset_path)
        return records

    def create(self, request: CreateTrainingJobRequest) -> TrainingJob:
        if self.launcher is not None and not isinstance(self.launcher, TrainingLauncher):
            raise ValueError(
                "training launch is unavailable: the trainer's data loader has no "
                "verified input-manifest adapter"
            )
        config_id = resolve_config_id(request.config_id, self.config_root)
        run_name = validate_run_name(request.run_name)
        if request.gpu_count > MAX_GPUS_PER_JOB:
            raise ValueError(f"gpu_count must be at most {MAX_GPUS_PER_JOB}")
        if request.max_steps > MAX_STEPS_LIMIT:
            raise ValueError(f"max_steps must be at most {MAX_STEPS_LIMIT}")
        resume_from = self._validate_resume_from(request.resume_from)

        # project_ids 只是血缘信息, 证明不了训练真正加载了什么。绑定的依据是生效配置
        # 解析出来的数据集与 episode 清单; 门禁不通过时连显卡都不选、job 也不落盘。
        config_path = resolve_config_path(config_id, self.config_root)
        training_manifest = manifest_module.resolve_manifest(
            config_path,
            artifact_root=self.artifact_root,
            provenance_resolver=self._resolve_provenance,
            dataset_base=getattr(self.launcher, "repo", None),
        )
        decision = manifest_module.check_real_only(training_manifest)
        if not decision.allowed:
            raise ValueError("; ".join(decision.reasons))

        manifest_ref = manifest_module.persist_manifest(training_manifest, self.artifact_root)
        binding = manifest_module.verify_manifest_binding(
            training_manifest, self.artifact_root
        )
        if not binding.allowed:
            raise ValueError("; ".join(binding.reasons))

        running = self.active_jobs()
        if len(running) >= MAX_CONCURRENT_JOBS:
            busy = ", ".join(f"{job.id}({job.state})" for job in running)
            raise TrainingConflictError(f"已有训练任务在进行中: {busy}")

        try:
            gpu_indexes = gpu_module.select(self.gpus(), request.gpu_count)
        except ValueError as error:
            raise TrainingConflictError(str(error)) from error

        job_id = uuid4().hex[:12]
        job = TrainingJob(
            id=job_id,
            spec=TrainingSpec(
                config_id=config_id,
                run_name=run_name,
                gpu_indexes=gpu_indexes,
                max_steps=request.max_steps,
                resume_from=resume_from,
                manifest_ref=str(manifest_ref),
                manifest_sha256=training_manifest.sha256,
            ),
            project_ids=list(request.project_ids),
            run_dir=str(self.out_root / f"rds_{job_id}"),
        )

        # 落盘到拉起之间还有窗口: 必须重新解析实际输入(配置 + provenance), 而不是拿同一份
        # 内存清单去比磁盘上同一份清单 —— 那样永远相等, 发现不了窗口内的任何变化。
        # 这一步必须在 job 落盘之前: 校验不过就什么都不留, 而不是留一个永远不会启动的
        # pending 任务占着唯一的并发额度。
        try:
            refreshed = manifest_module.resolve_manifest(
                config_path,
                artifact_root=self.artifact_root,
                provenance_resolver=self._resolve_provenance,
                dataset_base=getattr(self.launcher, "repo", None),
            )
        except (OSError, ValueError) as error:
            raise ValueError(f"training inputs cannot be re-resolved before launch: {error}") from error
        if refreshed.sha256 != training_manifest.sha256:
            raise ValueError(
                "training inputs changed after the manifest was persisted; refusing to launch"
            )
        rebinding = manifest_module.verify_manifest_binding(
            refreshed, self.artifact_root
        )
        if not rebinding.allowed:
            raise ValueError("; ".join(rebinding.reasons))

        self.store.upsert(job)
        return self._launch(job)

    def stop(self, job_id: str) -> TrainingJob:
        job = self.job(job_id)
        if job.is_terminal:
            raise TrainingConflictError(f"任务已结束 (state={job.state}), 无需停止")
        if self.launcher is None:
            return self.store.upsert(transition(job, "stopped"))
        # launcher 只动进程、不碰索引(那是刻意的分工), 所以这里必须自己把结果落盘 ——
        # 否则界面会一直显示 launching, 而并发额度也永远不释放。
        return self.store.upsert(self.launcher.stop(job))

    def delete(self, job_id: str) -> None:
        job = self.job(job_id)
        if job.is_active:
            # 删掉一个还在跑的任务等于把进程变成孤儿: run_dir 还在写, 平台上却查不到它了。
            raise TrainingConflictError(f"任务还在 {job.state}, 先停止再删除")
        self.store.delete(job_id)

    # ── 日志 ──────────────────────────────────────────────────────────

    def log_path(self, job: TrainingJob) -> Path:
        return rundir.log_path(job.run_dir)

    def read_logs(self, job_id: str, offset: int = 0, limit: int = LOG_READ_LIMIT) -> tuple[str, int]:
        """从 *offset* 字节处读一段日志, 返回 ``(文本, 新偏移)``。

        给前端滚动看的那一份, 所以读到文件尾为止(不像对账只读到最后一个换行 —— 那半行是给
        解析用的, 用户看着缺半行会很怪)。
        """
        return rundir.read_new_log(self.job(job_id).run_dir, offset=offset, limit=limit)

    # ── 内部 ──────────────────────────────────────────────────────────

    def _launch(self, job: TrainingJob) -> TrainingJob:
        if self.launcher is None:
            return job
        try:
            return self.store.upsert(self.launcher.start(job))
        except Exception as error:  # noqa: BLE001 - 启动失败必须落进 job, 而不是 500
            return self.store.upsert(
                transition(job, "failed", error=f"启动失败: {error}")
            )

    def _validate_resume_from(self, resume_from: str | None) -> str | None:
        """续训的起点必须是本模块输出目录里的 checkpoint —— 不许指到任意路径上去。"""
        if not resume_from:
            return None
        candidate = Path(resume_from).expanduser().resolve()
        root = self.out_root.expanduser().resolve()
        if not candidate.is_relative_to(root):
            raise ValueError(f"resume_from must live under {root}")
        if not candidate.exists():
            raise ValueError(f"resume_from does not exist: {candidate}")
        return str(candidate)
