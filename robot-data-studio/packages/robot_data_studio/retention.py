"""产物目录的保留策略。

`rds-artifacts/` 只增不减: 每录一集就落一个 `<project_id>-episode-NNNNNN.rrd`,
而 `project_id` 是每次注册随机生成的(`uuid4().hex[:12]`), 所以旧文件名**再也不会被
生成或请求** —— 是真孤儿不是缓存。2026-09-23 实测一次就攒下 3.24GB / 58 个。

⚠️ 只扫**顶层**、只删 `.rrd`:
- `projects/<id>/` 下是用户状态(`cleaning_state.json` 是手工标注的集决策), 递归删掉不可再生;
- 顶层的 `.hdf5` 是导出产物; `.mp4` 既可能是 montage 缓存也可能是导出 —— 一律不动。
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path

logger = logging.getLogger(__name__)

DEFAULT_RETENTION_DAYS = 5.0
ENV_VAR = "RDS_ARTIFACT_RETENTION_DAYS"
_SECONDS_PER_DAY = 86_400.0


def retention_days() -> float | None:
    """保留天数(读环境变量)。非法值退回默认; <=0 表示关闭清理。"""
    raw = os.environ.get(ENV_VAR, "").strip()
    if not raw:
        return DEFAULT_RETENTION_DAYS
    try:
        days = float(raw)
    except ValueError:
        logger.warning("%s=%r 不是数字, 按默认 %.0f 天", ENV_VAR, raw, DEFAULT_RETENTION_DAYS)
        return DEFAULT_RETENTION_DAYS
    return None if days <= 0 else days


def sweep_expired_recordings(
    artifact_root: Path,
    *,
    days: float | None = None,
    now: float | None = None,
) -> tuple[int, int]:
    """删掉顶层超过保留期的 `.rrd`, 返回 (删除个数, 释放字节数)。

    以 mtime 为准: 文件名不复用, 所以 mtime 等价于生成时刻。
    *days* 缺省时读环境变量。

    任何失败都吞掉只打日志 —— 调用点挂在录制请求路径上, 清理绝不能把录制带崩。
    """
    days = retention_days() if days is None else days
    if days is None:
        return (0, 0)

    root = Path(artifact_root)
    cutoff = (time.time() if now is None else now) - days * _SECONDS_PER_DAY
    removed = 0
    freed = 0

    try:
        entries = list(os.scandir(root))
    except OSError:
        logger.warning("扫描产物目录 %s 失败, 跳过清理", root, exc_info=True)
        return (0, 0)

    for entry in entries:
        # 顶层普通文件才看; 目录(projects/ 等)一律不碰。以 .rrd 结尾即可 ——
        # 崩掉的写会留下 `<name>.<pid>.part.rrd`, 也是垃圾, 一并收走。
        if not entry.name.endswith(".rrd"):
            continue
        try:
            if not entry.is_file(follow_symlinks=False):
                continue
            stat = entry.stat(follow_symlinks=False)
            if stat.st_mtime >= cutoff:
                continue
            Path(entry.path).unlink()
        except OSError:
            logger.warning("删除 %s 失败, 跳过", entry.path, exc_info=True)
            continue
        removed += 1
        freed += stat.st_size

    if removed:
        logger.info(
            "产物清理: 删除 %d 个超过 %.0f 天的 .rrd, 释放 %.1f MB",
            removed,
            days,
            freed / 1_048_576,
        )
    return (removed, freed)
