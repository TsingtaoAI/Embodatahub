"""Pure validation and helpers for the v1 provenance contract.

No storage, API, UI, training, or export module is imported here. Application
adapters call these validators at their own trust boundaries.
"""

# ruff: noqa: TRY004 - v1 validation contract
# ruff: noqa: F811 - additive v2 profile overrides
from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Any


class AssetOrigin(str, Enum):
    REAL = "real"
    SYNTHETIC = "synthetic"
    MIXED = "mixed"
    UNCLASSIFIED = "unclassified"  # read representation for legacy records only


class SignalDerivation(str, Enum):
    RECORDED = "recorded"
    ESTIMATED = "estimated"
    DISTILLED = "distilled"
    ABSENT = "absent"


class ReviewStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    NOT_REVIEWED = "not_reviewed"


SCHEMA_VERSION = "1.0"
ASSET_TYPES = ("dataset", "episode")
NEW_ORIGINS = ("real", "synthetic", "mixed")
READ_ORIGINS = tuple(item.value for item in AssetOrigin)
DERIVATIONS = tuple(item.value for item in SignalDerivation)
REVIEW_STATUSES = tuple(item.value for item in ReviewStatus)
ORIGIN_KEYS = ("real", "synthetic", "mixed", "unclassified")
SYNTHETIC_ORIGINS = ("synthetic", "mixed")
DIGEST_PATTERN = re.compile(r"[0-9a-f]{64}")
PROVENANCE_PROFILES = ("v1", "v2")
PROFILE_REJECTION_RECORD_TYPE = "provenance_profile_rejection"
ACTION_SOURCE_VALUES = ("recorded", "estimated", "absent", "unclassified")
V2_CONTRACT_GAP_REASON = (
    "v2 provenance contract unavailable: the formal v2 provenance field contract "
    "(Appendix C or another v2 profile) is not registered; rejecting without mapping"
)
_PROFILE_DECLARATION_KEYS = (
    "profile",
    "provenance_profile",
    "schema_profile",
    "contract_profile",
    "spec_profile",
    "standard_profile",
)


@dataclass(frozen=True)
class Generator:
    name: str
    version: str
    asset_refs: tuple[str, ...]


@dataclass(frozen=True)
class SignalProducer:
    name: str
    version: str


@dataclass(frozen=True)
class SignalProvenance:
    signal: str
    derivation: SignalDerivation
    producer: SignalProducer | None = None
    teacher_dataset_refs: tuple[str, ...] = ()
    calibration_refs: tuple[str, ...] = ()
    human_review_status: ReviewStatus | None = None


@dataclass(frozen=True)
class AssetProvenance:
    schema_version: str
    asset_type: str
    asset_id: str
    source: AssetOrigin
    generators: tuple[Generator, ...]
    signals: tuple[SignalProvenance, ...]


@dataclass(frozen=True)
class OriginCounts:
    real: int
    synthetic: int
    mixed: int
    unclassified: int


@dataclass(frozen=True)
class OriginProportions:
    real: float
    synthetic: float
    mixed: float
    unclassified: float


@dataclass(frozen=True)
class MixedExportAudit:
    audit_id: str
    export_id: str
    actor_id: str
    confirmed_at: str
    destination: str
    total_episodes: int
    origin_counts: OriginCounts
    selection_digest: str
    origin_proportions: OriginProportions


@dataclass(frozen=True)
class UnsupportedProvenanceProfile:
    profile: str
    declaration: dict[str, Any]


class UnsupportedProvenanceProfileError(ValueError):
    """Raised when a document declares a v2 profile without a registered contract."""

    def __init__(self, unsupported: UnsupportedProvenanceProfile):
        self.profile = unsupported.profile
        self.declaration = unsupported.declaration
        detail = ", ".join(
            f"{key}={value!r}" for key, value in sorted(unsupported.declaration.items())
        )
        super().__init__(f"{V2_CONTRACT_GAP_REASON} (declared profile: {detail})")


@dataclass(frozen=True)
class ProvenanceProfileRejection:
    record_type: str
    record_id: str
    document_ref: str
    content_sha256: str
    profile: str
    declaration: dict[str, Any]
    reason: str
    rejected_at: str


