"""ROS 2 rosbag2 SQLite (`.db3`) 只读适配。

对齐 MCAP 的帧语义: 把 state/action 话题重采样到统一 fps 网格, 不解码图像话题,
`video_keys` 留空。rosbag2 会把一个录包切成多个 `.db3` 分段, 因此带
`metadata.yaml` 的 bag 目录整体作为一集; 其它目录中每个 `.db3` 各算一集。
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

import yaml
from pydantic import BaseModel, Field

from robot_data_studio.formats.mapped_hdf5 import _natural_key
from robot_data_studio.formats.ros_topic import (
    ACTION_TOPIC_HINTS,
    DEFAULT_MAX_FRAMES,
    IMAGE_SCHEMAS,
    OBSERVATION_ONLY_SCHEMAS,
    ROSBAG2_VECTOR_EXTRACTORS,
    STATE_TOPIC_HINTS,
    VECTOR_LAYOUTS,
    EpisodeTimeline,
    build_episode_timeline,
    episode_bounds,
    hold,
    short_schema_name,
)
from robot_data_studio.lerobot.models import DatasetMetadata, EpisodeFrame, EpisodeSummary

try:
    from mcap.records import Schema
    from mcap.well_known import MessageEncoding, SchemaEncoding
    from mcap_ros2.decoder import DecoderFactory

    ROSBAG2_AVAILABLE = True
except ImportError:  # mcap 依赖未装时仍允许导入格式包, 由 probe/open 如实降级
    ROSBAG2_AVAILABLE = False

SQLITE_MAGIC = b"SQLite format 3\x00"
FIELDMAP_FILENAME = "rosbag2_fieldmap.json"
DEFAULT_EPISODE_GLOB = "**/*.db3"
COMPRESSED_STORAGE_SUFFIXES = (".db3.zst", ".db3.zstd", ".db3.lz4")
CDR_SERIALIZATION_FORMATS = frozenset({"cdr", "cdr_le", "cdr_be"})

_REQUIRED_COLUMNS: dict[str, tuple[str, ...]] = {
    "topics": ("id", "name", "type"),
    "messages": ("topic_id", "timestamp", "data"),
}

_HEADER_DEFINITION = """
================================================================================
MSG: std_msgs/Header
builtin_interfaces/Time stamp
string frame_id

================================================================================
MSG: builtin_interfaces/Time
int32 sec
uint32 nanosec
"""

_JOINT_TRAJECTORY_POINT_DEFINITION = """
================================================================================
MSG: trajectory_msgs/JointTrajectoryPoint
float64[] positions
float64[] velocities
float64[] accelerations
float64[] effort
builtin_interfaces/Duration time_from_start

================================================================================
MSG: builtin_interfaces/Duration
int32 sec
uint32 nanosec
"""

_MULTI_ARRAY_DEFINITION = """
================================================================================
MSG: std_msgs/MultiArrayLayout
std_msgs/MultiArrayDimension[] dim
uint32 data_offset

================================================================================
MSG: std_msgs/MultiArrayDimension
string label
uint32 size
uint32 stride
"""

_GEOMETRY_DEFINITION = """
================================================================================
MSG: geometry_msgs/Quaternion
float64 x
float64 y
float64 z
float64 w

================================================================================
MSG: geometry_msgs/Vector3
float64 x
float64 y
float64 z

================================================================================
MSG: geometry_msgs/Point
float64 x
float64 y
float64 z
"""

_IMU_DEFINITION = f"""std_msgs/Header header
geometry_msgs/Quaternion orientation
float64[9] orientation_covariance
geometry_msgs/Vector3 angular_velocity
float64[9] angular_velocity_covariance
geometry_msgs/Vector3 linear_acceleration
float64[9] linear_acceleration_covariance
{_HEADER_DEFINITION}{_GEOMETRY_DEFINITION}"""

_ODOMETRY_DEFINITION = f"""std_msgs/Header header
string child_frame_id
geometry_msgs/PoseWithCovariance pose
geometry_msgs/TwistWithCovariance twist
{_HEADER_DEFINITION}{_GEOMETRY_DEFINITION}
================================================================================
MSG: geometry_msgs/PoseWithCovariance
geometry_msgs/Pose pose
float64[36] covariance

================================================================================
MSG: geometry_msgs/Pose
geometry_msgs/Point position
geometry_msgs/Quaternion orientation

================================================================================
MSG: geometry_msgs/TwistWithCovariance
geometry_msgs/Twist twist
float64[36] covariance

================================================================================
MSG: geometry_msgs/Twist
geometry_msgs/Vector3 linear
geometry_msgs/Vector3 angular
"""

STANDARD_ROS2_DEFINITIONS: dict[str, str] = {
    "sensor_msgs/msg/JointState": f"""std_msgs/Header header
string[] name
float64[] position
float64[] velocity
float64[] effort
{_HEADER_DEFINITION}""",
    "sensor_msgs/JointState": f"""std_msgs/Header header
string[] name
float64[] position
float64[] velocity
float64[] effort
{_HEADER_DEFINITION}""",
    "trajectory_msgs/msg/JointTrajectory": f"""std_msgs/Header header
string[] joint_names
trajectory_msgs/JointTrajectoryPoint[] points
{_HEADER_DEFINITION}{_JOINT_TRAJECTORY_POINT_DEFINITION}""",
    "trajectory_msgs/JointTrajectory": f"""std_msgs/Header header
string[] joint_names
trajectory_msgs/JointTrajectoryPoint[] points
{_HEADER_DEFINITION}{_JOINT_TRAJECTORY_POINT_DEFINITION}""",
    "geometry_msgs/msg/Twist": """geometry_msgs/Vector3 linear
geometry_msgs/Vector3 angular

================================================================================
MSG: geometry_msgs/Vector3
float64 x
float64 y
float64 z
""",
    "geometry_msgs/Twist": """geometry_msgs/Vector3 linear
geometry_msgs/Vector3 angular

