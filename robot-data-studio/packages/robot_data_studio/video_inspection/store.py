from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from pathlib import Path

from .models import ArchiveRecord, InspectionRun, VideoBatch, VideoBatchFileIssue, VideoInspectionState


class VideoInspectionStore:
    """Small filesystem repository for video batch and item aggregates."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    def save_batch(self, batch: VideoBatch) -> VideoBatch:
        with self._lock:
            self._write(self._batch_path(batch.id), batch.model_dump(mode="json"))
        return batch

    def add_item_to_batch(self, batch_id: str, item_id: str) -> VideoBatch:
        with self._lock:
            batch = self.get_batch(batch_id)
            if item_id not in batch.item_ids:
                batch.item_ids.append(item_id)
            return self.save_batch(batch)

    def add_file_issue(self, batch_id: str, issue: VideoBatchFileIssue) -> VideoBatch:
        with self._lock:
            batch = self.get_batch(batch_id)
            batch.file_issues.append(issue)
            return self.save_batch(batch)

    def get_batch(self, batch_id: str) -> VideoBatch:
        path = self._batch_path(batch_id)
        if not path.is_file():
            raise KeyError(f"Video batch {batch_id!r} not found")
        return VideoBatch.model_validate_json(path.read_text(encoding="utf-8"))

    def list_batches(self, *, offset: int = 0, limit: int = 100) -> list[VideoBatch]:
        directory = self.root / "batches"
        if not directory.is_dir():
            return []
        paths = sorted(directory.glob("*.json"), key=lambda path: path.stat().st_mtime, reverse=True)
        start = max(0, offset)
        stop = start + max(1, min(limit, 500))
        batches: list[VideoBatch] = []
        for path in paths[start:stop]:
            try:
                batches.append(VideoBatch.model_validate_json(path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
        return batches

    def save_state(self, state: VideoInspectionState) -> VideoInspectionState:
        with self._lock:
            self._write(self._item_path(state.item.id), state.model_dump(mode="json"))
        return state

    def get_state(self, item_id: str) -> VideoInspectionState:
        path = self._item_path(item_id)
        if not path.is_file():
            raise KeyError(f"Video item {item_id!r} not found")
        return VideoInspectionState.model_validate_json(path.read_text(encoding="utf-8"))

    def list_states(self, batch_id: str, *, offset: int = 0, limit: int = 100) -> list[VideoInspectionState]:
        batch = self.get_batch(batch_id)
        selected = batch.item_ids[max(0, offset):max(0, offset) + max(1, min(limit, 500))]
        return [self.get_state(item_id) for item_id in selected]

    def append_run(self, item_id: str, run: InspectionRun) -> VideoInspectionState:
        with self._lock:
            state = self.get_state(item_id)
            if run.item_id != item_id or run.content_sha256 != state.item.content_sha256:
                raise ValueError("Inspection run does not match the current video item")
            state.runs.append(run)
            state.item.run_ids.append(run.id)
            return self.save_state(state)

    def update_run(self, item_id: str, run: InspectionRun) -> VideoInspectionState:
        with self._lock:
            state = self.get_state(item_id)
            index = next((i for i, existing in enumerate(state.runs) if existing.id == run.id), None)
            if index is None:
                raise KeyError(f"Inspection run {run.id!r} not found")
            state.runs[index] = run
            return self.save_state(state)

    def append_archive(self, item_id: str, record: ArchiveRecord) -> VideoInspectionState:
        with self._lock:
            state = self.get_state(item_id)
            if record.item_id != item_id:
                raise ValueError("Archive record does not match the video item")
            state.archive_records.append(record)
            state.item.archive_record_id = record.id
            return self.save_state(state)

    def update_archive(self, item_id: str, record: ArchiveRecord) -> VideoInspectionState:
        with self._lock:
            state = self.get_state(item_id)
            index = next((i for i, existing in enumerate(state.archive_records) if existing.id == record.id), None)
            if index is None:
                raise KeyError(f"Archive record {record.id!r} not found")
            state.archive_records[index] = record
            state.item.archive_record_id = record.id
            return self.save_state(state)

    def _batch_path(self, batch_id: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{32}", batch_id):
            raise ValueError("Invalid video batch ID")
        return self.root / "batches" / f"{batch_id}.json"

    def _item_path(self, item_id: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{32}", item_id):
            raise ValueError("Invalid video item ID")
        return self.root / "items" / f"{item_id}.json"

    @staticmethod
    def _write(path: Path, payload: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(payload, stream, ensure_ascii=False, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
