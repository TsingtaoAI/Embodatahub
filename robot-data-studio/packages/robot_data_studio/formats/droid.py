"""DROID-style demonstration dataset adapter.

Layout::

    <root>/
      droid.manifest.json
      recordings/<recording_id>/trajectory.json

The manifest sidecar is required and carries the format identity, collection
metadata and recording index. Each trajectory JSON file stores parallel
timestamp, observation state and action arrays.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from robot_data_studio.formats.contract import (
    ADAPTER_CONTRACT_VERSION,
    AdapterCapabilities,
    AdapterValidationError,
    AdapterValidationRule,
    CorruptDatasetError,
    DatasetAdapterContract,
    FormatIdentity,
    NormalizedMetadataDeclaration,
    SidecarRequirement,
    read_json_document,
    resolve_relative_file,
    validate_required_sidecars,
)
from robot_data_studio.formats.demo_common import (
    finite_timestamp,
    finite_vector,
    require_features,
    require_nonempty_str,
    require_nonnegative_int,
    require_positive_finite_number,
    require_string_list,
    validate_manifest_envelope,
)
from robot_data_studio.lerobot.models import (
    DatasetMetadata,
    EpisodeFrame,
    EpisodeSummary,
)

FORMAT_ID = "droid_demo"
FORMAT_VERSION = "1.0"
MANIFEST_NAME = "droid.manifest.json"
SUPPORTED_MANIFEST_VERSION = 1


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
            supports_video=False,
            supports_subtasks=False,
        ),
        validation_rules=[
            AdapterValidationRule(
                rule_id="manifest_readable",
                description="droid.manifest.json exists, is a readable JSON object and is inside the dataset root",
            ),
            AdapterValidationRule(
                rule_id="manifest_schema",
                description="format identity, version, robot_type, fps, feature descriptors, scalar keys and recording entries are valid",
            ),
            AdapterValidationRule(
                rule_id="recording_files_readable",
                description="every manifest recording trajectory is inside the dataset root, exists and is valid JSON",
            ),
            AdapterValidationRule(
                rule_id="trajectory_arrays_aligned",
                description="timestamp, observation state and action arrays have equal non-zero length, finite values and consistent dimensions",
            ),
        ],
        normalized_metadata=NormalizedMetadataDeclaration(
            field_sources={
                "path": "resolved dataset root",
                "format": "contract identity format_id",
                "version": "contract identity format_version",
                "robot_type": "manifest.robot_type",
                "total_episodes": "validated manifest.recordings count",
                "total_frames": "sum of validated trajectory frame counts",
                "fps": "manifest.fps",
                "video_keys": "empty list because supports_video is false",
                "scalar_keys": "manifest.scalar_keys",
                "features": "manifest.features descriptors",
            }
        ),
        sidecar_requirements=[
            SidecarRequirement(
                name="droid_manifest",
                path=MANIFEST_NAME,
                required=True,
                schema_version=str(SUPPORTED_MANIFEST_VERSION),
                description="DROID-style dataset manifest with format identity, metadata and recording index",
            )
        ],
    )


_CONTRACT = _build_contract()


@dataclass(frozen=True)
class _EpisodeRecord:
    summary: EpisodeSummary
    frames: tuple[EpisodeFrame, ...]


class DroidDemoDatasetAdapter:
    format_id = FORMAT_ID
    label = "DROID-style demonstration dataset"
    profile = "droid_demo"
    contract = _CONTRACT

    @classmethod
    def adapter_contract(cls) -> DatasetAdapterContract:
        return _CONTRACT

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()
        self._contract = self.adapter_contract()
        self._episodes: tuple[_EpisodeRecord, ...] = ()
        self._by_index: dict[int, _EpisodeRecord] = {}
        self._metadata: DatasetMetadata
        self._validate()

    @classmethod
    def probe(cls, root: str | Path) -> bool:
        path = Path(root).expanduser()
        if not path.is_dir():
            return False
        manifest_path = path / MANIFEST_NAME
        if not manifest_path.is_file():
            return False
        try:
            document = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            return True
        if not isinstance(document, Mapping):
            return True
        declared = document.get("format")
        return not (isinstance(declared, str) and declared.strip() != FORMAT_ID)

    @classmethod
    def validate_input(cls, root: str | Path) -> None:
        cls(root)

    def _validate(self) -> None:
        if not self.root.is_dir():
            raise AdapterValidationError(
                f"{FORMAT_ID} dataset root must be a directory: {self.root}"
            )
        sidecars = validate_required_sidecars(self._contract, self.root)
        manifest_path = sidecars["droid_manifest"]
        document = read_json_document(manifest_path, format_id=FORMAT_ID)
        if not isinstance(document, Mapping):
            raise CorruptDatasetError(
                FORMAT_ID, manifest_path, "manifest must be a JSON object"
            )
        validate_manifest_envelope(
            document,
            format_id=FORMAT_ID,
            format_version=FORMAT_VERSION,
            manifest_version=SUPPORTED_MANIFEST_VERSION,
            path=manifest_path,
        )
        robot_type = require_nonempty_str(
            document, "robot_type", format_id=FORMAT_ID, path=manifest_path
        )
        fps = require_positive_finite_number(
            document, "fps", format_id=FORMAT_ID, path=manifest_path
        )
        scalar_keys = require_string_list(
            document, "scalar_keys", format_id=FORMAT_ID, path=manifest_path
        )
        features = require_features(
            document,
            "features",
            format_id=FORMAT_ID,
            path=manifest_path,
            required_keys=("observation.state", "action"),
        )
        raw_recordings = document.get("recordings")
        if not isinstance(raw_recordings, list) or not raw_recordings:
            raise CorruptDatasetError(
                FORMAT_ID,
                manifest_path,
                "manifest must declare a non-empty recordings list",
                field="recordings",
            )
        seen_indices: set[int] = set()
        seen_recording_ids: set[str] = set()
        records: list[_EpisodeRecord] = []
        for position, entry in enumerate(raw_recordings):
            prefix = f"recordings[{position}]"
            if not isinstance(entry, Mapping):
                raise CorruptDatasetError(
                    FORMAT_ID,
                    manifest_path,
                    "recording entry must be an object",
                    field=prefix,
                )
            episode_index = require_nonnegative_int(
                entry.get("episode_index"),
                format_id=FORMAT_ID,
                path=manifest_path,
                field=f"{prefix}.episode_index",
            )
            if episode_index in seen_indices:
                raise CorruptDatasetError(
                    FORMAT_ID,
                    manifest_path,
                    f"duplicate episode_index {episode_index}",
                    field=f"{prefix}.episode_index",
                )
            seen_indices.add(episode_index)
            recording_id = entry.get("recording_id")
            if not isinstance(recording_id, str) or not recording_id.strip():
                raise CorruptDatasetError(
                    FORMAT_ID,
                    manifest_path,
                    "recording_id must be non-empty text",
                    field=f"{prefix}.recording_id",
                )
            recording_id = recording_id.strip()
            if recording_id in seen_recording_ids:
                raise CorruptDatasetError(
                    FORMAT_ID,
                    manifest_path,
                    f"duplicate recording_id {recording_id!r}",
                    field=f"{prefix}.recording_id",
                )
            seen_recording_ids.add(recording_id)
            instruction = entry.get("instruction")
            if not isinstance(instruction, str) or not instruction.strip():
                raise CorruptDatasetError(
                    FORMAT_ID,
                    manifest_path,
                    "instruction must be non-empty text",
                    field=f"{prefix}.instruction",
                )
            relative_path = entry.get("path")
            trajectory_path = resolve_relative_file(
                self.root,
                relative_path,
                format_id=FORMAT_ID,
                declared_in=manifest_path,
                field=f"{prefix}.path",
            )
            trajectory_document = read_json_document(trajectory_path, format_id=FORMAT_ID)
            if not isinstance(trajectory_document, Mapping):
                raise CorruptDatasetError(
                    FORMAT_ID,
                    trajectory_path,
                    "trajectory file must contain a JSON object",
                )
            record = self._build_episode(
                episode_index=episode_index,
                recording_id=recording_id,
                instruction=instruction.strip(),
                relative_path=PurePosixPath(str(relative_path).strip()).as_posix(),
                trajectory_document=trajectory_document,
                trajectory_path=trajectory_path,
                fps=fps,
            )
            records.append(record)
        records.sort(key=lambda record: record.summary.episode_index)
        self._episodes = tuple(records)
        self._by_index = {record.summary.episode_index: record for record in records}
        self._metadata = DatasetMetadata(
            path=str(self.root),
            format=FORMAT_ID,
            version=FORMAT_VERSION,
            robot_type=robot_type,
            total_episodes=len(records),
            total_frames=sum(record.summary.length for record in records),
            fps=fps,
            video_keys=[],
            scalar_keys=scalar_keys,
            features=features,
        )

    def _build_episode(
        self,
        *,
        episode_index: int,
        recording_id: str,
        instruction: str,
        relative_path: str,
        trajectory_document: Mapping[str, Any],
        trajectory_path: Path,
        fps: float,
    ) -> _EpisodeRecord:
        document_recording_id = trajectory_document.get("recording_id")
        if document_recording_id != recording_id:
            raise CorruptDatasetError(
                FORMAT_ID,
                trajectory_path,
                f"recording_id must equal manifest recording_id {recording_id!r}",
                field="recording_id",
            )
        timestamps_value = trajectory_document.get("timestamps_seconds")
        states_value = trajectory_document.get("observation_state")
        actions_value = trajectory_document.get("actions")
        for field_name, value in (
            ("timestamps_seconds", timestamps_value),
            ("observation_state", states_value),
            ("actions", actions_value),
        ):
            if not isinstance(value, list) or not value:
                raise CorruptDatasetError(
                    FORMAT_ID,
                    trajectory_path,
                    "must be a non-empty list",
                    field=field_name,
                )
        assert isinstance(timestamps_value, list)
        assert isinstance(states_value, list)
        assert isinstance(actions_value, list)
        frame_count = len(timestamps_value)
        if len(states_value) != frame_count:
            raise CorruptDatasetError(
                FORMAT_ID,
                trajectory_path,
                f"observation_state has {len(states_value)} rows but timestamps_seconds has {frame_count}",
                field="observation_state",
            )
        if len(actions_value) != frame_count:
            raise CorruptDatasetError(
                FORMAT_ID,
                trajectory_path,
                f"actions has {len(actions_value)} rows but timestamps_seconds has {frame_count}",
                field="actions",
            )
        frames: list[EpisodeFrame] = []
        state_dimension: int | None = None
        action_dimension: int | None = None
        previous_timestamp: float | None = None
        for index in range(frame_count):
            timestamp = finite_timestamp(
                timestamps_value[index],
                format_id=FORMAT_ID,
                path=trajectory_path,
                field=f"timestamps_seconds[{index}]",
            )
            if previous_timestamp is not None and timestamp < previous_timestamp:
                raise CorruptDatasetError(
                    FORMAT_ID,
                    trajectory_path,
                    "timestamps_seconds must be non-decreasing",
                    field=f"timestamps_seconds[{index}]",
                )
            previous_timestamp = timestamp
            state = finite_vector(
                states_value[index],
                format_id=FORMAT_ID,
                path=trajectory_path,
                field=f"observation_state[{index}]",
            )
            action = finite_vector(
                actions_value[index],
                format_id=FORMAT_ID,
                path=trajectory_path,
                field=f"actions[{index}]",
            )
            if state_dimension is None:
                state_dimension = len(state)
            elif len(state) != state_dimension:
                raise CorruptDatasetError(
                    FORMAT_ID,
                    trajectory_path,
                    f"observation_state dimension changed from {state_dimension} to {len(state)}",
                    field=f"observation_state[{index}]",
                )
            if action_dimension is None:
                action_dimension = len(action)
            elif len(action) != action_dimension:
                raise CorruptDatasetError(
                    FORMAT_ID,
                    trajectory_path,
                    f"action dimension changed from {action_dimension} to {len(action)}",
                    field=f"actions[{index}]",
                )
            frames.append(
                EpisodeFrame(
                    frame_index=index,
                    timestamp=round(timestamp, 6),
                    observation_state=[round(item, 6) for item in state],
                    action=[round(item, 6) for item in action],
                )
            )
        if not math.isfinite(fps) or fps <= 0:
            raise CorruptDatasetError(
                FORMAT_ID, trajectory_path, "invalid fps", field="fps"
            )
        summary = EpisodeSummary(
            episode_index=episode_index,
            length=frame_count,
            duration_seconds=round(frame_count / fps, 6),
            tasks=[instruction],
            subtasks=[],
            data_file=relative_path,
            video_files={},
            video_start_seconds={},
            video_end_seconds={},
        )
        return _EpisodeRecord(summary=summary, frames=tuple(frames))

    def metadata(self) -> DatasetMetadata:
        return self._metadata.model_copy(deep=True)

    def list_episodes(self, limit: int | None = None) -> list[EpisodeSummary]:
        summaries = [
            record.summary.model_copy(deep=True) for record in self._episodes
        ]
        return summaries[:limit] if limit is not None else summaries

    def episode(self, episode_index: int) -> EpisodeSummary:
        record = self._by_index.get(episode_index)
        if record is None:
            raise KeyError(f"Episode {episode_index} not found")
        return record.summary.model_copy(deep=True)

    def read_episode_frames(self, episode_index: int) -> list[EpisodeFrame]:
        record = self._by_index.get(episode_index)
        if record is None:
            raise KeyError(f"Episode {episode_index} not found")
        return [frame.model_copy(deep=True) for frame in record.frames]
