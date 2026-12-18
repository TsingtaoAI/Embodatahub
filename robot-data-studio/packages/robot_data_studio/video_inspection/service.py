from __future__ import annotations

import threading
from pathlib import Path
from uuid import uuid4

from robot_data_studio.formats.video_probe import probe_video
from robot_data_studio.quality.filter_models import FilterVisualQualityConfig
from robot_data_studio.quality.visual_quality import analyze_sampled_frames, sample_video_frames

from .models import (
    InspectionRun,
    VideoBatch,
    VideoBatchFileIssue,
    VideoInspectionState,
    VideoItem,
    VideoQualityFinding,
    utc_now,
)
from .store import VideoInspectionStore


class VideoInspectionService:
    """Owns video upload metadata and inspection state, independent of dataset projects."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.media_root = self.root / "media"
        self.media_root.mkdir(parents=True, exist_ok=True)
        self.store = VideoInspectionStore(self.root / "state")
        self._inspection_slots = threading.BoundedSemaphore(2)

    def create_batch(
        self,
        display_name: str,
        *,
        uploaded_by: str = "anonymous",
        uploader_uuid: str | None = None,
    ) -> VideoBatch:
        batch = VideoBatch(
            id=uuid4().hex,
            display_name=display_name,
            uploaded_by=uploaded_by,
            uploader_uuid=uploader_uuid,
        )
        return self.store.save_batch(batch)

    def list_batches(self, *, offset: int = 0, limit: int = 100):
        return self.store.list_batches(offset=offset, limit=limit)

    def recover_pending_inspections(self) -> list[tuple[str, str]]:
        pending: list[tuple[str, str]] = []
        batch_offset = 0
        while True:
            batches = self.store.list_batches(offset=batch_offset, limit=500)
            if not batches:
                break
            for batch in batches:
                item_offset = 0
                while item_offset < len(batch.item_ids):
                    states = self.store.list_states(batch.id, offset=item_offset, limit=500)
                    if not states:
                        break
                    for state in states:
                        run = state.latest_run
                        if not run or run.status not in {"queued", "running"}:
                            continue
                        if run.status == "running":
                            run = run.model_copy(update={"status": "queued"})
                            self.store.update_run(state.item.id, run)
                        pending.append((state.item.id, run.id))
                    item_offset += len(states)
            batch_offset += len(batches)
        return pending

    def new_item_path(self, filename: str) -> tuple[str, Path]:
        item_id = uuid4().hex
        suffix = Path(filename).suffix.lower()
        folder = self.media_root / item_id[:2]
        folder.mkdir(parents=True, exist_ok=True)
        return item_id, folder / f"{item_id}{suffix}"

    def register_item(
        self,
        *,
        batch_id: str,
        item_id: str,
        display_name: str,
        relative_path: str,
        storage_path: Path,
        size_bytes: int,
        content_sha256: str,
        archive_project_uuid: str | None = None,
        archive_mission_uuid: str | None = None,
    ) -> VideoInspectionState:
        self.store.get_batch(batch_id)
        item = VideoItem(
            id=item_id,
            batch_id=batch_id,
            display_name=display_name,
            relative_path=relative_path,
            storage_path=str(storage_path.resolve()),
            size_bytes=size_bytes,
            content_sha256=content_sha256,
            archive_project_uuid=archive_project_uuid,
            archive_mission_uuid=archive_mission_uuid,
        )
        state = self.store.save_state(VideoInspectionState(item=item))
        self.store.add_item_to_batch(batch_id, item_id)
        return state

    @staticmethod
    def _probe_video(path: Path) -> tuple[float | None, int | None, int | None, float | None]:
        probe = probe_video(path)
        return (
            probe.duration_seconds,
            probe.width,
            probe.height,
            probe.fps,
        )

    def record_file_issue(
        self, batch_id: str, relative_path: str, status: str, message: str
    ) -> VideoBatch:
        issue = VideoBatchFileIssue(
            relative_path=relative_path,
            status=status,  # type: ignore[arg-type]
            message=message,
        )
        return self.store.add_file_issue(batch_id, issue)

    def batch(self, batch_id: str, *, offset: int = 0, limit: int = 100):
        return self.store.get_batch(batch_id), self.store.list_states(
            batch_id, offset=offset, limit=limit
        )

    def item(self, item_id: str) -> VideoInspectionState:
        return self.store.get_state(item_id)

    def item_path(self, item_id: str) -> Path:
        path = Path(self.item(item_id).item.storage_path).resolve()
        if not path.is_relative_to(self.media_root):
            raise ValueError("Video item path is outside video storage")
        return path

    def queue_inspection(self, item_id: str) -> InspectionRun:
        state = self.store.get_state(item_id)
        latest = state.latest_run
        if latest and latest.status in {"queued", "running"}:
            return latest
        run = InspectionRun(
            id=uuid4().hex,
            item_id=item_id,
            content_sha256=state.item.content_sha256,
            status="queued",
        )
        self.store.append_run(item_id, run)
        return run

    def inspect(self, item_id: str, run_id: str | None = None) -> VideoInspectionState:
        with self._inspection_slots:
            return self._inspect_queued_run(item_id, run_id)

    def _inspect_queued_run(self, item_id: str, run_id: str | None) -> VideoInspectionState:
        state = self.store.get_state(item_id)
        run = next((candidate for candidate in state.runs if candidate.id == run_id), None) if run_id else None
        if run is None:
            run = self.queue_inspection(item_id)
            state = self.store.get_state(item_id)
        if run.status != "queued":
            return state
        run = run.model_copy(update={"status": "running"})
        state = self.store.update_run(item_id, run)
        config = FilterVisualQualityConfig()
        try:
            duration, width, height, frame_rate = self._probe_video(self.item_path(item_id))
            state.item.duration_seconds = duration
            state.item.width = width
            state.item.height = height
            state.item.frame_rate = frame_rate
            self.store.save_state(state)
            frames = sample_video_frames(self.item_path(item_id), config)
            if not frames:
                raise ValueError("视频无法解码或没有可采样的视频帧")
            result = analyze_sampled_frames(
                frames,
                config,
                # Video-only input has no robot state/action signal; frame sequence itself is
                # the available source for freeze detection.
                has_motion=True,
                camera="video",
                timestamps=[index / config.sample_fps for index in range(len(frames))],
            )
        except Exception as error:  # noqa: BLE001
            failed = run.model_copy(
                update={
                    "status": "failed",
                    "error": str(error) or "视频质检失败",
                    "completed_at": utc_now(),
                }
            )
            return self.store.update_run(item_id, failed)
        score = result.score
        outcome = "passed" if score >= 0.8 else "review" if score >= 0.6 else "excluded"
        severity_by_issue = {
            "bad_frame": "critical",
            "freeze": "error",
            "blur": "warn",
            "dark": "warn",
            "bright": "warn",
            "low_contrast": "warn",
        }
        findings = [
            VideoQualityFinding(
                code=row.issue,
                severity=severity_by_issue.get(row.issue, "info"),
                message=f"{row.issue}: value={row.value}, threshold={row.threshold}",
                start_seconds=row.timestamp,
                end_seconds=row.end_timestamp,
                frame=row.frame,
            )
            for row in result.rows
        ]
        completed = run.model_copy(
            update={
                "status": "completed",
                "outcome": outcome,
                "findings": tuple(findings),
                "score": score,
                "completed_at": utc_now(),
            }
        )
        return self.store.update_run(item_id, completed)
