"""Sparse block-matching optical flow over already decoded video frames."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np


@dataclass(frozen=True)
class OpticalFlowEvidence:
    status: Literal["available", "indeterminate", "unavailable"]
    source: str
    sampled_pairs: int
    evaluated_vectors: int
    expected_vectors: int
    coverage: float
    mean_magnitude_px: float | None
    moving_fraction: float | None
    motion_detected: bool | None
    motion_threshold_px: float
    reason: str | None = None

    def as_dict(self) -> dict[str, object]:
        return {
            "status": self.status,
            "source": self.source,
            "sampled_pairs": self.sampled_pairs,
            "evaluated_vectors": self.evaluated_vectors,
            "expected_vectors": self.expected_vectors,
            "coverage": self.coverage,
            "mean_magnitude_px": self.mean_magnitude_px,
            "moving_fraction": self.moving_fraction,
            "motion_detected": self.motion_detected,
            "motion_threshold_px": self.motion_threshold_px,
            "reason": self.reason,
        }


def estimate_optical_flow(
    frames: Sequence[object],
    *,
    motion_threshold_px: float = 0.75,
    minimum_coverage: float = 0.5,
    patch_radius: int = 2,
    search_radius: int = 3,
    grid_step: int = 24,
) -> OpticalFlowEvidence:
    """Estimate sparse local displacement with normalized block matching.

    Frames must be decoded image arrays. No container metadata is used as motion
    evidence. Textureless or insufficient samples remain indeterminate.
    """
    if not math.isfinite(motion_threshold_px) or motion_threshold_px < 0:
        raise ValueError("motion_threshold_px must be finite and non-negative")
    if not 0 <= minimum_coverage <= 1:
        raise ValueError("minimum_coverage must be in [0, 1]")
    if patch_radius < 1 or search_radius < 1 or grid_step < 1:
        raise ValueError("patch_radius, search_radius and grid_step must be positive")

    images = [_grayscale(frame) for frame in frames]
    if len(images) < 2:
        return _unavailable(motion_threshold_px, "fewer than two decoded frames", len(images) - 1)
    shape = images[0].shape
    if min(shape) <= 2 * (patch_radius + search_radius):
        return _unavailable(motion_threshold_px, "decoded frames are too small", len(images) - 1)
    if any(image.shape != shape for image in images):
        return _unavailable(motion_threshold_px, "decoded frame dimensions differ", len(images) - 1)

    ys = range(patch_radius + search_radius, shape[0] - patch_radius - search_radius, grid_step)
    xs = range(patch_radius + search_radius, shape[1] - patch_radius - search_radius, grid_step)
    centers = tuple((y, x) for y in ys for x in xs)
    expected = len(centers) * (len(images) - 1)
    if not centers:
        return _unavailable(motion_threshold_px, "no valid flow sample locations", len(images) - 1)

    magnitudes: list[float] = []
    for first, second in zip(images, images[1:], strict=False):
        for y, x in centers:
            patch = first[y - patch_radius : y + patch_radius + 1,
                          x - patch_radius : x + patch_radius + 1]
            if float(np.std(patch)) < 2.0:
                continue
            best_cost: float | None = None
            second_cost: float | None = None
            best_offset = (0, 0)
            for dy in range(-search_radius, search_radius + 1):
                for dx in range(-search_radius, search_radius + 1):
                    candidate = second[
                        y + dy - patch_radius : y + dy + patch_radius + 1,
                        x + dx - patch_radius : x + dx + patch_radius + 1,
                    ]
                    cost = float(np.mean(np.abs(patch - candidate)))
                    if best_cost is None or cost < best_cost:
                        second_cost = best_cost
                        best_cost = cost
                        best_offset = (dy, dx)
                    elif second_cost is None or cost < second_cost:
                        second_cost = cost
            if best_cost is None:
                continue
            if second_cost is not None and second_cost - best_cost < 0.25:
                continue
            dy, dx = best_offset
            magnitudes.append(math.hypot(dx, dy))

    evaluated = len(magnitudes)
    coverage = evaluated / expected if expected else 0.0
    if coverage < minimum_coverage:
        return OpticalFlowEvidence(
            "indeterminate", "decoded_frame_block_matching", len(images) - 1,
            evaluated, expected, coverage, None, None, None, motion_threshold_px,
            "texture coverage is below the configured minimum",
        )
    moving = sum(magnitude >= motion_threshold_px for magnitude in magnitudes)
    return OpticalFlowEvidence(
        "available",
        "decoded_frame_block_matching",
        len(images) - 1,
        evaluated,
        expected,
        coverage,
        sum(magnitudes) / evaluated,
        moving / evaluated,
        moving / evaluated >= 0.1,
        motion_threshold_px,
    )


def _grayscale(frame: object) -> np.ndarray:
    image = np.asarray(frame)
    if image.ndim == 3:
        image = np.mean(image[..., :3], axis=2)
    if image.ndim != 2 or not np.issubdtype(image.dtype, np.number):
        raise ValueError("decoded frame must be a numeric grayscale or RGB image")
    result = image.astype(np.float32)
    if not np.isfinite(result).all():
        raise ValueError("decoded frame contains non-finite pixel values")
    return result


def _unavailable(threshold: float, reason: str, sampled_pairs: int) -> OpticalFlowEvidence:
    return OpticalFlowEvidence(
        "unavailable", "decoded_frame_block_matching", max(0, sampled_pairs),
        0, 0, 0.0, None, None, None, threshold, reason,
    )
