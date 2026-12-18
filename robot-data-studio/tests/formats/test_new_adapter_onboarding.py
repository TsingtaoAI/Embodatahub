from __future__ import annotations

import json
import math
from collections.abc import Mapping
from pathlib import Path

import pytest
from robot_data_studio.formats import (
    ADAPTER_CONTRACT_VERSION,
    ContractNotFoundError,
    CorruptDatasetError,
    FormatRegistry,
    UnsupportedAdapterVersionError,
    read_json_document,
    validate_required_sidecars,
)
from robot_data_studio.lerobot.models import (
    DatasetMetadata,
    EpisodeFrame,
    EpisodeSummary,
)

from tests.formats.adapter_contract_suite import run_adapter_contract_suite

FORMAT_ID = "example_demo"
FORMAT_VERSION = "1.0"
MANIFEST_NAME = "example.manifest.json"


def _write_fixture(root: Path) -> Path:
    root.mkdir(parents=True)
    manifest = {
        "format": FORMAT_ID,
        "format_version": FORMAT_VERSION,
        "manifest_version": 1,
        "robot_type": "example_arm",
        "fps": 10.0,
        "features": {
            "observation.state": {"dtype": "float32", "shape": [2]},
            "action": {"dtype": "float32", "shape": [2]},
        },
        "scalar_keys": ["observation.state", "action"],
        "episodes": [
            {
                "episode_index": 0,
                "instruction": "move the example arm",
                "frames": [
                    {
                        "timestamp": 0.0,
                        "observation_state": [0.0, 0.1],
                        "action": [0.1, 0.2],
                    },
                    {
                        "timestamp": 0.1,
                        "observation_state": [0.1, 0.2],
                        "action": [0.2, 0.3],
                    },
                ],
            }
        ],
    }
    (root / MANIFEST_NAME).write_text(json.dumps(manifest), encoding="utf-8")
    return root


EXAMPLE_CONTRACT = {
    "format_identity": {
        "format_id": FORMAT_ID,
        "format_version": FORMAT_VERSION,
        "contract_version": ADAPTER_CONTRACT_VERSION,
    },
    "capabilities": {
        "can_import": True,
        "can_export": False,
        "supports_frames": True,
        "supports_video": False,
        "supports_subtasks": False,
    },
    "validation_rules": [
        {
            "rule_id": "manifest_valid",
            "description": "example.manifest.json is readable and declares valid inline frames",
            "severity": "error",
        }
    ],
    "normalized_metadata": {
        "field_sources": {
            "path": "resolved dataset root",
            "format": "contract identity format_id",
            "version": "contract identity format_version",
            "robot_type": "manifest.robot_type",
            "total_episodes": "validated manifest.episodes count",
            "total_frames": "sum of validated inline frame counts",
            "fps": "manifest.fps",
            "video_keys": "empty list because supports_video is false",
            "scalar_keys": "manifest.scalar_keys",
            "features": "manifest.features descriptors",
        }
    },
    "sidecar_requirements": [
        {
            "name": "example_manifest",
            "path": MANIFEST_NAME,
            "required": True,
            "description": "example dataset manifest",
            "schema_version": "1",
        }
    ],
}


