"""Shared validation helpers for the demonstration dataset adapters."""

from __future__ import annotations

import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from robot_data_studio.formats.contract import (
    CorruptDatasetError,
    UnsupportedAdapterVersionError,
)


def validate_manifest_envelope(
    document: Mapping[str, Any],
    *,
    format_id: str,
    format_version: str,
    manifest_version: int,
    path: Path,
) -> None:
    declared_format = document.get("format")
    if not isinstance(declared_format, str) or not declared_format.strip():
        raise CorruptDatasetError(
            format_id, path, "missing required format identifier", field="format"
        )
    if declared_format.strip() != format_id:
        raise CorruptDatasetError(
            format_id,
            path,
            f"expected format {format_id!r}, found {declared_format!r}",
            field="format",
        )

    declared_version = document.get("format_version")
    if not isinstance(declared_version, str) or not declared_version.strip():
        raise CorruptDatasetError(
            format_id,
            path,
            "missing required format_version",
            field="format_version",
        )
    if declared_version.strip() != format_version:
        raise UnsupportedAdapterVersionError(
            format_id, path, format_version, declared_version.strip()
        )

    declared_manifest_version = document.get("manifest_version")
    if isinstance(declared_manifest_version, bool) or not isinstance(
        declared_manifest_version, int
    ):
        raise CorruptDatasetError(
            format_id,
            path,
            "manifest_version must be an integer",
            field="manifest_version",
        )
    if declared_manifest_version != manifest_version:
        raise CorruptDatasetError(
            format_id,
            path,
            f"unsupported manifest_version {declared_manifest_version}; "
            f"expected {manifest_version}",
            field="manifest_version",
        )


def require_nonempty_str(
    document: Mapping[str, Any],
    field: str,
    *,
    format_id: str,
    path: Path,
) -> str:
    value = document.get(field)
    if not isinstance(value, str) or not value.strip():
        raise CorruptDatasetError(
            format_id,
            path,
            "must be non-empty text",
            field=field,
        )
    return value.strip()


def require_positive_finite_number(
    document: Mapping[str, Any],
    field: str,
    *,
    format_id: str,
    path: Path,
) -> float:
    value = document.get(field)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CorruptDatasetError(
            format_id, path, "must be a positive finite number", field=field
        )
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise CorruptDatasetError(
            format_id, path, "must be a positive finite number", field=field
        )
    return number


def require_nonnegative_int(
    value: object,
    *,
    format_id: str,
    path: Path,
    field: str,
) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise CorruptDatasetError(
            format_id, path, "must be a non-negative integer", field=field
        )
    return value


def require_string_list(
    document: Mapping[str, Any],
    field: str,
    *,
    format_id: str,
    path: Path,
) -> list[str]:
    value = document.get(field)
    if not isinstance(value, list) or not value:
        raise CorruptDatasetError(
            format_id, path, "must be a non-empty list of strings", field=field
        )
    cleaned: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            raise CorruptDatasetError(
                format_id,
                path,
                "entries must be non-empty strings",
                field=f"{field}[{index}]",
            )
        text = item.strip()
        if text in cleaned:
            raise CorruptDatasetError(
                format_id,
                path,
                f"duplicate entry {text!r}",
                field=f"{field}[{index}]",
            )
        cleaned.append(text)
    return cleaned


def require_features(
    document: Mapping[str, Any],
    field: str,
    *,
    format_id: str,
    path: Path,
    required_keys: tuple[str, ...] = (),
) -> dict[str, dict[str, Any]]:
    value = document.get(field)
    if not isinstance(value, Mapping) or not value:
        raise CorruptDatasetError(
            format_id, path, "must be a non-empty object", field=field
        )
    features: dict[str, dict[str, Any]] = {}
    for key, descriptor in value.items():
        if not isinstance(key, str) or not key.strip():
            raise CorruptDatasetError(
                format_id, path, "feature names must be non-empty text", field=field
            )
        if not isinstance(descriptor, Mapping) or not descriptor:
            raise CorruptDatasetError(
                format_id,
                path,
                f"feature descriptor for {key!r} must be a non-empty object",
                field=f"{field}.{key}",
            )
        features[key.strip()] = dict(descriptor)
    for key in required_keys:
        if key not in features:
            raise CorruptDatasetError(
                format_id,
                path,
                f"missing required feature descriptor {key!r}",
                field=f"{field}.{key}",
            )
    return features


def finite_vector(
    value: object,
    *,
    format_id: str,
    path: Path,
    field: str,
) -> list[float]:
    if not isinstance(value, (list, tuple)) or not value:
        raise CorruptDatasetError(
            format_id, path, "must be a non-empty numeric vector", field=field
        )
    numbers: list[float] = []
    for index, item in enumerate(value):
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise CorruptDatasetError(
                format_id,
                path,
                "vector entries must be finite numbers",
                field=f"{field}[{index}]",
            )
        number = float(item)
        if not math.isfinite(number):
            raise CorruptDatasetError(
                format_id,
                path,
                "vector entries must be finite numbers",
                field=f"{field}[{index}]",
            )
        numbers.append(number)
    return numbers


def finite_timestamp(
    value: object,
    *,
    format_id: str,
    path: Path,
    field: str,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CorruptDatasetError(
            format_id, path, "timestamp must be a finite non-negative number", field=field
        )
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise CorruptDatasetError(
            format_id, path, "timestamp must be a finite non-negative number", field=field
        )
    return number
