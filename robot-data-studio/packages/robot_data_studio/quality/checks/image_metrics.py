"""Deterministic frame-content metrics shared by the quality checks.

Similarity is normalized mean absolute difference on downsampled grayscale
frames. It is a sampling-level proxy, not optical flow and not a model judgment.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np

SIMILARITY_GRID_WIDTH = 48
SIMILARITY_GRID_HEIGHT = 36
_MIN_VARIANCE = 1e-9


def frame_similarity(first: object, second: object) -> float | None:
    """Return ``1 - normalized MAD`` in [0, 1], or ``None`` when incomparable."""
    left = _gray_grid(first)
    right = _gray_grid(second)
    if left is None or right is None or left.shape != right.shape:
        return None
    difference = float(np.mean(np.abs(left - right)))
    return max(0.0, min(1.0, 1.0 - difference))


def frame_change(first: object, second: object) -> float | None:
    """Return the normalized frame-to-frame change in [0, 1]."""
    value = frame_similarity(first, second)
    return None if value is None else 1.0 - value


def frame_mean_squared_error(first: object, second: object) -> float | None:
    """Return raw mean squared error, matching the visual-quality freeze metric."""
    left = np.asarray(first)
    right = np.asarray(second)
    if left.shape != right.shape or left.size == 0:
        return None
    if not np.all(np.isfinite(left)) or not np.all(np.isfinite(right)):
        return None
    difference = left.astype(np.float64) - right.astype(np.float64)
    return float(np.mean(difference * difference))


def pearson_correlation(first: Sequence[float], second: Sequence[float]) -> float | None:
    """Return the Pearson correlation, or ``None`` for degenerate input."""
    if len(first) != len(second) or len(first) < 2:
        return None
    left = np.asarray(first, dtype=np.float64)
    right = np.asarray(second, dtype=np.float64)
    if float(np.std(left)) < _MIN_VARIANCE or float(np.std(right)) < _MIN_VARIANCE:
        return None
    correlation = float(np.corrcoef(left, right)[0, 1])
    return correlation if math.isfinite(correlation) else None


def _gray_grid(image: object) -> np.ndarray | None:
    array = np.asarray(image)
    if array.ndim == 2:
        values = array
    elif array.ndim == 3 and array.shape[2] >= 3:
        values = array[:, :, 0] * 0.299 + array[:, :, 1] * 0.587 + array[:, :, 2] * 0.114
    else:
        return None
    if values.size == 0 or not np.all(np.isfinite(values)):
        return None
    values = values.astype(np.float64)
    if array.dtype == np.uint8 or float(np.max(values)) > 1.0:
        values = values / 255.0
    return _block_mean(values)


def _block_mean(values: np.ndarray) -> np.ndarray:
    height, width = values.shape
    rows = min(SIMILARITY_GRID_HEIGHT, height)
    columns = min(SIMILARITY_GRID_WIDTH, width)
    row_edges = np.linspace(0, height, rows + 1).astype(int)
    column_edges = np.linspace(0, width, columns + 1).astype(int)
    row_totals = np.add.reduceat(values, row_edges[:-1], axis=0)
    row_counts = np.diff(row_edges).astype(np.float64)
    row_means = row_totals / row_counts[:, None]
    column_totals = np.add.reduceat(row_means, column_edges[:-1], axis=1)
    column_counts = np.diff(column_edges).astype(np.float64)
    return column_totals / column_counts[None, :]
