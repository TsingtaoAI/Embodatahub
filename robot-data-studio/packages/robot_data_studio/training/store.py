"""训练任务的落盘索引。

**run_dir 才是硬证据, 这个文件只是索引/UI 缓存。** 训练产物(25G/ckpt)不进 artifact root,
但「有哪些 job、都是什么状态」必须跨重启活着 —— 否则后端重启一次, 用户就再也找不到自己
几小时前起的任务了。

写盘照 :class:`~robot_data_studio.projects.archive_state.ArchiveStateStore` 的做法: 全量重写。
这里多一层**原子 replace**(写 ``.tmp`` 再 ``os.replace``)和一把锁 —— 对账线程和 API 线程会
同时动它, 而重写一个半截的 JSON 会让整个索引永久读不出来。

那把锁必须**罩住整个「读—改—写」**, 不能只罩写盘: 对账线程在 ``upsert`` 的中途, API 线程
刚把一个新任务加进列表并写了盘, 对账线程接着用它那份旧列表覆盖过去 —— 新任务就从索引里凭空
消失了(而它的 run_dir 还在跑)。这类丢失只在有人同时看页面的时候复现, 是最难查的一类。
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

from robot_data_studio.quality.models import utc_now

from .models import (
    TERMINAL_STATES,
    TrainingJob,
    TrainingTransitionError,
)


class TrainingJobStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        # 可重入: upsert/delete 拿着锁, 里面还会调 save()。
        self._lock = threading.RLock()

    def load(self) -> list[TrainingJob]:
        with self._lock:
            return self._read()

    def save(self, jobs: list[TrainingJob]) -> list[TrainingJob]:
        with self._lock:
            self._write(jobs)
        return jobs

    def get(self, job_id: str) -> TrainingJob | None:
        for job in self.load():
            if job.id == job_id:
                return job
        return None

    def upsert(self, job: TrainingJob) -> TrainingJob:
        with self._lock:
            jobs = self._read()
            for position, existing in enumerate(jobs):
                if existing.id == job.id:
                    jobs[position] = job
                    break
            else:
                jobs.append(job)
            self._write(jobs)
        return job

    def delete(self, job_id: str) -> bool:
        with self._lock:
            jobs = self._read()
            remaining = [job for job in jobs if job.id != job_id]
            if len(remaining) == len(jobs):
                return False
            self._write(remaining)
        return True

    # ── 无锁原语: 只允许在已持锁的路径里调 ────────────────────────────────

    def _read(self) -> list[TrainingJob]:
        if not self.path.is_file():
            return []
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            # 索引坏了不该让整个训练页打不开: 空列表降级, 对账线程会把 run_dir 重新扫回来。
            return []
        return [TrainingJob.model_validate(item) for item in raw]

    def _write(self, jobs: list[TrainingJob]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(
            [job.model_dump(mode="json") for job in jobs], indent=2, ensure_ascii=False
        )
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, self.path)


def transition(job: TrainingJob, state: str, **fields: object) -> TrainingJob:
    """把 *job* 推进到 *state*, 顺带更新 *fields*。

    非法跃迁抛 :class:`TrainingTransitionError`。同状态重复写入(对账线程一天要写几千次)
    是幂等的 —— 那不是错误, 只是没人把状态改掉而已。
    """
    if not job.can_transition_to(state):
        if job.state == state:
            return job.model_copy(update={"updated_at": utc_now(), **fields})
        raise TrainingTransitionError(
            f"Training job {job.id} cannot go {job.state!r} -> {state!r}"
        )
    return job.model_copy(update={"state": state, "updated_at": utc_now(), **fields})


def touch(job: TrainingJob, **fields: object) -> TrainingJob:
    """只更新字段, 不动状态 —— 对账推进 step/loss 用。终态任务也能被它刷 ckpt 列表。"""
    return job.model_copy(update={"updated_at": utc_now(), **fields})


def is_finished(job: TrainingJob) -> bool:
    return job.state in TERMINAL_STATES
