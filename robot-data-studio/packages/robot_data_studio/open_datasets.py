"""开源数据集接入: 从 Hugging Face 下载 LeRobot 数据集, 进度可查, 供质检导入。

下载逻辑复用 :mod:`robot_data_studio.hf_download`; 每个任务的状态落在
``$RDS_ARTIFACT_DIR/open-datasets/jobs.json``, 后端重启后残留的 running 会被标成
interrupted, 不会被误当成还在跑。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from robot_data_studio import hf_download

MAX_BYTES = int(os.environ.get("RDS_OPEN_DATASET_MAX_BYTES", str(20 * 1024**3)))
FREE_SPACE_RESERVE = 1024**3

REPO_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,95}/[A-Za-z0-9][A-Za-z0-9._-]{0,95}$")
REVISION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,127}$")

MIRRORS = {
    "hf-mirror": "https://hf-mirror.com",
    "huggingface": "https://huggingface.co",
}

# 只放确认存在的仓库; 自定义仓库由用户手填, 服务端会先拉文件树再下载。
CATALOG: list[dict[str, Any]] = [
    {
        "repo_id": "lerobot/pusht",
        "title": "PushT",
        "description_zh": "推块操作, 206 集, 体量小, 适合做链路冒烟",
        "description_en": "Push-block manipulation, 206 episodes, small enough for a smoke test",
        "approx_size": "7.4 MB",
        "format": "LeRobot v2.1",
    },
    {
        "repo_id": "lerobot/aloha_sim_insertion_scripted",
        "title": "ALOHA Sim Insertion",
        "description_zh": "双臂仿真插入, 50 集, 单相机视频, 适合做 50 集链路验证",
        "description_en": "Bimanual simulated insertion, 50 episodes, single camera video, useful for 50-episode pipeline checks",
        "approx_size": "68 MB",
        "format": "LeRobot v3.0",
    },
    {
        "repo_id": "lerobot/pusht_image",
        "title": "PushT Image",
        "description_zh": "推块操作, 206 集, 图像帧存在 parquet, 无视频文件",
        "description_en": "Push-block manipulation, 206 episodes, image frames in parquet, no video files",
        "approx_size": "31 MB",
        "format": "LeRobot v3.0",
    },
    {
        "repo_id": "lerobot/pusht_keypoints",
        "title": "PushT Keypoints",
        "description_zh": "推块关键点, 206 集, 无视频, 纯数值与关键点",
        "description_en": "Push-T keypoints, 206 episodes, no video, numeric and keypoint data",
        "approx_size": "2.3 MB",
        "format": "LeRobot v3.0",
    },
    {
        "repo_id": "lerobot/aloha_static_coffee",
        "title": "ALOHA Coffee",
        "description_zh": "双臂静态倒咖啡, 多视角视频",
        "description_en": "Bimanual static coffee making, multi-view video",
        "approx_size": "~500 MB",
        "format": "LeRobot v2.1",
    },
    {
        "repo_id": "lerobot/aloha_table_wipe",
        "title": "ALOHA Table Wipe",
        "description_zh": "双臂擦桌子, 多视角",
        "description_en": "Bimanual table wiping, multi-view",
        "approx_size": "~1.5 GB",
        "format": "LeRobot v2.1",
    },
]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class OpenDatasetJob:
    id: str
    repo_id: str
    revision: str
    mirror: str
    data_only: bool
    status: str = "queued"
    path: str | None = None
    total_files: int = 0
    done_files: int = 0
    total_bytes: int = 0
    done_bytes: int = 0
    error: str | None = None
    created_at: str = ""
    updated_at: str = ""
    project_id: str | None = None


def normalize_repo_id(repo_id: str) -> str:
    value = (repo_id or "").strip()
    if not REPO_ID_RE.fullmatch(value):
        raise ValueError(f"仓库 id 必须是 owner/name 形式: {repo_id!r}")
    return value


def normalize_revision(revision: str) -> str:
    value = (revision or "main").strip() or "main"
    if not REVISION_RE.fullmatch(value) or ".." in value or value.startswith("/"):
        raise ValueError(f"非法的分支/版本: {revision!r}")
    return value


class OpenDatasetService:
    def __init__(self, samples_dir: str | Path, artifact_root: str | Path, max_bytes: int = MAX_BYTES) -> None:
        self.samples_dir = Path(samples_dir).resolve()
        self.download_root = self.samples_dir / "open-datasets"
        self.jobs_path = Path(artifact_root).resolve() / "open-datasets" / "jobs.json"
        self.max_bytes = max_bytes
        self._lock = threading.RLock()
        self._jobs: dict[str, OpenDatasetJob] = self._load()
        self._interrupt_stale()

    # ---------- 查询 ----------
    def catalog(self) -> list[dict[str, Any]]:
        return [dict(item) for item in CATALOG]

    def jobs(self) -> list[dict[str, Any]]:
        with self._lock:
            ordered = sorted(self._jobs.values(), key=lambda job: job.created_at, reverse=True)
            return [asdict(job) for job in ordered]

    def job(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise KeyError(job_id)
            return asdict(job)

    # ---------- 启动 ----------
    def start(
        self,
        repo_id: str,
        revision: str = "main",
        mirror: str = "hf-mirror",
        data_only: bool = False,
    ) -> dict[str, Any]:
        repo_id = normalize_repo_id(repo_id)
        revision = normalize_revision(revision)
        if mirror not in MIRRORS:
            raise ValueError(f"不支持的镜像: {mirror!r}")

        with self._lock:
            for existing in self._jobs.values():
                if existing.repo_id == repo_id and existing.status in ("queued", "running"):
                    raise ValueError(f"{repo_id} 正在下载中, 请等当前任务结束")

            job = OpenDatasetJob(
                id=uuid.uuid4().hex[:12],
                repo_id=repo_id,
                revision=revision,
                mirror=mirror,
                data_only=data_only,
                created_at=_now(),
                updated_at=_now(),
            )
            self._jobs[job.id] = job
            self._persist_locked()

        thread = threading.Thread(target=self._run, args=(job.id,), daemon=True, name=f"open-dataset-{job.id}")
        thread.start()
        return asdict(job)

    def mark_imported(self, job_id: str, project_id: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise KeyError(job_id)
            job.project_id = project_id
            job.updated_at = _now()
            self._persist_locked()

    # ---------- 下载 ----------
    def _run(self, job_id: str) -> None:
        with self._lock:
            job = self._jobs[job_id]
            job.status = "running"
            job.updated_at = _now()
            self._persist_locked()

        try:
            endpoint = MIRRORS[job.mirror]
            files = hf_download.fetch_tree(job.repo_id, job.revision, endpoint)
            selected = hf_download.select_repo_files(files, data_only=job.data_only)
            if not selected:
                raise RuntimeError(f"{job.repo_id} 没有可下载的文件")

            total_bytes = sum(item.size or 0 for item in selected)
            if total_bytes > self.max_bytes:
                raise RuntimeError(
                    f"数据集约 {total_bytes / 1024**3:.1f} GiB, 超过单次上限 {self.max_bytes / 1024**3:.1f} GiB"
                )

            destination = self._destination_for(job.repo_id)
            self.download_root.mkdir(parents=True, exist_ok=True)
            free = shutil.disk_usage(self.download_root).free
            if total_bytes + FREE_SPACE_RESERVE > free:
                raise RuntimeError(
                    f"磁盘余量不足: 需要约 {total_bytes / 1024**3:.1f} GiB, 当前可用 {free / 1024**3:.1f} GiB"
                )

            with self._lock:
                job.total_files = len(selected)
                job.total_bytes = total_bytes
                job.path = str(destination)
                job.updated_at = _now()
                self._persist_locked()

            for repo_file in selected:
                hf_download.download_file(
                    job.repo_id,
                    repo_file,
                    destination,
                    job.revision,
                    False,
                    endpoint,
                )
                with self._lock:
                    job.done_files += 1
                    job.done_bytes += repo_file.size or 0
                    job.updated_at = _now()
                    self._persist_locked()

            with self._lock:
                job.status = "succeeded"
                job.updated_at = _now()
                self._persist_locked()
        except Exception as error:  # noqa: BLE001 - 任务失败原因要原样回显
            with self._lock:
                job.status = "failed"
                job.error = str(error)
                job.updated_at = _now()
                self._persist_locked()

    def _destination_for(self, repo_id: str) -> Path:
        name = repo_id.replace("/", "__")
        destination = (self.download_root / name).resolve()
        if destination.parent != self.download_root.resolve():
            raise ValueError(f"非法的下载目录: {repo_id!r}")
        return destination

    # ---------- 持久化 ----------
    def _load(self) -> dict[str, OpenDatasetJob]:
        if not self.jobs_path.is_file():
            return {}
        try:
            payload = json.loads(self.jobs_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        jobs: dict[str, OpenDatasetJob] = {}
        for raw in payload.get("jobs", []):
            try:
                job = OpenDatasetJob(**raw)
            except TypeError:
                continue
            jobs[job.id] = job
        return jobs

    def _interrupt_stale(self) -> None:
        changed = False
        for job in self._jobs.values():
            if job.status in ("queued", "running"):
                job.status = "interrupted"
                job.error = job.error or "后端重启, 下载已中断"
                job.updated_at = _now()
                changed = True
        if changed:
            with self._lock:
                self._persist_locked()

    def _persist_locked(self) -> None:
        self.jobs_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"jobs": [asdict(job) for job in self._jobs.values()]}
        temp = self.jobs_path.with_suffix(".tmp")
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, self.jobs_path)
