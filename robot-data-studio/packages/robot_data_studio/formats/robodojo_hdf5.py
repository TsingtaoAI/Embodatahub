"""Official RoboDojo real-robot HDF5 dataset adapter (data_format_version ``v1.0``).

Layout::

    <root>/
      episode_0000000.hdf5
      episode_0000001.hdf5
      ...

A single HDF5 file may also be passed directly; its parent directory is then used
as the dataset root so relative video cache paths stay resolvable.  Every episode
file is validated strictly against the v1.0 schema:

- scalar datasets ``data_format_version`` (``v1.0``), ``instruction`` and
  ``additional_info/frequency``;
- groups ``state`` and ``action``, each containing exactly the six dual-arm
  fields ``left_arm_joint_states`` (6), ``left_ee_joint_states`` (1),
  ``left_ee_poses`` (7), ``right_arm_joint_states`` (6),
  ``right_ee_joint_states`` (1) and ``right_ee_poses`` (7);
- a ``vision`` group whose camera groups each contain ``colors`` (JPEG byte
  strings, one per frame) and ``shape`` (``[height, width, 3]``).

State and action vectors are concatenated in that fixed field order.  Camera
JPEG streams are encoded lazily into ``<root>/.robodojo_hdf5_cache/`` as H.264
MP4 files so the existing video-based quality and media routes can use them
without modifying the source HDF5 files.
"""

from __future__ import annotations

import hashlib
import io
import math
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from uuid import uuid4

import h5py
import numpy as np
from PIL import Image

from robot_data_studio.formats.contract import (
    ADAPTER_CONTRACT_VERSION,
    AdapterCapabilities,
    AdapterValidationError,
    AdapterValidationRule,
    CorruptDatasetError,
    DatasetAdapterContract,
    FormatIdentity,
    NormalizedMetadataDeclaration,
    UnsupportedAdapterVersionError,
)
from robot_data_studio.lerobot.models import DatasetMetadata, EpisodeFrame, EpisodeSummary

FORMAT_ID = "robodojo_hdf5"
FORMAT_VERSION = "v1.0"
SUPPORTED_DATA_FORMAT_VERSION = "v1.0"
CACHE_DIR_NAME = ".robodojo_hdf5_cache"
CAMERA_KEY_PREFIX = "observation.images."

SIGNAL_FIELDS: tuple[tuple[str, int], ...] = (
    ("left_arm_joint_states", 6),
    ("left_ee_joint_states", 1),
    ("left_ee_poses", 7),
    ("right_arm_joint_states", 6),
    ("right_ee_joint_states", 1),
    ("right_ee_poses", 7),
)
SIGNAL_DIMENSION = sum(width for _, width in SIGNAL_FIELDS)
EXPECTED_TOP_LEVEL = frozenset(
    {"action", "state", "vision", "data_format_version", "instruction", "additional_info"}
)
EXPECTED_ADDITIONAL_INFO = frozenset({"frequency"})
CAMERA_NAME_PATTERN = re.compile(r"[A-Za-z0-9_]+")


