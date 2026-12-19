"""Deterministic fixture builder for the RoboDojo real-robot HDF5 adapter tests."""

from __future__ import annotations

import io
from pathlib import Path

import h5py
import numpy as np
from PIL import Image

SIGNAL_FIELDS: tuple[tuple[str, int], ...] = (
    ("left_arm_joint_states", 6),
    ("left_ee_joint_states", 1),
    ("left_ee_poses", 7),
    ("right_arm_joint_states", 6),
    ("right_ee_joint_states", 1),
    ("right_ee_poses", 7),
)
SIGNAL_DIMENSION = sum(width for _, width in SIGNAL_FIELDS)
DEFAULT_CAMERAS = ("cam_head", "cam_left_wrist", "cam_right_wrist")


def make_jpeg(width: int = 16, height: int = 16, seed: int = 0) -> bytes:
    image = Image.new("RGB", (width, height))
    pixels = image.load()
    for y in range(height):
        for x in range(width):
            pixels[x, y] = (
                (seed * 37 + x * 11) % 256,
                (seed * 53 + y * 13) % 256,
                (seed * 71 + x * 3 + y * 5) % 256,
            )
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=75)
    return buffer.getvalue()


def expected_signal_vector(group_name: str, frame_index: int) -> list[float]:
    base = 0.0 if group_name == "state" else 100.0
    return [base + column + frame_index * 0.25 for column in range(SIGNAL_DIMENSION)]


def signal_array(group_name: str, length: int) -> np.ndarray:
    return np.asarray(
        [
            expected_signal_vector(group_name, frame_index)
            for frame_index in range(length)
        ],
        dtype=np.float64,
    )


def write_robodojo_episode(
    path: Path,
    *,
    length: int = 3,
    fps: float = 25.0,
    instruction: str = "Hang the mugs on the mug rack.",
    version: str = "v1.0",
    cameras: tuple[str, ...] = DEFAULT_CAMERAS,
    width: int = 16,
    height: int = 16,
    seed: int = 0,
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with h5py.File(path, "w") as file:
        file.create_dataset("data_format_version", data=version.encode("utf-8"))
        file.create_dataset("instruction", data=instruction.encode("utf-8"))
        additional = file.create_group("additional_info")
        frequency = np.int64(int(fps)) if float(fps).is_integer() else np.float64(fps)
        additional.create_dataset("frequency", data=frequency)
        for group_name in ("state", "action"):
            group = file.create_group(group_name)
            values = signal_array(group_name, length)
            offset = 0
            for name, field_width in SIGNAL_FIELDS:
                group.create_dataset(
                    name,
                    data=values[:, offset : offset + field_width],
                )
                offset += field_width
        vision = file.create_group("vision")
        for camera_index, camera in enumerate(cameras):
            group = vision.create_group(camera)
            payloads = [
                make_jpeg(
                    width=width,
                    height=height,
                    seed=seed + camera_index * 1000 + frame_index,
                )
                for frame_index in range(length)
            ]
            max_length = max(len(payload) for payload in payloads)
            group.create_dataset(
                "colors",
                data=np.asarray(payloads, dtype=f"S{max_length}"),
            )
            group.create_dataset(
                "shape",
                data=np.asarray([height, width, 3], dtype=np.int64),
            )
    return path


def write_robodojo_fixture(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    write_robodojo_episode(
        root / "episode_0000000.hdf5",
        length=3,
        instruction="Hang the mugs on the mug rack.",
        seed=0,
    )
    write_robodojo_episode(
        root / "episode_0000001.hdf5",
        length=4,
        instruction="Hang the second mug.",
        seed=10,
    )
    return root
