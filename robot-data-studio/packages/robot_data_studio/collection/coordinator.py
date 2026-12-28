"""Authenticated client for the main site's CollectionTask endpoints."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from robot_data_studio.identity import nestjs_request


class CollectionTaskCoordinator:
    def initialize(
        self, payload: Mapping[str, Any], token: str, request_key: str
    ) -> dict[str, Any]:
        if not request_key.strip():
            raise ValueError("Collection task idempotency key is required")
        result = nestjs_request(
            "POST",
            "/rds/collection-tasks",
            token=token,
            body=dict(payload),
            headers={"idempotency-key": request_key},
        )
        return self._object(result, "collection task initialization")

    def create_upload_session(self, task_uuid: str, token: str) -> dict[str, Any]:
        result = nestjs_request(
            "POST", f"/rds/collection-tasks/{task_uuid}/upload-session", token=token
        )
        return self._object(result, "collection upload session")

    def get_dataset(self, dataset_uuid: str, token: str) -> dict[str, Any]:
        result = nestjs_request("GET", f"/rds/datasets/{dataset_uuid}", token=token)
        return self._object(result, "dataset context")

    def get_task(self, task_uuid: str, token: str) -> dict[str, Any]:
        result = nestjs_request("GET", f"/rds/collection-tasks/{task_uuid}", token=token)
        return self._object(result, "collection task context")

    def ensure_archive_mission(
        self, task_uuid: str, token: str, legacy_mission_uuid: str | None
    ) -> dict[str, Any]:
        result = nestjs_request(
            "POST",
            f"/rds/collection-tasks/{task_uuid}/archive-mission",
            token=token,
            body={"missionUuid": legacy_mission_uuid} if legacy_mission_uuid else {},
        )
        return self._object(result, "legacy archive Mission binding")

    def record_upload_progress(
        self, task_uuid: str, payload: Mapping[str, Any], token: str
    ) -> dict[str, Any]:
        result = nestjs_request(
            "PATCH",
            f"/rds/collection-tasks/{task_uuid}/upload-progress",
            token=token,
            body=dict(payload),
        )
        return self._object(result, "collection upload progress")

    def finalize(
        self, task_uuid: str, payload: Mapping[str, Any], token: str
    ) -> dict[str, Any]:
        result = nestjs_request(
            "POST",
            f"/rds/collection-tasks/{task_uuid}/finalize",
            token=token,
            body=dict(payload),
        )
        return self._object(result, "collection task finalize")

    def upload_action(self, task_uuid: str, action: str, token: str) -> dict[str, Any] | None:
        if action not in {"pause-upload", "resume-upload", "cancel-upload"}:
            raise ValueError(f"Unsupported collection upload action: {action}")
        result = nestjs_request(
            "POST", f"/rds/collection-tasks/{task_uuid}/{action}", token=token
        )
        if result is None:
            return None
        return self._object(result, f"collection upload {action}")

    @staticmethod
    def _object(result: object, operation: str) -> dict[str, Any]:
        if not isinstance(result, dict):
            raise RuntimeError(f"Main site returned an invalid response for {operation}")
        return result
