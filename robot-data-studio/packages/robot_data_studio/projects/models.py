from pydantic import BaseModel, Field

from robot_data_studio.lerobot.models import DatasetMetadata
from robot_data_studio.quality import CleaningConfig, FilterConfig


class Project(BaseModel):
    id: str
    dataset: DatasetMetadata
    filter_config: FilterConfig | None = None
    scene: str | None = None
    task_version: str | None = None
    generator_version: str | None = None


class CreateProjectRequest(BaseModel):
    path: str
    format_hint: str | None = None
    scene: str | None = None
    task_version: str | None = None
    generator_version: str | None = None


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
    mission_uuid: str
    project_uuid: str | None = None
    force: bool = False


class ArchiveMissionRequest(BaseModel):
    mission_uuid: str
