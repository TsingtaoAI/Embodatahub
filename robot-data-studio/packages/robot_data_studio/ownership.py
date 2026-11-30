"""数据集归属登记: 谁的数据, 谁能读写。

平台原来的授权是空白的 —— 任何登录用户都能打开这台机器上任意 LeRobot 数据集。这里补上
最小可用的一层: 按**数据集目录**登记一个归属人, 登记成 ``private`` 的只有归属人和管理员
能碰; 没登记的按 ``RDS_DEFAULT_VISIBILITY`` 算(默认 ``shared``)。

为什么默认共享而不是默认私有: 登记表上线时是空的, 现网几十个数据集一个都没登记 ——
默认私有等于上线当天把所有人关在门外, 而且没人知道该把哪个数据集分给谁。默认共享至少
和现状一致, 要收紧就在登记表里逐个写明白。

为什么按**目录路径**登记而不是按 RDS 的 project_id: project_id 是 ``uuid4().hex[:12]``,
一次进程重启就全没了(projects/service.py 的内存注册表), 拿它当归属主键等于归属也是易失的。
数据集目录路径是稳定的, 且正是越权读取的入口(收路径的端点 + 内存里的 Project.dataset.path)。

登记表放在产物目录下(``<artifact_root>/ownership.json``): 那块目录已经进备份, 而清理
(retention.py)只删**顶层 .rrd**, 不会动它。

读的时候看 mtime 自动重载 —— 管理员用 CLI 改了归属, 跑着的 API 进程不用重启就能看见。
"""

from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel

from robot_data_studio.identity import Actor

logger = logging.getLogger(__name__)

SHARED = "shared"
PRIVATE = "private"
VISIBILITIES = (SHARED, PRIVATE)
ADMIN_ROLE = "ADMIN"

STORE_FILENAME = "ownership.json"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def default_visibility() -> str:
    """没登记的数据集算谁的。取值非法时退回 shared(宁可宽, 也不要因为一个拼错的
    环境变量把所有人的数据都锁上)。"""
    value = (os.environ.get("RDS_DEFAULT_VISIBILITY") or SHARED).strip().lower()
    return value if value in VISIBILITIES else SHARED


class OwnershipEntry(BaseModel):
    path: str
    owner_uuid: str | None = None
    owner_email: str | None = None
    visibility: str = SHARED
    updated_at: str | None = None

    @property
    def label(self) -> str:
        return self.owner_email or self.owner_uuid or "(未指定归属人)"


def _normalize(path: str | Path) -> Path:
    """统一成绝对、已解析的路径。

    一定是 ``resolve()`` 而不是字符串比较: Spark 那边就是用 ``str.startswith`` 做边界,
    结果同级同前缀的目录能绕过去。路径比较必须按路径语义做。
    """
    return Path(path).expanduser().resolve()


def _is_owner_or_admin(entry: OwnershipEntry | None, actor: Actor) -> bool:
    if actor is None or actor.anonymous:
        return False
    if (actor.role or "").upper() == ADMIN_ROLE:
        return True
    if entry is None:
        return False
    if entry.owner_uuid and actor.uuid == entry.owner_uuid:
        return True
    return bool(
        entry.owner_email and actor.email and entry.owner_email.lower() == actor.email.lower()
    )


