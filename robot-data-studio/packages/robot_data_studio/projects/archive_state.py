"""归档状态的落盘形态: 质检通过的一集 ⇒ 主站数据表里的一个文件。

落盘而不是只放内存, 是因为要跨重启活着: RDS 的项目注册表是内存态
(``ProjectService._projects``), 但 ``projects/<id>/`` 目录是持久的。同样放这里的还有
``project.json`` —— 主站 project_uuid 只在导入时由前端带进来一次, 丢了就再也查不出
「这批数据属于哪个主站项目」, 归档时的 mission 下拉也就填不出来。

幂等的判据在 :attr:`ArchiveEntry.source_updated_at`、:attr:`ArchiveEntry.provenanceSha256`
和 :attr:`ArchiveEntry.qualityVersion`: 前者记**归档那一刻该集的质检结果时间戳**, 后两者
绑定当时的 provenance 内容与打分规则版本。人工 approve 会把 ``updated_at`` 推新; provenance
或 scorer 版本变了也必须重传。老条目里后两者是 null, 与新值永不视为等价, 一律重传。
没变就跳过 —— 这正是「通过即传」不会把同一集反复传的根据。
"""

from __future__ import annotations

import json
import fcntl
import os
from collections.abc import Iterable
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
import tempfile
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from robot_data_studio.quality.models import utc_now

from .archive_idempotency import archive_idempotent

__all__ = [
    "ArchiveEntry",
    "ArchiveState",
    "ArchiveStateStore",
    "ProjectMeta",
    "ProjectMetaStore",
    "archive_completeness_summary",
    "archive_idempotent",
]


class ArchiveEntry(BaseModel):
    """一集的归档结果。失败也落盘: 用户要能看见「哪一集没上去、为什么」。"""

    episode_index: int
    status: Literal["archived", "failed"]
    filename: str
    mission_uuid: str | None = None
    file_uuid: str | None = None
    md5: str | None = None
    source_updated_at: datetime | None = None
    archived_at: datetime | None = None
    error: str | None = None
    # 归档时的 provenance 内容哈希。null 表示老条目没有 provenance; 它和新哈希
    # 永不视为等价, 必须重传以让主站拿到可解析的来源证据。
    provenanceSha256: str | None = None
    # 归档时的质检打分版本。规则变了就要重新判定并重传, 不能靠时间戳蒙混过去。
    qualityVersion: str | None = None
    # 证据包绑定。旧条目没有这些字段, 读取时显式视为 legacy_unverified,
    # 不伪装成已完整归档。
    bundle_ref: str | None = None
    bundle_sha256: str | None = None
    bundle_status: Literal["complete", "incomplete", "legacy_unverified"] | None = None
    bundle_error: str | None = None
    missing_members: list[str] = Field(default_factory=list)
    label_version: str | None = None
    label_package_ref: str | None = None

    @model_validator(mode="after")
    def _classify_missing_bundle(self) -> ArchiveEntry:
        if self.bundle_status is None:
            self.bundle_status = "legacy_unverified"
        return self


def archive_completeness_summary(items: Iterable[ArchiveEntry]) -> dict[str, int | float | None]:
    """Compute honest completeness: legacy archived entries stay in the denominator."""
    all_items = list(items)
    archived = sum(1 for item in all_items if item.status == "archived")
    complete = sum(
        1
        for item in all_items
        if item.status == "archived" and item.bundle_status == "complete"
    )
    legacy = sum(1 for item in all_items if item.bundle_status == "legacy_unverified")
    completeness = (complete / archived) if archived > 0 else None
    return {
        "archived_episodes": archived,
        "complete_bundles": complete,
        "legacy_unverified": legacy,
        "artifact_completeness": completeness,
    }


class ArchiveState(BaseModel):
    mission_uuid: str | None = None
    dataset_name: str | None = None
    items: list[ArchiveEntry] = Field(default_factory=list)
    updated_at: datetime = Field(default_factory=utc_now)

    def entry_for(self, episode_index: int) -> ArchiveEntry | None:
        for item in self.items:
            if item.episode_index == episode_index:
                return item
        return None

    def with_entry(self, entry: ArchiveEntry) -> ArchiveState:
        """一集只留一条 —— 重传覆盖旧结果, 而不是把历史堆成一条越来越长的流水。"""
        items = [item for item in self.items if item.episode_index != entry.episode_index]
        items.append(entry)
        items.sort(key=lambda item: item.episode_index)
        return self.model_copy(update={"items": items})


class ArchiveStateStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> ArchiveState | None:
        if not self.path.is_file():
            return None
        return ArchiveState.model_validate_json(self.path.read_text())

    def save(self, state: ArchiveState) -> ArchiveState:
        saved = state.model_copy(update={"updated_at": utc_now()})
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(saved.model_dump(mode="json"), indent=2), encoding="utf-8"
        )
        return saved


class ProjectMeta(BaseModel):
    """``projects/<id>/project.json``: 进程内存装不下、但重启后还得知道的那点东西。"""

    project_uuid: str | None = None
    dataset_name: str | None = None
    scene: str | None = None
    task_version: str | None = None
    generator_version: str | None = None
    dataset_path: str | None = None
    format_hint: str | None = None
    dataset_uuid: str | None = None
    task_uuid: str | None = None
    source_type: str | None = None
    source_ref: dict[str, object] | None = None
    artifact_project_id: str | None = None
    archive_mission_uuid: str | None = None


class ProjectMetaStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> ProjectMeta:
        with self.locked():
            return self._load_unlocked()

    def save(self, meta: ProjectMeta) -> ProjectMeta:
        with self.locked():
            self._save_unlocked(meta)
        return meta

    @contextmanager
    def locked(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = self.path.with_name(f"{self.path.name}.lock")
        with lock_path.open("a+") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    def _load_unlocked(self) -> ProjectMeta:
        if not self.path.is_file():
            return ProjectMeta()
        return ProjectMeta.model_validate_json(self.path.read_text())

    def _save_unlocked(self, meta: ProjectMeta) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(meta.model_dump(mode="json"), indent=2)
        descriptor, temporary_path = tempfile.mkstemp(
            dir=self.path.parent, prefix=f".{self.path.name}.", suffix=".tmp"
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary_path, self.path)
        finally:
            Path(temporary_path).unlink(missing_ok=True)

    def update(self, **fields: object) -> ProjectMeta:
        with self.locked():
            meta = self._load_unlocked().model_copy(update=fields)
            self._save_unlocked(meta)
        return meta
