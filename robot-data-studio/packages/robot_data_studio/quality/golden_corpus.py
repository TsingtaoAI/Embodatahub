"""Versioned golden corpus and paired training corpus contracts.

Golden quality-label corpora and paired training corpora are distinct:
quality-label corpora carry human annotations for F3/F4 metric acceptance and
must not declare a training split; paired training corpora require every episode
to declare recorded action signals and resolvable video evidence, plus an
explicit train/holdout split.

Draft versions may be updated before freezing. Frozen versions are immutable:
any content change must create a new version. Frozen content is protected by a
SHA-256 content digest that is verified on every read.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Callable, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from robot_data_studio.audit.provenance import summarize_action_source

CorpusPurpose = Literal["quality_labels", "paired_training"]
CorpusStatus = Literal["draft", "frozen"]

CORPUS_PURPOSES = ("quality_labels", "paired_training")
DEFAULT_MINIMUM_SAMPLE_SIZE = 50
DEFAULT_ACCEPTANCE_TARGETS: dict[str, dict[str, float]] = {
    "stage_boundary_error": {"max_seconds": 0.5, "max_frames": 3.0},
    "subgoal_agreement": {"min": 0.85},
    "instruction_agreement": {"min": 0.85},
    "instruction_mismatch_recall": {"min": 0.9},
    "mistake_recall": {"min": 0.9},
    "spearman_rank_correlation": {"min": 0.7},
}
_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class GoldenCorpusError(ValueError):
    """Base error for invalid golden corpus contracts and requests."""


class PairedCorpusError(GoldenCorpusError):
    """Raised when a paired-corpus episode fails composition validation."""


class GoldenCorpusNotFoundError(GoldenCorpusError):
    """Raised when a corpus version does not exist."""


class GoldenCorpusImmutableError(GoldenCorpusError):
    """Raised when a frozen corpus version would be edited or overwritten."""


class GoldenCorpusNotFrozenError(GoldenCorpusError):
    """Raised when formal acceptance is requested for an unfrozen version."""


def _validate_identifier(value: object, label: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value.strip()):
        raise GoldenCorpusError(
            f"{label} must be 1-64 characters of letters, digits, '.', '_' or '-' "
            "starting with a letter or digit"
        )
    return value.strip()


def _require_nonempty_text(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise GoldenCorpusError(f"{label} must be non-empty text")
    return value.strip()


def _episode_key(episode: Mapping[str, Any]) -> str:
    identifier = episode.get("episode_id")
    if identifier is None:
        identifier = episode.get("episode_index")
        if isinstance(identifier, bool) or not isinstance(identifier, int):
            raise GoldenCorpusError(
                "corpus episode requires episode_id or an integer episode_index"
            )
        return str(identifier)
    if isinstance(identifier, bool) or not isinstance(identifier, (str, int)):
        raise GoldenCorpusError("corpus episode_id must be a string or integer")
    key = str(identifier).strip()
    if not key:
        raise GoldenCorpusError("corpus episode_id must be non-empty")
    return key


def _normalize_targets(raw: Mapping[str, Any] | None) -> dict[str, dict[str, float]]:
    targets = deepcopy(DEFAULT_ACCEPTANCE_TARGETS)
    if raw is None:
        return targets
    if not isinstance(raw, Mapping):
        raise GoldenCorpusError("acceptance_targets must be an object")
    for metric, thresholds in raw.items():
        if metric not in targets:
            raise GoldenCorpusError(f"unknown acceptance metric target {metric!r}")
        if not isinstance(thresholds, Mapping) or not thresholds:
            raise GoldenCorpusError(
                f"acceptance target for {metric!r} must be a non-empty object"
            )
        expected_keys = set(targets[metric])
        provided_keys = set(thresholds)
        if provided_keys != expected_keys:
            raise GoldenCorpusError(
                f"acceptance target for {metric!r} requires keys {sorted(expected_keys)}"
            )
        cleaned: dict[str, float] = {}
        for key, value in thresholds.items():
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise GoldenCorpusError(
                    f"acceptance target {metric}.{key} must be a finite number"
                )
            number = float(value)
            if not math.isfinite(number) or number < 0:
                raise GoldenCorpusError(
                    f"acceptance target {metric}.{key} must be a finite non-negative number"
                )
            if key == "min" and number > 1:
                raise GoldenCorpusError(
                    f"acceptance target {metric}.min must be between 0 and 1"
                )
            if key == "max_seconds" and number <= 0:
                raise GoldenCorpusError(
                    f"acceptance target {metric}.max_seconds must be greater than 0"
                )
            cleaned[key] = number
        targets[metric] = cleaned
    return targets


def _canonical_json(payload: Mapping[str, Any]) -> str:
    return json.dumps(
        payload,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )


def validate_paired_episode(
    record: Mapping[str, Any],
    *,
    video_exists: Callable[[str], bool] | None,
) -> dict[str, Any]:
    """Validate one paired-corpus episode and return its normalized snapshot.

    The episode must declare all required action signals as ``recorded`` and
    must reference at least one video that the supplied resolver accepts. Missing
    or non-callable resolvers fail closed because video resolvability must be
    verified, not assumed.
    """

    if not isinstance(record, Mapping):
        raise PairedCorpusError("paired corpus episode must be an object")
    key = _episode_key(record)
    if not callable(video_exists):
        raise PairedCorpusError(
            f"paired episode {key} cannot be validated without a video_exists resolver"
        )
    signal_derivations = record.get("signal_derivations")
    if not isinstance(signal_derivations, Mapping) or not signal_derivations:
        raise PairedCorpusError(
            f"paired episode {key} lacks recorded action signal: "
            "signal_derivations is missing or empty"
        )
    action_signals = record.get("action_signals")
    if action_signals is None:
        paths: tuple[str, ...] = ("action",)
    else:
        if isinstance(action_signals, str) or not isinstance(action_signals, Sequence):
            raise PairedCorpusError(
                f"paired episode {key} action_signals must be a list of signal paths"
            )
        paths = tuple(action_signals)
        if not paths or any(not isinstance(item, str) or not item for item in paths):
            raise PairedCorpusError(
                f"paired episode {key} action_signals must contain non-empty signal paths"
            )
        if len(paths) != len(set(paths)):
            raise PairedCorpusError(
                f"paired episode {key} action_signals must not contain duplicates"
            )
    try:
        action_source = summarize_action_source(
            signal_derivations, action_signals=paths
        )
    except ValueError as error:
        raise PairedCorpusError(
            f"paired episode {key} has invalid signal_derivations: {error}"
        ) from error
    if action_source != "recorded":
        if action_source == "estimated":
            detail = "action signal derivation is estimated or distilled, not recorded"
        elif action_source == "absent":
            detail = "declared action signal is absent"
        else:
            detail = "action signal derivation is missing or unclassified"
        raise PairedCorpusError(
            f"paired episode {key} lacks recorded action signal: {detail}"
        )

    video_refs = record.get("video_refs")
    if not isinstance(video_refs, list) or not video_refs:
        raise PairedCorpusError(
            f"paired episode {key} is missing video references"
        )
    normalized_refs: list[dict[str, str]] = []
    seen_cameras: set[str] = set()
    for index, raw_ref in enumerate(video_refs):
        if not isinstance(raw_ref, Mapping):
            raise PairedCorpusError(
                f"paired episode {key} video_refs[{index}] must be an object"
            )
        camera = raw_ref.get("camera")
        path = raw_ref.get("path")
        if not isinstance(camera, str) or not camera.strip():
            raise PairedCorpusError(
                f"paired episode {key} video_refs[{index}].camera must be non-empty text"
            )
        if not isinstance(path, str) or not path.strip():
            raise PairedCorpusError(
                f"paired episode {key} video_refs[{index}].path must be non-empty text"
            )
        camera = camera.strip()
        path = path.strip()
        if camera in seen_cameras:
            raise PairedCorpusError(
                f"paired episode {key} has duplicate video camera {camera!r}"
            )
        seen_cameras.add(camera)
        try:
            resolved = bool(video_exists(path))
        except Exception as error:
            raise PairedCorpusError(
                f"paired episode {key} video resolver failed for {path!r}: {error}"
            ) from error
        if not resolved:
            raise PairedCorpusError(
                f"paired episode {key} video reference does not resolve: {path}"
            )
        normalized_refs.append({"camera": camera, "path": path})

    normalized = deepcopy(dict(record))
    normalized["episode_id"] = key
    normalized["signal_derivations"] = {
        str(signal): str(derivation)
        for signal, derivation in signal_derivations.items()
    }
    if action_signals is not None:
        normalized["action_signals"] = list(paths)
    normalized["video_refs"] = normalized_refs
    normalized["action_source"] = "recorded"
    for field_name in ("truth_signal_source", "calibration_basis", "sync_basis"):
        value = normalized.get(field_name)
        if not isinstance(value, str) or not value.strip():
            raise PairedCorpusError(
                f"paired episode {key} requires non-empty {field_name}"
            )
        normalized[field_name] = value.strip()
    return normalized


def _validate_split(
    episodes: Sequence[Mapping[str, Any]],
    split: object,
    split_version: object,
) -> tuple[dict[str, list[str]], str]:
    episode_keys = [_episode_key(episode) for episode in episodes]
    if len(set(episode_keys)) != len(episode_keys):
        raise GoldenCorpusError("corpus contains duplicate episode identifiers")
    if not isinstance(split, Mapping):
        raise GoldenCorpusError("paired_training corpus requires a split object")
    version = _require_nonempty_text(split_version, "split_version")
    if set(split) != {"train", "holdout"}:
        raise GoldenCorpusError("split must contain exactly train and holdout lists")
    normalized: dict[str, list[str]] = {}
    for name in ("train", "holdout"):
        values = split.get(name)
        if not isinstance(values, list) or any(
            not isinstance(item, (str, int)) or isinstance(item, bool)
            for item in values
        ):
            raise GoldenCorpusError(f"split.{name} must be a list of episode identifiers")
        items = [str(item) for item in values]
        if len(items) != len(set(items)):
            raise GoldenCorpusError(f"split.{name} contains duplicate episode identifiers")
        normalized[name] = items
    overlap = set(normalized["train"]) & set(normalized["holdout"])
    if overlap:
        raise GoldenCorpusError(
            f"split train and holdout overlap: {', '.join(sorted(overlap))}"
        )
    unknown = (
        set(normalized["train"]) | set(normalized["holdout"])
    ) - set(episode_keys)
    if unknown:
        raise GoldenCorpusError(
            f"split references unknown episodes: {', '.join(sorted(unknown))}"
        )
    missing = set(episode_keys) - (
        set(normalized["train"]) | set(normalized["holdout"])
    )
    if missing:
        raise GoldenCorpusError(
            f"split does not cover every episode: {', '.join(sorted(missing))}"
        )
    if not normalized["train"]:
        raise GoldenCorpusError("split.train must contain at least one episode")
    if not normalized["holdout"]:
        raise GoldenCorpusError("split.holdout must contain at least one episode")
    return normalized, version


@dataclass(frozen=True)
class GoldenCorpusVersion:
    corpus_id: str
    version: str
    purpose: CorpusPurpose
    status: CorpusStatus = "draft"
    episodes: tuple[dict[str, Any], ...] = ()
    annotators: tuple[str, ...] = ()
    annotated_at: str = ""
    source: str = ""
    frozen_at: str | None = None
    split: dict[str, list[str]] | None = field(default=None)
    split_version: str | None = None
    acceptance_targets: dict[str, dict[str, float]] = field(
        default_factory=lambda: deepcopy(DEFAULT_ACCEPTANCE_TARGETS)
    )
    minimum_sample_size: int = DEFAULT_MINIMUM_SAMPLE_SIZE
    content_digest: str | None = None

    @property
    def frozen(self) -> bool:
        return self.status == "frozen"

    @property
    def episode_keys(self) -> tuple[str, ...]:
        return tuple(_episode_key(episode) for episode in self.episodes)

    def episode_map(self) -> dict[str, dict[str, Any]]:
        return {_episode_key(episode): deepcopy(episode) for episode in self.episodes}

    @property
    def training_episode_ids(self) -> tuple[str, ...]:
        if self.purpose != "paired_training" or self.split is None:
            return ()
        return tuple(self.split["train"])

    @property
    def holdout_episode_ids(self) -> tuple[str, ...]:
        if self.purpose != "paired_training" or self.split is None:
            return ()
        return tuple(self.split["holdout"])

    def training_episodes(self) -> tuple[dict[str, Any], ...]:
        train = set(self.training_episode_ids)
        return tuple(
            deepcopy(episode)
            for episode in self.episodes
            if _episode_key(episode) in train
        )

    def holdout_episodes(self) -> tuple[dict[str, Any], ...]:
        holdout = set(self.holdout_episode_ids)
        return tuple(
            deepcopy(episode)
            for episode in self.episodes
            if _episode_key(episode) in holdout
        )

    def _content_payload(self) -> dict[str, Any]:
        return {
            "corpus_id": self.corpus_id,
            "version": self.version,
            "purpose": self.purpose,
            "status": self.status,
            "episodes": [deepcopy(episode) for episode in self.episodes],
            "annotators": list(self.annotators),
            "annotated_at": self.annotated_at,
            "source": self.source,
            "frozen_at": self.frozen_at,
            "split": deepcopy(self.split) if self.split is not None else None,
            "split_version": self.split_version,
            "acceptance_targets": deepcopy(self.acceptance_targets),
            "minimum_sample_size": self.minimum_sample_size,
        }

    def as_dict(self) -> dict[str, Any]:
        payload = self._content_payload()
        payload["content_digest"] = self.content_digest
        return payload

    def compute_digest(self) -> str:
        return hashlib.sha256(
            _canonical_json(self._content_payload()).encode("utf-8")
        ).hexdigest()


def _build_version(
    *,
    corpus_id: str,
    version: str,
    purpose: str,
    episodes: object,
    annotators: object,
    annotated_at: object,
    source: object,
    status: str = "draft",
    frozen_at: object = None,
    split: object = None,
    split_version: object = None,
    acceptance_targets: object = None,
    minimum_sample_size: object = None,
    content_digest: object = None,
    video_exists: Callable[[str], bool] | None = None,
) -> GoldenCorpusVersion:
    corpus_id = _validate_identifier(corpus_id, "corpus_id")
    version = _validate_identifier(version, "version")
    if purpose not in CORPUS_PURPOSES:
        raise GoldenCorpusError(
            f"purpose must be one of {', '.join(CORPUS_PURPOSES)}"
        )
    if status not in ("draft", "frozen"):
        raise GoldenCorpusError("status must be draft or frozen")
    if status == "draft" and frozen_at is not None:
        raise GoldenCorpusError("draft corpus version must not record frozen_at")
    frozen_value: str | None = None
    if status == "frozen":
        frozen_value = _require_nonempty_text(frozen_at, "frozen_at")

    if not isinstance(episodes, (list, tuple)) or not episodes:
        raise GoldenCorpusError("corpus version requires a non-empty episodes list")
    normalized_episodes: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for index, raw_episode in enumerate(episodes):
        if not isinstance(raw_episode, Mapping):
            raise GoldenCorpusError(f"episodes[{index}] must be an object")
        if purpose == "paired_training":
            episode = validate_paired_episode(raw_episode, video_exists=video_exists)
        else:
            episode = deepcopy(dict(raw_episode))
        key = _episode_key(episode)
        if key in seen_keys:
            raise GoldenCorpusError(f"duplicate corpus episode identifier {key!r}")
        seen_keys.add(key)
        normalized_episodes.append(episode)

    if not isinstance(annotators, (list, tuple)) or not annotators:
        raise GoldenCorpusError("corpus version requires at least one annotator")
    normalized_annotators: list[str] = []
    for index, annotator in enumerate(annotators):
        name = _require_nonempty_text(annotator, f"annotators[{index}]")
        if name in normalized_annotators:
            raise GoldenCorpusError(f"duplicate annotator {name!r}")
        normalized_annotators.append(name)
    annotated_at_value = _require_nonempty_text(annotated_at, "annotated_at")
    source_value = _require_nonempty_text(source, "source")

    if purpose == "quality_labels":
        if split is not None or split_version is not None:
            raise GoldenCorpusError(
                "quality_labels corpus must not declare a training split"
            )
        normalized_split: dict[str, list[str]] | None = None
        normalized_split_version: str | None = None
    else:
        normalized_split, normalized_split_version = _validate_split(
            normalized_episodes, split, split_version
        )

    targets = _normalize_targets(acceptance_targets)  # type: ignore[arg-type]
    if minimum_sample_size is None:
        minimum = DEFAULT_MINIMUM_SAMPLE_SIZE
    elif (
        isinstance(minimum_sample_size, bool)
        or not isinstance(minimum_sample_size, int)
        or minimum_sample_size <= 0
    ):
        raise GoldenCorpusError("minimum_sample_size must be a positive integer")
    else:
        minimum = minimum_sample_size

    version_value = GoldenCorpusVersion(
        corpus_id=corpus_id,
        version=version,
        purpose=purpose,  # type: ignore[arg-type]
        status=status,  # type: ignore[arg-type]
        episodes=tuple(normalized_episodes),
        annotators=tuple(normalized_annotators),
        annotated_at=annotated_at_value,
        source=source_value,
        frozen_at=frozen_value,
        split=normalized_split,
        split_version=normalized_split_version,
        acceptance_targets=targets,
        minimum_sample_size=minimum,
        content_digest=None,
    )
    if status == "frozen":
        expected = version_value.compute_digest()
        if content_digest is None:
            version_value = GoldenCorpusVersion(
                **{
                    **version_value.__dict__,
                    "content_digest": expected,
                }
            )
        elif content_digest != expected:
            raise GoldenCorpusError("frozen corpus content digest does not match")
        else:
            version_value = GoldenCorpusVersion(
                **{
                    **version_value.__dict__,
                    "content_digest": expected,
                }
            )
    elif content_digest is not None:
        raise GoldenCorpusError("draft corpus version must not carry content_digest")
    return version_value


def load_corpus_version(
    raw: object,
    *,
    video_exists: Callable[[str], bool] | None = None,
) -> GoldenCorpusVersion:
    if not isinstance(raw, Mapping):
        raise GoldenCorpusError("corpus version document must be an object")
    allowed = {
        "corpus_id",
        "version",
        "purpose",
        "status",
        "episodes",
        "annotators",
        "annotated_at",
        "source",
        "frozen_at",
        "split",
        "split_version",
        "acceptance_targets",
        "minimum_sample_size",
        "content_digest",
    }
    missing = sorted(
        key
        for key in (
            "corpus_id",
            "version",
            "purpose",
            "status",
            "episodes",
            "annotators",
            "annotated_at",
            "source",
        )
        if key not in raw
    )
    if missing:
        raise GoldenCorpusError(
            f"corpus version document is missing {', '.join(missing)}"
        )
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise GoldenCorpusError(
            f"corpus version document has unknown fields: {', '.join(unknown)}"
        )
    return _build_version(
        corpus_id=raw.get("corpus_id"),  # type: ignore[arg-type]
        version=raw.get("version"),  # type: ignore[arg-type]
        purpose=raw.get("purpose"),  # type: ignore[arg-type]
        episodes=raw.get("episodes"),
        annotators=raw.get("annotators"),
        annotated_at=raw.get("annotated_at"),
        source=raw.get("source"),
        status=raw.get("status"),  # type: ignore[arg-type]
        frozen_at=raw.get("frozen_at"),
        split=raw.get("split"),
        split_version=raw.get("split_version"),
        acceptance_targets=raw.get("acceptance_targets"),
        minimum_sample_size=raw.get("minimum_sample_size"),
        content_digest=raw.get("content_digest"),
        video_exists=video_exists,
    )


class GoldenCorpusStore:
    """File-backed store for versioned quality-label and paired corpora."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()

    def _version_path(self, corpus_id: str, version: str) -> Path:
        corpus = _validate_identifier(corpus_id, "corpus_id")
        ver = _validate_identifier(version, "version")
        return self.root / "golden-corpora" / corpus / f"{ver}.json"

    def _write(self, record: GoldenCorpusVersion) -> None:
        path = self._version_path(record.corpus_id, record.version)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            _canonical_json(record.as_dict()) + "\n",
            encoding="utf-8",
        )

    def create_version(
        self,
        corpus_id: str,
        version: str,
        *,
        purpose: str,
        episodes: Sequence[Mapping[str, Any]],
        annotators: Sequence[str],
        annotated_at: str,
        source: str,
        split: Mapping[str, Any] | None = None,
        split_version: str | None = None,
        acceptance_targets: Mapping[str, Any] | None = None,
        minimum_sample_size: int | None = None,
        video_exists: Callable[[str], bool] | None = None,
    ) -> GoldenCorpusVersion:
        path = self._version_path(corpus_id, version)
        if path.exists():
            raise GoldenCorpusImmutableError(
                f"corpus version {corpus_id}@{version} already exists; "
                "create a new version instead of overwriting it"
            )
        record = _build_version(
            corpus_id=corpus_id,
            version=version,
            purpose=purpose,
            episodes=list(episodes),
            annotators=list(annotators),
            annotated_at=annotated_at,
            source=source,
            split=split,
            split_version=split_version,
            acceptance_targets=acceptance_targets,
            minimum_sample_size=minimum_sample_size,
            video_exists=video_exists,
        )
        self._write(record)
        return record

    def get_version(
        self,
        corpus_id: str,
        version: str,
        *,
        video_exists: Callable[[str], bool] | None = None,
    ) -> GoldenCorpusVersion:
        path = self._version_path(corpus_id, version)
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as error:
            raise GoldenCorpusNotFoundError(
                f"golden corpus version {corpus_id}@{version} could not be read: {error}"
            ) from error
        try:
            raw = json.loads(text)
        except json.JSONDecodeError as error:
            raise GoldenCorpusError(
                f"golden corpus version {corpus_id}@{version} is not valid JSON: {error}"
            ) from error
        record = load_corpus_version(raw, video_exists=video_exists)
        if record.corpus_id != corpus_id or record.version != version:
            raise GoldenCorpusError(
                f"golden corpus file {path} identity does not match its request"
            )
        return record

    def update_draft(
        self,
        corpus_id: str,
        version: str,
        *,
        episodes: Sequence[Mapping[str, Any]] | None = None,
        annotators: Sequence[str] | None = None,
        annotated_at: str | None = None,
        source: str | None = None,
        split: Mapping[str, Any] | None = None,
        split_version: str | None = None,
        acceptance_targets: Mapping[str, Any] | None = None,
        minimum_sample_size: int | None = None,
        video_exists: Callable[[str], bool] | None = None,
    ) -> GoldenCorpusVersion:
        existing = self.get_version(corpus_id, version)
        if existing.frozen:
            raise GoldenCorpusImmutableError(
                f"golden corpus version {corpus_id}@{version} is frozen; "
                "create a new version for content changes"
            )
        existing = self.get_version(corpus_id, version, video_exists=video_exists)
        if existing.purpose == "paired_training" and not callable(video_exists):
            raise GoldenCorpusError(
                "updating a paired_training corpus requires a video_exists resolver"
            )
        updated = _build_version(
            corpus_id=corpus_id,
            version=version,
            purpose=existing.purpose,
            episodes=list(episodes) if episodes is not None else list(existing.episodes),
            annotators=(
                list(annotators) if annotators is not None else list(existing.annotators)
            ),
            annotated_at=(
                annotated_at if annotated_at is not None else existing.annotated_at
            ),
            source=source if source is not None else existing.source,
            split=split if split is not None else existing.split,
            split_version=(
                split_version if split_version is not None else existing.split_version
            ),
            acceptance_targets=(
                acceptance_targets
                if acceptance_targets is not None
                else existing.acceptance_targets
            ),
            minimum_sample_size=(
                minimum_sample_size
                if minimum_sample_size is not None
                else existing.minimum_sample_size
            ),
            video_exists=video_exists,
        )
        self._write(updated)
        return updated

    def freeze(
        self,
        corpus_id: str,
        version: str,
        *,
        frozen_at: str,
        video_exists: Callable[[str], bool] | None = None,
    ) -> GoldenCorpusVersion:
        existing = self.get_version(corpus_id, version, video_exists=video_exists)
        if existing.frozen:
            raise GoldenCorpusImmutableError(
                f"golden corpus version {corpus_id}@{version} is already frozen"
            )
        if existing.purpose == "paired_training" and not callable(video_exists):
            raise GoldenCorpusError(
                "freezing a paired_training corpus requires a video_exists resolver"
            )
        frozen = _build_version(
            corpus_id=corpus_id,
            version=version,
            purpose=existing.purpose,
            episodes=list(existing.episodes),
            annotators=list(existing.annotators),
            annotated_at=existing.annotated_at,
            source=existing.source,
            status="frozen",
            frozen_at=frozen_at,
            split=existing.split,
            split_version=existing.split_version,
            acceptance_targets=existing.acceptance_targets,
            minimum_sample_size=existing.minimum_sample_size,
            video_exists=video_exists,
        )
        self._write(frozen)
        return frozen

    def list_versions(
        self,
        corpus_id: str | None = None,
        *,
        video_exists: Callable[[str], bool] | None = None,
    ) -> list[GoldenCorpusVersion]:
        base = self.root / "golden-corpora"
        if not base.is_dir():
            return []
        corpus_dirs = (
            [base / _validate_identifier(corpus_id, "corpus_id")]
            if corpus_id is not None
            else sorted(base.iterdir())
        )
        versions: list[GoldenCorpusVersion] = []
        for corpus_dir in corpus_dirs:
            if not corpus_dir.is_dir():
                continue
            for path in sorted(corpus_dir.glob("*.json")):
                record = self.get_version(
                    corpus_dir.name, path.stem, video_exists=video_exists
                )
                versions.append(record)
        versions.sort(key=lambda item: (item.corpus_id, item.version))
        return versions

    def latest_frozen(
        self,
        corpus_id: str | None = None,
        *,
        purpose: str | None = None,
        video_exists: Callable[[str], bool] | None = None,
    ) -> GoldenCorpusVersion | None:
        candidates = [
            version
            for version in self.list_versions(corpus_id, video_exists=video_exists)
            if version.frozen
            and (purpose is None or version.purpose == purpose)
        ]
        if not candidates:
            return None
        candidates.sort(
            key=lambda item: (item.frozen_at or "", item.corpus_id, item.version)
        )
        return candidates[-1]
