"""RoboDojo-style demonstration dataset adapter.

Layout::

    <root>/
      robodojo.manifest.json
      tasks/<task>/episode_XXXXXXXX.json

The manifest sidecar is required and carries the format identity, collection
metadata and episode index. Episode JSON files contain timestamped frames and
optional subtask spans.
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
    EpisodeSubtask,
    EpisodeSummary,
)

FORMAT_ID = "robodojo_demo"
FORMAT_VERSION = "1.0"
MANIFEST_NAME = "robodojo.manifest.json"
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
            supports_subtasks=True,
        ),
        validation_rules=[
            AdapterValidationRule(
                rule_id="manifest_readable",
                description="robodojo.manifest.json exists, is a readable JSON object and is inside the dataset root",
            ),
            AdapterValidationRule(
                rule_id="manifest_schema",
                description="format identity, version, robot_type, fps, feature descriptors, scalar keys and episode entries are valid",
            ),
            AdapterValidationRule(
                rule_id="episode_files_readable",
                description="every manifest episode file is inside the dataset root, exists and is valid JSON",
            ),
            AdapterValidationRule(
                rule_id="episode_frames_valid",
                description="episode frames have finite timestamps, finite equal-length state/action vectors and in-range subtasks",
            ),
        ],
        normalized_metadata=NormalizedMetadataDeclaration(
            field_sources={
                "path": "resolved dataset root",
                "format": "contract identity format_id",
                "version": "contract identity format_version",
                "robot_type": "manifest.robot_type",
                "total_episodes": "validated manifest.episodes count",
                "total_frames": "sum of validated episode frame counts",
                "fps": "manifest.fps",
                "video_keys": "empty list because supports_video is false",
                "scalar_keys": "manifest.scalar_keys",
                "features": "manifest.features descriptors",
            }
        ),
        sidecar_requirements=[
            SidecarRequirement(
                name="robodojo_manifest",
                path=MANIFEST_NAME,
                required=True,
                schema_version=str(SUPPORTED_MANIFEST_VERSION),
                description="RoboDojo-style dataset manifest with format identity, metadata and episode index",
            )
        ],
    )


_CONTRACT = _build_contract()


@dataclass(frozen=True)
class _EpisodeRecord:
    summary: EpisodeSummary
    frames: tuple[EpisodeFrame, ...]


class RoboDojoDemoDatasetAdapter:
    format_id = FORMAT_ID
    label = "RoboDojo-style demonstration dataset"
    profile = "robodojo_demo"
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
        manifest_path = sidecars["robodojo_manifest"]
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
        raw_episodes = document.get("episodes")
        if not isinstance(raw_episodes, list) or not raw_episodes:
            raise CorruptDatasetError(
                FORMAT_ID,
                manifest_path,
                "manifest must declare a non-empty episodes list",
                field="episodes",
            )
        seen_indices: set[int] = set()
        records: list[_EpisodeRecord] = []
        for position, entry in enumerate(raw_episodes):
            prefix = f"episodes[{position}]"
            if not isinstance(entry, Mapping):
                raise CorruptDatasetError(
                    FORMAT_ID, manifest_path, "episode entry must be an object", field=prefix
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
            task = entry.get("task")
            if not isinstance(task, str) or not task.strip():
                raise CorruptDatasetError(
                    FORMAT_ID,
                    manifest_path,
                    "episode task must be non-empty text",
                    field=f"{prefix}.task",
                )
            relative_file = entry.get("file")
            episode_path = resolve_relative_file(
                self.root,
                relative_file,
                format_id=FORMAT_ID,
                declared_in=manifest_path,
                field=f"{prefix}.file",
            )
            episode_document = read_json_document(episode_path, format_id=FORMAT_ID)
            if not isinstance(episode_document, Mapping):
                raise CorruptDatasetError(
                    FORMAT_ID, episode_path, "episode file must contain a JSON object"
                )
            record = self._build_episode(
                episode_index=episode_index,
                relative_file=PurePosixPath(str(relative_file).strip()).as_posix(),
                episode_document=episode_document,
                episode_path=episode_path,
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
        relative_file: str,
        episode_document: Mapping[str, Any],
        episode_path: Path,
        fps: float,
    ) -> _EpisodeRecord:
        document_index = episode_document.get("episode_index")
        if isinstance(document_index, bool) or document_index != episode_index:
            raise CorruptDatasetError(
                FORMAT_ID,
                episode_path,
                f"episode_index must equal manifest episode_index {episode_index}",
                field="episode_index",
            )
        instruction = require_nonempty_str(
            episode_document, "instruction", format_id=FORMAT_ID, path=episode_path
        )
        raw_frames = episode_document.get("frames")
        if not isinstance(raw_frames, list) or not raw_frames:
            raise CorruptDatasetError(
                FORMAT_ID,
                episode_path,
                "episode must declare a non-empty frames list",
                field="frames",
            )
        frames: list[EpisodeFrame] = []
        state_dimension: int | None = None
        action_dimension: int | None = None
        previous_timestamp: float | None = None
        for frame_position, raw_frame in enumerate(raw_frames):
            prefix = f"frames[{frame_position}]"
            if not isinstance(raw_frame, Mapping):
                raise CorruptDatasetError(
                    FORMAT_ID,
                    episode_path,
                    "frame entry must be an object",
                    field=prefix,
                )
            timestamp = finite_timestamp(
                raw_frame.get("timestamp"),
                format_id=FORMAT_ID,
                path=episode_path,
                field=f"{prefix}.timestamp",
            )
            if previous_timestamp is not None and timestamp < previous_timestamp:
                raise CorruptDatasetError(
                    FORMAT_ID,
                    episode_path,
                    "timestamps must be non-decreasing",
                    field=f"{prefix}.timestamp",
                )
            previous_timestamp = timestamp
            state = finite_vector(
                raw_frame.get("observation_state"),
                format_id=FORMAT_ID,
                path=episode_path,
                field=f"{prefix}.observation_state",
            )
            action = finite_vector(
                raw_frame.get("action"),
                format_id=FORMAT_ID,
                path=episode_path,
                field=f"{prefix}.action",
            )
            if state_dimension is None:
                state_dimension = len(state)
            elif len(state) != state_dimension:
                raise CorruptDatasetError(
                    FORMAT_ID,
                    episode_path,
                    f"observation_state dimension changed from {state_dimension} to {len(state)}",
                    field=f"{prefix}.observation_state",
                )
            if action_dimension is None:
                action_dimension = len(action)
            elif len(action) != action_dimension:
                raise CorruptDatasetError(
                    FORMAT_ID,
                    episode_path,
                    f"action dimension changed from {action_dimension} to {len(action)}",
                    field=f"{prefix}.action",
                )
            frames.append(
                EpisodeFrame(
                    frame_index=frame_position,
                    timestamp=round(timestamp, 6),
                    observation_state=[round(item, 6) for item in state],
                    action=[round(item, 6) for item in action],
                )
            )
        subtasks = self._parse_subtasks(
            episode_document,
            episode_path=episode_path,
            frame_count=len(frames),
            fps=fps,
        )
        length = len(frames)
        summary = EpisodeSummary(
            episode_index=episode_index,
            length=length,
            duration_seconds=round(length / fps, 6),
            tasks=[instruction],
            subtasks=subtasks,
            data_file=relative_file,
            video_files={},
            video_start_seconds={},
            video_end_seconds={},
        )
        return _EpisodeRecord(summary=summary, frames=tuple(frames))

    def _parse_subtasks(
        self,
        episode_document: Mapping[str, Any],
        *,
        episode_path: Path,
        frame_count: int,
        fps: float,
    ) -> list[EpisodeSubtask]:
        raw_subtasks = episode_document.get("subtasks", [])
        if raw_subtasks is None:
            raw_subtasks = []
        if not isinstance(raw_subtasks, list):
            raise CorruptDatasetError(
                FORMAT_ID,
                episode_path,
                "subtasks must be a list when provided",
                field="subtasks",
            )
        subtasks: list[EpisodeSubtask] = []
        for position, raw_subtask in enumerate(raw_subtasks):
            prefix = f"subtasks[{position}]"
            if not isinstance(raw_subtask, Mapping):
                raise CorruptDatasetError(
                    FORMAT_ID,
                    episode_path,
                    "subtask entry must be an object",
                    field=prefix,
                )
            start_frame = require_nonnegative_int(
                raw_subtask.get("start_frame"),
                format_id=FORMAT_ID,
                path=episode_path,
                field=f"{prefix}.start_frame",
            )
            end_frame = require_nonnegative_int(
                raw_subtask.get("end_frame"),
                format_id=FORMAT_ID,
                path=episode_path,
                field=f"{prefix}.end_frame",
            )
            if start_frame > end_frame or end_frame >= frame_count:
                raise CorruptDatasetError(
                    FORMAT_ID,
                    episode_path,
                    f"subtask frame range [{start_frame}, {end_frame}] is outside episode length {frame_count}",
                    field=prefix,
                )
            prompt = raw_subtask.get("prompt")
            if not isinstance(prompt, str) or not prompt.strip():
                raise CorruptDatasetError(
                    FORMAT_ID,
                    episode_path,
                    "subtask prompt must be non-empty text",
                    field=f"{prefix}.prompt",
                )
            skill = raw_subtask.get("skill")
            if skill is not None and (not isinstance(skill, str) or not skill.strip()):
                raise CorruptDatasetError(
                    FORMAT_ID,
                    episode_path,
                    "subtask skill must be non-empty text or null",
                    field=f"{prefix}.skill",
                )
            track = raw_subtask.get("track")
            if track is not None and (not isinstance(track, str) or not track.strip()):
                raise CorruptDatasetError(
                    FORMAT_ID,
                    episode_path,
                    "subtask track must be non-empty text or null",
                    field=f"{prefix}.track",
                )
            is_mistake = raw_subtask.get("is_mistake", False)
            if not isinstance(is_mistake, bool):
                raise CorruptDatasetError(
                    FORMAT_ID,
                    episode_path,
                    "subtask is_mistake must be a boolean",
                    field=f"{prefix}.is_mistake",
                )
            if not math.isfinite(fps) or fps <= 0:
                raise CorruptDatasetError(
                    FORMAT_ID, episode_path, "invalid fps for subtask timing", field="fps"
                )
            subtasks.append(
                EpisodeSubtask(
                    start_frame=start_frame,
                    end_frame=end_frame,
                    start_seconds=round(start_frame / fps, 6),
                    end_seconds=round(end_frame / fps, 6),
                    prompt=prompt.strip(),
                    skill=skill.strip() if isinstance(skill, str) else None,
                    track=track.strip() if isinstance(track, str) else None,
                    is_mistake=is_mistake,
                )
            )
        return subtasks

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