class OwnershipRegistry:
    """归属登记表。进程内单例使用, 也可被 CLI 直接构造来读写同一个文件。"""

    def __init__(self, store_path: str | Path) -> None:
        self.store_path = Path(store_path)
        self._lock = threading.RLock()
        self._entries: dict[Path, OwnershipEntry] = {}
        self._mtime: float | None = None
        self._loaded = False

    # ── 读 ────────────────────────────────────────────────────────────────
    def _reload_locked(self) -> None:
        """文件变了就重读。读不动时当空表(全部共享)并留一条 warning ——
        登记表坏掉不该让整个平台瘫掉, 但也不能悄悄按私有处理把人锁死。"""
        try:
            mtime = self.store_path.stat().st_mtime
        except OSError:
            self._entries = {}
            self._mtime = None
            self._loaded = True
            return
        if self._loaded and self._mtime == mtime:
            return
        try:
            raw = json.loads(self.store_path.read_text("utf-8"))
        except (OSError, ValueError) as error:
            logger.warning("ownership: 读不了登记表 %s: %s", self.store_path, error)
            self._entries = {}
            self._mtime = mtime
            self._loaded = True
            return

        entries: dict[Path, OwnershipEntry] = {}
        datasets = raw.get("datasets") if isinstance(raw, dict) else None
        for key, value in (datasets or {}).items():
            if not isinstance(value, dict):
                continue
            visibility = str(value.get("visibility") or SHARED).lower()
            try:
                entry = OwnershipEntry(
                    path=key,
                    owner_uuid=value.get("owner_uuid") or None,
                    owner_email=value.get("owner_email") or None,
                    visibility=visibility if visibility in VISIBILITIES else SHARED,
                    updated_at=value.get("updated_at"),
                )
                entries[_normalize(key)] = entry
            except (TypeError, ValueError):
                logger.warning("ownership: 跳过一条读不懂的登记 %r", key)
        self._entries = entries
        self._mtime = mtime
        self._loaded = True

    def entry_for(self, path: str | Path) -> OwnershipEntry | None:
        """路径落在哪条登记之下(取最长匹配)。没登记返回 None。"""
        candidate = _normalize(path)
        with self._lock:
            self._reload_locked()
            items = list(self._entries.items())
        best: tuple[Path, OwnershipEntry] | None = None
        for root, entry in items:
            if candidate != root and not candidate.is_relative_to(root):
                continue
            if best is None or len(str(root)) > len(str(best[0])):
                best = (root, entry)
        return best[1] if best else None

    def visibility_for(self, path: str | Path) -> str:
        entry = self.entry_for(path)
        return entry.visibility if entry is not None else default_visibility()

    def visible_to(self, path: str | Path, actor: Actor) -> bool:
        """读(以及写)这个路径合不合法。共享的谁都能碰, 私有的只有归属人和管理员。"""
        if self.visibility_for(path) == SHARED:
            return True
        return _is_owner_or_admin(self.entry_for(path), actor)

    def entries(self) -> list[OwnershipEntry]:
        with self._lock:
            self._reload_locked()
            return sorted(
                (
                    entry.model_copy(update={"path": str(root)})
                    for root, entry in self._entries.items()
                ),
                key=lambda item: item.path,
            )

    # ── 写 ────────────────────────────────────────────────────────────────
    def assign(
        self,
        path: str | Path,
        *,
        owner_uuid: str | None = None,
        owner_email: str | None = None,
        visibility: str = SHARED,
    ) -> OwnershipEntry:
        if visibility not in VISIBILITIES:
            raise ValueError(f"visibility 只能是 {VISIBILITIES} 之一: {visibility!r}")
        root = _normalize(path)
        entry = OwnershipEntry(
            path=str(root),
            owner_uuid=owner_uuid or None,
            owner_email=owner_email or None,
            visibility=visibility,
            updated_at=utc_now().isoformat(timespec="seconds"),
        )
        with self._lock:
            self._reload_locked()
            self._entries[root] = entry
            self._save_locked()
        return entry

    def release(self, path: str | Path) -> bool:
        """撤销登记(回到默认可见性)。返回是否真有这条。"""
        root = _normalize(path)
        with self._lock:
            self._reload_locked()
            if root not in self._entries:
                return False
            del self._entries[root]
            self._save_locked()
        return True

    def _save_locked(self) -> None:
        payload = {
            "version": 1,
            "updated_at": utc_now().isoformat(timespec="seconds"),
            "datasets": {
                str(root): entry.model_dump(exclude={"path"})
                for root, entry in self._entries.items()
            },
        }
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        # 原子落盘: 就地重写会让正在读的进程看到一个半截文件。同目录 rename 是原子的。
        tmp = self.store_path.with_name(self.store_path.name + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), "utf-8")
        os.replace(tmp, self.store_path)
        try:
            self._mtime = self.store_path.stat().st_mtime
        except OSError:
            self._mtime = None
        self._loaded = True


def registry_for(artifact_root: str | Path) -> OwnershipRegistry:
    return OwnershipRegistry(Path(artifact_root) / STORE_FILENAME)
