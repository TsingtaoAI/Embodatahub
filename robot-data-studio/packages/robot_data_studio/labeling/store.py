"""Fail-closed content-addressed storage for canonical timeline packages."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PACKAGE_PREFIX = "artifacts/label-timeline"
_REFERENCE = re.compile(rf"^{PACKAGE_PREFIX}/label-([0-9a-f]{{64}})\.json$")
_ENVELOPE_WITHOUT_VERSION = ("timeline", "producer_identity", "producer_versions", "canonical_inputs")


class TimelinePackageError(ValueError):
    """A package reference could not be written or verified."""


def canonical_bytes(payload: Mapping[str, Any]) -> bytes:
    try:
        encoded = json.dumps(
            payload,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError) as error:
        raise TimelinePackageError(f"timeline package is not JSON encodable: {error}") from error
    return encoded.encode("utf-8")


def _digest(payload: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_bytes(payload)).hexdigest()


def _normalized_timeline(timeline: Mapping[str, Any]) -> dict[str, Any]:
    """Exclude self-referential version/reference fields from the identity digest."""
    normalized = dict(timeline)
    normalized["label_version"] = None
    normalized["artifact_ref"] = None
    return normalized


@dataclass(frozen=True)
class PublishResult:
    reference: str
    label_version: str
    package: dict[str, Any]


class TimelinePackageStore:
    """Write and resolve versioned packages under one workspace root."""

    def __init__(self, root: str | Path) -> None:
        self._root = Path(root)

    def _target(self, reference: str) -> Path:
        match = _REFERENCE.fullmatch(reference)
        if not match:
            raise TimelinePackageError(f"invalid timeline package reference: {reference}")
        return self._root / PACKAGE_PREFIX / f"label-{match.group(1)}.json"

    def _index_path(self, episode_id: str) -> Path:
        key = hashlib.sha256(episode_id.encode("utf-8")).hexdigest()
        return self._root / "label-timeline-index" / f"{key}.json"

    def publish(
        self,
        timeline: Mapping[str, Any],
        *,
        producer_identity: str,
        producer_versions: Mapping[str, Any],
        canonical_inputs: tuple[str, ...] | list[str],
        set_current: bool = True,
    ) -> PublishResult:
        """Persist a package and return its content-addressed reference."""
        versions = dict(producer_versions)
        if "version" not in versions:
            taxonomy = str(versions.get("taxonomy_version", ""))
            if versions.get("kind") == "model":
                versions["version"] = "/".join(
                    str(versions.get(key))
                    for key in ("model", "model_version", "prompt_version", "taxonomy_version")
                )
            else:
                versions["version"] = f"{versions.get('kind', producer_identity)}/{taxonomy}"
        version_payload: dict[str, Any] = {
            "timeline": _normalized_timeline(timeline),
            "producer_identity": producer_identity,
            "producer_versions": versions,
            "canonical_inputs": list(canonical_inputs),
        }
        label_version = _digest(version_payload)
        package = {**version_payload, "label_version": label_version}
        data = canonical_bytes(package)
        reference = f"{PACKAGE_PREFIX}/label-{label_version}.json"
        target = self._target(reference)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                if target.read_bytes() != data:
                    raise TimelinePackageError(
                        f"timeline package {reference} already exists with other content"
                    )
                self._record(
                    episode_id=str(timeline.get("episode_id", "")),
                    reference=reference,
                    set_current=set_current,
                )
                return PublishResult(reference, label_version, package)
            fd, temporary = tempfile.mkstemp(
                dir=target.parent, prefix=".label-timeline-", suffix=".tmp"
            )
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(data)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, target)
            except BaseException:
                Path(temporary).unlink(missing_ok=True)
                raise
        except OSError as error:
            raise TimelinePackageError(
                f"timeline package {reference} could not be written: {error}"
            ) from error
        self._record(
            episode_id=str(timeline.get("episode_id", "")),
            reference=reference,
            set_current=set_current,
        )
        return PublishResult(reference, label_version, package)

    def _record(self, *, episode_id: str, reference: str, set_current: bool = True) -> None:
        path = self._index_path(episode_id)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            index: dict[str, Any]
            if path.exists():
                index = json.loads(path.read_text(encoding="utf-8"))
            else:
                index = {"episode_id": episode_id, "current_ref": reference, "refs": []}
            refs = list(index.get("refs", []))
            if reference not in refs:
                refs.append(reference)
            if set_current:
                index["current_ref"] = reference
            index["refs"] = refs
            path.write_text(
                json.dumps(index, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
        except (OSError, ValueError) as error:
            raise TimelinePackageError(f"timeline index could not be updated: {error}") from error

    def resolve(self, reference: str) -> dict[str, Any]:
        """Read and verify a package, failing closed on any byte mismatch."""
        target = self._target(reference)
        try:
            data = target.read_bytes()
        except OSError as error:
            raise TimelinePackageError(f"timeline package {reference} could not be read: {error}") from error
        expected = _REFERENCE.fullmatch(reference).group(1)
        try:
            package = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as error:
            raise TimelinePackageError(f"timeline package {reference} is not valid JSON: {error}") from error
        if not isinstance(package, dict) or package.get("label_version") != expected:
            raise TimelinePackageError(f"timeline package {reference} has an inconsistent version")
        if canonical_bytes(package) != data:
            raise TimelinePackageError(f"timeline package {reference} failed its digest check")
        version_payload = {key: package.get(key) for key in _ENVELOPE_WITHOUT_VERSION}
        version_payload["timeline"] = _normalized_timeline(version_payload.get("timeline") or {})
        if _digest(version_payload) != expected:
            raise TimelinePackageError(f"timeline package {reference} failed its version check")
        timeline = dict(package.get("timeline") or {})
        timeline["label_version"] = expected
        timeline["artifact_ref"] = reference
        return {**package, "timeline": timeline}

    def current_ref(self, episode_id: str) -> str | None:
        path = self._index_path(episode_id)
        if not path.exists():
            return None
        index = json.loads(path.read_text(encoding="utf-8"))
        return str(index.get("current_ref")) if index.get("current_ref") else None

    def history(self, episode_id: str) -> tuple[str, ...]:
        path = self._index_path(episode_id)
        if not path.exists():
            return ()
        index = json.loads(path.read_text(encoding="utf-8"))
        return tuple(str(item) for item in index.get("refs", []))
