"""训练模块的用例层 —— 照 :class:`~robot_data_studio.projects.service.ProjectService` 分层。

控制面在 RDS, 执行体是宿主上的一个 setsid 进程(见 ``launcher.py``)。所以这里的职责是
「校验 + 记账 + 选卡」, 真正把进程拉起来/杀掉/对账交给注入进来的 launcher ——
没有 launcher 时(比如没装 torch 的开发机)服务仍然可用, 只是任务停在 ``pending``。
"""

from __future__ import annotations

import os
from pathlib import Path
from uuid import uuid4

from . import gpu as gpu_module
from . import rundir
from .configs import (
    config_root as default_config_root,
)
from .configs import list_configs, resolve_config_id, validate_run_name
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


class TrainingService:
    def __init__(
        self,
        artifact_root: Path,
        *,
        out_root: str | Path | None = None,
        config_root: str | Path | None = None,
        launcher=None,
        runner=None,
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

    def create(self, request: CreateTrainingJobRequest) -> TrainingJob:
        config_id = resolve_config_id(request.config_id, self.config_root)
        run_name = validate_run_name(request.run_name)
        if request.gpu_count > MAX_GPUS_PER_JOB:
            raise ValueError(f"gpu_count must be at most {MAX_GPUS_PER_JOB}")
        if request.max_steps > MAX_STEPS_LIMIT:
            raise ValueError(f"max_steps must be at most {MAX_STEPS_LIMIT}")
        resume_from = self._validate_resume_from(request.resume_from)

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
            ),
            project_ids=list(request.project_ids),
            run_dir=str(self.out_root / f"rds_{job_id}"),
        )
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
