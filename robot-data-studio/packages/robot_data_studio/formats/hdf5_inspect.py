"""HDF5 结构探查: 只读 group/dataset 的 shape 与 dtype, 不解码任何数组荷载。"""

from __future__ import annotations

import re
from pathlib import Path

import h5py
import numpy as np
from pydantic import BaseModel, Field

from robot_data_studio.formats.mapped_hdf5 import (
    HDF5FieldMapping,
    fieldmap_path,
    load_field_mapping,
)

IMAGE_TOKENS = {"image", "images", "rgb", "cam", "camera", "color", "depth", "wrist"}

# 各角色的候选名, 靠前的优先。匹配规则: 路径相等, 或以 /pattern 结尾。
ROLE_PATTERNS: dict[str, tuple[str, ...]] = {
    "action": (
        "action",
        "actions",
        "ctrl",
        "control",
        "command",
        "right_arm_action",
        "left_arm_action",
    ),
    "state": (
        "observations/qpos",
        "obs/qpos",
        "observations/state",
        "obs/state",
        "observations/joint_positions",
        "obs/joint_positions",
        "joint_position",
        "joint_positions",
        "joint_pos",
        "states",
        "state",
        "qpos",
        "robot0_joint_pos",
        "position",
    ),
    "timestamp": (
        "observations/timestamp",
        "obs/timestamp",
        "timestamps",
        "timestamp",
        "time",
        "observations/time",
    ),
}


class HDF5Node(BaseModel):
    path: str
    kind: str
    shape: list[int] | None = None
    dtype: str | None = None
    attrs: dict[str, str] = Field(default_factory=dict)


class HDF5Structure(BaseModel):
    path: str
    inspected_file: str | None
    file_count: int
    truncated: bool
    nodes: list[HDF5Node]
    suggestions: dict[str, str | None]
    # 前端表单直接拿这份预填, 免得用户从零手写字段名。
    suggested_fieldmap: HDF5FieldMapping
    fieldmap_path: str
    existing_fieldmap: HDF5FieldMapping | None = None


def _hdf5_files(path: Path) -> list[Path]:
    if path.is_file():
        return [path]
    seen: dict[Path, None] = {}
    for pattern in ("**/*.hdf5", "**/*.h5"):
        for item in path.glob(pattern):
            if item.is_file():
                seen[item] = None
    return sorted(seen, key=lambda item: str(item.relative_to(path)))


def _to_text(value: object) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    if isinstance(value, np.ndarray):
        value = value.reshape(-1)[:4].tolist()
    text = str(value)
    return text if len(text) <= 120 else f"{text[:117]}..."


def _small_attrs(obj: h5py.Group | h5py.Dataset) -> dict[str, str]:
    attrs: dict[str, str] = {}
    for name in list(obj.attrs.keys())[:8]:
        try:
            attrs[str(name)] = _to_text(obj.attrs[name])
        except (OSError, TypeError, ValueError):
            continue
    return attrs


def _walk(file: h5py.File, max_nodes: int) -> tuple[list[HDF5Node], bool]:
    nodes: list[HDF5Node] = []
    stack: list[tuple[str, h5py.Group]] = [("", file)]
    while stack:
        prefix, group = stack.pop()
        try:
            names = sorted(group.keys())
        except (OSError, TypeError):
            continue
        for name in names:
            if len(nodes) >= max_nodes:
                return nodes, True
            child_path = f"{prefix}/{name}" if prefix else str(name)
            try:
                child = group[name]
            except (OSError, KeyError, TypeError):
                continue
            if isinstance(child, h5py.Group):
                nodes.append(HDF5Node(path=child_path, kind="group", attrs=_small_attrs(child)))
                stack.append((child_path, child))
            else:
                nodes.append(
                    HDF5Node(
                        path=child_path,
                        kind="dataset",
                        shape=list(child.shape),
                        dtype=str(child.dtype),
                        attrs=_small_attrs(child),
                    )
                )
    return nodes, False


def _pick(dataset_paths: list[str], patterns: tuple[str, ...]) -> str | None:
    """按候选名的优先级挑一个数据集路径。

    私有 schema 常把角色藏在同名组下(actions/cmd、robot/joint_position),
    所以除了整路径匹配, 还接受"某一层就叫这个名字"。
    """
    for pattern in patterns:
        for path in dataset_paths:
            if path == pattern:
                return path
        for path in dataset_paths:
            if path.endswith(f"/{pattern}"):
                return path
        for path in dataset_paths:
            if pattern in path.split("/"):
                return path
    return None


def _pick_image_prefix(dataset_paths: list[str]) -> str | None:
    for path in dataset_paths:
        segments = path.split("/")
        for index, segment in enumerate(segments):
            if segment.lower() in IMAGE_TOKENS:
                return "/".join(segments[: index + 1])
    return None


