"""操作人身份: 把请求里的 authtoken cookie 换成「谁在操作」。

NestJS 已经有 ``GET /user/me``。RDS 不复刻一份用户表, 只是把 cookie 原样转发过去问一句 ——
留痕需要的只是一个能落进 JSON 的名字, 不需要第二套鉴权。

**契约: 永不抛异常。** 没有 cookie、token 过期、NestJS 挂了、返回体长得不对, 一律返回
``ANONYMOUS``。留痕是锦上添花, 失败的代价只能是「这次没记上名字」, 绝不该变成一次
数据操作被拦下、或者一个 500。

正负结果都进 TTL 缓存: 一次清洗里用户会连着裁决几十集, 每集都去问一次 NestJS 没必要;
失败也缓存(短一些), 是为了对方挂掉时不要把超时一个接一个地叠上去。
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from pydantic import BaseModel

logger = logging.getLogger(__name__)

AUTH_COOKIE = "authtoken"

# 和 projects/nestjs_client.py 读同一个环境变量、同一个默认值: 两处必须指向同一个后端,
# 否则「写回结果」和「认人」会分别打到不同的服务上。刻意没有从那边 import 常量 ——
# projects 包会反过来 import 本模块, 那样容易绕成环。
RSLSTUDIO_API_URL = os.environ.get("RSLSTUDIO_API_URL", "http://localhost:3000").rstrip("/")

# NestJS 有一道版本闸: 请求头里没有 rslstudio-client-version 就直接 426。
VERSION_HEADER = "rslstudio-client-version"
# 426 的响应头里带的是服务端当前版本 —— 名字和请求头不是同一个, 别混。
SERVER_VERSION_HEADER = "rslstudio-version"
CLIENT_VERSION = os.environ.get("RSLSTUDIO_CLIENT_VERSION", "0.59.0")

POSITIVE_TTL_SECONDS = 60.0
NEGATIVE_TTL_SECONDS = 15.0
TIMEOUT_SECONDS = 1.5
MAX_CACHE_ENTRIES = 512


class Actor(BaseModel):
    """一次操作的署名。``anonymous`` 为真时其余字段可能全空。"""

    uuid: str | None = None
    name: str | None = None
    email: str | None = None
    role: str | None = None
    anonymous: bool = True

    @property
    def label(self) -> str:
        return self.name or self.email or self.uuid or "anonymous"


ANONYMOUS = Actor()


class Unauthenticated(Exception):
    """请求里根本没有凭证。"""


class IdentityUnavailable(Exception):
    """带了凭证, 但问不出「这是谁」—— 主站挂了/超时/令牌过期。"""


# token hash -> (expires_at, actor, failure)
# failure is None on success, "unauthenticated" when NestJS rejected the token
# (401), or "unavailable" when NestJS could not be reached / answered oddly.
_cache: dict[str, tuple[float, Actor, str | None]] = {}
_cache_lock = threading.Lock()
# 服务端自报的版本号。拿到一次就记住, 免得每次 426 都要多打一个来回。
_server_version: str | None = None


def _cache_key(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _actor_from_payload(payload: object) -> Actor:
    """NestJS 的 CurrentAPIUserDto: {uuid, name, email, role, memberships}。"""
    if not isinstance(payload, dict):
        return ANONYMOUS
    uuid = payload.get("uuid")
    email = payload.get("email")
    if not uuid and not email:
        # 200 但认不出人, 当作没认出来 —— 比记一个全空的署名强。
        return ANONYMOUS
    return Actor(
        uuid=str(uuid) if uuid else None,
        name=payload.get("name") or None,
        email=email or None,
        role=payload.get("role") or None,
        anonymous=False,
    )


def _request_once(
    method: str,
    path: str,
    *,
    token: str | None,
    body: dict | None,
    timeout: float,
    version: str,
    extra_headers: dict[str, str] | None = None,
) -> object | None:
    headers = {"Accept": "application/json", VERSION_HEADER: version}
    headers.update(extra_headers or {})
    payload: bytes | None = None
    if body is not None:
        payload = json.dumps(body, ensure_ascii=False, default=str).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["Cookie"] = f"{AUTH_COOKIE}={token}"
    request = Request(f"{RSLSTUDIO_API_URL}{path}", data=payload, headers=headers, method=method)
    with urlopen(request, timeout=timeout) as response:
        raw = response.read().decode("utf-8")
        return json.loads(raw) if raw else None


def nestjs_request(
    method: str,
    path: str,
    *,
    token: str | None = None,
    body: dict | None = None,
    timeout: float = 20.0,
    headers: dict[str, str] | None = None,
) -> object | None:
    """调一次 NestJS, 自动带版本闸所需的头。

    与 ``resolve_actor`` 的「永不抛」相反: 这里把 ``HTTPError``/``URLError`` 原样抛出去,
    由调用方决定语义 —— 认人可以退化成匿名, 归档失败必须让人看见。

    除 ``/rds/*`` 外所有端点的版本闸都要求 ``rslstudio-client-version``, 缺失即 426;
    426 时用响应头里服务端自报的版本重试一次, 并把版本号记住。
    """
    global _server_version
    version = _server_version or CLIENT_VERSION
    try:
        return _request_once(
            method,
            path,
            token=token,
            body=body,
            timeout=timeout,
            version=version,
            extra_headers=headers,
        )
    except HTTPError as error:
        advertised = error.headers.get(SERVER_VERSION_HEADER) if error.headers else None
        if error.code == 426 and advertised and advertised != version:
            _server_version = advertised
            return _request_once(
                method,
                path,
                token=token,
                body=body,
                timeout=timeout,
                version=advertised,
                extra_headers=headers,
            )
        raise


def token_from_cookies(cookies: object) -> str | None:
    """Starlette 请求的 cookies -> authtoken 值。取不到返回 None。"""
    if cookies is None:
        return None
    getter = getattr(cookies, "get", None)
    if getter is None:
        return None
    return getter(AUTH_COOKIE) or None


def _fetch_actor(token: str) -> tuple[Actor, str | None]:
    """问一次 NestJS。返回 (actor, failure)。failure 为 None 表示成功。"""
    try:
        payload = nestjs_request("GET", "/user/me", token=token, timeout=TIMEOUT_SECONDS)
    except HTTPError as error:
        logger.warning("identity: /user/me returned %s for %s", error.code, error.url)
        if error.code == 401:
            return ANONYMOUS, "unauthenticated"
        return ANONYMOUS, "unavailable"
    except (URLError, OSError, ValueError) as error:
        logger.warning("identity: /user/me unreachable: %s", error)
        return ANONYMOUS, "unavailable"
    actor = _actor_from_payload(payload)
    if actor.anonymous:
        return ANONYMOUS, "unavailable"
    return actor, None


def _store(
    key: str, actor: Actor, now: float, ttl: float, failure: str | None
) -> None:
    with _cache_lock:
        if len(_cache) >= MAX_CACHE_ENTRIES:
            expired = [item for item, entry in _cache.items() if entry[0] <= now]
            for item in expired:
                del _cache[item]
            if len(_cache) >= MAX_CACHE_ENTRIES:
                # 还是满的: token 太杂了, 整表丢掉重来, 总好过无上限地长。
                _cache.clear()
        _cache[key] = (now + ttl, actor, failure)


def _lookup(token: str) -> tuple[Actor, str | None]:
    key = _cache_key(token)
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(key)
    if hit is not None and hit[0] > now:
        return hit[1], hit[2]

    actor, failure = _fetch_actor(token)
    ttl = POSITIVE_TTL_SECONDS if failure is None else NEGATIVE_TTL_SECONDS
    _store(key, actor, now, ttl, failure)
    return actor, failure


def resolve_actor(token: str | None) -> Actor:
    """cookie 值 -> Actor。任何失败都返回匿名, 绝不抛异常。"""
    if not token:
        return ANONYMOUS
    actor, _failure = _lookup(token)
    return actor


def require_actor(cookies: object) -> Actor:
    """严格版: 认不出人就拦住, **绝不回落匿名**。

    上面那个 ``resolve_actor`` 的契约是永不抛异常, 那对留痕是对的 —— 记不上名字不该拦操作。
    但授权不能这样: 主站一重启/一超时, 它会把所有人变匿名, 而「未登记=共享」的策略下匿名
    畅通无阻, 于是 :8005/:8004(两个都绑 0.0.0.0)出现一个瞬时越权窗口。

    所以这里把三种情况分开:
    - 没有 cookie: 401(本来就没登录);
    - NestJS 明确返回 401(令牌过期/无效): 401 —— 前端收到 401 才会走
      ``/auth/refresh-token`` 续期并重试; 如果错报 503, 过期会话会被永久卡死;
    - NestJS 挂了/超时/返回异常: 503(认证服务不可用)。
    三种都不放行 —— 让人看见是依赖挂了, 而不是悄悄当访客放行。
    """
    token = token_from_cookies(cookies)
    if not token:
        raise Unauthenticated("缺少 authtoken cookie")
    actor, failure = _lookup(token)
    if failure == "unauthenticated":
        raise Unauthenticated("登录已过期或令牌无效，请刷新登录后重试")
    if failure is not None or actor.anonymous:
        raise IdentityUnavailable("无法确认登录身份: 认证服务不可用或令牌已过期")
    return actor


def reset_cache() -> None:
    """测试用: 清掉进程级缓存和记住的版本号。"""
    global _server_version
    with _cache_lock:
        _cache.clear()
    _server_version = None
