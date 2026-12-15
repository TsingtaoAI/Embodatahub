"""Canonical audit event taxonomy.

This registry is the single source of truth for new event codes. Legacy values are
classified for historical reads but are never accepted from new producers.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class EventCategory(str, Enum):
    RECORDING_FAULT = "recording_fault"
    DEMONSTRATION_MISTAKE = "demonstration_mistake"
    DATA_QUALITY = "data_quality"
    INSTRUCTION_PROBLEM = "instruction_problem"


class EventSeverity(str, Enum):
    INFO = "info"
    WARN = "warn"
    ERROR = "error"
    CRITICAL = "critical"


class TaxonomyStatus(str, Enum):
    VALID_V1 = "valid-v1"
    LEGACY_ALIAS = "legacy-alias"
    LEGACY_UNCLASSIFIED = "legacy-unclassified"
    STATUS_ONLY = "status-only"


class CodeKind(str, Enum):
    CANONICAL = "canonical"
    LEGACY_ALIAS = "legacy-alias"
    CATEGORY_ALIAS = "category-alias"
    STATUS_ONLY = "status-only"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class TaxonomyEntry:
    code: str
    category: EventCategory
    severity: EventSeverity


@dataclass(frozen=True)
class CodeResolution:
    kind: CodeKind
    original: str
    canonical_code: str | None
    category: EventCategory | None
    severity: EventSeverity | None
    taxonomy_status: TaxonomyStatus


def _entry(code: str, category: EventCategory, severity: EventSeverity) -> TaxonomyEntry:
    return TaxonomyEntry(code=code, category=category, severity=severity)


CANONICAL_REGISTRY: dict[str, TaxonomyEntry] = {
    entry.code: entry
    for entry in (
        _entry("empty_episode", EventCategory.DATA_QUALITY, EventSeverity.CRITICAL),
        _entry("dimension_mismatch", EventCategory.DATA_QUALITY, EventSeverity.CRITICAL),
        _entry("non_finite_signal", EventCategory.DATA_QUALITY, EventSeverity.CRITICAL),
        _entry("non_monotonic_timestamp", EventCategory.DATA_QUALITY, EventSeverity.CRITICAL),
        _entry("task_description_missing", EventCategory.INSTRUCTION_PROBLEM, EventSeverity.WARN),
        _entry("instruction_language_mismatch", EventCategory.INSTRUCTION_PROBLEM, EventSeverity.WARN),
        _entry("instruction_task_mismatch", EventCategory.INSTRUCTION_PROBLEM, EventSeverity.WARN),
        _entry("instruction_conflict", EventCategory.INSTRUCTION_PROBLEM, EventSeverity.WARN),
        _entry("camera_naming", EventCategory.DATA_QUALITY, EventSeverity.WARN),
        _entry("resolution_unknown", EventCategory.DATA_QUALITY, EventSeverity.WARN),
        _entry("resolution_inconsistent", EventCategory.DATA_QUALITY, EventSeverity.WARN),
        _entry("single_view", EventCategory.DATA_QUALITY, EventSeverity.INFO),
        _entry("action_missing", EventCategory.DATA_QUALITY, EventSeverity.WARN),
        _entry("action_names_missing", EventCategory.DATA_QUALITY, EventSeverity.WARN),
        _entry("dimension_metadata_mismatch", EventCategory.DATA_QUALITY, EventSeverity.WARN),
        _entry("episode_incomplete", EventCategory.DATA_QUALITY, EventSeverity.WARN),
        _entry("video_file_missing", EventCategory.RECORDING_FAULT, EventSeverity.WARN),
        _entry("action_jump", EventCategory.DATA_QUALITY, EventSeverity.WARN),
        _entry("gripper_frozen", EventCategory.DATA_QUALITY, EventSeverity.WARN),
        _entry("state_action_alignment", EventCategory.RECORDING_FAULT, EventSeverity.WARN),
        _entry("extreme_value", EventCategory.DATA_QUALITY, EventSeverity.WARN),
        _entry("field_unit_mismatch", EventCategory.DATA_QUALITY, EventSeverity.WARN),
        _entry("field_axis_mismatch", EventCategory.DATA_QUALITY, EventSeverity.WARN),
        _entry("extrinsic_mismatch", EventCategory.DATA_QUALITY, EventSeverity.WARN),
        _entry("field_metadata_missing", EventCategory.DATA_QUALITY, EventSeverity.WARN),
        _entry("kinematic_consistency", EventCategory.DATA_QUALITY, EventSeverity.WARN),
        _entry("orientation_alignment", EventCategory.DATA_QUALITY, EventSeverity.WARN),
        _entry("multimodal_alignment", EventCategory.RECORDING_FAULT, EventSeverity.WARN),
        _entry("metadata_completeness", EventCategory.DATA_QUALITY, EventSeverity.WARN),
        _entry("visual_quality", EventCategory.RECORDING_FAULT, EventSeverity.WARN),
        _entry("temporal_timestamp_gap", EventCategory.RECORDING_FAULT, EventSeverity.WARN),
        _entry("temporal_coverage_insufficient", EventCategory.RECORDING_FAULT, EventSeverity.WARN),
        _entry("bad_frame", EventCategory.RECORDING_FAULT, EventSeverity.CRITICAL),
        _entry("freeze", EventCategory.RECORDING_FAULT, EventSeverity.ERROR),
        _entry("blur", EventCategory.RECORDING_FAULT, EventSeverity.WARN),
        _entry("dark", EventCategory.RECORDING_FAULT, EventSeverity.WARN),
        _entry("bright", EventCategory.RECORDING_FAULT, EventSeverity.WARN),
        _entry("low_contrast", EventCategory.RECORDING_FAULT, EventSeverity.WARN),
        _entry("low_visual_quality", EventCategory.RECORDING_FAULT, EventSeverity.WARN),
        _entry("low_sudden_change", EventCategory.DATA_QUALITY, EventSeverity.WARN),
        _entry("low_state_action_alignment", EventCategory.RECORDING_FAULT, EventSeverity.WARN),
        _entry("low_extreme_value", EventCategory.DATA_QUALITY, EventSeverity.WARN),
        _entry("low_orientation_alignment", EventCategory.RECORDING_FAULT, EventSeverity.WARN),
        _entry("low_multimodal_alignment", EventCategory.RECORDING_FAULT, EventSeverity.WARN),
        _entry("low_task_success", EventCategory.DEMONSTRATION_MISTAKE, EventSeverity.WARN),
        _entry("camera_stream_swap", EventCategory.RECORDING_FAULT, EventSeverity.WARN),
        _entry("camera_stream_duplicate", EventCategory.RECORDING_FAULT, EventSeverity.WARN),
        _entry("video_speed_change", EventCategory.RECORDING_FAULT, EventSeverity.WARN),
        _entry("video_dropped_frames", EventCategory.RECORDING_FAULT, EventSeverity.WARN),
        _entry("video_repeated_frames", EventCategory.RECORDING_FAULT, EventSeverity.WARN),
    )
}

LEGACY_ALIASES: dict[str, str] = {
    "sudden_change": "action_jump",
    "time_sync": "state_action_alignment",
    "video_blur": "blur",
    "video_dark": "dark",
    "video_bright": "bright",
    "video_low_contrast": "low_contrast",
    "video_freeze": "freeze",
    "temporal_low_frequency": "temporal_coverage_insufficient",
    "temporal_clock_drift": "multimodal_alignment",
}

# Producers that build a code from an alignment issue type must map it before
# publication; the alias rows above only cover stored historical results.
TEMPORAL_ISSUE_CODES: dict[str, str] = {
    "timestamp_gap": "temporal_timestamp_gap",
    "coverage_insufficient": "temporal_coverage_insufficient",
    "low_frequency": "temporal_coverage_insufficient",
    "clock_drift": "multimodal_alignment",
}

# Category aliases are not event codes. They only appear in historical payloads.
CATEGORY_ALIASES: dict[str, EventCategory] = {
    "instruction_mismatch": EventCategory.INSTRUCTION_PROBLEM,
}

STATUS_ONLY_CODES: frozenset[str] = frozenset(
    {
        "video_missing",
        "decode_failed",
        "vlm_unavailable",
        "vlm_failed",
        "model_not_available",
        "not_configured",
        "kinematic_consistency_unconfigured",
        "orientation_alignment_unconfigured",
        "disabled",
        "backend_missing",
        "urdf_missing",
        "eef_pose_missing",
        "fk_failed",
        "integrity_failure",
    }
)


def classify_code(code: str) -> CodeResolution:
    """Classify a stored or submitted code without changing its original value."""
    if code in CANONICAL_REGISTRY:
        entry = CANONICAL_REGISTRY[code]
        return CodeResolution(
            CodeKind.CANONICAL, code, code, entry.category, entry.severity, TaxonomyStatus.VALID_V1
        )
    if code in LEGACY_ALIASES:
        canonical = LEGACY_ALIASES[code]
        entry = CANONICAL_REGISTRY[canonical]
        return CodeResolution(
            CodeKind.LEGACY_ALIAS,
            code,
            canonical,
            entry.category,
            entry.severity,
            TaxonomyStatus.LEGACY_ALIAS,
        )
    if code in CATEGORY_ALIASES:
        return CodeResolution(
            CodeKind.CATEGORY_ALIAS,
            code,
            None,
            CATEGORY_ALIASES[code],
            None,
            TaxonomyStatus.LEGACY_ALIAS,
        )
    if code in STATUS_ONLY_CODES:
        return CodeResolution(
            CodeKind.STATUS_ONLY, code, None, None, None, TaxonomyStatus.STATUS_ONLY
        )
    return CodeResolution(
        CodeKind.UNKNOWN, code, None, None, None, TaxonomyStatus.LEGACY_UNCLASSIFIED
    )


def entry_for(code: str) -> TaxonomyEntry:
    """Return a canonical entry, rejecting every other code kind."""
    resolution = classify_code(code)
    if resolution.kind is CodeKind.CANONICAL:
        return CANONICAL_REGISTRY[code]
    raise ValueError(f"code {code!r} is not a canonical event code")


def canonical_code_for(code: str) -> str:
    """Return a canonical code for new publication; aliases are not accepted."""
    resolution = classify_code(code)
    if resolution.kind is CodeKind.CANONICAL:
        return code
    if isinstance(code, str):
        if code.startswith("low_") and resolution.kind is CodeKind.UNKNOWN:
            raise ValueError(f"unregistered low_* code {code!r}: allowed suffixes are fixed")
        if code.startswith("temporal_") and resolution.kind is CodeKind.UNKNOWN:
            raise ValueError(f"unregistered temporal_* code {code!r}: only two codes are canonical")
    raise ValueError(f"code {code!r} is not a canonical event code")


def resolve_legacy_alias(code: str) -> str | None:
    """Return the canonical code for a legacy alias, or None."""
    return LEGACY_ALIASES.get(code)


def canonical_code_for_temporal_issue(issue_type: str) -> str:
    """Map a temporal-alignment issue type to the canonical code to publish."""
    try:
        code = TEMPORAL_ISSUE_CODES[issue_type]
    except KeyError as error:
        raise ValueError(f"unknown temporal issue type {issue_type!r}") from error
    canonical_code_for(code)
    return code


def is_status_only(code: str) -> bool:
    return code in STATUS_ONLY_CODES


def resolve_category(value: str | EventCategory) -> EventCategory:
    if isinstance(value, EventCategory):
        return value
    if isinstance(value, str):
        try:
            return EventCategory(value)
        except ValueError:
            alias = CATEGORY_ALIASES.get(value)
            if alias is not None:
                return alias
    raise ValueError(f"unknown category {value!r}")


def resolve_severity(value: str | EventSeverity) -> EventSeverity:
    if isinstance(value, EventSeverity):
        return value
    try:
        return EventSeverity(value)
    except ValueError as error:
        raise ValueError(f"unknown severity {value!r}") from error