class ExampleDemoAdapter:
    """Minimal adapter written against the public contract without core edits."""

    format_id = FORMAT_ID
    label = "Example demonstration dataset"
    profile = "example_demo"
    contract = EXAMPLE_CONTRACT

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()
        self._metadata = DatasetMetadata(path="", format="", version="", robot_type="",
                                         total_episodes=0, total_frames=0, fps=0.0,
                                         video_keys=[], scalar_keys=[], features={})
        self._episodes: list[EpisodeSummary] = []
        self._frames: dict[int, list[EpisodeFrame]] = {}
        self._load()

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

    def _load(self) -> None:
        contract = self.adapter_contract_model()
        sidecars = validate_required_sidecars(contract, self.root)
        manifest_path = sidecars["example_manifest"]
        document = read_json_document(manifest_path, format_id=FORMAT_ID)
        if not isinstance(document, Mapping):
            raise CorruptDatasetError(FORMAT_ID, manifest_path, "manifest must be an object")
        declared_format = document.get("format")
        if declared_format != FORMAT_ID:
            raise CorruptDatasetError(
                FORMAT_ID, manifest_path, f"expected format {FORMAT_ID!r}", field="format"
            )
        declared_version = document.get("format_version")
        if declared_version != FORMAT_VERSION:
            raise UnsupportedAdapterVersionError(
                FORMAT_ID, manifest_path, FORMAT_VERSION, declared_version
            )
        if document.get("manifest_version") != 1:
            raise CorruptDatasetError(
                FORMAT_ID, manifest_path, "manifest_version must be 1", field="manifest_version"
            )
        robot_type = document.get("robot_type")
        if not isinstance(robot_type, str) or not robot_type.strip():
            raise CorruptDatasetError(
                FORMAT_ID, manifest_path, "must be non-empty text", field="robot_type"
            )
        fps = document.get("fps")
        if isinstance(fps, bool) or not isinstance(fps, (int, float)):
            raise CorruptDatasetError(
                FORMAT_ID, manifest_path, "must be a positive number", field="fps"
            )
        fps_value = float(fps)
        if not math.isfinite(fps_value) or fps_value <= 0:
            raise CorruptDatasetError(
                FORMAT_ID, manifest_path, "must be a positive number", field="fps"
            )
        features = document.get("features")
        if not isinstance(features, Mapping):
            raise CorruptDatasetError(
                FORMAT_ID, manifest_path, "must be an object", field="features"
            )
        scalar_keys = document.get("scalar_keys")
        if not isinstance(scalar_keys, list):
            raise CorruptDatasetError(
                FORMAT_ID, manifest_path, "must be a list", field="scalar_keys"
            )
        raw_episodes = document.get("episodes")
        if not isinstance(raw_episodes, list) or not raw_episodes:
            raise CorruptDatasetError(
                FORMAT_ID, manifest_path, "must be a non-empty list", field="episodes"
            )
        episodes: list[EpisodeSummary] = []
        frames_by_episode: dict[int, list[EpisodeFrame]] = {}
        seen_indices: set[int] = set()
        for position, entry in enumerate(raw_episodes):
            prefix = f"episodes[{position}]"
            if not isinstance(entry, Mapping):
                raise CorruptDatasetError(
                    FORMAT_ID, manifest_path, "episode entry must be an object", field=prefix
                )
            episode_index = entry.get("episode_index")
            if (
                isinstance(episode_index, bool)
                or not isinstance(episode_index, int)
                or episode_index < 0
                or episode_index in seen_indices
            ):
                raise CorruptDatasetError(
                    FORMAT_ID,
                    manifest_path,
                    "must be a unique non-negative integer",
                    field=f"{prefix}.episode_index",
                )
            seen_indices.add(episode_index)
            instruction = entry.get("instruction")
            if not isinstance(instruction, str) or not instruction.strip():
                raise CorruptDatasetError(
                    FORMAT_ID,
                    manifest_path,
                    "must be non-empty text",
                    field=f"{prefix}.instruction",
                )
            raw_frames = entry.get("frames")
            if not isinstance(raw_frames, list) or not raw_frames:
                raise CorruptDatasetError(
                    FORMAT_ID,
                    manifest_path,
                    "must be a non-empty list",
                    field=f"{prefix}.frames",
                )
            frames: list[EpisodeFrame] = []
            previous_timestamp: float | None = None
            for frame_position, raw_frame in enumerate(raw_frames):
                frame_prefix = f"{prefix}.frames[{frame_position}]"
                if not isinstance(raw_frame, Mapping):
                    raise CorruptDatasetError(
                        FORMAT_ID,
                        manifest_path,
                        "frame entry must be an object",
                        field=frame_prefix,
                    )
                timestamp = raw_frame.get("timestamp")
                state = raw_frame.get("observation_state")
                action = raw_frame.get("action")
                if (
                    isinstance(timestamp, bool)
                    or not isinstance(timestamp, (int, float))
                    or not math.isfinite(float(timestamp))
                    or float(timestamp) < 0
                ):
                    raise CorruptDatasetError(
                        FORMAT_ID,
                        manifest_path,
                        "timestamp must be finite and non-negative",
                        field=f"{frame_prefix}.timestamp",
                    )
                timestamp_value = float(timestamp)
                if previous_timestamp is not None and timestamp_value < previous_timestamp:
                    raise CorruptDatasetError(
                        FORMAT_ID,
                        manifest_path,
                        "timestamps must be non-decreasing",
                        field=f"{frame_prefix}.timestamp",
                    )
                previous_timestamp = timestamp_value
                for field_name, vector in (
                    ("observation_state", state),
                    ("action", action),
                ):
                    if not isinstance(vector, list) or not vector:
                        raise CorruptDatasetError(
                            FORMAT_ID,
                            manifest_path,
                            "must be a non-empty numeric list",
                            field=f"{frame_prefix}.{field_name}",
                        )
                    for vector_index, item in enumerate(vector):
                        if (
                            isinstance(item, bool)
                            or not isinstance(item, (int, float))
                            or not math.isfinite(float(item))
                        ):
                            raise CorruptDatasetError(
                                FORMAT_ID,
                                manifest_path,
                                "must contain finite numbers",
                                field=f"{frame_prefix}.{field_name}[{vector_index}]",
                            )
                frames.append(
                    EpisodeFrame(
                        frame_index=frame_position,
                        timestamp=round(timestamp_value, 6),
                        observation_state=[round(float(item), 6) for item in state],
                        action=[round(float(item), 6) for item in action],
                    )
                )
            frames_by_episode[episode_index] = frames
            episodes.append(
                EpisodeSummary(
                    episode_index=episode_index,
                    length=len(frames),
                    duration_seconds=round(len(frames) / fps_value, 6),
                    tasks=[instruction.strip()],
                    subtasks=[],
                    data_file=MANIFEST_NAME,
                    video_files={},
                    video_start_seconds={},
                    video_end_seconds={},
                )
            )
        episodes.sort(key=lambda item: item.episode_index)
        self._episodes = episodes
        self._frames = frames_by_episode
        self._metadata = DatasetMetadata(
            path=str(self.root),
            format=FORMAT_ID,
            version=FORMAT_VERSION,
            robot_type=robot_type.strip(),
            total_episodes=len(episodes),
            total_frames=sum(episode.length for episode in episodes),
            fps=fps_value,
            video_keys=[],
            scalar_keys=[str(item) for item in scalar_keys],
            features={str(key): dict(value) for key, value in features.items() if isinstance(value, Mapping)},
        )

    @classmethod
    def adapter_contract_model(cls):
        from robot_data_studio.formats import parse_adapter_contract

        return parse_adapter_contract(EXAMPLE_CONTRACT)

    def metadata(self) -> DatasetMetadata:
        return self._metadata.model_copy(deep=True)

    def list_episodes(self, limit: int | None = None) -> list[EpisodeSummary]:
        items = [episode.model_copy(deep=True) for episode in self._episodes]
        return items[:limit] if limit is not None else items

    def episode(self, episode_index: int) -> EpisodeSummary:
        for episode in self._episodes:
            if episode.episode_index == episode_index:
                return episode.model_copy(deep=True)
        raise KeyError(f"Episode {episode_index} not found")

    def read_episode_frames(self, episode_index: int) -> list[EpisodeFrame]:
        if episode_index not in self._frames:
            raise KeyError(f"Episode {episode_index} not found")
        return [frame.model_copy(deep=True) for frame in self._frames[episode_index]]


def test_new_adapter_follows_documented_path_without_core_changes(tmp_path: Path) -> None:
    fixture = _write_fixture(tmp_path / "example_fixture")
    with pytest.raises(ContractNotFoundError):
        FormatRegistry.default().adapter_contract(FORMAT_ID)

    result = run_adapter_contract_suite(
        ExampleDemoAdapter,
        fixture,
        tmp_path=tmp_path,
        expected_episode_count=1,
    )
    assert result.metadata.format == FORMAT_ID
    assert result.metadata.version == FORMAT_VERSION
    assert result.metadata.total_frames == 2
    assert result.episodes[0].tasks == ["move the example arm"]
    assert len(result.frames[0]) == 2

    registry = FormatRegistry(adapters=[ExampleDemoAdapter])
    assert registry.probe_dataset(fixture) == FORMAT_ID
    opened = registry.open_dataset(fixture)
    assert isinstance(opened, ExampleDemoAdapter)
    assert registry.capabilities(FORMAT_ID).supports_frames is True
