from __future__ import annotations

import fnmatch
import re
from pathlib import Path

import h5py
import numpy as np
from pydantic import BaseModel, Field

from robot_data_studio.formats.hdf5 import NotHDF5Profile, _as_float_list
from robot_data_studio.lerobot.models import DatasetMetadata, EpisodeFrame, EpisodeSummary

FIELDMAP_FILENAME = "fieldmap.json"


def _natural_key(value: str) -> list[tuple[int, object]]:
    """demo_2 排在 demo_10 前面: 纯字典序会把 10 排到 2 前面。"""
    return [
        (0, int(part)) if part.isdigit() else (1, part)
        for part in re.split(r"(\d+)", value)
    ]


class HDF5FieldMapping(BaseModel):
    """私有 HDF5 的字段映射, 以 sidecar 形式存放, 绝不改动原始采集文件。

    覆盖两种常见排布:
    - 一文件一集: ``episode_glob`` 在 root 下匹配, 多个模式用逗号分隔;
    - 一文件多集: ``episode_group`` 指向文件内的组通配(如 ``data/demo_*``)。
    """

    version: int = 1
    episode_glob: str = "**/*.hdf5,**/*.h5"
    episode_group: str | None = None
    action_dataset: str = "action"
    state_dataset: str | None = None
    timestamp_dataset: str | None = None
    image_dataset: str | None = None
    fps: float = Field(default=30.0, gt=0)
    robot_type: str = "unknown"


def fieldmap_path(root: str | Path) -> Path:
    """目录数据集 -> <root>/fieldmap.json;单文件数据集 -> <root>.fieldmap.json。"""
    path = Path(root).expanduser()
    if path.is_dir():
        return path / FIELDMAP_FILENAME
    return path.with_name(f"{path.name}.fieldmap.json")


def load_field_mapping(root: str | Path) -> HDF5FieldMapping | None:
    path = fieldmap_path(root)
    if not path.is_file():
        return None
    try:
        return HDF5FieldMapping.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def save_field_mapping(root: str | Path, mapping: HDF5FieldMapping) -> Path:
    path = fieldmap_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(mapping.model_dump_json(indent=2), encoding="utf-8")
    return path


