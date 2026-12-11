from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


RunStatus = Literal["queued", "running", "completed", "failed"]
QualityOutcome = Literal["passed", "review", "excluded"]
ArchiveStatus = Literal["in_progress", "archived", "failed"]


class VideoBatch(BaseModel):
    """A folder upload grouping; item workflow state remains owned by each item."""

    id: str
    display_name: str
    uploaded_by: str = "anonymous"
    uploader_uuid: str | None = None
    item_ids: list[str] = Field(default_factory=list)
    file_issues: list["VideoBatchFileIssue"] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)


class VideoBatchFileIssue(BaseModel):
    relative_path: str
    status: Literal["skipped", "failed"]
    message: str
    created_at: datetime = Field(default_factory=utc_now)


class VideoQualityFinding(BaseModel):
    model_config = ConfigDict(frozen=True)

    code: str
    severity: Literal["info", "warn", "error", "critical"]
    message: str
    start_seconds: float | None = None
    end_seconds: float | None = None
    frame: int | None = None


class VideoArchiveRequest(BaseModel):
    item_ids: list[str] = Field(min_length=1, max_length=100)


class InspectionRun(BaseModel):
    """An immutable inspection attempt for a specific content version."""

    model_config = ConfigDict(frozen=True)

    id: str
    item_id: str
    content_sha256: str
    status: RunStatus = "queued"
    outcome: QualityOutcome | None = None
    findings: tuple[VideoQualityFinding, ...] = ()
    score: float | None = Field(default=None, ge=0, le=1)
    config_version: str = "visual-quality-v1"
    error: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    completed_at: datetime | None = None


class ArchiveRecord(BaseModel):
    """One explicit archive attempt for an item and selected main-site task."""

    id: str
    item_id: str
    inspection_run_id: str
    content_sha256: str
    project_uuid: str
    mission_uuid: str
    status: ArchiveStatus = "in_progress"
    idempotency_key: str
    file_uuid: str | None = None
    error: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class VideoItem(BaseModel):
    """One immutable uploaded video content version; never a robot Episode."""

    id: str
    batch_id: str | None = None
    display_name: str
    relative_path: str
    storage_path: str
    size_bytes: int = Field(ge=0)
    content_sha256: str
    archive_project_uuid: str | None = None
    archive_mission_uuid: str | None = None
    duration_seconds: float | None = Field(default=None, ge=0)
    width: int | None = Field(default=None, ge=1)
    height: int | None = Field(default=None, ge=1)
    frame_rate: float | None = Field(default=None, gt=0)
    run_ids: list[str] = Field(default_factory=list)
    archive_record_id: str | None = None
    created_at: datetime = Field(default_factory=utc_now)


class VideoInspectionState(BaseModel):
    """Persisted aggregate root for one independently inspectable video item."""

    item: VideoItem
    runs: list[InspectionRun] = Field(default_factory=list)
    archive_records: list[ArchiveRecord] = Field(default_factory=list)

    @property
    def latest_run(self) -> InspectionRun | None:
        return self.runs[-1] if self.runs else None

    @property
    def can_archive(self) -> bool:
        run = self.latest_run
        return bool(
            run
            and run.status == "completed"
            and run.outcome == "passed"
            and run.content_sha256 == self.item.content_sha256
        )


class VideoItemView(BaseModel):
    id: str
    batch_id: str | None
    display_name: str
    relative_path: str
    size_bytes: int
    content_sha256: str
    archive_project_uuid: str | None = None
    archive_mission_uuid: str | None = None
    duration_seconds: float | None = None
    width: int | None = None
    height: int | None = None
    frame_rate: float | None = None
    latest_run: InspectionRun | None = None
    can_archive: bool
    archive_records: list[ArchiveRecord] = Field(default_factory=list)

    @classmethod
    def from_state(cls, state: VideoInspectionState) -> "VideoItemView":
        return cls(
            id=state.item.id,
            batch_id=state.item.batch_id,
            display_name=state.item.display_name,
            relative_path=state.item.relative_path,
            size_bytes=state.item.size_bytes,
            content_sha256=state.item.content_sha256,
            archive_project_uuid=state.item.archive_project_uuid,
            archive_mission_uuid=state.item.archive_mission_uuid,
            duration_seconds=state.item.duration_seconds,
            width=state.item.width,
            height=state.item.height,
            frame_rate=state.item.frame_rate,
            latest_run=state.latest_run,
            can_archive=state.can_archive,
            archive_records=state.archive_records,
        )
