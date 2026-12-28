"""身份解析: 重点不是「能认出人」, 而是「认不出人时绝不出事」。"""

from __future__ import annotations

import json
from email.message import Message
from urllib.error import HTTPError, URLError

import pytest

from robot_data_studio import identity
from robot_data_studio.identity import (
    AUTH_COOKIE,
    IdentityUnavailable,
    Unauthenticated,
    require_actor,
    resolve_actor,
)

PAYLOAD = {
    "uuid": "30877669-0ec9-497d-849d-a04a05e95fef",
    "name": "管理员",
    "avatarUrl": "",
    "email": "admin@demo.com",
    "role": "ADMIN",
    "memberships": [],
}


class _Response:
    def __init__(self, body: bytes) -> None:
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _Response:
        return self

    def __exit__(self, *args: object) -> None:
        return None


@pytest.fixture(autouse=True)
def _clean_cache():
    identity.reset_cache()
    yield
    identity.reset_cache()


def _stub(monkeypatch: pytest.MonkeyPatch, handler) -> list[dict]:
    calls: list[dict] = []

    def fake_urlopen(request, timeout=None):
        calls.append({"url": request.full_url, "headers": dict(request.headers), "timeout": timeout})
        return handler(request)

    monkeypatch.setattr(identity, "urlopen", fake_urlopen)
    return calls


def test_resolves_the_user_from_the_auth_cookie(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _stub(monkeypatch, lambda request: _Response(json.dumps(PAYLOAD).encode()))

    actor = resolve_actor("jwt-token")

    assert actor.anonymous is False
    assert actor.email == "admin@demo.com"
    assert actor.name == "管理员"
    assert actor.role == "ADMIN"
    assert actor.label == "管理员"
    assert calls[0]["url"].endswith("/user/me")
    # NestJS 的版本闸: 不带这个头就是 426, 而不是 401。
    assert calls[0]["headers"].get("Rslstudio-client-version") == identity.CLIENT_VERSION
    assert calls[0]["headers"].get("Cookie") == f"{AUTH_COOKIE}=jwt-token"


def test_no_cookie_is_anonymous_and_costs_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _stub(monkeypatch, lambda request: _Response(b"{}"))

    assert resolve_actor(None).anonymous is True
    assert resolve_actor("").anonymous is True
    assert calls == []


def test_an_expired_token_is_anonymous_not_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request):
        raise HTTPError(request.full_url, 401, "Unauthorized", Message(), None)

    _stub(monkeypatch, handler)

    actor = resolve_actor("stale-token")

    assert actor.anonymous is True
    assert actor.label == "anonymous"


def test_an_unreachable_backend_is_anonymous_not_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request):
        raise URLError("connection refused")

    _stub(monkeypatch, handler)

    assert resolve_actor("jwt-token").anonymous is True


def test_a_malformed_body_is_anonymous(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub(monkeypatch, lambda request: _Response(b"not json at all"))

    assert resolve_actor("jwt-token").anonymous is True


def test_a_body_without_an_identity_is_anonymous(monkeypatch: pytest.MonkeyPatch) -> None:
    """200 但认不出人 —— 记一个全空的署名比记「匿名」更误导。"""
    _stub(monkeypatch, lambda request: _Response(json.dumps({"memberships": []}).encode()))

    assert resolve_actor("jwt-token").anonymous is True


def test_a_426_retries_once_with_the_version_the_server_advertises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """对方升版本号时不能静默退化成「所有人都匿名」—— 那正好毁掉留痕本身。"""
    seen_versions: list[str] = []

    def handler(request):
        version = request.headers.get("Rslstudio-client-version")
        seen_versions.append(version)
        if version == identity.CLIENT_VERSION:
            headers = Message()
            headers["rslstudio-version"] = "0.61.0"
            raise HTTPError(request.full_url, 426, "Upgrade Required", headers, None)
        return _Response(json.dumps(PAYLOAD).encode())

    _stub(monkeypatch, handler)

    actor = resolve_actor("jwt-token")

    assert actor.email == "admin@demo.com"
    assert seen_versions == [identity.CLIENT_VERSION, "0.61.0"]


def test_repeat_lookups_hit_the_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    """一次清洗里用户会连着裁决几十集, 不能每集都去问一次 NestJS。"""
    calls = _stub(monkeypatch, lambda request: _Response(json.dumps(PAYLOAD).encode()))

    first = resolve_actor("jwt-token")
    second = resolve_actor("jwt-token")

    assert first is second or first.model_dump() == second.model_dump()
    assert len(calls) == 1


def test_failed_lookups_are_cached_and_do_not_retry_the_backend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """NestJS 挂着的时候, 不能每个请求都叠一次 1.5s 超时上去。"""
    def handler(request):
        raise URLError("connection refused")

    calls = _stub(monkeypatch, handler)

    resolve_actor("jwt-token")
    resolve_actor("jwt-token")

    assert len(calls) == 1


def test_a_positive_lookup_is_not_shared_with_another_token(monkeypatch: pytest.MonkeyPatch) -> None:
    """缓存按 token 分桶, 不能把 A 的名字按到 B 头上。"""
    calls = _stub(monkeypatch, lambda request: _Response(json.dumps(PAYLOAD).encode()))

    resolve_actor("token-a")
    resolve_actor("token-b")

    assert len(calls) == 2


class _Cookies:
    def __init__(self, token: str | None) -> None:
        self._token = token

    def get(self, key: str) -> str | None:
        return self._token if key == AUTH_COOKIE else None


def test_require_actor_maps_expired_token_to_401(monkeypatch: pytest.MonkeyPatch) -> None:
    """过期令牌必须报 401, 前端才会续期并重试; 报 503 会把会话永久卡死。"""

    def handler(request):
        raise HTTPError(request.full_url, 401, "Unauthorized", Message(), None)

    calls = _stub(monkeypatch, handler)

    with pytest.raises(Unauthenticated):
        require_actor(_Cookies("stale-token"))
    with pytest.raises(Unauthenticated):
        require_actor(_Cookies("stale-token"))

    assert len(calls) == 1


def test_require_actor_maps_unreachable_backend_to_503(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(request):
        raise URLError("connection refused")

    _stub(monkeypatch, handler)

    with pytest.raises(IdentityUnavailable):
        require_actor(_Cookies("jwt-token"))


def test_require_actor_without_cookie_does_not_call_backend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _stub(monkeypatch, lambda request: _Response(b"{}"))

    with pytest.raises(Unauthenticated):
        require_actor(_Cookies(None))

    assert calls == []
