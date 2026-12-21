"""Atomic project-scoped JSON stores and external binding/artifact resolution."""

from __future__ import annotations

import json
import os
import tempfile
import threading
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

from .common import (
    SCHEMA_VERSION,
    GovernanceConflictError,
    GovernanceNotFoundError,
    GovernanceUnavailableError,
    GovernanceValidationError,
)

_LOCKS_GUARD = threading.Lock()
_PROJECT_LOCKS: dict[str, threading.RLock] = {}


def project_lock(project_dir: str | Path) -> threading.RLock:
    key = str(Path(project_dir).expanduser().resolve())
    with _LOCKS_GUARD:
        lock = _PROJECT_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _PROJECT_LOCKS[key] = lock
        return lock


@dataclass(frozen=True)
class ArtifactRead:
    status: str
    data: Any = None
    reason: str | None = None
    path: str | None = None

    @property
    def ok(self) -> bool:
        return self.status in {"recorded", "available"}


def _safe_json_load(path: Path) -> ArtifactRead:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ArtifactRead("not_recorded", reason=f"{path.name} is not recorded")
    except OSError as error:
        return ArtifactRead("unavailable", reason=f"{path.name} could not be read: {error}")
    try:
        raw = json.loads(text)
    except (ValueError, UnicodeDecodeError) as error:
        return ArtifactRead("unavailable", reason=f"{path.name} is not valid JSON: {error}")
    if not isinstance(raw, Mapping):
        return ArtifactRead("unavailable", reason=f"{path.name} must contain a JSON object")
    return ArtifactRead("recorded", data=dict(raw), path=str(path))


def read_json_artifact(
    path: str | Path,
    *,
    schema_version: int | None = None,
) -> ArtifactRead:
    target = Path(path)
    result = _safe_json_load(target)
    if not result.ok:
        return result
    if schema_version is not None:
        declared = result.data.get("schema_version", SCHEMA_VERSION)
        if declared != schema_version:
            return ArtifactRead(
                "unavailable",
                reason=(
                    f"{target.name} has unsupported schema version {declared!r}; "
                    f"expected {schema_version}"
                ),
                path=str(target),
            )
    return result


def _atomic_write(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, sort_keys=True, ensure_ascii=False, indent=2) + "\n"
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


class GovernanceJsonStore:
    """One schema-versioned JSON document under a project's artifact directory."""

    def __init__(self, project_dir: str | Path, relative_path: str) -> None:
        self.project_dir = Path(project_dir).expanduser().resolve()
        self.relative_path = relative_path.strip().lstrip("/")
        if not self.relative_path or ".." in Path(self.relative_path).parts:
            raise GovernanceValidationError("store path must stay inside the project directory")
        self.path = self.project_dir / self.relative_path
        self.lock = project_lock(self.project_dir)

    def read(self, *, missing_as: str = "not_recorded") -> ArtifactRead:
        result = read_json_artifact(self.path, schema_version=SCHEMA_VERSION)
        if result.status == "not_recorded":
            return ArtifactRead(
                missing_as, reason=f"{self.relative_path} is not recorded", path=str(self.path)
            )
        return result

    def _read_for_write(self) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        result = read_json_artifact(self.path, schema_version=SCHEMA_VERSION)
        if result.status == "recorded":
            payload = dict(result.data)
            return payload, payload
        if result.status == "not_recorded":
            return None, {"schema_version": SCHEMA_VERSION}
        raise GovernanceUnavailableError(
            f"{self.relative_path} is unavailable and will not be overwritten: {result.reason}"
        )

    def write(self, data: Mapping[str, Any]) -> dict[str, Any]:
        payload = {"schema_version": SCHEMA_VERSION, **dict(data)}
        with self.lock:
            # Refuse to replace a corrupt document or one with an unknown schema version.
            existing = read_json_artifact(self.path, schema_version=SCHEMA_VERSION)
            if existing.status == "unavailable":
                raise GovernanceUnavailableError(
                    f"{self.relative_path} is unavailable and will not be overwritten: "
                    f"{existing.reason}"
                )
            _atomic_write(self.path, payload)
        return payload

    def mutate(
        self,
        updater: Callable[[dict[str, Any] | None], tuple[dict[str, Any], Any]],
        *,
        missing_as: str = "not_recorded",
    ) -> tuple[dict[str, Any], Any]:
        """Run read-modify-write under the project lock."""
        with self.lock:
            existing = read_json_artifact(self.path, schema_version=SCHEMA_VERSION)
            if existing.status == "unavailable":
                raise GovernanceUnavailableError(
                    f"{self.relative_path} is unavailable: {existing.reason}"
                )
            current = dict(existing.data) if existing.status == "recorded" else None
            updated, result = updater(current)
            payload = {"schema_version": SCHEMA_VERSION, **dict(updated)}
            _atomic_write(self.path, payload)
            return payload, result

    @contextmanager
    def transaction(self) -> Iterator[None]:
        with self.lock:
            yield


