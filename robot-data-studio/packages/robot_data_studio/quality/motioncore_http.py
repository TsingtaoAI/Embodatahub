"""Production MotionCore HTTP adapter for the proposed v1 contract."""

from __future__ import annotations

import base64
import hashlib
import time
from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import quote

import httpx

from .motioncore_contract import MotionCoreProtocolError
from .motioncore_contract import validate_state
from .motioncore_contract import validate_task_request
from .motioncore_runtime import ProductionMotionCoreAdapter

MAX_ATTEMPTS = 3


class MotionCoreRequestError(RuntimeError):
    def __init__(self, kind: str, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.kind = kind
        self.status_code = status_code


class MotionCoreHttpAdapter(ProductionMotionCoreAdapter):
    mode = "production"

    def __init__(
        self,
        endpoint: str,
        credential: str,
        *,
        protocol_confirmed: bool,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not endpoint.strip() or not credential:
            raise ValueError("MotionCore endpoint and credential are required")
        if not protocol_confirmed:
            raise MotionCoreRequestError(
                "protocol_unconfirmed", "MotionCore production protocol is not confirmed"
            )
        self._endpoint = endpoint.rstrip("/")
        self._credential = credential
        self._client = client or httpx.Client(timeout=30.0)
        self._sleep = sleep
        self._cancelled: dict[str, dict[str, str]] = {}

    def close(self) -> None:
        self._client.close()

    def submit_task(self, request: Mapping[str, Any]) -> Mapping[str, Any]:
        try:
            payload = validate_task_request(request)
        except MotionCoreProtocolError as error:
            raise MotionCoreRequestError("invalid_request", str(error)) from error
        client_task_id = payload["client_task_id"]
        headers = self._headers({"Idempotency-Key": client_task_id})
        for attempt in range(MAX_ATTEMPTS):
            failure: MotionCoreRequestError | None = None
            try:
                response = self._client.request(
                    "POST",
                    f"{self._endpoint}/v1/tasks",
                    headers=headers,
                    json=payload,
                )
            except httpx.TimeoutException:
                failure = MotionCoreRequestError("timeout", "MotionCore request timed out")
            else:
                if response.status_code >= 500:
                    failure = MotionCoreRequestError(
                        "http_error",
                        f"MotionCore returned HTTP {response.status_code}",
                        status_code=response.status_code,
                    )
                elif response.is_error:
                    raise MotionCoreRequestError(
                        "http_error",
                        f"MotionCore returned HTTP {response.status_code}",
                        status_code=response.status_code,
                    )
                else:
                    return {**self._task_payload(response), "mode": self.mode}
            existing = self._lookup_submitted_task(client_task_id)
            if existing is not None:
                return {**existing, "mode": self.mode}
            if attempt + 1 < MAX_ATTEMPTS:
                self._sleep(0.1 * (attempt + 1))
                continue
            raise failure
        raise AssertionError("bounded submit loop ended without a result")

    def _lookup_submitted_task(self, client_task_id: str) -> dict[str, Any] | None:
        query = quote(client_task_id, safe="")
        try:
            response = self._request(
                "GET", f"/v1/tasks?client_task_id={query}", retry=True
            )
        except MotionCoreRequestError as error:
            if error.status_code == 404:
                return None
            raise MotionCoreRequestError(
                "ambiguous_submission",
                "MotionCore submission outcome is ambiguous; task state could not be queried",
            ) from error
        return self._task_payload(response)

    def get_task(self, task_id: str) -> Mapping[str, Any]:
        response = self._request("GET", f"/v1/tasks/{quote(task_id, safe='')}", retry=True)
        return {**self._task_payload(response), "mode": self.mode}

    def cancel_task(self, task_id: str, *, actor: str, reason: str) -> Mapping[str, Any]:
        if not actor.strip() or not reason.strip():
            raise MotionCoreRequestError("invalid_request", "cancel actor and reason are required")
        response = self._request(
            "POST",
            f"/v1/tasks/{quote(task_id, safe='')}/cancel",
            json={"actor": actor, "reason": reason},
            retry=True,
        )
        payload = self._json_object(response)
        if not isinstance(payload.get("task_id"), str) or not isinstance(payload.get("state"), str):
            raise MotionCoreRequestError("protocol_error", "invalid cancel response")
        try:
            validate_state(payload["state"])
        except MotionCoreProtocolError as error:
            raise MotionCoreRequestError("protocol_error", str(error)) from error
        cancellation = {"actor": actor, "reason": reason}
        if payload["state"] == "cancelled":
            self._cancelled[task_id] = cancellation
        return {"task_id": payload["task_id"], "state": payload["state"],
                "cancellation": cancellation, "mode": self.mode}

    def get_artifact(self, task_id: str, artifact_id: str) -> Mapping[str, Any]:
        response = self._request(
            "GET",
            f"/v1/tasks/{quote(task_id, safe='')}/artifacts/{quote(artifact_id, safe='')}",
            retry=True,
        )
        if response.headers.get("content-type", "").startswith("application/json"):
            payload = self._json_object(response)
            encoded = payload.get("content_base64")
            declared_hash = payload.get("sha256")
            if not isinstance(encoded, str) or not isinstance(declared_hash, str):
                raise MotionCoreRequestError("protocol_error", "artifact response lacks content or SHA-256")
            try:
                content = base64.b64decode(encoded, validate=True)
            except ValueError as error:
                raise MotionCoreRequestError("protocol_error", "artifact content is invalid base64") from error
            provider_lineage = payload.get("lineage")
        else:
            content = response.content
            declared_hash = response.headers.get("X-Artifact-SHA256")
            if not declared_hash:
                raise MotionCoreRequestError("protocol_error", "artifact response lacks SHA-256")
            provider_lineage = None
        actual_hash = hashlib.sha256(content).hexdigest()
        if actual_hash != declared_hash:
            raise MotionCoreRequestError("artifact_hash_mismatch", "MotionCore artifact SHA-256 mismatch")
        return {
            "task_id": task_id,
            "artifact_id": artifact_id,
            "content": content,
            "sha256": actual_hash,
            "mode": self.mode,
            "lineage": {
                "provenance_ref": f"motioncore/{task_id}/{artifact_id}",
                "provenance_hash": actual_hash,
                "remote_task_id": task_id,
                "artifact_id": artifact_id,
                "mode": self.mode,
                "provider": provider_lineage,
            },
            "cancellation": self._cancelled.get(task_id),
            "disposition": "discarded_after_cancel" if task_id in self._cancelled else "available",
        }

    def _headers(self, extra: Mapping[str, str] | None = None) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._credential}", **(extra or {})}

    def _request(
        self,
        method: str,
        path: str,
        *,
        retry: bool = False,
        **kwargs: Any,
    ) -> httpx.Response:
        headers = self._headers(kwargs.pop("headers", None))
        attempts = MAX_ATTEMPTS if retry else 1
        for attempt in range(attempts):
            try:
                response = self._client.request(
                    method,
                    f"{self._endpoint}{path}",
                    headers=headers,
                    **kwargs,
                )
            except httpx.TimeoutException as error:
                if attempt + 1 < attempts:
                    self._sleep(0.1 * (attempt + 1))
                    continue
                raise MotionCoreRequestError("timeout", "MotionCore request timed out") from error
            if response.status_code >= 500 and attempt + 1 < attempts:
                self._sleep(0.1 * (attempt + 1))
                continue
            if response.is_error:
                raise MotionCoreRequestError(
                    "http_error",
                    f"MotionCore returned HTTP {response.status_code}",
                    status_code=response.status_code,
                )
            return response
        raise AssertionError("bounded retry loop ended without a response")

    @staticmethod
    def _json_object(response: httpx.Response) -> dict[str, Any]:
        try:
            payload = response.json()
        except ValueError as error:
            raise MotionCoreRequestError("protocol_error", "MotionCore returned invalid JSON") from error
        if not isinstance(payload, dict):
            raise MotionCoreRequestError("protocol_error", "MotionCore response must be an object")
        return payload

    def _task_payload(self, response: httpx.Response) -> dict[str, Any]:
        payload = self._json_object(response)
        task_id = payload.get("task_id")
        state = payload.get("state")
        progress = payload.get("progress")
        error = payload.get("error")
        artifacts = payload.get("artifacts")
        if (
            not isinstance(task_id, str)
            or not isinstance(state, str)
            or (progress is not None and (not isinstance(progress, (int, float)) or not 0 <= progress <= 1))
            or (error is not None and not isinstance(error, dict))
            or not isinstance(artifacts, list)
        ):
            raise MotionCoreRequestError("protocol_error", "MotionCore returned an invalid task status")
        try:
            validate_state(state)
        except MotionCoreProtocolError as error:
            raise MotionCoreRequestError("protocol_error", str(error)) from error
        for artifact in artifacts:
            if (
                not isinstance(artifact, dict)
                or not isinstance(artifact.get("artifact_id"), str)
                or not isinstance(artifact.get("sha256"), str)
                or len(artifact["sha256"]) != 64
            ):
                raise MotionCoreRequestError("protocol_error", "MotionCore returned invalid artifact metadata")
        return payload
