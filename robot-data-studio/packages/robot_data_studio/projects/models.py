from typing import Any, Literal

from pydantic import BaseModel, Field

from robot_data_studio.lerobot.models import DatasetMetadata
from robot_data_studio.quality import CleaningConfig, FilterConfig


class SidecarNote(BaseModel):
    source_path: str
    source_sha256: str
    scope: Literal["dataset", "episode"]
    episode_index: int | None = None
    format: str
    text: str
    frame: Any | None = None
    start_seconds: Any | None = None
    end_seconds: Any | None = None
    camera: Any | None = None
    extra_fields: dict[str, Any] = Field(default_factory=dict)


class SidecarIssue(BaseModel):
    source_path: str
    reason: str
    line: int | None = None


class SidecarNotesResponse(BaseModel):
    notes: list[SidecarNote] = Field(default_factory=list)
    issues: list[SidecarIssue] = Field(default_factory=list)


class Project(BaseModel):
    id: str
    dataset: DatasetMetadata
    filter_config: FilterConfig | None = None
    scene: str | None = None
    task_version: str | None = None
    generator_version: str | None = None


class EpisodeActionSourceView(BaseModel):
    episode_index: int
    episode_id: str
    origin: str
    provenance_ref: str | None = None
    provenance_sha256: str | None = None
    signal_derivations: dict[str, str]
    action_signals: list[str]
    action_source: Literal["recorded", "estimated", "absent", "unclassified"]


class ProvenanceView(BaseModel):
    project_id: str
    episodes: list[EpisodeActionSourceView]


class CreateProjectRequest(BaseModel):
    path: str
    format_hint: str | None = None
    scene: str | None = None
    task_version: str | None = None
    generator_version: str | None = None
    dataset_uuid: str | None = None
    task_uuid: str | None = None
    source_type: str | None = None
    source_ref: dict[str, object] | None = None
    artifact_project_id: str | None = None


class ExportOptions(BaseModel):
    output_dir: str | None = None
    confirm_non_real_export: bool = False
    actor_id: str | None = None


class ExportRequest(BaseModel):
    episode_indexes: list[int]
    format: str
    options: ExportOptions = Field(default_factory=ExportOptions)


class CleaningRunRequest(CleaningConfig):
    episode_indexes: list[int] | None = None


class ArchiveRequest(BaseModel):
    """归档请求。project_uuid 由前端带过来 —— RDS 的项目注册表是内存态, 重启后自己不知道。"""

    episode_indexes: list[int]
    mission_uuid: str | None = None
    project_uuid: str | None = None
    force: bool = False


class ArchiveMissionRequest(BaseModel):
    mission_uuid: str