def _suggest(nodes: list[HDF5Node]) -> dict[str, str | None]:
    dataset_paths = sorted(node.path for node in nodes if node.kind == "dataset")
    suggestions: dict[str, str | None] = {
        role: _pick(dataset_paths, patterns) for role, patterns in ROLE_PATTERNS.items()
    }
    suggestions["image"] = _pick_image_prefix(dataset_paths)
    return suggestions


def _suggest_episode_glob(path: Path, files: list[Path]) -> str:
    if path.is_file() or not files:
        return "**/*.hdf5,**/*.h5"
    return f"**/*{files[0].suffix or '.hdf5'}"


def _suggest_episode_group(file: h5py.File) -> tuple[str, str] | None:
    """找出形如 data/demo_0, data/demo_1 ... 的兄弟组。

    返回 (通配模式, 首个实例的完整路径)。组模式下字段名是相对 episode 组而言的,
    所以除了 data/demo_* 还要拿到 data/demo_0, 才能把 data/demo_0/actions 剪回 actions。
    """
    found: list[tuple[str, str]] = []

    def collect(prefix: str, group: h5py.Group, depth: int) -> None:
        if depth > 3 or found:
            return
        try:
            children = [name for name in group.keys() if isinstance(group[name], h5py.Group)]
        except (OSError, KeyError, TypeError):
            return
        if len(children) > 1 and all(re.search(r"\d+", name) for name in children):
            heads = {re.sub(r"\d+", "", name) for name in children}
            if len(heads) == 1:
                head = heads.pop()
                pattern = f"{prefix}/{head}*" if prefix else f"{head}*"
                instance = f"{prefix}/{children[0]}" if prefix else children[0]
                found.append((pattern, instance))
                return
        for name in children:
            collect(f"{prefix}/{name}" if prefix else name, group[name], depth + 1)

    try:
        collect("", file, 0)
    except (OSError, KeyError, TypeError):
        return None
    return found[0] if found else None


def _relative_to_group(dataset_path: str | None, group_path: str) -> str | None:
    if dataset_path is None:
        return None
    prefix = f"{group_path}/"
    return dataset_path[len(prefix):] if dataset_path.startswith(prefix) else dataset_path


def suggest_field_mapping(path: Path, nodes: list[HDF5Node], file: h5py.File | None) -> HDF5FieldMapping:
    files = _hdf5_files(path)
    suggestions = _suggest(nodes)
    group = _suggest_episode_group(file) if file is not None else None
    if group:
        pattern, instance = group
        return HDF5FieldMapping(
            episode_group=pattern,
            action_dataset=_relative_to_group(suggestions["action"], instance) or "action",
            state_dataset=_relative_to_group(suggestions["state"], instance),
            timestamp_dataset=_relative_to_group(suggestions["timestamp"], instance),
            image_dataset=_relative_to_group(suggestions["image"], instance),
        )
    return HDF5FieldMapping(
        episode_glob=_suggest_episode_glob(path, files),
        action_dataset=suggestions["action"] or "action",
        state_dataset=suggestions["state"],
        timestamp_dataset=suggestions["timestamp"],
        image_dataset=suggestions["image"],
    )


def describe_hdf5(path: str | Path, max_nodes: int = 1500) -> HDF5Structure:
    root = Path(path).expanduser().resolve()
    if not root.exists():
        raise FileNotFoundError(f"Path does not exist: {root}")
    files = _hdf5_files(root)
    if not files:
        raise FileNotFoundError(f"No HDF5 file found under {root}")

    nodes: list[HDF5Node] = []
    truncated = False
    inspected: Path | None = None
    file: h5py.File | None = None
    suggestions: dict[str, str | None] = {}
    mapping: HDF5FieldMapping | None = None
    try:
        file = h5py.File(files[0], "r")
        nodes, truncated = _walk(file, max_nodes)
        nodes.sort(key=lambda node: node.path)
        inspected = files[0]
        suggestions = _suggest(nodes)
        mapping = suggest_field_mapping(root, nodes, file)
    except OSError as error:
        raise FileNotFoundError(f"Cannot open {files[0]}: {error}") from error
    finally:
        if file is not None:
            file.close()

    assert mapping is not None
    return HDF5Structure(
        path=str(root),
        inspected_file=str(inspected) if inspected else None,
        file_count=len(files),
        truncated=truncated,
        nodes=nodes,
        suggestions=suggestions,
        suggested_fieldmap=mapping,
        fieldmap_path=str(fieldmap_path(root)),
        existing_fieldmap=load_field_mapping(root),
    )
