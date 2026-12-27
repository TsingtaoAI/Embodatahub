from __future__ import annotations

import hashlib

import httpx
import pytest
from robot_data_studio.quality.motioncore_http import (
    MotionCoreHttpAdapter,
    MotionCoreRequestError,
)


def _adapter(handler, *, sleep=lambda delay: None) -> MotionCoreHttpAdapter:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return MotionCoreHttpAdapter(
        "https://motioncore.example",
        "secret-token",
        protocol_confirmed=True,
        client=client,
        sleep=sleep,
    )


def _status(state: str = "queued") -> dict:
    return {
        "task_id": "remote-1",
        "state": state,
        "progress": 0.0,
        "error": None,
        "artifacts": [],
    }


def _request_payload(client_task_id: str = "client-1") -> dict:
    return {
        "client_task_id": client_task_id,
        "scope": {"episode_ids": ["ep-1"]},
        "pipeline": ["slam"],
        "inputs": [{"reference": "ep-1"}],
    }


def test_get_retries_5xx_and_timeout_but_caps_attempts() -> None:
    calls = 0
    delays: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls < 3:
            return httpx.Response(503)
        return httpx.Response(200, json=_status("running"))

    adapter = _adapter(handler, sleep=delays.append)
    assert adapter.get_task("remote-1")["state"] == "running"
    assert calls == 3
    assert delays == [0.1, 0.2]

    timeout_calls = 0

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        nonlocal timeout_calls
        timeout_calls += 1
        raise httpx.ReadTimeout("timed out")

    with pytest.raises(MotionCoreRequestError) as error:
        _adapter(timeout_handler).get_task("remote-1")
    assert error.value.kind == "timeout"
    assert timeout_calls == 3
    assert "secret-token" not in str(error.value)


@pytest.mark.parametrize("status_code", [401, 403, 409])
def test_4xx_is_not_retried(status_code: int) -> None:
    calls = 0

    def reject(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status_code)

    with pytest.raises(MotionCoreRequestError) as error:
        _adapter(reject).get_task("remote-1")
    assert error.value.status_code == status_code
    assert calls == 1


def test_submit_uses_bearer_and_idempotency_key() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(201, json=_status())

    result = _adapter(handler).submit_task(_request_payload())

    assert len(requests) == 1
    assert requests[0].headers["Authorization"] == "Bearer secret-token"
    assert requests[0].headers["Idempotency-Key"] == "client-1"
    assert result["mode"] == "production"


def test_submit_rejects_invalid_request_before_any_http_call() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(201, json=_status())

    with pytest.raises(MotionCoreRequestError) as error:
        _adapter(handler).submit_task(
            {"client_task_id": "client-1", "scope": {}, "pipeline": ["slam"], "inputs": [{}]}
        )
    assert error.value.kind == "invalid_request"
    assert calls == 0


def test_submit_retries_5xx_with_same_idempotency_key_and_bounded_attempts() -> None:
    posts: list[httpx.Request] = []
    lookups: list[httpx.Request] = []
    delays: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            posts.append(request)
            if len(posts) < 3:
                return httpx.Response(503)
            return httpx.Response(201, json=_status("queued"))
        lookups.append(request)
        return httpx.Response(404)

    adapter = _adapter(handler, sleep=delays.append)
    result = adapter.submit_task(_request_payload())

    assert result["state"] == "queued"
    assert len(posts) == 3
    assert {request.headers["Idempotency-Key"] for request in posts} == {"client-1"}
    assert len(lookups) == 2
    assert all(
        request.url.path == "/v1/tasks"
        and request.url.params["client_task_id"] == "client-1"
        for request in lookups
    )
    assert delays == [0.1, 0.2]


def test_submit_timeout_queries_state_before_resubmitting() -> None:
    posts = 0
    lookups: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal posts
        if request.method == "POST":
            posts += 1
            raise httpx.ReadTimeout("timed out")
        lookups.append(request)
        return httpx.Response(200, json={**_status("running"), "task_id": "remote-existing"})

    result = _adapter(handler).submit_task(_request_payload())

    assert posts == 1
    assert len(lookups) == 1
    assert lookups[0].url.params["client_task_id"] == "client-1"
    assert result["task_id"] == "remote-existing"
    assert result["mode"] == "production"


def test_ambiguous_submission_lookup_failure_does_not_resubmit() -> None:
    posts = 0
    lookups = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal posts, lookups
        if request.method == "POST":
            posts += 1
            return httpx.Response(503)
        lookups += 1
        return httpx.Response(503)

    with pytest.raises(MotionCoreRequestError) as error:
        _adapter(handler).submit_task(_request_payload("client-3"))
    assert error.value.kind == "ambiguous_submission"
    assert posts == 1
    assert lookups == 3


def test_submit_retries_exhausted_returns_failure_after_three_attempts() -> None:
    posts: list[httpx.Request] = []
    delays: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            posts.append(request)
            return httpx.Response(503)
        return httpx.Response(404)

    with pytest.raises(MotionCoreRequestError) as error:
        _adapter(handler, sleep=delays.append).submit_task(_request_payload("client-4"))
    assert error.value.kind == "http_error"
    assert error.value.status_code == 503
    assert len(posts) == 3
    assert {request.headers["Idempotency-Key"] for request in posts} == {"client-4"}
    assert delays == [0.1, 0.2]


@pytest.mark.parametrize("status_code", [400, 401, 403, 409])
def test_submit_4xx_is_not_retried(status_code: int) -> None:
    calls = 0

    def reject(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status_code)

    with pytest.raises(MotionCoreRequestError) as error:
        _adapter(reject).submit_task(_request_payload("client-5"))
    assert error.value.status_code == status_code
    assert calls == 1


def test_cancel_records_actor_and_reason_and_late_artifact_is_discarded() -> None:
    payload = b"motioncore-result"
    payload_hash = hashlib.sha256(payload).hexdigest()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/cancel"):
            return httpx.Response(200, json={"task_id": "remote-1", "state": "cancelled"})
        return httpx.Response(
            200,
            content=payload,
            headers={"content-type": "application/octet-stream", "X-Artifact-SHA256": payload_hash},
        )

    adapter = _adapter(handler)
    cancelled = adapter.cancel_task("remote-1", actor="reviewer-1", reason="stop run")
    assert cancelled["cancellation"] == {"actor": "reviewer-1", "reason": "stop run"}
    artifact = adapter.get_artifact("remote-1", "artifact-1")
    assert artifact["sha256"] == payload_hash
    assert artifact["mode"] == "production"
    assert artifact["disposition"] == "discarded_after_cancel"
    assert artifact["lineage"]["provenance_hash"] == payload_hash
    assert artifact["lineage"]["remote_task_id"] == "remote-1"


def test_artifact_hash_mismatch_and_bad_status_are_protocol_errors() -> None:
    def bad_hash(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, content=b"payload", headers={"X-Artifact-SHA256": "0" * 64}
        )

    with pytest.raises(MotionCoreRequestError) as error:
        _adapter(bad_hash).get_artifact("remote-1", "artifact-1")
    assert error.value.kind == "artifact_hash_mismatch"

    def bad_state(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_status("completed"))

    with pytest.raises(MotionCoreRequestError) as error:
        _adapter(bad_state).get_task("remote-1")
    assert error.value.kind == "protocol_error"


def test_production_adapter_refuses_to_construct_before_protocol_confirmation() -> None:
    with pytest.raises(MotionCoreRequestError) as error:
        MotionCoreHttpAdapter("https://motioncore.example", "secret", protocol_confirmed=False)
    assert error.value.kind == "protocol_unconfirmed"
