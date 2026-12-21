"""鉴权接缝: 数据集路径 / 项目访问 / 管理员操作。

用工厂返回而不是模块级函数, 是因为它们要用 create_app 闭包里的 ProjectService 和归属登记表
—— 为了少写几行就把服务实例塞进模块级全局, 测试里一建多个 app 就会互相串。

**为什么项目族用依赖而不是中间件**: Starlette 的 HTTP 中间件跑在路由之前, 拿不到
``path_params``, 得把路由文法(``/filters/{stage_id}/episodes/{episode_index}`` 这种)手抄一遍
正则, 抄漏一条就是一个越权; 还要手动放行 CORS 预检; 而且 ``BaseHTTPMiddleware`` 会干扰
StreamingResponse(``/pipeline/runs/stream`` 是 SSE, nginx 那边专门关了 proxy_buffering)。
做成依赖则是 FastAPI 自己解析真实路径参数, 顺序也对(依赖先于 handler, 未知 project 仍是 404)。

**为什么「数据集路径」那五个端点用显式调用而不是依赖**: 它们的 path 有的在 query(inspect /
fieldmap 的 GET), 有的在 JSON body(scan / fieldmap 的 PUT / 建项目), 而依赖里声明的
``path: str`` 会被 FastAPI 当成 query 参数, 拿不到 body 里的那个字段; 想让依赖拿到就得按
每种 body 模型各写一个, 反而更绕。所以给一个共享的助手函数, 在这五个 handler 开头显式调用
—— 它们就是「收数据集路径」的全部, 将来新增同类端点要照着写一行。

身份一律走 ``identity.require_actor``(严格版)。宽松版 ``resolve_actor`` 只留给留痕用。
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from fastapi import HTTPException, Request

from robot_data_studio import identity
from robot_data_studio.fs_browse import FsRoots
from robot_data_studio.identity import Actor, IdentityUnavailable, Unauthenticated
from robot_data_studio.ownership import OwnershipRegistry
from robot_data_studio.projects.acl import can_read_project
from robot_data_studio.projects.service import ProjectService, _normalize_filesystem_path

logger = logging.getLogger(__name__)

ADMIN_ROLE = "ADMIN"


def _actor_or_http_error(cookies: object) -> Actor:
    try:
        return identity.require_actor(cookies)
    except Unauthenticated as error:
        raise HTTPException(status_code=401, detail=str(error)) from error
    except IdentityUnavailable as error:
        # 503 而不是 403/401: 这是「认证服务现在不可用」, 不是「你没权限」。
        raise HTTPException(status_code=503, detail=str(error)) from error


def build_dataset_authorizer(
    fs_roots: FsRoots, ownership: OwnershipRegistry
) -> Callable[[str, object], Actor]:
    """收数据集路径的 handler 开头调用: 先关进白名单, 再看归属。

    ``cookies`` 传 Starlette 请求的 ``request.cookies``。
    """

    def authorize_dataset_path(path: str, cookies: object) -> Actor:
        actor = _actor_or_http_error(cookies)
        # 用户常从终端里粘路径, 外面带引号/空格。用 ProjectService 那套归一化, 否则同一条路径
        # 「过不过得了白名单」会取决于有没有带引号 —— 而 handler 检查的还是原始字符串。
        normalized = _normalize_filesystem_path(path or "")
        if not normalized:
            # 空路径不拦: 交给 handler 报它自己那句更具体的 400, 别把「没填」说成「没权限」。
            return actor
        try:
            resolved = fs_roots.resolve(normalized)
        except PermissionError as error:
            raise HTTPException(status_code=403, detail=str(error)) from error
        if not ownership.visible_to(resolved, actor):
            raise HTTPException(status_code=403, detail=f"无权访问该数据集: {resolved}")
        return actor

    return authorize_dataset_path


def build_login_guard() -> Callable[[Request], Actor]:
    def require_login(request: Request) -> Actor:
        return _actor_or_http_error(request.cookies)

    return require_login


def build_project_guard(
    service: ProjectService, ownership: OwnershipRegistry
) -> Callable[[str, Request], Actor]:
    """``/api/projects/{project_id}/*`` 共用(挂在 APIRouter 上, 新增端点自动覆盖)。

    判定优先级: 绑了主站项目 → 问主站的 ACL(权限口径只有一处); 没绑 → 看这个数据集目录的
    归属。未知 project_id 仍然 404, 跟原来的语义一致。
    """

    def require_project_access(project_id: str, request: Request) -> Actor:
        actor = _actor_or_http_error(request.cookies)
        try:
            project = service.project(project_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

        project_uuid = service.project_uuid(project_id)
        if project_uuid:
            allowed = can_read_project(project_uuid, identity.token_from_cookies(request.cookies))
        else:
            allowed = ownership.visible_to(project.dataset.path, actor)
        if not allowed:
            raise HTTPException(status_code=403, detail=f"无权访问该项目: {project_id}")
        return actor

    return require_project_access


def build_graded_access_guard(delivery: Any) -> Callable[[str, Request], None]:
    """Layered graded authorization check on top of existing ACL and path sandbox."""

    authorize = delivery.authorize_data_access

    def require_graded_access(project_id: str, request: Request) -> None:
        if request.url.path.rstrip("/").endswith("/delivery/authorization"):
            return
        actor = _actor_or_http_error(request.cookies)
        authorize(project_id, actor)

    return require_graded_access


def build_admin_guard() -> Callable[[Request], Actor]:
    def require_admin(request: Request) -> Actor:
        actor = _actor_or_http_error(request.cookies)
        if (actor.role or "").upper() != ADMIN_ROLE:
            raise HTTPException(status_code=403, detail="需要管理员权限")
        return actor

    return require_admin