def _build_contract() -> DatasetAdapterContract:
    return DatasetAdapterContract(
        identity=FormatIdentity(
            format_id=FORMAT_ID,
            format_version=FORMAT_VERSION,
            contract_version=ADAPTER_CONTRACT_VERSION,
        ),
        capabilities=AdapterCapabilities(
            can_import=True,
            can_export=False,
            supports_frames=True,
            supports_video=True,
            supports_subtasks=False,
        ),
        validation_rules=[
            AdapterValidationRule(
                rule_id="hdf5_files_present",
                description=(
                    "dataset root is a readable HDF5 file or a directory containing "
                    "at least one .hdf5/.h5 file and every discovered file is a valid episode"
                ),
            ),
            AdapterValidationRule(
                rule_id="data_format_version_supported",
                description=(
                    "every episode declares scalar data_format_version equal to the "
                    "contract format_version"
                ),
            ),
            AdapterValidationRule(
                rule_id="episode_schema_complete",
                description=(
                    "instruction, additional_info/frequency, the fixed dual-arm state/action "
                    "field sets and vision camera groups match the v1.0 schema with equal frame counts"
                ),
            ),
            AdapterValidationRule(
                rule_id="episode_layout_consistent",
                description=(
                    "all episodes share the same frequency, camera keys and camera resolutions"
                ),
            ),
            AdapterValidationRule(
                rule_id="frames_and_vision_valid",
                description=(
                    "state/action vectors are finite and camera colors contain locally decodable "
                    "JPEG frames matching the declared shape"
                ),
            ),
        ],
        normalized_metadata=NormalizedMetadataDeclaration(
            field_sources={
                "path": "resolved dataset root directory",
                "format": "contract identity format_id",
                "version": "contract identity format_version validated against HDF5 data_format_version",
                "robot_type": "literal 'unknown' because the v1.0 HDF5 schema declares no robot_type",
                "total_episodes": "count of validated episode HDF5 files resolved under the dataset root",
                "total_frames": "sum of validated frame counts from HDF5 state/action dataset shapes",
                "fps": "validated additional_info/frequency scalar dataset",
                "video_keys": "observation.images.<camera> keys derived from validated vision/<camera> groups",
                "scalar_keys": "fixed observation.state and action signal keys",
                "features": "concatenated state/action field descriptors and vision shape descriptors",
            }
        ),
        sidecar_requirements=[],
    )


_CONTRACT = _build_contract()


def _natural_key(value: str) -> list[tuple[int, object]]:
    return [
        (0, int(part)) if part.isdigit() else (1, part)
        for part in re.split(r"(\d+)", value)
    ]


def _discover_episode_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for current, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(name for name in dirnames if not name.startswith("."))
        current_path = Path(current)
        for filename in filenames:
            if filename.startswith("."):
                continue
            path = current_path / filename
            if path.suffix.lower() in {".hdf5", ".h5"}:
                files.append(path)
    return sorted(
        files,
        key=lambda path: _natural_key(path.relative_to(root).as_posix()),
    )


def _read_text_scalar(dataset: object, path: Path, field: str) -> str:
    if not isinstance(dataset, h5py.Dataset) or dataset.shape != ():
        raise CorruptDatasetError(
            FORMAT_ID, path, "must be a scalar dataset", field=field
        )
    try:
        value = dataset[()]
    except Exception as error:
        raise CorruptDatasetError(
            FORMAT_ID, path, f"unable to read scalar value: {error}", field=field
        ) from error
    if isinstance(value, np.ndarray) and value.shape == ():
        value = value.item()
    if isinstance(value, (bytes, bytearray, np.bytes_)):
        try:
            return bytes(value).decode("utf-8")
        except UnicodeDecodeError as error:
            raise CorruptDatasetError(
                FORMAT_ID, path, "must contain valid UTF-8 text", field=field
            ) from error
    if isinstance(value, str):
        return value
    raise CorruptDatasetError(
        FORMAT_ID,
        path,
        f"must be text, found {type(value).__name__}",
        field=field,
    )


def _read_frequency(dataset: object, path: Path) -> float:
    field = "additional_info/frequency"
    if not isinstance(dataset, h5py.Dataset) or dataset.shape != ():
        raise CorruptDatasetError(
            FORMAT_ID, path, "must be a scalar dataset", field=field
        )
    try:
        value = dataset[()]
    except Exception as error:
        raise CorruptDatasetError(
            FORMAT_ID, path, f"unable to read scalar value: {error}", field=field
        ) from error
    if isinstance(value, np.ndarray) and value.shape == ():
        value = value.item()
    if isinstance(value, (bool, np.bool_)) or not isinstance(
        value, (int, float, np.integer, np.floating)
    ):
        raise CorruptDatasetError(
            FORMAT_ID, path, "must be a positive finite number", field=field
        )
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise CorruptDatasetError(
            FORMAT_ID, path, "must be a positive finite number", field=field
        )
    return number


