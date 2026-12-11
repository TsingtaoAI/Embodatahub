from __future__ import annotations

import hashlib
import re
import threading
from pathlib import Path
from urllib.error import HTTPError
from uuid import uuid4

from robot_data_studio.archive_client import (
    ArchiveTransportError,
    TemporaryAccess,
    cancel_upload,
    confirm_upload,
    delete_files,
    find_file_uuid,
    list_missions,
    put_object,
    request_temporary_access,
)

from .models import ArchiveRecord, VideoInspectionState, utc_now
from .store import VideoInspectionStore


def _archive_filename(state: VideoInspectionState) -> str:
    original = Path(state.item.display_name)
    suffix = original.suffix.lower()
    stem = re.sub(r"[^A-Za-z0-9_\-.()]", "_", original.stem).strip("_.-") or "video"
    stable = hashlib.sha256(
        f"{state.item.id}:{state.item.content_sha256}".encode("utf-8")
    ).hexdigest()[:10]
    room = max(3, 50 - len(suffix) - len(stable) - 1)
    return f"{stem[:room]}_{stable}{suffix}"


class VideoArchiveService:
    """Explicit per-item handoff to the main site; independent of dataset archives."""

    def __init__(self, store: VideoInspectionStore, item_path) -> None:
        self.store = store
        self._item_path = item_path
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    def archive_bound_items(
        self,
        item_ids: list[str],
        *,
        token: str,
    ) -> list[ArchiveRecord | dict[str, str]]:
        missions_by_project: dict[str, set[str]] = {}
        outcomes: list[ArchiveRecord | dict[str, str]] = []
        for item_id in dict.fromkeys(item_ids):
            try:
                state = self.store.get_state(item_id)
                project_uuid = (state.item.archive_project_uuid or "").strip()
                mission_uuid = (state.item.archive_mission_uuid or "").strip()
                if not project_uuid or not mission_uuid:
                    raise ValueError("视频上传时未绑定项目和任务")
                if project_uuid not in missions_by_project:
                    missions_by_project[project_uuid] = {
                        mission["uuid"] for mission in list_missions(project_uuid, token)
                    }
                if mission_uuid not in missions_by_project[project_uuid]:
                    raise ValueError("所选任务不属于目标项目，或当前用户无权访问")
                outcomes.append(
                    self._archive_item(
                        item_id,
                        project_uuid=project_uuid,
                        mission_uuid=mission_uuid,
                        token=token,
                    )
                )
            except (KeyError, ValueError) as error:
                outcomes.append({"item_id": item_id, "status": "failed", "error": str(error)})
        return outcomes

    def _archive_item(
        self,
        item_id: str,
        *,
        project_uuid: str,
        mission_uuid: str,
        token: str,
    ) -> ArchiveRecord:
        with self._lock_for(item_id):
            state = self.store.get_state(item_id)
            run = state.latest_run
            if not state.can_archive or run is None:
                raise ValueError("视频没有当前有效的通过质检结果")
            project_uuid = project_uuid.strip()
            mission_uuid = mission_uuid.strip()
            if not project_uuid or not mission_uuid:
                raise ValueError("必须选择主站项目和任务")
            if (
                state.item.archive_project_uuid != project_uuid
                or state.item.archive_mission_uuid != mission_uuid
            ):
                raise ValueError("归档目标必须使用视频上传时绑定的项目和任务")
            idempotency_key = hashlib.sha256(
                f"{item_id}:{state.item.content_sha256}:{project_uuid}:{mission_uuid}".encode("utf-8")
            ).hexdigest()
            previous = next(
                (record for record in state.archive_records if record.idempotency_key == idempotency_key),
                None,
            )
            if previous and previous.status == "archived":
                return previous
            record = previous.model_copy(
                update={"status": "in_progress", "error": None, "updated_at": utc_now()}
            ) if previous else ArchiveRecord(
                id=uuid4().hex,
                item_id=item_id,
                inspection_run_id=run.id,
                content_sha256=state.item.content_sha256,
                project_uuid=project_uuid,
                mission_uuid=mission_uuid,
                idempotency_key=idempotency_key,
            )
            if previous:
                self.store.update_archive(item_id, record)
            else:
                self.store.append_archive(item_id, record)

            file_uuid: str | None = None
            try:
                filename = _archive_filename(state)
                access = request_temporary_access([filename], mission_uuid, token).get(filename)
                if not isinstance(access, TemporaryAccess):
                    stale_file_uuid = find_file_uuid(mission_uuid, filename, token)
                    if stale_file_uuid:
                        delete_files([stale_file_uuid], mission_uuid, token)
                        access = request_temporary_access([filename], mission_uuid, token).get(filename)
                if not isinstance(access, TemporaryAccess):
                    raise ArchiveTransportError(str(access or "主站未返回上传授权"))
                file_uuid = access.file_uuid
                md5 = put_object(self._item_path(item_id), access)
                confirm_upload(file_uuid, md5, token)
                completed = record.model_copy(
                    update={"status": "archived", "file_uuid": file_uuid, "updated_at": utc_now()}
                )
                self.store.update_archive(item_id, completed)
                return completed
            except HTTPError as error:
                if error.code == 401:
                    if file_uuid:
                        try:
                            cancel_upload([file_uuid], mission_uuid, token)
                        except Exception:
                            pass
                    failed = record.model_copy(
                        update={
                            "status": "failed",
                            "error": "主站登录已过期，请重试",
                            "updated_at": utc_now(),
                        }
                    )
                    self.store.update_archive(item_id, failed)
                    raise
                if file_uuid:
                    try:
                        cancel_upload([file_uuid], mission_uuid, token)
                    except Exception:
                        pass
                failed = record.model_copy(
                    update={"status": "failed", "error": str(error)[:1000], "updated_at": utc_now()}
                )
                self.store.update_archive(item_id, failed)
                return failed
            except Exception as error:
                if file_uuid:
                    try:
                        cancel_upload([file_uuid], mission_uuid, token)
                    except Exception:
                        pass
                failed = record.model_copy(
                    update={"status": "failed", "error": str(error)[:1000], "updated_at": utc_now()}
                )
                self.store.update_archive(item_id, failed)
                return failed

    def _lock_for(self, item_id: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(item_id, threading.Lock())