class ProjectBindingResolver:
    """Resolve project-recorded external input bindings without guessing defaults.

    Bindings may be stored in ``governance/bindings.json`` under the ``golden``,
    ``field_dictionary`` or ``multimodal`` keys, or in the capability-specific
    ``<name>_binding.json`` file.  Multiple files for the same capability are
    treated as ambiguous rather than silently preferring one.
    """

    _FILES: ClassVar[dict[str, tuple[str, ...]]] = {
        "golden": ("golden_binding.json", "golden-bindings.json"),
        "field_dictionary": ("field_dictionary_binding.json", "field-dictionary-binding.json"),
        "multimodal": ("multimodal_binding.json", "multimodal-adapter-binding.json"),
    }

    def __init__(self, project_dir: str | Path, artifact_root: str | Path) -> None:
        self.project_dir = Path(project_dir).expanduser().resolve()
        self.artifact_root = Path(artifact_root).expanduser().resolve()

    def resolve(self, name: str) -> ArtifactRead:
        candidates: list[ArtifactRead] = []
        shared = read_json_artifact(
            self.project_dir / "governance" / "bindings.json",
            schema_version=SCHEMA_VERSION,
        )
        if shared.status == "unavailable":
            return shared
        if shared.status == "recorded":
            value = shared.data.get(name)
            if value is not None:
                if not isinstance(value, Mapping):
                    return ArtifactRead(
                        "unavailable",
                        reason=f"binding {name!r} in governance/bindings.json must be an object",
                    )
                candidates.append(ArtifactRead("recorded", data=dict(value), path=shared.path))
        for filename in self._FILES.get(name, ()):
            path = self.project_dir / "governance" / filename
            result = read_json_artifact(path, schema_version=SCHEMA_VERSION)
            if result.status == "unavailable":
                return result
            if result.status == "recorded":
                candidates.append(result)
            if path.exists() is False:
                continue
        if len(candidates) > 1:
            return ArtifactRead(
                "unavailable",
                reason=(
                    f"multiple recorded bindings exist for {name}; refusing to guess which "
                    "binding applies"
                ),
                path=", ".join(sorted(item.path or "" for item in candidates)),
            )
        if candidates:
            return candidates[0]
        return ArtifactRead(
            "not_recorded",
            reason=f"no {name} binding is recorded for this project",
        )

    def resolve_artifact_ref(
        self,
        reference: str,
        *,
        schema_version: int | None = None,
        allow_project_dir: bool = True,
    ) -> ArtifactRead:
        """Read a project-recorded artifact reference inside the artifact root or project dir."""
        if not isinstance(reference, str) or not reference.strip():
            return ArtifactRead("unavailable", reason="artifact reference is empty")
        raw = Path(reference.strip())
        if raw.is_absolute():
            return ArtifactRead(
                "unavailable", reason=f"artifact reference {reference!r} must be relative"
            )
        candidates = []
        if allow_project_dir:
            candidates.append((self.project_dir / raw).resolve())
        candidates.append((self.artifact_root / raw).resolve())
        safe_candidates = []
        for candidate in candidates:
            inside_root = candidate in {self.artifact_root, self.project_dir} or (
                self.artifact_root in candidate.parents
                or self.project_dir in candidate.parents
            )
            if inside_root:
                safe_candidates.append(candidate)
        if not safe_candidates:
            return ArtifactRead(
                "unavailable", reason=f"artifact reference {reference!r} escapes the artifact root"
            )
        for candidate in safe_candidates:
            if candidate.exists():
                return read_json_artifact(candidate, schema_version=schema_version)
        return ArtifactRead(
            "not_recorded", reason=f"recorded artifact {reference!r} does not exist"
        )

    def find_first_artifact(
        self,
        names: tuple[str, ...],
        *,
        schema_version: int | None = None,
        subdirs: tuple[str, ...] = ("", "governance", "quality"),
    ) -> ArtifactRead:
        """Find one explicitly supported artifact file; corrupt files are unavailable."""
        found: list[ArtifactRead] = []
        for subdir in subdirs:
            base = self.project_dir / subdir if subdir else self.project_dir
            for name in names:
                path = base / name
                if not path.exists():
                    continue
                result = read_json_artifact(path, schema_version=schema_version)
                if result.status == "unavailable":
                    return result
                if result.status == "recorded":
                    found.append(result)
        if len(found) > 1:
            return ArtifactRead(
                "unavailable",
                reason="multiple candidate artifacts were recorded; selection is ambiguous",
                path=", ".join(sorted(item.path or "" for item in found)),
            )
        if found:
            return found[0]
        return ArtifactRead("not_recorded", reason="no recorded artifact was found")


def require_found(value: Any, label: str) -> Any:
    if value is None:
        raise GovernanceNotFoundError(f"{label} not found")
    return value


def conflict(message: str, **kwargs: Any) -> GovernanceConflictError:
    return GovernanceConflictError(message, **kwargs)