def _validate_signal_group(
    file: h5py.File,
    group_name: str,
    path: Path,
) -> int:
    group = file.get(group_name)
    if not isinstance(group, h5py.Group):
        raise CorruptDatasetError(
            FORMAT_ID, path, "must be a group", field=group_name
        )
    expected = {name: width for name, width in SIGNAL_FIELDS}
    actual = set(group.keys())
    missing = sorted(set(expected) - actual)
    unexpected = sorted(actual - set(expected))
    if missing:
        raise CorruptDatasetError(
            FORMAT_ID,
            path,
            f"missing required field(s): {', '.join(missing)}",
            field=group_name,
        )
    if unexpected:
        raise CorruptDatasetError(
            FORMAT_ID,
            path,
            f"unsupported field(s): {', '.join(unexpected)}",
            field=group_name,
        )
    length: int | None = None
    for name, width in SIGNAL_FIELDS:
        field = f"{group_name}/{name}"
        dataset = group[name]
        if not isinstance(dataset, h5py.Dataset):
            raise CorruptDatasetError(
                FORMAT_ID, path, "must be a dataset", field=field
            )
        if dataset.ndim != 2 or int(dataset.shape[1]) != width:
            raise CorruptDatasetError(
                FORMAT_ID,
                path,
                f"shape {tuple(int(part) for part in dataset.shape)} must be (frames, {width})",
                field=field,
            )
        if int(dataset.shape[0]) <= 0:
            raise CorruptDatasetError(
                FORMAT_ID, path, "must contain at least one frame", field=field
            )
        dtype = dataset.dtype
        if (
            not np.issubdtype(dtype, np.number)
            or np.issubdtype(dtype, np.complexfloating)
            or np.issubdtype(dtype, np.bool_)
        ):
            raise CorruptDatasetError(
                FORMAT_ID,
                path,
                f"dtype {dtype} must be a real numeric type",
                field=field,
            )
        frames = int(dataset.shape[0])
        if length is None:
            length = frames
        elif frames != length:
            raise CorruptDatasetError(
                FORMAT_ID,
                path,
                f"frame count {frames} differs from {length}",
                field=field,
            )
    assert length is not None
    return length


def _read_jpeg_payload(
    colors: h5py.Dataset,
    index: int,
    *,
    path: Path,
    field: str,
) -> bytes:
    try:
        raw = colors[index]
    except Exception as error:
        raise CorruptDatasetError(
            FORMAT_ID, path, f"unable to read frame {index}: {error}", field=field
        ) from error
    if isinstance(raw, np.void):
        raw = raw.tobytes()
    elif isinstance(raw, np.bytes_):
        raw = bytes(raw)
    elif isinstance(raw, memoryview):
        raw = raw.tobytes()
    if not isinstance(raw, (bytes, bytearray)):
        raise CorruptDatasetError(
            FORMAT_ID,
            path,
            f"frame {index} must be stored as JPEG bytes",
            field=field,
        )
    payload = bytes(raw).rstrip(b"\x00")
    if not payload or not payload.startswith(b"\xff\xd8") or not payload.endswith(b"\xff\xd9"):
        raise CorruptDatasetError(
            FORMAT_ID,
            path,
            f"frame {index} is not a complete JPEG byte stream",
            field=field,
        )
    return payload