def _major_version(value: object) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        if not math.isfinite(number):
            return None
        return int(number)
    if isinstance(value, str):
        text = value.strip().lower().removeprefix("v")
        match = re.match(r"(\d+)", text)
        if match:
            return int(match.group(1))
    return None


def _profile_text_declares_v2(value: object) -> bool:
    if isinstance(value, bool) or value is None:
        return False
    if isinstance(value, (int, float)):
        major = _major_version(value)
        return major is not None and major >= 2
    if isinstance(value, Mapping):
        return any(_profile_text_declares_v2(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_profile_text_declares_v2(item) for item in value)
    if not isinstance(value, str):
        return False
    text = value.strip().lower()
    if not text:
        return False
    normalized = re.sub(r"[^a-z0-9]+", " ", text).strip()
    if not normalized:
        return False
    if "appendix c" in normalized or "appendixc" in normalized:
        return True
    if re.search(r"(?<![a-z0-9])v2(?![0-9])", normalized):
        return True
    return re.search(r"(?<![a-z0-9])2(?:\.0+)*(?![0-9])", text) is not None


def _is_unsupported_schema_version(value: object) -> bool:
    if value is None:
        return False
    if isinstance(value, str) and value.strip() == SCHEMA_VERSION:
        return False
    major = _major_version(value)
    if major is not None and major >= 2:
        return True
    return _profile_text_declares_v2(value)


def detect_unsupported_provenance_profile(
    raw: object,
) -> UnsupportedProvenanceProfile | None:
    """Detect a declared v2 profile whose field contract is not registered."""
    if not isinstance(raw, Mapping):
        return None
    declarations: dict[str, Any] = {}
    if "schema_version" in raw and _is_unsupported_schema_version(raw["schema_version"]):
        declarations["schema_version"] = raw["schema_version"]
    for key in _PROFILE_DECLARATION_KEYS:
        if key in raw and _profile_text_declares_v2(raw[key]):
            declarations[key] = raw[key]
    if not declarations:
        return None
    return UnsupportedProvenanceProfile(profile="v2", declaration=declarations)


def _reject_unsupported_provenance_profile(raw: object) -> None:
    unsupported = detect_unsupported_provenance_profile(raw)
    if unsupported is not None:
        raise UnsupportedProvenanceProfileError(unsupported)


def normalize_provenance_profile(profile: object) -> str:
    """Normalize an explicit read profile selector without mapping v2 fields."""
    if profile is None:
        return "v1"
    if isinstance(profile, str):
        text = profile.strip().lower()
        if text in ("v1", "v1.0", "1", "1.0"):
            return "v1"
        if _profile_text_declares_v2(profile):
            return "v2"
    raise ValueError("profile: must be one of v1 or v2")


def summarize_action_source(
    signal_derivations: object,
    *,
    action_signals: Iterable[str] = ("action",),
) -> str:
    """Derive the read-only episode-level action-source summary.

    ``unclassified`` is returned for legacy or missing declarations and for
    missing/invalid derivations of a required action signal. ``absent`` is
    returned when no action signal is required or every declared action signal
    is absent. The input mapping is never mutated.
    """
    if isinstance(action_signals, str):
        raise ValueError(            "action_signals must be an iterable of signal paths, not a string"
        )
    try:
        action_paths = tuple(action_signals)
    except TypeError as error:
        raise ValueError("action_signals must be an iterable of signal paths") from error
    for signal in action_paths:
        if not isinstance(signal, str) or not signal:
            raise ValueError("action_signals must contain non-empty signal paths")
    if len(action_paths) != len(set(action_paths)):
        raise ValueError("action_signals must not contain duplicates")

    if signal_derivations is None:
        return "unclassified"
    if not isinstance(signal_derivations, Mapping):
        raise ValueError("signal_derivations must be a mapping or None")
    if not signal_derivations:
        return "unclassified"
    if not action_paths:
        return "absent"

    derivations: list[str] = []
    for signal in action_paths:
        if signal not in signal_derivations:
            return "unclassified"
        derivation = signal_derivations[signal]
        if not isinstance(derivation, str) or derivation not in DERIVATIONS:
            return "unclassified"
        derivations.append(derivation)

    if all(derivation == "recorded" for derivation in derivations):
        return "recorded"
    if any(derivation in ("estimated", "distilled") for derivation in derivations):
        return "estimated"
    return "absent"


def validate_provenance_profile_rejection(raw: object) -> ProvenanceProfileRejection:
    """Validate a persisted audit record for a rejected provenance profile."""
    if not isinstance(raw, dict):
        raise ValueError("profile rejection audit must be an object")
    allowed = (
        "record_type",
        "record_id",
        "document_ref",
        "content_sha256",
        "profile",
        "declaration",
        "reason",
        "rejected_at",
    )
    _require_exact_keys(raw, allowed, "profile rejection audit")
    for key in allowed:
        if key not in raw:
            raise ValueError(f"profile rejection audit is missing {key}")
    record_type = _const(
        raw.get("record_type"),
        PROFILE_REJECTION_RECORD_TYPE,
        "record_type",
    )
    digest = _nonempty(raw.get("content_sha256"), "content_sha256")
    if not DIGEST_PATTERN.fullmatch(digest):
        raise ValueError("content_sha256 must be a lowercase SHA-256 hex string")
    declaration = raw.get("declaration")
    if not isinstance(declaration, dict) or not declaration:
        raise ValueError("declaration must be a non-empty object")
    return ProvenanceProfileRejection(
        record_type=record_type,
        record_id=_nonempty(raw.get("record_id"), "record_id"),
        document_ref=_nonempty(raw.get("document_ref"), "document_ref"),
        content_sha256=digest,
        profile=_enum(raw.get("profile"), PROVENANCE_PROFILES, "profile"),
        declaration=dict(declaration),
        reason=_nonempty(raw.get("reason"), "reason"),
        rejected_at=_timestamp(raw.get("rejected_at"), "rejected_at"),
    )


def _nonempty(value: object, path: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{path} must be a non-empty string")
    return value


def _enum(value: object, allowed: tuple[str, ...], path: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise ValueError(f"{path} must be one of {', '.join(allowed)}")
    return value


def _const(value: object, expected: str, path: str) -> str:
    if value != expected:
        raise ValueError(f"{path} must be {expected!r}")
    return expected


def _integer(value: object, path: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{path} must be an integer")
    return value


def _nonnegative_integer(value: object, path: str) -> int:
    number = _integer(value, path)
    if number < 0:
        raise ValueError(f"{path} must be non-negative")
    return number


def _number(value: object, path: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{path} must be a finite number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{path} must be a finite number")
    return number


def _timestamp(value: object, path: str) -> str:
    text = _nonempty(value, path)
    candidate = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    if "T" not in text.upper():
        raise ValueError(f"{path} must be an RFC 3339 timestamp with timezone")
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as error:
        raise ValueError(f"{path} must be an RFC 3339 timestamp with timezone") from error
    if parsed.tzinfo is None:
        raise ValueError(f"{path} must include a timezone")
    return text


def _no_unknown_keys(raw: dict[str, Any], allowed: tuple[str, ...], path: str) -> None:
    """Unknown optional fields are ignored for v1 forward compatibility."""


def _require_exact_keys(raw: dict[str, Any], allowed: tuple[str, ...], path: str) -> None:
    unknown = sorted(set(raw) - set(allowed))
    if unknown:
        raise ValueError(f"{path} has unknown field(s): {', '.join(unknown)}")


def _string_list(value: object, path: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not value:
        raise ValueError(f"{path} must be a non-empty array of strings")
    return tuple(_nonempty(item, path) for item in value)


def _validate_generator(raw: object) -> Generator:
    if not isinstance(raw, dict):
        raise ValueError("each generator must be an object")
    _no_unknown_keys(raw, ("name", "version", "asset_refs"), "generator")
    return Generator(
        name=_nonempty(raw.get("name"), "generator.name"),
        version=_nonempty(raw.get("version"), "generator.version"),
        asset_refs=_string_list(raw.get("asset_refs"), "generator.asset_refs"),
    )


def _require_distilled_evidence(raw: dict[str, Any]) -> tuple[SignalProducer, tuple[str, ...], tuple[str, ...], ReviewStatus]:
    producer = raw.get("producer")
    if not isinstance(producer, dict):
        raise ValueError("distilled signal requires a producer object")
    _no_unknown_keys(producer, ("name", "version"), "signal.producer")
    typed_producer = SignalProducer(
        name=_nonempty(producer.get("name"), "signal.producer.name"),
        version=_nonempty(producer.get("version"), "signal.producer.version"),
    )
    for field in ("teacher_dataset_refs", "calibration_refs", "human_review_status"):
        if field not in raw:
            raise ValueError(f"distilled signal is missing {field}")
    return (
        typed_producer,
        _string_list(raw["teacher_dataset_refs"], "signal.teacher_dataset_refs"),
        _string_list(raw["calibration_refs"], "signal.calibration_refs"),
        ReviewStatus(_enum(raw["human_review_status"], REVIEW_STATUSES, "signal.human_review_status")),
    )


def validate_signal(raw: object) -> SignalProvenance:
    if not isinstance(raw, dict):
        raise ValueError("each signal must be an object")
    allowed = (
        "signal",
        "derivation",
        "producer",
        "teacher_dataset_refs",
        "calibration_refs",
        "human_review_status",
    )
    _no_unknown_keys(raw, allowed, "signal")
    derivation = SignalDerivation(
        _enum(raw.get("derivation"), DERIVATIONS, "signal.derivation")
    )
    signal = SignalProvenance(
        signal=_nonempty(raw.get("signal"), "signal.signal"),
        derivation=derivation,
    )
    if derivation is not SignalDerivation.DISTILLED:
        return signal
    producer, teachers, calibration, review = _require_distilled_evidence(raw)
    return SignalProvenance(
        signal=signal.signal,
        derivation=derivation,
        producer=producer,
        teacher_dataset_refs=teachers,
        calibration_refs=calibration,
        human_review_status=review,
    )


def _generators(raw: dict[str, Any], source: str) -> tuple[Generator, ...]:
    if "generators" not in raw:
        if source in SYNTHETIC_ORIGINS:
            raise ValueError(f"{source} assets require generators")
        return ()
    values = raw["generators"]
    if not isinstance(values, list) or not values:
        raise ValueError("generators must be a non-empty array when present")
    return tuple(_validate_generator(item) for item in values)


def _signals(raw: dict[str, Any]) -> tuple[SignalProvenance, ...]:
    values = raw.get("signals")
    if not isinstance(values, list):
        raise ValueError("signals must be an array")
    signals = tuple(validate_signal(item) for item in values)
    paths = [item.signal for item in signals]
    if len(paths) != len(set(paths)):
        raise ValueError("signal paths must be unique within an asset")
    return signals


def validate_asset_provenance(raw: object) -> AssetProvenance:
    """Validate a versioned asset provenance document."""
    _reject_unsupported_provenance_profile(raw)
    if not isinstance(raw, dict):
        raise ValueError("asset provenance must be an object")
    allowed = ("schema_version", "asset_type", "asset_id", "source", "generators", "signals")
    _no_unknown_keys(raw, allowed, "asset provenance")
    _const(raw.get("schema_version"), SCHEMA_VERSION, "schema_version")
    return AssetProvenance(
        schema_version=SCHEMA_VERSION,
        asset_type=_enum(raw.get("asset_type"), ASSET_TYPES, "asset_type"),
        asset_id=_nonempty(raw.get("asset_id"), "asset_id"),
        source=AssetOrigin(_enum(raw.get("source"), NEW_ORIGINS, "source")),
        generators=_generators(raw, raw.get("source")),
        signals=_signals(raw),
    )


def origin_consistent(dataset_origin: str, episode_origins: Iterable[str]) -> bool:
    """Return whether a dataset declaration agrees with its episode origins."""
    origins = tuple(_enum(origin, READ_ORIGINS, "episode origin") for origin in episode_origins)
    declared = _enum(dataset_origin, READ_ORIGINS, "dataset origin")
    if not origins:
        return False
    distinct = set(origins)
    expected = "mixed" if len(distinct) != 1 or "mixed" in distinct or "unclassified" in distinct else origins[0]
    return declared == expected


def selection_digest(
    *,
    episode_ids: Iterable[str],
    origins: Iterable[str],
    provenance_hashes: Iterable[str],
    destination: str,
) -> str:
    """Hash a canonically ordered export selection and its destination."""
    episode_list = list(episode_ids)
    origins_list = list(origins)
    hashes_list = list(provenance_hashes)
    if len(episode_list) != len(origins_list) or len(episode_list) != len(hashes_list):
        raise ValueError("episode_ids, origins and provenance_hashes must have equal length")
    entries = []
    for index, episode_id in enumerate(episode_list):
        entries.append(
            {
                "episode_id": _nonempty(episode_id, "episode_id"),
                "origin": _enum(origins_list[index], READ_ORIGINS, "origin"),
                "provenance_sha256": _nonempty(hashes_list[index], "provenance_sha256"),
            }
        )
    payload = {
        "episodes": sorted(entries, key=lambda item: item["episode_id"]),
        "destination": _nonempty(destination, "destination"),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _origin_counts(raw: object) -> OriginCounts:
    if not isinstance(raw, dict):
        raise ValueError("origin_counts must be an object")
    _require_exact_keys(raw, ORIGIN_KEYS, "origin_counts")
    for key in ORIGIN_KEYS:
        if key not in raw:
            raise ValueError(f"origin_counts is missing {key}")
    return OriginCounts(
        **{key: _nonnegative_integer(raw[key], f"origin_counts.{key}") for key in ORIGIN_KEYS}
    )


def _origin_proportions(raw: object) -> OriginProportions:
    if not isinstance(raw, dict):
        raise ValueError("origin_proportions must be an object")
    _require_exact_keys(raw, ORIGIN_KEYS, "origin_proportions")
    for key in ORIGIN_KEYS:
        if key not in raw:
            raise ValueError(f"origin_proportions is missing {key}")
    values = {key: _number(raw[key], f"origin_proportions.{key}") for key in ORIGIN_KEYS}
    for key in ORIGIN_KEYS:
        if not 0 <= values[key] <= 1:
            raise ValueError(f"origin_proportions.{key} must be in [0, 1]")
    return OriginProportions(**values)


def _matching_proportions(counts: OriginCounts, total: int) -> OriginProportions:
    expected = {key: getattr(counts, key) / total for key in ORIGIN_KEYS}
    return OriginProportions(**expected)


def validate_mixed_export_audit(raw: object) -> MixedExportAudit:
    """Validate a confirmed non-real-only export audit record."""
    _reject_unsupported_provenance_profile(raw)
    if not isinstance(raw, dict):
        raise ValueError("mixed export audit must be an object")
    allowed = (
        "audit_id",
        "export_id",
        "actor_id",
        "confirmed_at",
        "destination",
        "total_episodes",
        "origin_counts",
        "selection_digest",
        "origin_proportions",
    )
    _no_unknown_keys(raw, allowed, "mixed export audit")
    total = _integer(raw.get("total_episodes"), "total_episodes")
    if total <= 0:
        raise ValueError("total_episodes must be greater than zero")
    counts = _origin_counts(raw.get("origin_counts"))
    if sum(getattr(counts, key) for key in ORIGIN_KEYS) != total:
        raise ValueError("origin_counts must sum to total_episodes")
    digest = _nonempty(raw.get("selection_digest"), "selection_digest")
    if not DIGEST_PATTERN.fullmatch(digest):
        raise ValueError("selection_digest must be a lowercase SHA-256 hex string")
    proportions = _origin_proportions(raw.get("origin_proportions"))
    expected = _matching_proportions(counts, total)
    for key in ORIGIN_KEYS:
        actual = getattr(proportions, key)
        if not math.isclose(actual, getattr(expected, key), rel_tol=1e-9, abs_tol=1e-12):
            raise ValueError(f"origin_proportions.{key} must equal its count divided by total_episodes")
    return MixedExportAudit(
        audit_id=_nonempty(raw.get("audit_id"), "audit_id"),
        export_id=_nonempty(raw.get("export_id"), "export_id"),
        actor_id=_nonempty(raw.get("actor_id"), "actor_id"),
        confirmed_at=_timestamp(raw.get("confirmed_at"), "confirmed_at"),
        destination=_nonempty(raw.get("destination"), "destination"),
        total_episodes=total,
        origin_counts=counts,
        selection_digest=digest,
        origin_proportions=proportions,
    )


def parse_provenance_document(raw: object) -> AssetProvenance | MixedExportAudit:
    """Route a document to the asset or export-audit validator."""
    _reject_unsupported_provenance_profile(raw)
    if isinstance(raw, dict) and "audit_id" in raw:
        return validate_mixed_export_audit(raw)
    return validate_asset_provenance(raw)


# ---------------------------------------------------------------------------
# Additive v2 profile extension.
#
# The definitions above are intentionally left untouched: the audit contract is
# additive-only. The definitions below override them at import time to register
# a repo-owned v2 profile. They do not claim conformance to any external
# Appendix C standard.
# ---------------------------------------------------------------------------

V2_SCHEMA_VERSION = "2.0"
V2_PROFILE_ID = "rds-repo-owned-v2"
V2_CONTRACT_GAP_REASON = (
    "v2 provenance profile is not registered: the only supported v2 profile is "
    f"{V2_PROFILE_ID!r} with schema_version {V2_SCHEMA_VERSION!r}; rejecting without mapping"
)


@dataclass(frozen=True)
class AssetProvenance:
    schema_version: str
    asset_type: str
    asset_id: str
    source: AssetOrigin
    generators: tuple[Generator, ...]
    signals: tuple[SignalProvenance, ...]
    profile: str = "v1"


@dataclass(frozen=True)
class MixedExportAudit:
    audit_id: str
    export_id: str
    actor_id: str
    confirmed_at: str
    destination: str
    total_episodes: int
    origin_counts: OriginCounts
    selection_digest: str
    origin_proportions: OriginProportions
    profile: str = "v1"


def _is_v2_schema_version(value: object) -> bool:
    if value is None:
        return False
    if isinstance(value, str) and value.strip() == SCHEMA_VERSION:
        return False
    major = _major_version(value)
    if major is not None and major >= 2:
        return True
    return _profile_text_declares_v2(value)


def _declared_v2_fields(raw: Mapping[str, Any]) -> dict[str, Any]:
    declarations: dict[str, Any] = {}
    if "schema_version" in raw and _is_v2_schema_version(raw["schema_version"]):
        declarations["schema_version"] = raw["schema_version"]
    for key in _PROFILE_DECLARATION_KEYS:
        if key in raw and _profile_text_declares_v2(raw[key]):
            declarations[key] = raw[key]
    return declarations


def _registered_profile_values(raw: Mapping[str, Any]) -> tuple[object, ...]:
    return tuple(
        raw[key]
        for key in _PROFILE_DECLARATION_KEYS
        if key in raw and _profile_text_declares_v2(raw[key])
    )


def detect_provenance_profile(raw: object) -> str:
    """Resolve the declared profile, rejecting any unregistered v2 declaration."""
    if not isinstance(raw, Mapping):
        return "v1"
    declarations = _declared_v2_fields(raw)
    if not declarations:
        return "v1"
    schema_ok = "schema_version" not in raw or raw.get("schema_version") == V2_SCHEMA_VERSION
    profile_values = _registered_profile_values(raw)
    profile_ok = bool(profile_values) and all(
        value == V2_PROFILE_ID for value in profile_values
    )
    if schema_ok and profile_ok:
        return "v2"
    raise UnsupportedProvenanceProfileError(
        UnsupportedProvenanceProfile(profile="v2", declaration=declarations)
    )


def detect_unsupported_provenance_profile(
    raw: object,
) -> UnsupportedProvenanceProfile | None:
    """Return the unsupported v2 declaration, if the document declares one."""
    try:
        detect_provenance_profile(raw)
    except UnsupportedProvenanceProfileError as error:
        return UnsupportedProvenanceProfile(
            profile=error.profile, declaration=dict(error.declaration)
        )
    return None


def _reject_unsupported_provenance_profile(raw: object) -> None:
    detect_provenance_profile(raw)


def normalize_provenance_profile(profile: object) -> str:
    """Normalize an explicit read profile selector."""
    if profile is None:
        return "v1"
    if isinstance(profile, str):
        text = profile.strip().lower()
        if text in ("v1", "v1.0", "1", "1.0"):
            return "v1"
        if text == V2_PROFILE_ID or _profile_text_declares_v2(profile):
            return "v2"
    raise ValueError("profile: must be one of v1 or v2")


def _check_keys(
    raw: dict[str, Any], allowed: tuple[str, ...], path: str, *, strict: bool
) -> None:
    if strict:
        _require_exact_keys(raw, allowed, path)
    else:
        _no_unknown_keys(raw, allowed, path)


def _validate_generator(raw: object, *, strict: bool = False) -> Generator:
    if not isinstance(raw, dict):
        raise ValueError("each generator must be an object")
    _check_keys(raw, ("name", "version", "asset_refs"), "generator", strict=strict)
    return Generator(
        name=_nonempty(raw.get("name"), "generator.name"),
        version=_nonempty(raw.get("version"), "generator.version"),
        asset_refs=_string_list(raw.get("asset_refs"), "generator.asset_refs"),
    )


def _require_distilled_evidence(
    raw: dict[str, Any], *, strict: bool = False
) -> tuple[SignalProducer, tuple[str, ...], tuple[str, ...], ReviewStatus]:
    producer = raw.get("producer")
    if not isinstance(producer, dict):
        raise ValueError("distilled signal requires a producer object")
    _check_keys(producer, ("name", "version"), "signal.producer", strict=strict)
    for field in ("teacher_dataset_refs", "calibration_refs", "human_review_status"):
        if field not in raw:
            raise ValueError(f"distilled signal is missing {field}")
    return (
        SignalProducer(
            name=_nonempty(producer.get("name"), "signal.producer.name"),
            version=_nonempty(producer.get("version"), "signal.producer.version"),
        ),
        _string_list(raw["teacher_dataset_refs"], "signal.teacher_dataset_refs"),
        _string_list(raw["calibration_refs"], "signal.calibration_refs"),
        ReviewStatus(_enum(raw["human_review_status"], REVIEW_STATUSES, "signal.human_review_status")),
    )


def validate_signal(raw: object, *, strict: bool = False) -> SignalProvenance:
    if not isinstance(raw, dict):
        raise ValueError("each signal must be an object")
    allowed = (
        "signal",
        "derivation",
        "producer",
        "teacher_dataset_refs",
        "calibration_refs",
        "human_review_status",
    )
    _check_keys(raw, allowed, "signal", strict=strict)
    derivation = SignalDerivation(
        _enum(raw.get("derivation"), DERIVATIONS, "signal.derivation")
    )
    signal = SignalProvenance(
        signal=_nonempty(raw.get("signal"), "signal.signal"),
        derivation=derivation,
    )
    if derivation is not SignalDerivation.DISTILLED:
        return signal
    producer, teachers, calibration, review = _require_distilled_evidence(raw, strict=strict)
    return SignalProvenance(
        signal=signal.signal,
        derivation=derivation,
        producer=producer,
        teacher_dataset_refs=teachers,
        calibration_refs=calibration,
        human_review_status=review,
    )


def _generators(
    raw: dict[str, Any], source: str, *, strict: bool = False
) -> tuple[Generator, ...]:
    if "generators" not in raw:
        if source in SYNTHETIC_ORIGINS:
            raise ValueError(f"{source} assets require generators")
        return ()
    values = raw["generators"]
    if not isinstance(values, list) or not values:
        raise ValueError("generators must be a non-empty array when present")
    return tuple(_validate_generator(item, strict=strict) for item in values)


def _signals(raw: dict[str, Any], *, strict: bool = False) -> tuple[SignalProvenance, ...]:
    values = raw.get("signals")
    if not isinstance(values, list):
        raise ValueError("signals must be an array")
    signals = tuple(validate_signal(item, strict=strict) for item in values)
    paths = [item.signal for item in signals]
    if len(paths) != len(set(paths)):
        raise ValueError("signal paths must be unique within an asset")
    return signals


def validate_asset_provenance(raw: object) -> AssetProvenance:
    """Validate a v1 or registered v2 asset provenance document."""
    profile = detect_provenance_profile(raw)
    if not isinstance(raw, dict):
        raise ValueError("asset provenance must be an object")
    strict = profile == "v2"
    allowed = (
        "schema_version",
        "asset_type",
        "asset_id",
        "source",
        "generators",
        "signals",
        "profile",
    )
    _check_keys(raw, allowed, "asset provenance", strict=strict)
    expected_schema = V2_SCHEMA_VERSION if strict else SCHEMA_VERSION
    _const(raw.get("schema_version"), expected_schema, "schema_version")
    if strict:
        _const(raw.get("profile"), V2_PROFILE_ID, "profile")
    return AssetProvenance(
        schema_version=expected_schema,
        asset_type=_enum(raw.get("asset_type"), ASSET_TYPES, "asset_type"),
        asset_id=_nonempty(raw.get("asset_id"), "asset_id"),
        source=AssetOrigin(_enum(raw.get("source"), NEW_ORIGINS, "source")),
        generators=_generators(raw, raw.get("source"), strict=strict),
        signals=_signals(raw, strict=strict),
        profile=profile,
    )


def validate_mixed_export_audit(raw: object) -> MixedExportAudit:
    """Validate a v1 or registered v2 confirmed non-real-only export audit."""
    profile = detect_provenance_profile(raw)
    if not isinstance(raw, dict):
        raise ValueError("mixed export audit must be an object")
    strict = profile == "v2"
    allowed = (
        "audit_id",
        "export_id",
        "actor_id",
        "confirmed_at",
        "destination",
        "total_episodes",
        "origin_counts",
        "selection_digest",
        "origin_proportions",
        "profile",
    )
    _check_keys(raw, allowed, "mixed export audit", strict=strict)
    if strict:
        _const(raw.get("profile"), V2_PROFILE_ID, "profile")
    total = _integer(raw.get("total_episodes"), "total_episodes")
    if total <= 0:
        raise ValueError("total_episodes must be greater than zero")
    counts = _origin_counts(raw.get("origin_counts"))
    if sum(getattr(counts, key) for key in ORIGIN_KEYS) != total:
        raise ValueError("origin_counts must sum to total_episodes")
    digest = _nonempty(raw.get("selection_digest"), "selection_digest")
    if not DIGEST_PATTERN.fullmatch(digest):
        raise ValueError("selection_digest must be a lowercase SHA-256 hex string")
    proportions = _origin_proportions(raw.get("origin_proportions"))
    expected = _matching_proportions(counts, total)
    for key in ORIGIN_KEYS:
        actual = getattr(proportions, key)
        if not math.isclose(actual, getattr(expected, key), rel_tol=1e-9, abs_tol=1e-12):
            raise ValueError(f"origin_proportions.{key} must equal its count divided by total_episodes")
    return MixedExportAudit(
        audit_id=_nonempty(raw.get("audit_id"), "audit_id"),
        export_id=_nonempty(raw.get("export_id"), "export_id"),
        actor_id=_nonempty(raw.get("actor_id"), "actor_id"),
        confirmed_at=_timestamp(raw.get("confirmed_at"), "confirmed_at"),
        destination=_nonempty(raw.get("destination"), "destination"),
        total_episodes=total,
        origin_counts=counts,
        selection_digest=digest,
        origin_proportions=proportions,
        profile=profile,
    )


def parse_provenance_document(raw: object) -> AssetProvenance | MixedExportAudit:
    """Route a document to the asset or export-audit validator."""
    detect_provenance_profile(raw)
    if isinstance(raw, dict) and "audit_id" in raw:
        return validate_mixed_export_audit(raw)
    return validate_asset_provenance(raw)
