"""Immutable input manifest for real-only training.

The training gate must bind to the data the loader will actually consume. This
module resolves dataset paths from the effective YAML configuration, collects
episode provenance records, and produces a stable digest that can be persisted
and rechecked immediately before launch. ``project_ids`` never participate in
this resolution: they are lineage metadata only.

Dependencies are limited to the standard library, ``yaml`` (already used by
the launcher), and the local audit policy.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from robot_data_studio.audit import policy

DATASET_KEYS = frozenset(
    {
        "dataset",
        "datasets",
        "data",
        "data_root",
        "dataset_root",
        "data_path",
        "dataset_dir",
        "root",
    }
)
DEFAULT_REQUIRED_SIGNALS: tuple[str, ...] = ("observation.state", "action")
MANIFEST_DIR = Path("training") / "manifests"


@dataclass(frozen=True)
class TrainingManifest:
    config_path: str
    config_sha256: str
    dataset_paths: tuple[str, ...]
    dataset_sha256: tuple[str, ...]
    required_signals: tuple[str, ...]
    episodes: tuple[dict[str, Any], ...]
    sha256: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "config_path": self.config_path,
            "config_sha256": self.config_sha256,
            "dataset_paths": list(self.dataset_paths),
            "dataset_sha256": list(self.dataset_sha256),
            "required_signals": list(self.required_signals),
            "episodes": [dict(episode) for episode in self.episodes],
            "sha256": self.sha256,
        }


def _read_config(config_path: str | Path) -> Any:
    path = Path(config_path).expanduser().resolve()
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(document, Mapping):
        raise ValueError(f"Training config {path} is not a mapping")
    return document


def _collect_dataset_paths(document: Any) -> tuple[str, ...]:
    """Recursively collect path-like values under common dataset/data keys."""
    found: list[str] = []
    seen: set[str] = set()

    def visit(node: Any) -> None:
        if isinstance(node, Mapping):
            for key, value in node.items():
                if isinstance(key, str) and key in DATASET_KEYS:
                    add(value)
                else:
                    visit(value)
        elif isinstance(node, (list, tuple)):
            for item in node:
                visit(item)

    def add(value: Any) -> None:
        if isinstance(value, (str, os.PathLike)):
            text = str(value).strip()
            if text and text not in seen:
                seen.add(text)
                found.append(text)
        elif isinstance(value, Mapping):
            visit(value)
        elif isinstance(value, (list, tuple)):
            for item in value:
                add(item)

    visit(document)
    return tuple(found)


def _resolve_required_signals(document: Mapping[str, Any]) -> tuple[str, ...]:
    for key in ("required_signals", "signals"):
        if key not in document:
            continue
        value = document[key]
        if isinstance(value, str):
            values: Any = [value]
        elif isinstance(value, (list, tuple)):
            values = value
        else:
            raise ValueError(f"Training config {key!r} must be a string or a list of strings")
        signals = tuple(item for item in values if isinstance(item, str) and item)
        if not signals:
            raise ValueError(f"Training config {key!r} must contain non-empty signal paths")
        return signals
    return DEFAULT_REQUIRED_SIGNALS


def _unclassified_record(episode_id: str) -> dict[str, Any]:
    return {
        "episode_id": episode_id,
        "origin": "unclassified",
        "provenance_sha256": "",
        "signal_derivations": {
            signal: "unknown" for signal in DEFAULT_REQUIRED_SIGNALS
        },
    }


def _normalize_episode(raw: Any, fallback_id: str) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        return _unclassified_record(fallback_id)

    episode_id = raw.get("episode_id")
    if not isinstance(episode_id, str) or not episode_id:
        episode_id = fallback_id
    origin = raw.get("origin")
    if not isinstance(origin, str) or not origin:
        origin = "unclassified"
    provenance_hash = raw.get("provenance_sha256")
    if not isinstance(provenance_hash, str):
        provenance_hash = ""

    derivations = raw.get("signal_derivations")
    if not isinstance(derivations, Mapping):
        derivations = {}
    normalized_derivations = {
        str(signal): derivation
        for signal, derivation in derivations.items()
        if isinstance(signal, str) and signal and isinstance(derivation, str) and derivation
    }
    return {
        "episode_id": episode_id,
        "origin": origin,
        "provenance_sha256": provenance_hash,
        "signal_derivations": normalized_derivations,
    }


def _resolve_episodes(
    dataset_paths: tuple[str, ...],
    provenance_resolver: Callable[[str], Any] | None,
) -> tuple[dict[str, Any], ...]:
    episodes: list[dict[str, Any]] = []
    for dataset_path in dataset_paths:
        if provenance_resolver is not None:
            resolved = provenance_resolver(dataset_path)
            if resolved is None:
                records: Any = []
            elif isinstance(resolved, Mapping) or isinstance(resolved, (str, bytes)):
                records = [resolved]
            else:
                try:
                    records = list(resolved)
                except TypeError:
                    records = [resolved]
        else:
            # A directory scan cannot prove that every loader episode is covered.
            records = []

        if not records:
            episodes.append(_unclassified_record(dataset_path))
            continue
        for index, record in enumerate(records):
            episodes.append(_normalize_episode(record, f"{dataset_path}:{index}"))
    return tuple(episodes)


def _manifest_digest(
    config_path: str,
    config_sha256: str,
    dataset_paths: tuple[str, ...],
    dataset_sha256: tuple[str, ...],
    required_signals: tuple[str, ...],
    episodes: tuple[dict[str, Any], ...],
) -> str:
    """Hash the canonical manifest fields that determine the effective inputs."""
    payload = {
        "config_path": str(config_path),
        "config_sha256": config_sha256,
        "dataset_paths": list(dataset_paths),
        "dataset_sha256": list(dataset_sha256),
        "required_signals": list(required_signals),
        "episodes": [dict(episode) for episode in episodes],
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _dataset_digest(path: Path) -> str:
    if path.is_file():
        return _file_digest(path)
    if not path.is_dir():
        return ""
    digest = hashlib.sha256()
    for item in sorted(path.rglob("*")):
        if item.is_file():
            entry = [item.relative_to(path).as_posix(), _file_digest(item)]
            digest.update(json.dumps(entry, ensure_ascii=False).encode("utf-8"))
            digest.update(b"\n")
    return digest.hexdigest()


def resolve_manifest(
    config_path: str | Path,
    *,
    artifact_root: str | Path,
    provenance_resolver: Callable[[str], Any] | None = None,
    dataset_base: str | Path | None = None,
) -> TrainingManifest:
    """Resolve effective config inputs into an immutable training manifest."""
    del artifact_root  # accepted for service symmetry; resolution uses config inputs only
    path = Path(config_path).expanduser().resolve()
    document = _read_config(path)
    config_text = str(path)
    paths = _collect_dataset_paths(document)
    base = Path(dataset_base).expanduser().resolve() if dataset_base else Path.cwd()
    dataset_paths = tuple(
        str((base / Path(item).expanduser()).resolve()) for item in paths
    )
    config_sha256 = _file_digest(path)
    dataset_sha256 = tuple(_dataset_digest(Path(item)) for item in dataset_paths)
    required_signals = _resolve_required_signals(document)
    episodes = _resolve_episodes(dataset_paths, provenance_resolver)
    digest = _manifest_digest(config_text, config_sha256, dataset_paths, dataset_sha256, required_signals, episodes)
    return TrainingManifest(
        config_path=config_text,
        config_sha256=config_sha256,
        dataset_paths=dataset_paths,
        dataset_sha256=dataset_sha256,
        required_signals=required_signals,
        episodes=episodes,
        sha256=digest,
    )


def check_real_only(manifest: TrainingManifest) -> policy.PolicyResult:
    """Delegate the real-only gate to the shared audit policy."""
    if not manifest.dataset_paths:
        return policy.PolicyResult.deny(
            "at least one resolved input is required from the effective training config"
        )
    if any(not digest for digest in manifest.dataset_sha256):
        return policy.PolicyResult.deny("training dataset cannot be fingerprinted")
    return policy.check_real_only_selection(
        manifest.episodes,
        manifest.required_signals,
        operation="training",
    )


def persist_manifest(manifest: TrainingManifest, artifact_root: str | Path) -> Path:
    """Write a manifest as immutable JSON under the artifact root."""
    directory = Path(artifact_root).expanduser().resolve() / MANIFEST_DIR
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"{manifest.sha256}.json"
    if not target.exists():
        payload = json.dumps(
            manifest.to_dict(), indent=2, sort_keys=True, ensure_ascii=False
        )
        try:
            handle = target.open("x", encoding="utf-8")
        except FileExistsError:
            pass
        else:
            with handle:
                handle.write(payload)
    target.chmod(0o444)
    return target


def _manifest_from_stored(payload: Any) -> TrainingManifest:
    """Read a stored manifest and recompute its digest from the stored fields.

    The recorded fields are the canonical materialization of the manifest. If
    any of them is edited, the recomputed digest no longer matches the digest
    encoded in the filename or carried by the service, so the binding fails.
    """
    if not isinstance(payload, Mapping):
        raise ValueError("stored manifest must be a mapping")
    config_path = payload.get("config_path")
    config_sha256 = payload.get("config_sha256")
    dataset_paths = payload.get("dataset_paths")
    dataset_sha256 = payload.get("dataset_sha256")
    required_signals = payload.get("required_signals")
    episodes = payload.get("episodes")
    if not isinstance(config_path, str) or not config_path:
        raise ValueError("stored manifest.config_path must be a non-empty string")
    if not isinstance(config_sha256, str) or not config_sha256:
        raise ValueError("stored manifest.config_sha256 must be a non-empty string")
    if not isinstance(dataset_paths, (list, tuple)):
        raise ValueError("stored manifest.dataset_paths must be a list")
    if not isinstance(dataset_sha256, (list, tuple)) or len(dataset_sha256) != len(dataset_paths):
        raise ValueError("stored manifest.dataset_sha256 must match dataset_paths")
    if not isinstance(required_signals, (list, tuple)):
        raise ValueError("stored manifest.required_signals must be a list")
    if not isinstance(episodes, (list, tuple)):
        raise ValueError("stored manifest.episodes must be a list")
    paths = tuple(str(item) for item in dataset_paths)
    signals = tuple(str(item) for item in required_signals)
    records = tuple(
        _normalize_episode(item, f"stored:{index}") for index, item in enumerate(episodes)
    )
    fingerprints = tuple(str(item) for item in dataset_sha256)
    digest = _manifest_digest(config_path, config_sha256, paths, fingerprints, signals, records)
    return TrainingManifest(
        config_path=config_path,
        config_sha256=config_sha256,
        dataset_paths=paths,
        dataset_sha256=fingerprints,
        required_signals=signals,
        episodes=records,
        sha256=digest,
    )


def verify_manifest_binding(
    manifest: TrainingManifest, artifact_root: str | Path
) -> policy.PolicyResult:
    """Recompute the digest from the stored manifest and compare the binding."""
    path = Path(artifact_root).expanduser().resolve() / MANIFEST_DIR / f"{manifest.sha256}.json"
    if not path.is_file():
        return policy.PolicyResult.deny(f"manifest: stored binding not found at {path}")
    try:
        stored_payload = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as error:
        return policy.PolicyResult.deny(f"manifest: cannot read stored binding: {error}")
    try:
        stored = _manifest_from_stored(stored_payload)
    except ValueError as error:
        return policy.PolicyResult.deny(f"manifest: invalid stored binding: {error}")

    reasons: list[str] = []
    if stored.sha256 != manifest.sha256:
        reasons.append("manifest.sha256: stored content does not match the manifest digest")
    if stored.config_path != manifest.config_path:
        reasons.append("manifest.config_path: stored binding differs from the manifest")
    if stored.dataset_paths != manifest.dataset_paths:
        reasons.append("manifest.dataset_paths: stored binding differs from the manifest")
    if stored.required_signals != manifest.required_signals:
        reasons.append("manifest.required_signals: stored binding differs from the manifest")
    if stored.episodes != manifest.episodes:
        reasons.append("manifest.episodes: stored binding differs from the manifest")
    if reasons:
        return policy.PolicyResult.deny(*reasons)
    return policy.PolicyResult.ok()
