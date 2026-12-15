"""Content-addressed declaration snapshots for textual quality findings.

The v1 audit contract has no declaration evidence kind, so unit, axis,
extrinsic and instruction comparisons cite a JSON snapshot through ``artifact``
evidence. Snapshots are addressed by the SHA-256 of their canonical bytes, which
makes a reference self-verifying and lets the metadata check promise that the
published evidence resolves.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

SNAPSHOT_PREFIX = "artifacts/field_rules"
_REFERENCE = re.compile(rf"^{SNAPSHOT_PREFIX}/declarations-([0-9a-f]{{64}})\.json$")


class DeclarationSnapshotError(ValueError):
    """A snapshot could not be written, resolved or verified."""


def _canonical_bytes(payload: Mapping[str, Any]) -> bytes:
    try:
        encoded = json.dumps(
            payload,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError) as error:
        raise DeclarationSnapshotError(
            f"declaration snapshot is not JSON encodable: {error}"
        ) from error
    return encoded.encode("utf-8")


def reference_for(payload: Mapping[str, Any]) -> str:
    """Return the content-addressed reference a snapshot payload resolves to."""
    return f"{SNAPSHOT_PREFIX}/declarations-{hashlib.sha256(_canonical_bytes(payload)).hexdigest()}.json"


class DeclarationSnapshotStore:
    """Write and resolve declaration snapshots under one workspace root."""

    def __init__(self, root: str | Path) -> None:
        self._root = Path(root)

    def write(self, payload: Mapping[str, Any]) -> str:
        """Persist ``payload`` atomically and return its content-addressed reference."""
        data = _canonical_bytes(payload)
        artifact_ref = reference_for(payload)
        target = self._target(artifact_ref)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                if target.read_bytes() != data:
                    raise DeclarationSnapshotError(
                        f"declaration snapshot {artifact_ref} already exists with other content"
                    )
                return artifact_ref
            handle_fd, temporary = tempfile.mkstemp(
                dir=target.parent, prefix=".declarations-", suffix=".tmp"
            )
            try:
                with os.fdopen(handle_fd, "wb") as handle:
                    handle.write(data)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, target)
            except BaseException:
                Path(temporary).unlink(missing_ok=True)
                raise
        except OSError as error:
            raise DeclarationSnapshotError(
                f"declaration snapshot {artifact_ref} could not be written: {error}"
            ) from error
        return artifact_ref

    def resolve(self, artifact_ref: str) -> dict[str, Any]:
        """Read and verify a snapshot, failing closed on any mismatch."""
        target = self._target(artifact_ref)
        try:
            data = target.read_bytes()
        except OSError as error:
            raise DeclarationSnapshotError(
                f"declaration snapshot {artifact_ref} could not be read: {error}"
            ) from error
        if hashlib.sha256(data).hexdigest() != self._digest(artifact_ref):
            raise DeclarationSnapshotError(
                f"declaration snapshot {artifact_ref} content does not match its reference"
            )
        try:
            payload = json.loads(data)
        except ValueError as error:
            raise DeclarationSnapshotError(
                f"declaration snapshot {artifact_ref} is not valid JSON: {error}"
            ) from error
        if not isinstance(payload, dict):
            raise DeclarationSnapshotError(
                f"declaration snapshot {artifact_ref} must be a JSON object"
            )
        return payload

    def _target(self, artifact_ref: str) -> Path:
        parts = Path(artifact_ref).parts
        if len(parts) != 3 or any(part in ("", ".", "..") for part in parts):
            raise DeclarationSnapshotError(
                f"invalid declaration snapshot reference {artifact_ref!r}"
            )
        target = self._root.joinpath(*parts)
        resolved = target.resolve()
        root = self._root.resolve()
        if resolved != root and root not in resolved.parents:
            raise DeclarationSnapshotError(
                f"declaration snapshot {artifact_ref} escapes the snapshot root"
            )
        return resolved

    @staticmethod
    def _digest(artifact_ref: str) -> str:
        match = _REFERENCE.match(artifact_ref)
        if match is None:
            raise DeclarationSnapshotError(
                f"invalid declaration snapshot reference {artifact_ref!r}"
            )
        return match.group(1)
