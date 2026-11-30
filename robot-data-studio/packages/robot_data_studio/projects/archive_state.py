"""归档状态的落盘形态: 质检通过的一集 ⇒ 主站数据表里的一个文件。

落盘而不是只放内存, 是因为要跨重启活着: RDS 的项目注册表是内存态
(``ProjectService._projects``), 但 ``projects/<id>/`` 目录是持久的。同样放这里的还有
``project.json`` —— 主站 project_uuid 只在导入时由前端带进来一次, 丢了就再也查不出
「这批数据属于哪个主站项目」, 归档时的 mission 下拉也就填不出来。

幂等的判据全在 :attr:`ArchiveEntry.source_updated_at`: 它记的是**归档那一刻该集的质检结果
时间戳**。人工 approve 会把 ``updated_at`` 推新 ⇒ 下一次 sweep 认出「结果变了」而重传;
没变就跳过 —— 这正是「通过即传」不会把同一集反复传的根据。
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from robot_data_studio.quality.models import utc_now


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


class ProjectMetaStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> ProjectMeta:
        if not self.path.is_file():
            return ProjectMeta()
        return ProjectMeta.model_validate_json(self.path.read_text())

    def save(self, meta: ProjectMeta) -> ProjectMeta:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(meta.model_dump(mode="json"), indent=2), encoding="utf-8"
        )
        return meta

    def update(self, **fields: object) -> ProjectMeta:
        return self.save(self.load().model_copy(update=fields))