class MappedHDF5DatasetAdapter:
    """按 sidecar 字段映射读取任意排布的 HDF5, 无需为每款机器人写解析代码。"""

    format_id = "mapped_hdf5"

    def __init__(self, root: str | Path, mapping: HDF5FieldMapping | None = None) -> None:
        self.root = Path(root).expanduser().resolve()
        self.mapping = mapping or load_field_mapping(self.root)
        if self.mapping is None:
            raise NotHDF5Profile(f"No field map found for {self.root}")
        targets = self._episode_targets()
        if not targets:
            raise NotHDF5Profile(f"Field map matches no episodes under {self.root}")
        # 先验一次动作字段: 否则坏映射会一路静默走到"0 帧数据集"。
        self._require_action_dataset(targets[0])

    def _require_action_dataset(self, target: tuple[Path, str | None]) -> None:
        assert self.mapping is not None
        file_path, group_path = target
        try:
            with h5py.File(file_path, "r") as file:
                handle = file[group_path] if group_path else file
                handle[self.mapping.action_dataset].shape
        except (OSError, KeyError) as error:
            raise NotHDF5Profile(
                f"Action dataset {self.mapping.action_dataset!r} is not readable in {file_path}: {error}"
            ) from error

    @classmethod
    def probe(cls, root: str | Path) -> bool:
        path = Path(root).expanduser().resolve()
        mapping = load_field_mapping(path)
        if mapping is None:
            return False
        try:
            return bool(cls(path, mapping)._episode_targets())
        except (OSError, KeyError, ValueError):
            return False

    def _episode_targets(self) -> list[tuple[Path, str | None]]:
        assert self.mapping is not None
        mapping = self.mapping
        if mapping.episode_group:
            if not self.root.is_file():
                return []
            parent_path, _, leaf = mapping.episode_group.rpartition("/")
            try:
                with h5py.File(self.root, "r") as file:
                    parent = file[parent_path] if parent_path else file
                    names = sorted(
                        (name for name in parent.keys() if fnmatch.fnmatch(name, leaf)),
                        key=_natural_key,
                    )
            except (OSError, KeyError):
                return []
            return [
                (self.root, f"{parent_path}/{name}" if parent_path else name) for name in names
            ]

        if self.root.is_file():
            return [(self.root, None)]
        seen: dict[Path, None] = {}
        for pattern in mapping.episode_glob.split(","):
            pattern = pattern.strip()
            if not pattern:
                continue
            for path in self.root.glob(pattern):
                if path.is_file():
                    seen[path] = None
        files = sorted(seen, key=lambda path: _natural_key(str(path.relative_to(self.root))))
        return [(path, None) for path in files]

    def _open_episode(self, episode_index: int) -> tuple[h5py.File, h5py.Group | h5py.File]:
        targets = self._episode_targets()
        if episode_index < 0 or episode_index >= len(targets):
            raise KeyError(f"Episode {episode_index} not found")
        file_path, group_path = targets[episode_index]
        file = h5py.File(file_path, "r")
        return file, (file[group_path] if group_path else file)

    def metadata(self) -> DatasetMetadata:
        assert self.mapping is not None
        mapping = self.mapping
        episodes = self.list_episodes()
        features: dict[str, dict] = {
            "observation.state": {"dtype": "float32", "source": mapping.state_dataset},
            "action": {"dtype": "float32", "source": mapping.action_dataset},
        }
        if mapping.image_dataset:
            # 只登记路径不做 video_keys: 同目录下没有 mp4, 下游解码会失败。
            features["hdf5.image"] = {"dtype": "uint8", "source": mapping.image_dataset}
        return DatasetMetadata(
            path=str(self.root),
            format=self.format_id,
            version=f"fieldmap_v{mapping.version}",
            robot_type=mapping.robot_type,
            total_episodes=len(episodes),
            total_frames=sum(episode.length for episode in episodes),
            fps=mapping.fps,
            video_keys=[],
            scalar_keys=["observation.state", "action"],
            features=features,
        )

    def list_episodes(self, limit: int | None = None) -> list[EpisodeSummary]:
        assert self.mapping is not None
        mapping = self.mapping
        summaries: list[EpisodeSummary] = []
        for index, (file_path, group_path) in enumerate(self._episode_targets()):
            # 读不出来也要占一个位: 否则 list_episodes 的下标会和 _episode_targets 错位。
            try:
                with h5py.File(file_path, "r") as file:
                    handle = file[group_path] if group_path else file
                    shape = handle[mapping.action_dataset].shape
            except (OSError, KeyError):
                shape = ()
            length = int(shape[0]) if len(shape) else 0
            summaries.append(
                EpisodeSummary(
                    episode_index=index,
                    length=length,
                    duration_seconds=length / mapping.fps,
                    tasks=[],
                    data_file=group_path or str(file_path),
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
        assert self.mapping is not None
        mapping = self.mapping
        file, handle = self._open_episode(episode_index)
        try:
            actions = self._series(handle, mapping.action_dataset)
            if actions is None:
                raise KeyError(
                    f"Action dataset {mapping.action_dataset!r} not found in {file.filename}"
                )
            if mapping.state_dataset:
                states = self._series(handle, mapping.state_dataset)
                states = actions if states is None else states
            else:
                states = actions
            timestamps = (
                self._series(handle, mapping.timestamp_dataset)
                if mapping.timestamp_dataset
                else None
            )
            if timestamps is None:
                timestamps = np.arange(actions.shape[0], dtype=np.float64) / mapping.fps
            else:
                timestamps = timestamps.reshape(-1)
        finally:
            file.close()
        frame_count = min(actions.shape[0], states.shape[0], timestamps.shape[0])
        return [
            EpisodeFrame(
                frame_index=index,
                timestamp=round(float(timestamps[index]), 6),
                observation_state=_as_float_list(states[index]),
                action=_as_float_list(actions[index]),
            )
            for index in range(frame_count)
        ]

    @staticmethod
    def _series(handle: h5py.Group, dataset_path: str) -> np.ndarray | None:
        try:
            array = np.asarray(handle[dataset_path], dtype=np.float64)
        except (OSError, KeyError, TypeError, ValueError):
            return None
        return array.reshape(-1, 1) if array.ndim == 1 else array