================================================================================
MSG: geometry_msgs/Vector3
float64 x
float64 y
float64 z
""",
    "std_msgs/msg/Float64MultiArray": f"""std_msgs/MultiArrayLayout layout
float64[] data
{_MULTI_ARRAY_DEFINITION}""",
    "std_msgs/Float64MultiArray": f"""std_msgs/MultiArrayLayout layout
float64[] data
{_MULTI_ARRAY_DEFINITION}""",
    "std_msgs/msg/Float32MultiArray": f"""std_msgs/MultiArrayLayout layout
float32[] data
{_MULTI_ARRAY_DEFINITION}""",
    "std_msgs/Float32MultiArray": f"""std_msgs/MultiArrayLayout layout
float32[] data
{_MULTI_ARRAY_DEFINITION}""",
    "sensor_msgs/msg/Imu": _IMU_DEFINITION,
    "sensor_msgs/Imu": _IMU_DEFINITION,
    "nav_msgs/msg/Odometry": _ODOMETRY_DEFINITION,
    "nav_msgs/Odometry": _ODOMETRY_DEFINITION,
}


class NotRosbag2Profile(ValueError):
    pass


def rosbag2_fieldmap_path(root: str | Path) -> Path:
    """目录数据集 -> <root>/rosbag2_fieldmap.json;单文件数据集 -> <root>.rosbag2_fieldmap.json。"""
    path = Path(root).expanduser()
    if path.is_dir():
        return path / FIELDMAP_FILENAME
    return path.with_name(f"{path.name}.{FIELDMAP_FILENAME}")


class Rosbag2FieldMapping(BaseModel):
    """rosbag2 的字段映射, 以 sidecar 存放, 绝不改动原始录包。

    ``signal_mode`` 决定数值话题的语义: ``infer`` 按 schema 推断(传感器观测不会
    被当成指令), ``state_action`` 强制旧式的 state/action 配对,
    ``observation_only`` 明确声明只有传感器观测、没有动作。
    """

    version: int = 1
    episode_glob: str = DEFAULT_EPISODE_GLOB
    state_topic: str | None = None
    action_topic: str | None = None
    signal_mode: Literal["infer", "state_action", "observation_only"] = "infer"
    fps: float | None = Field(default=None, gt=0)
    robot_type: str = "unknown"
    max_frames: int = Field(default=DEFAULT_MAX_FRAMES, gt=0)


def load_rosbag2_field_mapping(root: str | Path) -> Rosbag2FieldMapping | None:
    path = rosbag2_fieldmap_path(root)
    if not path.is_file():
        return None
    try:
        return Rosbag2FieldMapping.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def save_rosbag2_field_mapping(root: str | Path, mapping: Rosbag2FieldMapping) -> Path:
    path = rosbag2_fieldmap_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(mapping.model_dump_json(indent=2), encoding="utf-8")
    return path


@dataclass
class _EpisodeUnit:
    segments: tuple[Path, ...]
    metadata: dict[str, Any] | None = None
    bag_dir: Path | None = None


@dataclass
class _Topic:
    name: str
    type: str
    serialization_format: str | None
    message_count: int
    first_ns: int | None = None
    last_ns: int | None = None


@dataclass
class _UnitInfo:
    topics: dict[str, _Topic]
    message_counts: dict[str, int]
    total_messages: int
    start_ns: int
    end_ns: int
    metadata: dict[str, Any] | None


@dataclass
class _DbLayout:
    columns: dict[str, set[str]]

    @property
    def has_message_definitions(self) -> bool:
        return bool(self.columns.get("message_definitions"))

    @property
    def has_schemas(self) -> bool:
        return bool(self.columns.get("schemas"))


class _DecoderCache:
    """按 (schema 名, 定义文本) 缓存 CDR 解码器。

    mcap_ros2 的 DecoderFactory 只按 schema.id 缓存, 重复用同一个 id 会串包。
    """

    def __init__(self) -> None:
        self._factory = DecoderFactory()
        self._decoders: dict[tuple[str, str], Callable[[bytes], Any]] = {}
        self._next_schema_id = 1

    def decoder(self, schema_name: str, definition: str) -> Callable[[bytes], Any]:
        key = (schema_name, definition)
        cached = self._decoders.get(key)
        if cached is not None:
            return cached
        schema = Schema(
            id=self._next_schema_id,
            name=schema_name,
            encoding=SchemaEncoding.ROS2,
            data=definition.encode("utf-8"),
        )
        self._next_schema_id += 1
        decoder = self._factory.decoder_for(MessageEncoding.CDR, schema)
        if decoder is None:
            raise NotRosbag2Profile(f"Unsupported message schema {schema_name!r}")
        self._decoders[key] = decoder
        return decoder


def _is_compressed_storage_file(path: Path) -> bool:
    name = path.name.lower()
    return any(name.endswith(suffix) for suffix in COMPRESSED_STORAGE_SUFFIXES)


def _has_sqlite_magic(path: Path) -> bool:
    try:
        with path.open("rb") as stream:
            return stream.read(len(SQLITE_MAGIC)) == SQLITE_MAGIC
    except OSError:
        return False


@contextmanager
def _open_connection(path: Path) -> Iterator[sqlite3.Connection]:
    uri = f"file:{quote(str(path.resolve()), safe='/')}?mode=ro"
    try:
        connection = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as error:
        raise NotRosbag2Profile(f"Cannot open SQLite file {path}: {error}") from error
    try:
        connection.execute("PRAGMA query_only = ON")
        yield connection
    except sqlite3.Error as error:
        raise NotRosbag2Profile(f"Failed reading SQLite file {path}: {error}") from error
    finally:
        connection.close()


def _table_columns(connection: sqlite3.Connection, table: str) -> set[str]:
    rows = connection.execute(f'PRAGMA table_info("{table}")').fetchall()
    return {str(row[1]) for row in rows}


def _load_layout(connection: sqlite3.Connection, path: Path) -> _DbLayout:
    columns = {
        table: _table_columns(connection, table)
        for table in ("topics", "messages", "message_definitions", "schemas")
    }
    for table, required in _REQUIRED_COLUMNS.items():
        present = columns[table]
        if not present:
            raise NotRosbag2Profile(
                f"Not a rosbag2 SQLite database (missing table {table!r}): {path}"
            )
        missing = set(required) - present
        if missing:
            raise NotRosbag2Profile(
                f"Not a rosbag2 SQLite database (table {table!r} missing columns "
                f"{sorted(missing)}): {path}"
            )
    return _DbLayout(columns=columns)


def _check_message_compression(
    connection: sqlite3.Connection, path: Path, layout: _DbLayout
) -> None:
    message_columns = layout.columns["messages"]
    for column in ("compression", "compression_format"):
        if column not in message_columns:
            continue
        row = connection.execute(
            f"SELECT {column} FROM messages "
            f"WHERE {column} IS NOT NULL "
            f"AND LOWER(TRIM(CAST({column} AS TEXT))) NOT IN ('', 'none') "
            "LIMIT 1"
        ).fetchone()
        if row is not None:
            raise NotRosbag2Profile(
                f"Unsupported rosbag2 message compression {column}={row[0]!r} in {path}"
            )


def _inspect_layout(path: Path, *, check_compression: bool) -> _DbLayout:
    with _open_connection(path) as connection:
        layout = _load_layout(connection, path)
        if check_compression:
            _check_message_compression(connection, path, layout)
    return layout


def _is_rosbag2_db3(path: Path) -> bool:
    if not path.is_file() or path.suffix.lower() != ".db3" or not _has_sqlite_magic(path):
        return False
    try:
        _inspect_layout(path, check_compression=False)
    except (OSError, ValueError, sqlite3.Error):
        return False
    return True


def _metadata_looks_sqlite(metadata_path: Path) -> bool:
    try:
        document = yaml.safe_load(metadata_path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return False
    if not isinstance(document, dict):
        return False
    info = document.get("rosbag2_bagfile_information")
    return isinstance(info, dict) and info.get("storage_identifier") == "sqlite3"


def _dir_has_storage(directory: Path) -> bool:
    try:
        entries = list(directory.iterdir())
    except OSError:
        return False
    return any(
        entry.is_file()
        and (entry.suffix.lower() == ".db3" or _is_compressed_storage_file(entry))
        for entry in entries
    )


def _normalize_compression(value: object) -> str:
    if value is None:
        return ""
    normalized = str(value).strip()
    if normalized.lower() in {"", "none"}:
        return ""
    return normalized


def _optional_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return int(value)


def _nested_int(info: dict[str, Any], parent: str, child: str) -> int | None:
    nested = info.get(parent)
    if not isinstance(nested, dict):
        return None
    return _optional_int(nested.get(child))


def _decode_text(value: object, context: str) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, (bytes, bytearray, memoryview)):
        try:
            return bytes(value).decode("utf-8")
        except UnicodeDecodeError as error:
            raise NotRosbag2Profile(f"Malformed {context}: {error}") from error
    raise NotRosbag2Profile(f"Malformed {context}: expected text or bytes")


def _resolve_segments(
    bag_dir: Path, raw_info: dict[str, Any], metadata_path: Path
) -> tuple[Path, ...]:
    relative_paths = raw_info.get("relative_file_paths")
    if relative_paths is not None and not isinstance(relative_paths, list):
        raise NotRosbag2Profile(f"Malformed relative_file_paths in {metadata_path}")
    if isinstance(relative_paths, list) and relative_paths:
        root_resolved = bag_dir.resolve()
        segments: list[Path] = []
        seen: set[Path] = set()
        for entry in relative_paths:
            if not isinstance(entry, str) or not entry.strip():
                raise NotRosbag2Profile(
                    f"Malformed relative_file_paths entry {entry!r} in {metadata_path}"
                )
            candidate = (bag_dir / entry).resolve()
            if not candidate.is_relative_to(root_resolved):
                raise NotRosbag2Profile(
                    f"rosbag2 segment escapes bag directory: {entry!r} in {metadata_path}"
                )
            if _is_compressed_storage_file(candidate):
                raise NotRosbag2Profile(
                    f"Compressed rosbag2 storage is not supported: {candidate}"
                )
            if candidate.suffix.lower() != ".db3":
                raise NotRosbag2Profile(
                    f"Unsupported rosbag2 segment {candidate} declared in {metadata_path}"
                )
            if not candidate.is_file():
                raise NotRosbag2Profile(
                    f"Missing rosbag2 segment {candidate} declared in {metadata_path}"
                )
            if candidate not in seen:
                seen.add(candidate)
                segments.append(candidate)
        listed = set(segments)
        for extra in sorted(bag_dir.iterdir(), key=lambda item: _natural_key(item.name)):
            if (
                extra.is_file()
                and extra.suffix.lower() == ".db3"
                and extra.resolve() not in listed
            ):
                raise NotRosbag2Profile(
                    f"Unlisted .db3 segment {extra} found next to rosbag2 metadata "
                    f"{metadata_path}"
                )
        return tuple(segments)
    entries = sorted(bag_dir.iterdir(), key=lambda item: _natural_key(item.name))
    compressed = [
        entry for entry in entries if entry.is_file() and _is_compressed_storage_file(entry)
    ]
    if compressed:
        raise NotRosbag2Profile(f"Compressed rosbag2 storage is not supported: {compressed[0]}")
    loose = [
        entry for entry in entries if entry.is_file() and entry.suffix.lower() == ".db3"
    ]
    if not loose:
        raise NotRosbag2Profile(f"No .db3 segments found in rosbag2 bag directory {bag_dir}")
    return tuple(loose)


def _parse_declared_topics(
    raw_info: dict[str, Any], metadata_path: Path
) -> list[dict[str, Any]]:
    raw_topics = raw_info.get("topics_with_message_count")
    if raw_topics is None:
        return []
    if not isinstance(raw_topics, list):
        raise NotRosbag2Profile(f"Malformed topics_with_message_count in {metadata_path}")
    parsed: list[dict[str, Any]] = []
    for entry in raw_topics:
        if not isinstance(entry, dict):
            raise NotRosbag2Profile(f"Malformed topic entry in {metadata_path}")
        topic_metadata = entry.get("topic_metadata")
        if not isinstance(topic_metadata, dict):
            raise NotRosbag2Profile(f"Malformed topic_metadata in {metadata_path}")
        name = topic_metadata.get("name")
        type_name = topic_metadata.get("type")
        if not isinstance(name, str) or not name or not isinstance(type_name, str) or not type_name:
            raise NotRosbag2Profile(
                f"Malformed topic_metadata name/type in {metadata_path}"
            )
        serialization = topic_metadata.get("serialization_format")
        parsed.append(
            {
                "name": name,
                "type": type_name,
                "serialization_format": serialization if isinstance(serialization, str) else None,
                "declared_message_count": _optional_int(entry.get("message_count")),
            }
        )
    return parsed


def _parse_metadata_file(bag_dir: Path) -> tuple[dict[str, Any], tuple[Path, ...]]:
    metadata_path = bag_dir / "metadata.yaml"
    try:
        document = yaml.safe_load(metadata_path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        raise NotRosbag2Profile(f"Malformed rosbag2 metadata at {metadata_path}: {error}") from error
    if not isinstance(document, dict):
        raise NotRosbag2Profile(
            f"Malformed rosbag2 metadata at {metadata_path}: expected a mapping"
        )
    raw_info = document.get("rosbag2_bagfile_information")
    if not isinstance(raw_info, dict):
        raise NotRosbag2Profile(f"Missing rosbag2_bagfile_information in {metadata_path}")
    storage_identifier = raw_info.get("storage_identifier")
    if storage_identifier != "sqlite3":
        raise NotRosbag2Profile(
            f"Unsupported rosbag2 storage_identifier {storage_identifier!r} in "
            f"{metadata_path}; expected 'sqlite3'"
        )
    compression_format = _normalize_compression(raw_info.get("compression_format"))
    compression_mode = _normalize_compression(raw_info.get("compression_mode"))
    if compression_format:
        raise NotRosbag2Profile(
            f"Unsupported rosbag2 compression compression_format="
            f"{raw_info.get('compression_format')!r} in {metadata_path}"
        )
    if compression_mode:
        raise NotRosbag2Profile(
            f"Unsupported rosbag2 compression compression_mode="
            f"{raw_info.get('compression_mode')!r} in {metadata_path}"
        )
    segments = _resolve_segments(bag_dir, raw_info, metadata_path)
    metadata = {
        "version": raw_info.get("version"),
        "storage_identifier": storage_identifier,
        "declared_message_count": _optional_int(raw_info.get("message_count")),
        "declared_starting_time_ns": _nested_int(
            raw_info, "starting_time", "nanoseconds_since_epoch"
        ),
        "declared_duration_ns": _nested_int(raw_info, "duration", "nanoseconds"),
        "compression_format": compression_format or None,
        "compression_mode": compression_mode or None,
        "topics": _parse_declared_topics(raw_info, metadata_path),
    }
    return metadata, segments


def _bag_directories(root: Path) -> list[Path]:
    metadata_files = sorted(
        root.glob("**/metadata.yaml"),
        key=lambda item: _natural_key(str(item.relative_to(root))),
    )
    directories: list[Path] = []
    consumed: list[Path] = []
    for metadata_file in metadata_files:
        bag_dir = metadata_file.parent
        if bag_dir == root:
            continue
        resolved = bag_dir.resolve()
        if any(resolved.is_relative_to(consumed_dir) for consumed_dir in consumed):
            continue
        if not (_metadata_looks_sqlite(metadata_file) or _dir_has_storage(bag_dir)):
            continue
        directories.append(bag_dir)
        consumed.append(resolved)
    return directories


def _glob_db3_files(root: Path, mapping: Rosbag2FieldMapping | None) -> list[Path]:
    pattern = (mapping.episode_glob if mapping else None) or DEFAULT_EPISODE_GLOB
    root_resolved = root.resolve()
    seen: dict[Path, None] = {}
    for part in pattern.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            for match in root.glob(part):
                if not match.is_file() or match.suffix.lower() != ".db3":
                    continue
                resolved = match.resolve()
                if not resolved.is_relative_to(root_resolved):
                    continue
                seen[resolved] = None
        except (OSError, ValueError):
            continue
    return sorted(
        seen, key=lambda path: _natural_key(str(path.relative_to(root_resolved)))
    )


class Rosbag2DatasetAdapter:
    format_id = "rosbag2_sqlite"

    def __init__(self, root: str | Path, mapping: Rosbag2FieldMapping | None = None) -> None:
        if not ROSBAG2_AVAILABLE:
            raise NotRosbag2Profile("mcap / mcap-ros2-support is not installed")
        self.root = Path(root).expanduser().resolve()
        self.mapping = mapping if mapping is not None else load_rosbag2_field_mapping(self.root)
        self._layout_cache: dict[Path, _DbLayout] = {}
        self._unit_info_cache: dict[tuple[Path, ...], _UnitInfo] = {}
        self._timeline_cache: dict[tuple[Path, ...], EpisodeTimeline] = {}
        self._definition_cache: dict[tuple[tuple[Path, ...], str], str] = {}
        self._decoder_cache = _DecoderCache()
        self._units = self._discover_episode_units()
        first_info = self._unit_info(self._units[0])
        self._resolve_topics(self._units[0], first_info)

    @classmethod
    def probe(cls, root: str | Path) -> bool:
        if not ROSBAG2_AVAILABLE:
            return False
        path = Path(root).expanduser().resolve()
        if path.is_file():
            return _is_rosbag2_db3(path)
        if not path.is_dir():
            return False
        metadata_file = path / "metadata.yaml"
        if metadata_file.is_file() and _dir_has_storage(path):
            return True
        try:
            bag_directories = _bag_directories(path)
        except OSError:
            bag_directories = []
        if bag_directories:
            return True
        try:
            files = _glob_db3_files(path, load_rosbag2_field_mapping(path))
        except (OSError, ValueError):
            files = []
        return any(_is_rosbag2_db3(item) for item in files)

    @property
    def _max_frames(self) -> int:
        return self.mapping.max_frames if self.mapping else DEFAULT_MAX_FRAMES

    def _discover_episode_units(self) -> list[_EpisodeUnit]:
        root = self.root
        if root.is_file():
            if _is_compressed_storage_file(root):
                raise NotRosbag2Profile(f"Compressed rosbag2 storage is not supported: {root}")
            if root.suffix.lower() != ".db3":
                raise NotRosbag2Profile(f"Unsupported rosbag2 file: {root}")
            return [_EpisodeUnit(segments=(root,))]
        if not root.is_dir():
            raise NotRosbag2Profile(f"Path does not exist: {root}")
        metadata_file = root / "metadata.yaml"
        if metadata_file.is_file() and (
            _metadata_looks_sqlite(metadata_file) or _dir_has_storage(root)
        ):
            metadata, segments = _parse_metadata_file(root)
            return [_EpisodeUnit(segments=segments, metadata=metadata, bag_dir=root)]

        units_with_key: list[tuple[str, _EpisodeUnit]] = []
        consumed_dirs: list[Path] = []
        for bag_dir in _bag_directories(root):
            metadata, segments = _parse_metadata_file(bag_dir)
            consumed_dirs.append(bag_dir.resolve())
            units_with_key.append(
                (
                    str(bag_dir.relative_to(root)),
                    _EpisodeUnit(segments=segments, metadata=metadata, bag_dir=bag_dir),
                )
            )
        for path in _glob_db3_files(root, self.mapping):
            if any(path.is_relative_to(consumed_dir) for consumed_dir in consumed_dirs):
                continue
            units_with_key.append(
                (
                    str(path.relative_to(root.resolve())),
                    _EpisodeUnit(segments=(path,)),
                )
            )
        if not units_with_key:
            compressed = next(
                (
                    item
                    for item in root.rglob("*")
                    if item.is_file() and _is_compressed_storage_file(item)
                ),
                None,
            )
            if compressed is not None:
                raise NotRosbag2Profile(
                    f"Compressed rosbag2 storage is not supported: {compressed}"
                )
            raise NotRosbag2Profile(f"No rosbag2 SQLite .db3 files found under {root}")
        units_with_key.sort(key=lambda item: _natural_key(item[0]))
        return [unit for _, unit in units_with_key]

    def _layout(self, path: Path) -> _DbLayout:
        cached = self._layout_cache.get(path)
        if cached is not None:
            return cached
        layout = _inspect_layout(path, check_compression=True)
        self._layout_cache[path] = layout
        return layout

    def _unit_info(self, unit: _EpisodeUnit) -> _UnitInfo:
        cached = self._unit_info_cache.get(unit.segments)
        if cached is not None:
            return cached
        topics_by_name: dict[str, _Topic] = {}
        start_candidates: list[int] = []
        end_candidates: list[int] = []
        total_messages = 0
        for segment in unit.segments:
            layout = self._layout(segment)
            with _open_connection(segment) as connection:
                has_serialization = "serialization_format" in layout.columns["topics"]
                serialization_select = (
                    "serialization_format" if has_serialization else "NULL AS serialization_format"
                )
                topic_rows = connection.execute(
                    f"SELECT id, name, type, {serialization_select} FROM topics ORDER BY id"
                ).fetchall()
                timing_rows = connection.execute(
                    "SELECT topic_id, COUNT(*), MIN(timestamp), MAX(timestamp) "
                    "FROM messages GROUP BY topic_id"
                ).fetchall()
            timings = {
                int(topic_id): (int(count), int(first), int(last))
                for topic_id, count, first, last in timing_rows
                if first is not None and last is not None
            }
            for count, first, last in timings.values():
                total_messages += count
                start_candidates.append(first)
                end_candidates.append(last)
            for row in topic_rows:
                topic_id = int(row[0])
                name = str(row[1])
                type_name = str(row[2])
                serialization_value = row[3]
                serialization = (
                    str(serialization_value) if serialization_value is not None else None
                )
                timing = timings.get(topic_id)
                count, first_ns, last_ns = timing if timing is not None else (0, None, None)
                existing = topics_by_name.get(name)
                if existing is None:
                    topics_by_name[name] = _Topic(
                        name=name,
                        type=type_name,
                        serialization_format=serialization,
                        message_count=count,
                        first_ns=first_ns,
                        last_ns=last_ns,
                    )
                    continue
                if existing.type != type_name:
                    raise NotRosbag2Profile(
                        f"Topic {name!r} has conflicting types {existing.type!r} and "
                        f"{type_name!r} across segments of {unit.segments[0]}"
                    )
                if existing.serialization_format is None and serialization is not None:
                    existing.serialization_format = serialization
                existing.message_count += count
                if first_ns is not None:
                    existing.first_ns = (
                        first_ns
                        if existing.first_ns is None
                        else min(existing.first_ns, first_ns)
                    )
                if last_ns is not None:
                    existing.last_ns = (
                        last_ns
                        if existing.last_ns is None
                        else max(existing.last_ns, last_ns)
                    )
        self._validate_declared_topics(unit, topics_by_name)
        info = _UnitInfo(
            topics=topics_by_name,
            message_counts={name: topic.message_count for name, topic in topics_by_name.items()},
            total_messages=total_messages,
            start_ns=min(start_candidates) if start_candidates else 0,
            end_ns=max(end_candidates) if end_candidates else 0,
            metadata=unit.metadata,
        )
        self._unit_info_cache[unit.segments] = info
        return info

    def _validate_declared_topics(self, unit: _EpisodeUnit, topics: dict[str, _Topic]) -> None:
        if not unit.metadata:
            return
        context = unit.bag_dir or unit.segments[0]
        for declared in unit.metadata.get("topics", []):
            actual = topics.get(declared["name"])
            if actual is None:
                raise NotRosbag2Profile(
                    f"Declared rosbag2 topic {declared['name']!r} is missing from SQLite "
                    f"storage in {context}"
                )
            if actual.type != declared["type"]:
                raise NotRosbag2Profile(
                    f"Declared rosbag2 topic {declared['name']!r} has type "
                    f"{declared['type']!r} but SQLite has {actual.type!r} in {context}"
                )

    def _observation_only_topics(self, state: _Topic) -> bool:
        mapping = self.mapping
        if mapping and mapping.action_topic:
            if mapping.signal_mode == "observation_only":
                raise NotRosbag2Profile(
                    "action_topic cannot be combined with signal_mode='observation_only'"
                )
            return False
        mode = mapping.signal_mode if mapping else "infer"
        if mode == "observation_only":
            return True
        if mode == "state_action":
            return False
        return short_schema_name(state.type) in OBSERVATION_ONLY_SCHEMAS

    def _resolve_topics(
        self, unit: _EpisodeUnit, info: _UnitInfo
    ) -> tuple[_Topic, _Topic | None]:
        candidates = sorted(
            (
                topic
                for topic in info.topics.values()
                if short_schema_name(topic.type) in ROSBAG2_VECTOR_EXTRACTORS
                and topic.message_count > 0
            ),
            key=lambda topic: topic.name,
        )
        path = unit.segments[0]
        if not candidates:
            raise NotRosbag2Profile(f"No joint/command topics found in {path}")
        mapping = self.mapping

        def resolve(
            configured: str | None,
            hints: re.Pattern[str],
            exclude: _Topic | None,
        ) -> _Topic | None:
            if configured:
                match = next((item for item in candidates if item.name == configured), None)
                if match is None:
                    existing = info.topics.get(configured)
                    if existing is not None:
                        raise NotRosbag2Profile(
                            f"Configured topic {configured!r} has unsupported schema "
                            f"{existing.type!r} in {path}"
                        )
                    available = ", ".join(sorted(item.name for item in candidates))
                    raise NotRosbag2Profile(
                        f"Configured topic {configured!r} not found in {path}; "
                        f"available: {available}"
                    )
                return match
            by_name = next(
                (
                    item
                    for item in candidates
                    if item is not exclude and hints.search(item.name)
                ),
                None,
            )
            return by_name or next((item for item in candidates if item is not exclude), None)

        def resolve_state() -> _Topic | None:
            configured = mapping.state_topic if mapping else None
            if configured:
                return resolve(configured, STATE_TOPIC_HINTS, None)
            prefer_observation = bool(
                mapping and mapping.signal_mode == "observation_only"
            )
            preferred = [
                item
                for item in candidates
                if STATE_TOPIC_HINTS.search(item.name)
                and (
                    short_schema_name(item.type) in OBSERVATION_ONLY_SCHEMAS
                    if prefer_observation
                    else short_schema_name(item.type) not in OBSERVATION_ONLY_SCHEMAS
                )
            ]
            return preferred[0] if preferred else resolve(None, STATE_TOPIC_HINTS, None)

        state = resolve_state()
        if state is None:
            raise NotRosbag2Profile(f"No state topic found in {path}")
        if self._observation_only_topics(state):
            action = None
        elif mapping and mapping.action_topic:
            action = resolve(mapping.action_topic, ACTION_TOPIC_HINTS, None)
        else:
            action = next(
                (
                    item
                    for item in candidates
                    if item is not state
                    and ACTION_TOPIC_HINTS.search(item.name)
                    and short_schema_name(item.type) not in OBSERVATION_ONLY_SCHEMAS
                ),
                None,
            ) or next(
                (
                    item
                    for item in candidates
                    if item is not state
                    and short_schema_name(item.type) not in OBSERVATION_ONLY_SCHEMAS
                ),
                state,
            )
        for topic in (state, action):
            if topic is not None:
                self._decoder_for(unit, topic)
        return state, action

    def _count_in_window(
        self, unit: _EpisodeUnit, topic: _Topic, start_ns: int, end_ns: int
    ) -> int:
        total = 0
        for segment in unit.segments:
            with _open_connection(segment) as connection:
                row = connection.execute(
                    "SELECT id, type FROM topics WHERE name = ?", (topic.name,)
                ).fetchone()
                if row is None:
                    continue
                if str(row[1]) != topic.type:
                    raise NotRosbag2Profile(
                        f"Topic {topic.name!r} type {row[1]!r} does not match "
                        f"{topic.type!r} in {segment}"
                    )
                count_row = connection.execute(
                    "SELECT COUNT(*) FROM messages WHERE topic_id = ? "
                    "AND timestamp >= ? AND timestamp <= ?",
                    (int(row[0]), start_ns, end_ns),
                ).fetchone()
            total += int(count_row[0] or 0)
        return total

    def _timeline(self, unit: _EpisodeUnit) -> EpisodeTimeline:
        """state/action 重叠区间与区间内消息数决定整集 fps/帧数, 与取帧共用。"""
        cached = self._timeline_cache.get(unit.segments)
        if cached is not None:
            return cached
        info = self._unit_info(unit)
        state, action = self._resolve_topics(unit, info)
        if state.first_ns is None or state.last_ns is None:
            raise NotRosbag2Profile(
                f"Topic {state.name!r} carries no messages in {unit.segments[0]}"
            )
        if action is not None and (action.first_ns is None or action.last_ns is None):
            raise NotRosbag2Profile(
                f"Topic {action.name!r} carries no messages in {unit.segments[0]}"
            )
        action_bounds = (
            (action.first_ns, action.last_ns) if action is not None
            else (state.first_ns, state.last_ns)
        )
        start_ns, end_ns = episode_bounds(
            (state.first_ns, state.last_ns),
            action_bounds,
        )
        state_count = self._count_in_window(unit, state, start_ns, end_ns)
        if action is None or (action.name == state.name and action.type == state.type):
            action_count = state_count
        else:
            action_count = self._count_in_window(unit, action, start_ns, end_ns)
        timeline = build_episode_timeline(
            start_ns,
            end_ns,
            state_count,
            action_count,
            fps=self.mapping.fps if self.mapping else None,
            max_frames=self._max_frames,
        )
        self._timeline_cache[unit.segments] = timeline
        return timeline

    def _episode_shape(self, unit: _EpisodeUnit) -> tuple[int, float]:
        timeline = self._timeline(unit)
        return timeline.length, timeline.fps

    def _topic_definition(self, unit: _EpisodeUnit, topic: _Topic) -> str:
        cache_key = (unit.segments, topic.name)
        cached = self._definition_cache.get(cache_key)
        if cached is not None:
            return cached
        required_definition_columns = {"topic_id", "encoding", "encoded_message_definition"}
        for segment in unit.segments:
            layout = self._layout(segment)
            if not layout.has_message_definitions:
                continue
            columns = layout.columns["message_definitions"]
            if not required_definition_columns <= columns:
                missing = sorted(required_definition_columns - columns)
                raise NotRosbag2Profile(
                    f"Malformed message_definitions table in {segment}: missing columns {missing}"
                )
            with _open_connection(segment) as connection:
                row = connection.execute(
                    "SELECT md.encoding, md.encoded_message_definition "
                    "FROM message_definitions md JOIN topics t ON t.id = md.topic_id "
                    "WHERE t.name = ? ORDER BY md.rowid DESC LIMIT 1",
                    (topic.name,),
                ).fetchone()
            if row is not None:
                encoding, raw_definition = row
                if encoding != "ros2msg":
                    raise NotRosbag2Profile(
                        f"Unsupported rosbag2 message definition encoding {encoding!r} "
                        f"for topic {topic.name!r} in {segment}"
                    )
                definition = _decode_text(
                    raw_definition,
                    f"message definition for topic {topic.name!r} in {segment}",
                )
                self._definition_cache[cache_key] = definition
                return definition
        wanted_short = short_schema_name(topic.type)
        for segment in unit.segments:
            layout = self._layout(segment)
            if not layout.has_schemas:
                continue
            columns = layout.columns["schemas"]
            if not {"name", "data"} <= columns:
                missing = sorted({"name", "data"} - columns)
                raise NotRosbag2Profile(
                    f"Malformed schemas table in {segment}: missing columns {missing}"
                )
            with _open_connection(segment) as connection:
                rows = connection.execute("SELECT name, data FROM schemas").fetchall()
            for name, raw_data in rows:
                if not isinstance(name, str):
                    continue
                if name == topic.type or short_schema_name(name) == wanted_short:
                    definition = _decode_text(
                        raw_data, f"schema {name!r} in {segment}"
                    )
                    self._definition_cache[cache_key] = definition
                    return definition
        builtin = STANDARD_ROS2_DEFINITIONS.get(topic.type)
        if builtin is not None:
            self._definition_cache[cache_key] = builtin
            return builtin
        raise NotRosbag2Profile(
            f"Missing message definition for topic {topic.name!r} ({topic.type}) "
            f"in {unit.segments[0]}"
        )

    def _decoder_for(self, unit: _EpisodeUnit, topic: _Topic) -> Callable[[bytes], Any]:
        serialization = (topic.serialization_format or "").strip().lower()
        if serialization not in CDR_SERIALIZATION_FORMATS:
            raise NotRosbag2Profile(
                f"Unsupported serialization_format {topic.serialization_format!r} for topic "
                f"{topic.name!r} in {unit.segments[0]}; expected CDR"
            )
        definition = self._topic_definition(unit, topic)
        try:
            return self._decoder_cache.decoder(topic.type, definition)
        except NotRosbag2Profile:
            raise
        except Exception as error:
            raise NotRosbag2Profile(
                f"Malformed message definition for topic {topic.name!r} in "
                f"{unit.segments[0]}: {type(error).__name__}: {error}"
            ) from error

    def _read_series(self, unit: _EpisodeUnit, topic: _Topic) -> tuple[list[int], list[list[float]]]:
        extractor = ROSBAG2_VECTOR_EXTRACTORS[short_schema_name(topic.type)]
        decoder = self._decoder_for(unit, topic)
        samples: list[tuple[int, list[float]]] = []
        for segment in unit.segments:
            with _open_connection(segment) as connection:
                row = connection.execute(
                    "SELECT id, type FROM topics WHERE name = ?", (topic.name,)
                ).fetchone()
                if row is None:
                    continue
                if str(row[1]) != topic.type:
                    raise NotRosbag2Profile(
                        f"Topic {topic.name!r} type {row[1]!r} does not match "
                        f"{topic.type!r} in {segment}"
                    )
                topic_id = int(row[0])
                try:
                    cursor = connection.execute(
                        "SELECT timestamp, data FROM messages WHERE topic_id = ? "
                        "ORDER BY timestamp ASC",
                        (topic_id,),
                    )
                    for timestamp, payload in cursor:
                        if isinstance(payload, (bytes, bytearray, memoryview)):
                            raw = bytes(payload)
                        else:
                            raise NotRosbag2Profile(
                                f"Topic {topic.name!r} has non-binary payload in {segment}"
                            )
                        try:
                            decoded = decoder(raw)
                            vector = extractor(decoded)
                        except Exception as error:
                            raise NotRosbag2Profile(
                                f"Failed to decode topic {topic.name!r} in {segment}: "
                                f"{type(error).__name__}: {error}"
                            ) from error
                        if vector:
                            samples.append((int(timestamp), vector))
                except sqlite3.Error as error:
                    raise NotRosbag2Profile(
                        f"Failed reading topic {topic.name!r} in {segment}: {error}"
                    ) from error
        if not samples:
            raise NotRosbag2Profile(
                f"Topic {topic.name!r} carries no decodable vectors in {unit.segments[0]}"
            )
        samples.sort(key=lambda item: item[0])
        return [item[0] for item in samples], [item[1] for item in samples]

    def _metadata_features(self) -> dict[str, Any]:
        episodes_payload: list[dict[str, Any]] = []
        for unit in self._units:
            info = self._unit_info(unit)
            metadata = info.metadata or {}
            declared_topics = {
                item["name"]: item for item in metadata.get("topics", [])
            }
            topics_payload = []
            for topic in sorted(info.topics.values(), key=lambda item: item.name):
                declared = declared_topics.get(topic.name, {})
                topics_payload.append(
                    {
                        "name": topic.name,
                        "type": topic.type,
                        "message_count": topic.message_count,
                        "serialization_format": topic.serialization_format,
                        "declared_message_count": declared.get("declared_message_count"),
                    }
                )
            episodes_payload.append(
                {
                    "segments": [str(segment) for segment in unit.segments],
                    "version": metadata.get("version"),
                    "storage_identifier": "sqlite3",
                    "message_count": info.total_messages,
                    "declared_message_count": metadata.get("declared_message_count"),
                    "starting_time_ns": info.start_ns,
                    "end_time_ns": info.end_ns,
                    "declared_starting_time_ns": metadata.get("declared_starting_time_ns"),
                    "declared_duration_ns": metadata.get("declared_duration_ns"),
                    "compression_format": metadata.get("compression_format"),
                    "compression_mode": metadata.get("compression_mode"),
                    "topics": topics_payload,
                }
            )
        return {"storage_identifier": "sqlite3", "episodes": episodes_payload}

    def _features(self) -> dict[str, dict]:
        features: dict[str, dict] = {}
        first_unit = self._units[0]
        info = self._unit_info(first_unit)
        state, action = self._resolve_topics(first_unit, info)
        declared_mode = self.mapping.signal_mode if self.mapping else "infer"
        features["rosbag2.signal_semantics"] = {
            "declared_mode": declared_mode,
            "resolved_mode": "observation_only" if action is None else "state_action",
            "state_topic": state.name,
            "state_schema": state.type,
            "action_topic": action.name if action is not None else None,
            "action_source": (
                "none" if action is None
                else "state_topic" if action.name == state.name
                else "topic"
            ),
        }
        if action is None:
            components = VECTOR_LAYOUTS.get(short_schema_name(state.type), ())
            features["rosbag2.sensor_observations"] = {
                "dtype": "float32",
                "topic": state.name,
                "schema": state.type,
                "semantics": "sensor_observation",
                "shape": [len(components)] if components else [],
                "components": list(components),
            }
        else:
            features["observation.state"] = {
                "dtype": "float32",
                "topic": state.name,
                "schema": state.type,
            }
            features["action"] = {
                "dtype": "float32",
                "topic": action.name,
                "schema": action.type,
            }
            for key, topic in (("observation.state", state), ("action", action)):
                components = VECTOR_LAYOUTS.get(short_schema_name(topic.type), ())
                if components:
                    features[key]["shape"] = [len(components)]
                    features[key]["components"] = list(components)
        images: set[str] = set()
        for unit in self._units:
            unit_info = self._unit_info(unit)
            images.update(
                topic.name
                for topic in unit_info.topics.values()
                if short_schema_name(topic.type) in IMAGE_SCHEMAS
            )
        if images:
            features["rosbag2.images"] = {"dtype": "uint8", "topics": sorted(images)}
        features["rosbag2.metadata"] = self._metadata_features()
        return features

    def metadata(self) -> DatasetMetadata:
        episodes = self.list_episodes()
        fps = self._episode_shape(self._units[0])[1]
        features = self._features()
        scalar_keys = [
            key for key in ("observation.state", "action") if key in features
        ]
        return DatasetMetadata(
            path=str(self.root),
            format=self.format_id,
            version="rosbag2",
            robot_type=(self.mapping.robot_type if self.mapping else None) or "unknown",
            total_episodes=len(episodes),
            total_frames=sum(episode.length for episode in episodes),
            fps=fps,
            video_keys=[],
            scalar_keys=scalar_keys,
            features=features,
        )

    def list_episodes(self, limit: int | None = None) -> list[EpisodeSummary]:
        summaries: list[EpisodeSummary] = []
        for index, unit in enumerate(self._units):
            length, fps = self._episode_shape(unit)
            summaries.append(
                EpisodeSummary(
                    episode_index=index,
                    length=length,
                    duration_seconds=round(length / fps, 6),
                    tasks=[],
                    data_file=str(unit.segments[0]),
                    video_files={},
                    video_start_seconds={},
                    video_end_seconds={},
                )
            )
        return summaries[:limit] if limit is not None else summaries

    def episode(self, episode_index: int) -> EpisodeSummary:
        episodes = self.list_episodes()
        if episode_index < 0 or episode_index >= len(episodes):
            raise KeyError(f"Episode {episode_index} not found")
        return episodes[episode_index]

    def read_episode_frames(self, episode_index: int) -> list[EpisodeFrame]:
        if episode_index < 0 or episode_index >= len(self._units):
            raise KeyError(f"Episode {episode_index} not found")
        unit = self._units[episode_index]
        timeline = self._timeline(unit)
        info = self._unit_info(unit)
        state, action = self._resolve_topics(unit, info)
        state_times, state_values = self._read_series(unit, state)
        if action is None:
            action_times, action_values = [], []
        elif action.name == state.name and action.type == state.type:
            action_times, action_values = state_times, state_values
        else:
            action_times, action_values = self._read_series(unit, action)
        step_ns = 1e9 / timeline.fps
        frames: list[EpisodeFrame] = []
        for index in range(timeline.length):
            at_ns = timeline.start_ns + index * step_ns
            sensor_observations: dict[str, list[float]] = {}
            if action is None:
                sensor_observations[state.name] = hold(state_times, state_values, at_ns)
            frames.append(
                EpisodeFrame(
                    frame_index=index,
                    timestamp=round(index / timeline.fps, 6),
                    observation_state=[] if action is None else hold(
                        state_times, state_values, at_ns
                    ),
                    action=[] if action is None else hold(action_times, action_values, at_ns),
                    sensor_observations=sensor_observations,
                )
            )
        return frames