def _validate_vision(
    group: object,
    frame_count: int,
    path: Path,
) -> tuple[tuple[str, int, int], ...]:
    if not isinstance(group, h5py.Group):
        raise CorruptDatasetError(FORMAT_ID, path, "must be a group", field="vision")
    camera_names = sorted(group.keys())
    if not camera_names:
        raise CorruptDatasetError(
            FORMAT_ID,
            path,
            "must contain at least one camera group",
            field="vision",
        )
    cameras: list[tuple[str, int, int]] = []
    for camera in camera_names:
        field = f"vision/{camera}"
        if not CAMERA_NAME_PATTERN.fullmatch(camera):
            raise CorruptDatasetError(
                FORMAT_ID,
                path,
                f"unsupported camera group name {camera!r}",
                field="vision",
            )
        camera_group = group[camera]
        if not isinstance(camera_group, h5py.Group):
            raise CorruptDatasetError(
                FORMAT_ID, path, "must be a group", field=field
            )
        keys = set(camera_group.keys())
        if keys != {"colors", "shape"}:
            missing = sorted({"colors", "shape"} - keys)
            unexpected = sorted(keys - {"colors", "shape"})
            detail = []
            if missing:
                detail.append(f"missing {', '.join(missing)}")
            if unexpected:
                detail.append(f"unsupported {', '.join(unexpected)}")
            raise CorruptDatasetError(
                FORMAT_ID,
                path,
                f"must contain only colors and shape datasets ({'; '.join(detail)})",
                field=field,
            )
        colors = camera_group["colors"]
        shape_dataset = camera_group["shape"]
        if (
            not isinstance(colors, h5py.Dataset)
            or colors.ndim != 1
            or int(colors.shape[0]) != frame_count
        ):
            raise CorruptDatasetError(
                FORMAT_ID,
                path,
                f"colors must have shape ({frame_count},)",
                field=f"{field}/colors",
            )
        if colors.dtype.kind not in {"S", "O", "V"}:
            raise CorruptDatasetError(
                FORMAT_ID,
                path,
                f"colors dtype {colors.dtype} must store JPEG byte strings",
                field=f"{field}/colors",
            )
        if (
            not isinstance(shape_dataset, h5py.Dataset)
            or shape_dataset.shape != (3,)
            or not np.issubdtype(shape_dataset.dtype, np.integer)
            or np.issubdtype(shape_dataset.dtype, np.bool_)
        ):
            raise CorruptDatasetError(
                FORMAT_ID,
                path,
                "shape must be an integer dataset with shape (3,)",
                field=f"{field}/shape",
            )
        height, width, channels = (
            int(part) for part in np.asarray(shape_dataset[...]).reshape(-1)
        )
        if height <= 0 or width <= 0 or channels != 3:
            raise CorruptDatasetError(
                FORMAT_ID,
                path,
                f"shape [{height}, {width}, {channels}] must be positive height/width and 3 channels",
                field=f"{field}/shape",
            )
        first_payload = _read_jpeg_payload(
            colors, 0, path=path, field=f"{field}/colors"
        )
        try:
            with Image.open(io.BytesIO(first_payload)) as image:
                image.load()
                if image.size != (width, height) or image.mode != "RGB":
                    raise CorruptDatasetError(
                        FORMAT_ID,
                        path,
                        f"colors[0] decodes to {image.size} {image.mode}; expected {(width, height)} RGB",
                        field=f"{field}/colors",
                    )
        except CorruptDatasetError:
            raise
        except Exception as error:
            raise CorruptDatasetError(
                FORMAT_ID,
                path,
                f"colors[0] is not a decodable JPEG: {error}",
                field=f"{field}/colors",
            ) from error
        cameras.append((camera, height, width))
    return tuple(cameras)


def _cache_video_relative_path(
    relative_file: str,
    file_path: Path,
    camera: str,
) -> str:
    stat = file_path.stat()
    signature = f"{relative_file}|{stat.st_size}|{stat.st_mtime_ns}".encode()
    digest = hashlib.sha256(signature).hexdigest()[:16]
    return (PurePosixPath(CACHE_DIR_NAME) / digest / f"{camera}.mp4").as_posix()


def _ffmpeg_executable() -> str:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        return ffmpeg
    try:
        import imageio_ffmpeg  # type: ignore[import-not-found]
    except ImportError as error:
        raise AdapterValidationError(
            "FFmpeg is required to materialize RoboDojo HDF5 camera videos"
        ) from error
    try:
        executable = str(imageio_ffmpeg.get_ffmpeg_exe())
    except Exception as error:
        raise AdapterValidationError(
            "FFmpeg is required to materialize RoboDojo HDF5 camera videos"
        ) from error
    if not Path(executable).is_file():
        raise AdapterValidationError(
            f"FFmpeg executable is missing: {executable}"
        )
    return executable


