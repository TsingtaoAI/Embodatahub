"""Registered MotionCore signal contracts and project-scoped storage."""

from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path
from typing import Any, Literal

SignalValueType = Literal["scalar", "vector"]
SignalDerivation = Literal["recorded", "distilled", "estimated"]
_SHA256 = re.compile(r"^[a-f0-9]{64}$")


class MotionCoreSignalStore:
    def __init__(self, project_artifact_dir: str | Path) -> None:
        self.root = Path(project_artifact_dir) / "motioncore-signals"
        self.registry_path = self.root / "registry.json"
        self.episodes_dir = self.root / "episodes"

    def register(
        self, name: str, *, value_type: str, derivation: str
    ) -> dict[str, str]:
        if not isinstance(name, str) or not name.startswith("mc.") or len(name) <= 3:
            raise ValueError("MotionCore signal name must use a non-empty mc.* name")
        if not isinstance(value_type, str) or value_type not in {"scalar", "vector"}:
            raise ValueError("value_type must be scalar or vector")
        if not isinstance(derivation, str) or derivation not in {
            "recorded",
            "distilled",
            "estimated",
        }:
            raise ValueError("unknown signal derivation")
        signals = self._read_registry()
        declaration = {"name": name, "value_type": value_type, "derivation": derivation}
        existing = signals.get(name)
        if existing is not None and existing != declaration:
            raise ValueError(f"MotionCore signal {name} is already registered differently")
        if existing is None:
            signals[name] = declaration
            self._write_json(self.registry_path, signals)
        return declaration

    def list_registered(self) -> list[dict[str, str]]:
        registered = self._read_registry()
        return [registered[name] for name in sorted(registered)]

    def import_episode(
        self,
        episode_index: int,
        *,
        frame_count: int,
        signals: list[dict[str, Any]],
        lineage: dict[str, Any],
    ) -> dict[str, Any]:
        if (
            not isinstance(episode_index, int)
            or isinstance(episode_index, bool)
            or episode_index < 0
            or not isinstance(frame_count, int)
            or frame_count < 1
        ):
            raise ValueError("episode index and frame count must be positive")
        if not isinstance(signals, list) or not signals:
            raise ValueError("at least one MotionCore signal is required")
        if not isinstance(lineage, dict):
            raise ValueError("MotionCore lineage is incomplete")
        self._validate_lineage(lineage)
        registered = self._read_registry()
        names: set[str] = set()
        normalized: dict[str, list[Any]] = {}
        for signal in signals:
            if not isinstance(signal, dict):
                raise ValueError("signal entries must be objects")
            if set(signal) != {"name", "values"}:
                raise ValueError("signal entries must contain only name and values")
            name = signal["name"]
            if not isinstance(name, str) or name not in registered:
                raise ValueError(f"MotionCore signal {name!r} is not registered")
            if name in names:
                raise ValueError(f"duplicate MotionCore signal {name}")
            names.add(name)
            values = signal["values"]
            if not isinstance(values, list) or len(values) != frame_count:
                raise ValueError(f"signal {name} must provide one value for each frame")
            self._validate_values(name, values, registered[name]["value_type"])
            normalized[name] = values

        path = self._episode_path(episode_index)
        previous = self._read_episode(path)
        overlap = names.intersection(previous["signals"])
        if overlap:
            raise ValueError(f"MotionCore signals already imported for episode: {sorted(overlap)}")
        payload = {
            "episode_index": episode_index,
            "frame_count": frame_count,
            "signals": {**previous["signals"], **normalized},
            "lineage": {**previous.get("lineage", {}), **lineage},
            "mode": lineage["mode"],
        }
        self._write_json(path, payload)
        return payload

    def episode(self, episode_index: int) -> dict[str, Any]:
        return self._read_episode(self._episode_path(episode_index))

    def _read_registry(self) -> dict[str, dict[str, str]]:
        if not self.registry_path.exists():
            return {}
        return json.loads(self.registry_path.read_text(encoding="utf-8"))

    def _episode_path(self, episode_index: int) -> Path:
        return self.episodes_dir / f"episode-{episode_index}.json"

    @staticmethod
    def _read_episode(path: Path) -> dict[str, Any]:
        if not path.exists():
            return {"signals": {}, "lineage": {}}
        return json.loads(path.read_text(encoding="utf-8"))

    @staticmethod
    def _write_json(path: Path, payload: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        os.replace(temporary, path)

    @staticmethod
    def _validate_lineage(lineage: dict[str, Any]) -> None:
        required = {"provenance_ref", "provenance_hash", "remote_task_id", "artifact_id", "mode"}
        if not isinstance(lineage, dict) or not required.issubset(lineage):
            raise ValueError("MotionCore lineage is incomplete")
        for key in ("provenance_ref", "remote_task_id", "artifact_id"):
            if not isinstance(lineage[key], str) or not lineage[key].strip():
                raise ValueError(f"MotionCore lineage {key} must be non-empty")
        if not isinstance(lineage["provenance_hash"], str) or not _SHA256.fullmatch(
            lineage["provenance_hash"]
        ):
            raise ValueError("MotionCore provenance_hash must be a SHA-256 hex digest")
        if not isinstance(lineage["mode"], str) or lineage["mode"] not in {
            "mock",
            "production",
        }:
            raise ValueError("MotionCore lineage mode must be mock or production")

    @staticmethod
    def _validate_values(name: str, values: list[Any], value_type: str) -> None:
        if value_type == "scalar":
            valid = all(
                isinstance(value, (int, float))
                and not isinstance(value, bool)
                and math.isfinite(value)
                for value in values
            )
        else:
            valid = all(
                isinstance(value, list)
                and value
                and all(
                    isinstance(item, (int, float))
                    and not isinstance(item, bool)
                    and math.isfinite(item)
                    for item in value
                )
                for value in values
            )
        if not valid:
            raise ValueError(f"signal {name} values do not match its registered {value_type} type")
