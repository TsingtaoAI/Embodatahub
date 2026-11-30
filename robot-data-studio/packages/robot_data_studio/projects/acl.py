"""主站项目 ACL 委托: 不自己造第二套权限。

主站早就有按项目的 ACL —— ``project_access_view(userUuid, projectUuid, rights)`` 加
``UserRole.ADMIN`` 放行, 并且挂在 ``GET /projects/:uuid`` 上(``@CanReadProject``, 见
endpoints/project/project.controller.ts)。RDS 只要带着**同一个** authtoken cookie 问一句:
200 = 能读, 403/404 = 不能读。

这样做的理由: 权限口径只有一处(NestJS), 用户表/权限组不用复制到 Python 进程里, 管理员
和成员关系天然一致 —— 如果 RDS 自己存一份, 两边迟早对不上。

**失败一律当「不能读」。** 这是授权判定, 猜错的代价是让人看到不该看的数据, 而"多拒绝一次"
的代价只是一次 403。注意这跟 identity.resolve_actor 的「永不抛异常、认不出就当匿名」是
相反的取向, 两边刻意不统一。
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote

from robot_data_studio.identity import nestjs_request

logger = logging.getLogger(__name__)

POSITIVE_TTL_SECONDS = 60.0
NEGATIVE_TTL_SECONDS = 15.0
TIMEOUT_SECONDS = 2.0
MAX_CACHE_ENTRIES = 512

# (token 指纹, project_uuid) → (过期时刻, 结论)
#
# 键里必须带 project_uuid: 只按 token 缓存的话, 同一个用户在 A 项目上问出来的结论会被拿去
# 回答 B 项目 —— 那是一个静默的越权。
_cache: dict[tuple[str, str], tuple[float, bool]] = {}
_cache_lock = threading.Lock()


def _cache_key(token: str, project_uuid: str) -> tuple[str, str]:
    return hashlib.sha256(token.encode("utf-8")).hexdigest(), project_uuid


def _store(key: tuple[str, str], verdict: bool, now: float) -> None:
    ttl = POSITIVE_TTL_SECONDS if verdict else NEGATIVE_TTL_SECONDS
    with _cache_lock:
        if len(_cache) >= MAX_CACHE_ENTRIES:
            expired = [item for item, entry in _cache.items() if entry[0] <= now]
            for item in expired:
                del _cache[item]
            if len(_cache) >= MAX_CACHE_ENTRIES:
                _cache.clear()
        _cache[key] = (now + ttl, verdict)


def can_read_project(project_uuid: str | None, token: str | None) -> bool:
    """这个用户能不能读这个主站项目。拿不准就 False。"""
    if not project_uuid or not token:
        return False

    key = _cache_key(token, project_uuid)
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(key)
    if hit is not None and hit[0] > now:
        return hit[1]

    # quote 一下: uuid 正常是 36 位标准形式, 但值是从磁盘上的 project.json 读回来的,
    # 不该让一个脏字符串有机会改写请求路径。
    path = f"/projects/{quote(project_uuid, safe='')}"
    try:
        nestjs_request("GET", path, token=token, timeout=TIMEOUT_SECONDS)
    except HTTPError as error:
        # 403/404 是「不能读」的正常回答, 401 是 cookie 过期 —— 都不算故障。
        if error.code not in {401, 403, 404}:
            logger.warning("acl: /projects 返回 %s (project=%s)", error.code, project_uuid)
        verdict = False
    except (URLError, OSError, ValueError) as error:
        logger.warning("acl: 问不到主站权限 (project=%s): %s", project_uuid, error)
        verdict = False
    else:
        verdict = True

    _store(key, verdict, now)
    return verdict


def reset_cache() -> None:
    """测试用: 清掉进程级缓存。"""
    with _cache_lock:
        _cache.clear()
