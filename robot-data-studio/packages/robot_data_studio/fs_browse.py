"""服务器目录浏览: 给前端一个"点着选路径"的入口。

只列**名字**, 不读任何内容: 目录 + HDF5 文件, 隐藏点文件, 条数封顶。

⚠️ 与扫描接口不同, 这个端点列的是**服务器上任意目录的名字**, 而它挂在公网、外壳还是公开的。
所以它被关在 `FsRoots` 白名单里: 越界的路径直接拒绝, 白名单根自身看起来就是文件系统根
(没有上级可去), 前端的上移按钮到那儿自然就灰了。
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from pathlib import Path

from pydantic import BaseModel

from robot_data_studio.formats.mapped_hdf5 import fieldmap_path

HDF5_SUFFIXES = (".hdf5", ".h5")
MAX_ENTRIES = 500


class FsEntry(BaseModel):
    name: str
    path: str
    kind: str  # "dir" | "hdf5"
    size_bytes: int = 0
    has_fieldmap: bool = False


class FsListing(BaseModel):
    path: str
    parent: str | None
    entries: list[FsEntry]
    truncated: bool


class FsRoots:
    """浏览端点的允许范围。"""

    def __init__(self, roots: Iterable[str | Path]) -> None:
        self.roots = [Path(root).expanduser().resolve() for root in roots]

    def resolve(self, path: str | Path) -> Path:
        """解析请求路径; 落在任何白名单子树之外就拒绝。"""
        candidate = Path(path).expanduser().resolve()
        if self.boundary(candidate) is None:
            allowed = ", ".join(str(root) for root in self.roots) or "(none)"
            raise PermissionError(f"Path is outside the browsable roots: {candidate} (allowed: {allowed})")
        return candidate

    def boundary(self, candidate: Path) -> Path | None:
        """candidate 所属的那棵白名单子树的根, 也就是它上不去的天花板。"""
        for root in self.roots:
            if candidate == root or root in candidate.parents:
                return root
        return None


def _is_hdf5(path: Path) -> bool:
    return path.name.lower().endswith(HDF5_SUFFIXES)


def list_directory(
    path: str | Path, roots: FsRoots, max_entries: int = MAX_ENTRIES
) -> FsListing:
    root = roots.resolve(path)
    if not root.exists():
        raise FileNotFoundError(f"Path does not exist: {root}")
    if not root.is_dir():
        raise NotADirectoryError(f"Not a directory: {root}")

    entries: list[FsEntry] = []
    truncated = False
    try:
        children = sorted(root.iterdir(), key=lambda item: item.name.lower())
    except PermissionError:
        children = []
    for child in children:
        if child.name.startswith("."):
            continue
        try:
            if child.is_dir():
                entries.append(
                    FsEntry(
                        name=child.name,
                        path=str(child),
                        kind="dir",
                        # 目录不递归算大小: 浏览要秒回, 体积交给扫描页。
                        has_fieldmap=fieldmap_path(child).is_file(),
                    )
                )
            elif child.is_file() and _is_hdf5(child):
                entries.append(
                    FsEntry(
                        name=child.name,
                        path=str(child),
                        kind="hdf5",
                        size_bytes=child.stat().st_size,
                        has_fieldmap=fieldmap_path(child).is_file(),
                    )
                )
        except OSError:
            continue
        if len(entries) >= max_entries:
            truncated = True
            break

    entries.sort(key=lambda entry: (entry.kind != "dir", entry.name.lower()))
    # 到了白名单根就不给上级 —— 面板里的"上级目录"到此为止, 走不出沙箱。
    parent = None if root == roots.boundary(root) else root.parent
    return FsListing(
        path=str(root),
        parent=str(parent) if parent is not None else None,
        entries=entries,
        truncated=truncated,
    )


def roots_from_env(samples_dir: str | Path, *extra: str | Path) -> FsRoots:
    """白名单来源: `RDS_FS_ROOTS`(冒号分隔) 优先, 没配就退回数据目录本身。

    没配时退回数据目录是刻意的 —— 宁可默认窄, 也不要"忘了配 = 全网可达"。
    """
    configured = os.environ.get("RDS_FS_ROOTS", "")
    candidates = [item.strip() for item in configured.split(os.pathsep) if item.strip()]
    if not candidates:
        # 空串要滤掉: Path("") 会解析成当前工作目录, 等于把代码目录也开放出去。
        candidates = [str(item) for item in (samples_dir, *extra) if str(item).strip()]
    return FsRoots(candidates)