def _signal_names() -> list[str]:
    names: list[str] = []
    for name, width in SIGNAL_FIELDS:
        if width == 1:
            names.append(name)
        else:
            names.extend(f"{name}[{index}]" for index in range(width))
    return names


def _signal_feature(group_name: str) -> dict[str, object]:
    return {
        "dtype": "float64",
        "shape": [SIGNAL_DIMENSION],
        "names": _signal_names(),
        "source_fields": [
            {"path": f"{group_name}/{name}", "width": width}
            for name, width in SIGNAL_FIELDS
        ],
    }


@dataclass(frozen=True)
class _CameraRecord:
    name: str
    video_key: str
    height: int
    width: int
    relative_video_path: str


@dataclass(frozen=True)
class _EpisodeRecord:
    episode_index: int
    file_path: Path
    relative_file: str
    length: int
    fps: float
    instruction: str
    cameras: tuple[_CameraRecord, ...]
    summary: EpisodeSummary


class RoboDojoHDF5DatasetAdapter:
    format_id = FORMAT_ID
    label = "RoboDojo real-robot HDF5"
    profile = "robodojo_hdf5"
    contract = _CONTRACT

    @classmethod
    def adapter_contract(cls) -> DatasetAdapterContract:
        return _CONTRACT

    @classmethod
    def validate_input(cls, root: str | Path) -> None:
        cls(root)

    @classmethod
    def probe(cls, root: str | Path) -> bool:
        path = Path(root).expanduser().resolve()
        if path.is_dir():
            files = _discover_episode_files(path)
            if not files:
                return False
            return any(cls._file_has_markers(file_path) for file_path in files)
        if path.is_file():
            return cls._file_has_markers(path)
        return False

    @staticmethod
    def _file_has_markers(path: Path) -> bool:
        try:
            with h5py.File(path, "r") as file:
                keys = set(file.keys())
                if "data_format_version" in keys:
                    return True
                action = file.get("action")
                state = file.get("state")
                return isinstance(action, h5py.Group) and isinstance(state, h5py.Group)
        except (OSError, ValueError, TypeError):
            return False

    def __init__(self, root: str | Path) -> None:
        source = Path(root).expanduser().resolve()
        if source.is_dir():
            self.root = source
            files = _discover_episode_files(source)
        elif source.is_file():
            self.root = source.parent
            files = [source]
        else:
            raise CorruptDatasetError(
                FORMAT_ID, source, "dataset path does not exist"
            )
        if not files:
            raise CorruptDatasetError(
                FORMAT_ID, self.root, "no HDF5 episode files found"
            )
        records: list[_EpisodeRecord] = []
        expected_layout: tuple[tuple[str, int, int], ...] | None = None
        dataset_fps: float | None = None
        for episode_index, file_path in enumerate(files):
            relative_file = file_path.relative_to(self.root).as_posix()
            record = self._inspect_episode(file_path, relative_file, episode_index)
            layout = tuple(
                (camera.name, camera.height, camera.width) for camera in record.cameras
            )
            if expected_layout is None:
                expected_layout = layout
            elif layout != expected_layout:
                raise CorruptDatasetError(
                    FORMAT_ID,
                    file_path,
                    f"camera layout {layout} differs from first episode {expected_layout}",
                    field="vision",
                )
            if dataset_fps is None:
                dataset_fps = record.fps
            elif abs(record.fps - dataset_fps) > 1e-9:
                raise CorruptDatasetError(
                    FORMAT_ID,
                    file_path,
                    f"frequency {record.fps:g} differs from first episode {dataset_fps:g}",
                    field="additional_info/frequency",
                )
            records.append(record)
        assert expected_layout is not None
        assert dataset_fps is not None
        self._records = tuple(records)
        self._by_index = {record.episode_index: record for record in records}
        self._metadata = DatasetMetadata(
            path=str(self.root),
            format=FORMAT_ID,
            version=FORMAT_VERSION,
            robot_type="unknown",
            total_episodes=len(records),
            total_frames=sum(record.length for record in records),
            fps=dataset_fps,
            video_keys=[camera.video_key for camera in records[0].cameras],
            scalar_keys=["observation.state", "action"],
            features=self._build_features(records[0].cameras),
        )

    @staticmethod
    def _build_features(cameras: tuple[_CameraRecord, ...]) -> dict[str, dict[str, object]]:
        features: dict[str, dict[str, object]] = {
            "observation.state": _signal_feature("state"),
            "action": _signal_feature("action"),
        }
        for camera in cameras:
            features[camera.video_key] = {
                "dtype": "video",
                "shape": [camera.height, camera.width, 3],
                "camera": camera.name,
                "source": f"vision/{camera.name}/colors",
            }
        return features

    def _inspect_episode(
        self,
        file_path: Path,
        relative_file: str,
        episode_index: int,
    ) -> _EpisodeRecord:
        resolved_root = self.root.resolve()
        resolved_file = file_path.resolve()
        if not resolved_file.is_relative_to(resolved_root):
            raise CorruptDatasetError(
                FORMAT_ID, file_path, f"episode file escapes dataset root {resolved_root}"
            )
        try:
            with h5py.File(file_path, "r") as file:
                keys = set(file.keys())
                if "data_format_version" not in keys:
                    raise CorruptDatasetError(
                        FORMAT_ID,
                        file_path,
                        "missing required scalar dataset",
                        field="data_format_version",
                    )
                version = _read_text_scalar(
                    file["data_format_version"], file_path, "data_format_version"
                )
                if version != SUPPORTED_DATA_FORMAT_VERSION:
                    raise UnsupportedAdapterVersionError(
                        FORMAT_ID,
                        file_path,
                        SUPPORTED_DATA_FORMAT_VERSION,
                        version,
                    )
                missing = sorted(EXPECTED_TOP_LEVEL - keys)
                unexpected = sorted(keys - EXPECTED_TOP_LEVEL)
                if missing:
                    raise CorruptDatasetError(
                        FORMAT_ID,
                        file_path,
                        f"missing required top-level entry/entries: {', '.join(missing)}",
                    )
                if unexpected:
                    raise CorruptDatasetError(
                        FORMAT_ID,
                        file_path,
                        f"unsupported top-level entry/entries: {', '.join(unexpected)}",
                    )
                instruction = _read_text_scalar(
                    file["instruction"], file_path, "instruction"
                ).strip()
                if not instruction:
                    raise CorruptDatasetError(
                        FORMAT_ID,
                        file_path,
                        "must be non-empty text",
                        field="instruction",
                    )
                additional_info = file["additional_info"]
                if not isinstance(additional_info, h5py.Group):
                    raise CorruptDatasetError(
                        FORMAT_ID,
                        file_path,
                        "must be a group",
                        field="additional_info",
                    )
                additional_keys = set(additional_info.keys())
                missing_additional = sorted(EXPECTED_ADDITIONAL_INFO - additional_keys)
                unexpected_additional = sorted(additional_keys - EXPECTED_ADDITIONAL_INFO)
                if missing_additional:
                    raise CorruptDatasetError(
                        FORMAT_ID,
                        file_path,
                        f"missing required field(s): {', '.join(missing_additional)}",
                        field="additional_info",
                    )
                if unexpected_additional:
                    raise CorruptDatasetError(
                        FORMAT_ID,
                        file_path,
                        f"unsupported field(s): {', '.join(unexpected_additional)}",
                        field="additional_info",
                    )
                fps = _read_frequency(additional_info["frequency"], file_path)
                state_length = _validate_signal_group(file, "state", file_path)
                action_length = _validate_signal_group(file, "action", file_path)
                if action_length != state_length:
                    raise CorruptDatasetError(
                        FORMAT_ID,
                        file_path,
                        f"action frame count {action_length} differs from state frame count {state_length}",
                        field="action",
                    )
                camera_layout = _validate_vision(file["vision"], state_length, file_path)
        except (CorruptDatasetError, UnsupportedAdapterVersionError):
            raise
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise CorruptDatasetError(
                FORMAT_ID, file_path, f"unable to read HDF5 episode: {error}"
            ) from error
        cameras = tuple(
            _CameraRecord(
                name=camera_name,
                video_key=f"{CAMERA_KEY_PREFIX}{camera_name}",
                height=height,
                width=width,
                relative_video_path=_cache_video_relative_path(
                    relative_file, file_path, camera_name
                ),
            )
            for camera_name, height, width in camera_layout
        )
        duration_seconds = round(state_length / fps, 6)
        summary = EpisodeSummary(
            episode_index=episode_index,
            length=state_length,
            duration_seconds=duration_seconds,
            tasks=[instruction],
            subtasks=[],
            data_file=relative_file,
            video_files={camera.video_key: camera.relative_video_path for camera in cameras},
            video_start_seconds={camera.video_key: 0.0 for camera in cameras},
            video_end_seconds={camera.video_key: duration_seconds for camera in cameras},
        )
        return _EpisodeRecord(
            episode_index=episode_index,
            file_path=file_path,
            relative_file=relative_file,
            length=state_length,
            fps=fps,
            instruction=instruction,
            cameras=cameras,
            summary=summary,
        )

    def _record(self, episode_index: int) -> _EpisodeRecord:
        record = self._by_index.get(episode_index)
        if record is None:
            raise KeyError(f"Episode {episode_index} not found")
        return record

    def _read_signal_group(
        self,
        file: h5py.File,
        group_name: str,
        record: _EpisodeRecord,
    ) -> np.ndarray:
        arrays: list[np.ndarray] = []
        for name, width in SIGNAL_FIELDS:
            field = f"{group_name}/{name}"
            dataset = file[field]
            shape = tuple(int(part) for part in dataset.shape)
            expected_shape = (record.length, width)
            if shape != expected_shape:
                raise CorruptDatasetError(
                    FORMAT_ID,
                    record.file_path,
                    f"shape {shape} changed after validation; expected {expected_shape}",
                    field=field,
                )
            array = np.asarray(dataset[...], dtype=np.float64)
            if not np.isfinite(array).all():
                raise CorruptDatasetError(
                    FORMAT_ID,
                    record.file_path,
                    "contains non-finite values",
                    field=field,
                )
            arrays.append(array)
        return np.concatenate(arrays, axis=1)

    def _ensure_videos(self, record: _EpisodeRecord) -> None:
        for camera in record.cameras:
            output_path = self.root / camera.relative_video_path
            if output_path.is_file() and output_path.stat().st_size > 0:
                continue
            self._encode_camera_video(record, camera, output_path)

    def _encode_camera_video(
        self,
        record: _EpisodeRecord,
        camera: _CameraRecord,
        output_path: Path,
    ) -> None:
        ffmpeg = _ffmpeg_executable()
        try:
            output_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise AdapterValidationError(
                f"Unable to create RoboDojo HDF5 video cache directory "
                f"{output_path.parent}: {error}"
            ) from error
        temp_path = output_path.with_name(f".{output_path.name}.{uuid4().hex}.tmp.mp4")
        command = [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "rawvideo",
            "-vcodec",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{camera.width}x{camera.height}",
            "-r",
            f"{record.fps:g}",
            "-i",
            "pipe:0",
            "-an",
            "-c:v",
            "libx264",
            "-vf",
            "pad=ceil(iw/2)*2:ceil(ih/2)*2",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(temp_path),
        ]
        process: subprocess.Popen[bytes] | None = None
        field = f"vision/{camera.name}/colors"
        try:
            with h5py.File(record.file_path, "r") as file:
                if field not in file:
                    raise CorruptDatasetError(
                        FORMAT_ID,
                        record.file_path,
                        "camera colors dataset disappeared after validation",
                        field=field,
                    )
                colors = file[field]
                if colors.ndim != 1 or int(colors.shape[0]) != record.length:
                    raise CorruptDatasetError(
                        FORMAT_ID,
                        record.file_path,
                        f"colors shape changed after validation; expected ({record.length},)",
                        field=field,
                    )
                process = subprocess.Popen(
                    command,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                )
                assert process.stdin is not None
                try:
                    for frame_index in range(record.length):
                        payload = _read_jpeg_payload(
                            colors,
                            frame_index,
                            path=record.file_path,
                            field=field,
                        )
                        try:
                            with Image.open(io.BytesIO(payload)) as image:
                                image.load()
                                if (
                                    image.size != (camera.width, camera.height)
                                    or image.mode != "RGB"
                                ):
                                    raise CorruptDatasetError(
                                        FORMAT_ID,
                                        record.file_path,
                                        f"frame {frame_index} decodes to {image.size} {image.mode}; "
                                        f"expected {(camera.width, camera.height)} RGB",
                                        field=f"{field}[{frame_index}]",
                                    )
                                frame_bytes = image.tobytes()
                        except CorruptDatasetError:
                            raise
                        except Exception as error:
                            raise CorruptDatasetError(
                                FORMAT_ID,
                                record.file_path,
                                f"frame {frame_index} is not a decodable JPEG: {error}",
                                field=f"{field}[{frame_index}]",
                            ) from error
                        try:
                            process.stdin.write(frame_bytes)
                        except BrokenPipeError:
                            break
                finally:
                    try:
                        process.stdin.close()
                    except (BrokenPipeError, OSError):
                        pass
                stderr = (
                    process.stderr.read() if process.stderr is not None else b""
                )
                return_code = process.wait()
                if return_code != 0:
                    detail = stderr.decode("utf-8", "replace").strip()
                    raise AdapterValidationError(
                        f"FFmpeg failed to encode {field} for {record.file_path}: {detail}"
                    )
            if not temp_path.is_file() or temp_path.stat().st_size <= 0:
                raise AdapterValidationError(
                    f"FFmpeg produced no video for {field} in {record.file_path}"
                )
            os.replace(temp_path, output_path)
        except (CorruptDatasetError, AdapterValidationError):
            if process is not None and process.poll() is None:
                process.kill()
                process.wait()
            raise
        except OSError as error:
            if process is not None and process.poll() is None:
                process.kill()
                process.wait()
            raise AdapterValidationError(
                f"Unable to cache camera video for {record.file_path}: {error}"
            ) from error
        finally:
            if temp_path.exists():
                try:
                    temp_path.unlink()
                except OSError:
                    pass

    def metadata(self) -> DatasetMetadata:
        return self._metadata.model_copy(deep=True)

    def list_episodes(self, limit: int | None = None) -> list[EpisodeSummary]:
        summaries = [
            record.summary.model_copy(deep=True) for record in self._records
        ]
        return summaries[:limit] if limit is not None else summaries

    def episode(self, episode_index: int) -> EpisodeSummary:
        record = self._record(episode_index)
        self._ensure_videos(record)
        return record.summary.model_copy(deep=True)

    def read_episode_frames(self, episode_index: int) -> list[EpisodeFrame]:
        record = self._record(episode_index)
        try:
            with h5py.File(record.file_path, "r") as file:
                states = self._read_signal_group(file, "state", record)
                actions = self._read_signal_group(file, "action", record)
        except CorruptDatasetError:
            raise
        except (OSError, KeyError, ValueError, TypeError) as error:
            raise CorruptDatasetError(
                FORMAT_ID,
                record.file_path,
                f"unable to read episode signal datasets: {error}",
            ) from error
        self._ensure_videos(record)
        return [
            EpisodeFrame(
                frame_index=index,
                timestamp=round(index / record.fps, 6),
                observation_state=[round(float(value), 6) for value in states[index]],
                action=[round(float(value), 6) for value in actions[index]],
            )
            for index in range(record.length)
        ]
