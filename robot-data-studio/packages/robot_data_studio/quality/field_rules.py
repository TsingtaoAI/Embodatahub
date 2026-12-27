"""Versioned field-rule profile for the deterministic quality checks.

The profile is the subset of the F1.5 field dictionary consumed by F2.2–F2.6.
It is stored with the project filter configuration and snapshotted per run.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from .field_dictionary import DICTIONARY_REFERENCE_KEYS, validate_dictionary_reference

SignalSemantic = Literal["pose", "gripper", "gripper_command"]
Timebase = Literal["state_action_timestamps", "episode_duration"]
DeclarationName = Literal["unit", "axis", "extrinsic"]
MotionEstimator = Literal["mean_absolute_difference"]

# An absent section leaves only the checks that depend on it unconfigured.
CHECK_RULE_SECTIONS: dict[str, tuple[str, ...]] = {
    "camera_stream": ("cameras",),
    "video_timing": ("timing",),
    "signal_integrity": ("signals",),
    "field_metadata": ("metadata",),
    "instruction_consistency": ("instructions",),
}


def _text(value: str, path: str) -> str:
    text = value.strip()
    if not text:
        raise ValueError(f"{path} must not be empty")
    return text


def _indices(value: list[int] | None, path: str) -> list[int] | None:
    if value is None:
        return None
    if not value:
        raise ValueError(f"{path} must not be empty")
    if any(index < 0 for index in value):
        raise ValueError(f"{path} must contain non-negative indices")
    if len(set(value)) != len(value):
        raise ValueError(f"{path} must not repeat indices")
    return list(value)


class CameraRule(BaseModel):
    """How one camera view proves its identity independently of the compared interval."""

    reference_frame: int | None = Field(default=None, ge=0)
    semantic_anchor: str | None = None

    @field_validator("semantic_anchor")
    @classmethod
    def _anchor(cls, value: str | None) -> str | None:
        return None if value is None else _text(value, "semantic_anchor")


class CameraRuleProfile(BaseModel):
    primary_camera: str | None = None
    cameras: dict[str, CameraRule] = Field(min_length=1)
    similarity_threshold: float = Field(ge=0, le=1, allow_inf_nan=False)
    ambiguity_margin: float = Field(ge=0, le=1, allow_inf_nan=False)
    min_covarying_samples: int = Field(default=3, ge=2)
    # Temporal co-variation separates a duplicate stream from two static views.
    min_covariation_correlation: float = Field(default=0.5, ge=-1, le=1)
    # A step whose frame-to-frame similarity drops by at least this much counts as motion.
    motion_similarity_delta: float = Field(default=0.002, ge=0, le=1)

    @field_validator("primary_camera")
    @classmethod
    def _primary_text(cls, value: str | None) -> str | None:
        return None if value is None else _text(value, "primary_camera")

    @field_validator("cameras")
    @classmethod
    def _camera_names(cls, value: dict[str, CameraRule]) -> dict[str, CameraRule]:
        if len(value) != len({name.strip() for name in value}):
            raise ValueError("cameras must not repeat camera names")
        return {_text(name, "cameras"): rule for name, rule in value.items()}



@dataclass(frozen=True)
class PrimaryCameraResolution:
    camera: str | None
    source: Literal["profile", "dataset", "unconfigured"]
    reason: str | None = None


def resolve_primary_camera(
    profile_camera: str | None,
    dataset_camera: str | None,
    stream_names: set[str] | frozenset[str],
) -> PrimaryCameraResolution:
    """Resolve primary view in the configured precedence without guessing."""
    if profile_camera is not None:
        if profile_camera in stream_names:
            return PrimaryCameraResolution(profile_camera, "profile")
        return PrimaryCameraResolution(
            None,
            "unconfigured",
            f"profile primary_camera {profile_camera!r} does not match a configured stream",
        )
    if dataset_camera is not None:
        if dataset_camera in stream_names:
            return PrimaryCameraResolution(dataset_camera, "dataset")
        return PrimaryCameraResolution(
            None,
            "unconfigured",
            f"dataset primary_camera {dataset_camera!r} does not match a configured stream",
        )
    return PrimaryCameraResolution(
        None, "unconfigured", "primary_camera is not configured by profile or dataset"
    )


class TimingRuleProfile(BaseModel):
    reference_timebase: Timebase
    speed_ratio_tolerance: float = Field(ge=0, allow_inf_nan=False)
    dropped_frame_gap_multiple: float = Field(default=2.0, ge=1, allow_inf_nan=False)
    repeated_frame_similarity: float = Field(default=0.99, ge=0, le=1)
    repeated_frame_min_run: int = Field(default=2, ge=2)
    repeated_frame_motion_delta: float = Field(default=0.002, ge=0, le=1)
    expected_frame_interval_seconds: float | None = Field(default=None, gt=0)
    min_sampling_fps: float | None = Field(default=None, gt=0)
    motion_estimator: MotionEstimator | None = None
    flow_motion_threshold_px: float = Field(default=0.75, ge=0, allow_inf_nan=False)
    flow_minimum_coverage: float = Field(default=0.5, ge=0, le=1, allow_inf_nan=False)


class SignalRule(BaseModel):
    """A pose or gripper channel addressed by path and explicit dimension indices."""

    path: str
    indices: list[int] | None = None
    semantics: SignalSemantic
    camera: str | None = None
    step_threshold: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    step_window_frames: int = Field(default=1, ge=1)
    position_tolerance: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    closed_threshold: float | None = Field(
        default=None,
        ge=0,
        le=1,
        allow_inf_nan=False,
        exclude_if=lambda value: value is None,
    )
    freeze_duration_seconds: float | None = Field(default=None, gt=0)
    command_path: str | None = None
    command_indices: list[int] | None = None
    command_delta: float | None = Field(default=None, ge=0, allow_inf_nan=False)

    @field_validator("path", "command_path")
    @classmethod
    def _path_text(cls, value: str | None) -> str | None:
        return None if value is None else _text(value, "path")

    @field_validator("indices")
    @classmethod
    def _signal_indices(cls, value: list[int] | None) -> list[int] | None:
        return _indices(value, "indices")

    @field_validator("command_indices")
    @classmethod
    def _command_indices(cls, value: list[int] | None) -> list[int] | None:
        return _indices(value, "command_indices")

    @field_validator("camera")
    @classmethod
    def _camera_text(cls, value: str | None) -> str | None:
        return None if value is None else _text(value, "camera")

    @model_validator(mode="after")
    def _semantics_requirements(self) -> SignalRule:
        if self.semantics == "pose" and self.step_threshold is None:
            raise ValueError("pose signals require step_threshold")
        if self.semantics == "gripper":
            missing = [
                name
                for name in (
                    "position_tolerance",
                    "freeze_duration_seconds",
                    "command_path",
                    "command_delta",
                )
                if getattr(self, name) is None
            ]
            if missing:
                raise ValueError(f"gripper signals require {', '.join(missing)}")
        return self


class RangeRule(BaseModel):
    min: float = Field(allow_inf_nan=False)
    max: float = Field(allow_inf_nan=False)

    @model_validator(mode="after")
    def _ordered(self) -> RangeRule:
        if self.min > self.max:
            raise ValueError("range.min must not exceed range.max")
        return self


class ExtrinsicRule(BaseModel):
    expected: dict[str, float] | None = None
    tolerance: float = Field(default=0.0, ge=0, allow_inf_nan=False)
    required: bool = False

    @field_validator("expected")
    @classmethod
    def _finite_expected(cls, value: dict[str, float] | None) -> dict[str, float] | None:
        if value is None:
            return None
        if not value:
            raise ValueError("extrinsic.expected must not be empty")
        for key, item in value.items():
            if not key.strip():
                raise ValueError("extrinsic.expected keys must not be empty")
            if not math.isfinite(item):
                raise ValueError(f"extrinsic.expected.{key} must be finite")
        return value


class FieldMetadataRule(BaseModel):
    """Declared unit, range, axis or extrinsic expectation for one signal path."""

    path: str
    indices: list[int] | None = None
    camera: str | None = None
    expected_unit: str | None = None
    range: RangeRule | None = None
    expected_axis: str | None = None
    extrinsic: ExtrinsicRule | None = None
    required_declarations: list[DeclarationName] = Field(default_factory=list)

    @field_validator("path")
    @classmethod
    def _path_text(cls, value: str) -> str:
        return _text(value, "path")

    @field_validator("indices")
    @classmethod
    def _indices_value(cls, value: list[int] | None) -> list[int] | None:
        return _indices(value, "indices")

    @field_validator("camera", "expected_unit", "expected_axis")
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        return None if value is None else _text(value, "field")

    @field_validator("required_declarations")
    @classmethod
    def _unique_declarations(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("required_declarations must not repeat entries")
        return value

    @model_validator(mode="after")
    def _declares_something(self) -> FieldMetadataRule:
        if (
            self.expected_unit is None
            and self.range is None
            and self.expected_axis is None
            and self.extrinsic is None
            and not self.required_declarations
        ):
            raise ValueError("metadata rules must declare an expected value or required declaration")
        return self


class InstructionRule(BaseModel):
    id: str
    language: str
    task_type: str
    forms: list[str] = Field(min_length=1)

    @field_validator("id", "language", "task_type")
    @classmethod
    def _text_fields(cls, value: str) -> str:
        return _text(value, "instruction rule")

    @field_validator("forms")
    @classmethod
    def _forms(cls, value: list[str]) -> list[str]:
        cleaned = [_text(form, "forms") for form in value]
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("forms must not repeat within a rule")
        return cleaned


class InstructionRuleProfile(BaseModel):
    rules: list[InstructionRule] = Field(min_length=1)
    incompatible_pairs: list[tuple[str, str]] = Field(default_factory=list)

    @model_validator(mode="after")
    def _consistent(self) -> InstructionRuleProfile:
        ids = [rule.id for rule in self.rules]
        if len(set(ids)) != len(ids):
            raise ValueError("instruction rule ids must be unique")
        seen_forms: dict[str, str] = {}
        for rule in self.rules:
            for form in rule.forms:
                owner = seen_forms.get(form)
                if owner is not None:
                    raise ValueError(
                        f"form {form!r} is declared by both {owner!r} and {rule.id!r}"
                    )
                seen_forms[form] = rule.id
        known = set(ids)
        pairs: list[tuple[str, str]] = []
        for first, second in self.incompatible_pairs:
            if first not in known or second not in known:
                raise ValueError("incompatible_pairs must reference declared rule ids")
            if first == second:
                raise ValueError("incompatible_pairs must not pair a rule with itself")
            pairs.append(tuple(sorted((first, second))))
        if len(set(pairs)) != len(pairs):
            raise ValueError("incompatible_pairs must not repeat pairs")
        return self


class FieldRuleProfile(BaseModel):
    """One versioned rule profile; absent sections leave only their checks unconfigured."""

    profile_id: str
    version: str
    cameras: CameraRuleProfile | None = None
    timing: TimingRuleProfile | None = None
    signals: list[SignalRule] | None = Field(default=None, min_length=1)
    metadata: list[FieldMetadataRule] | None = Field(default=None, min_length=1)
    instructions: InstructionRuleProfile | None = None
    dictionary_id: str | None = None
    dictionary_version: str | None = None
    dictionary_digest: str | None = None

    @field_validator("profile_id", "version")
    @classmethod
    def _identity_text(cls, value: str) -> str:
        return _text(value, "profile identity")

    @field_validator("dictionary_id", "dictionary_version")
    @classmethod
    def _dictionary_identity_text(cls, value: str | None) -> str | None:
        return None if value is None else _text(value, "dictionary reference")

    @model_validator(mode="after")
    def _dictionary_reference(self) -> FieldRuleProfile:
        validate_dictionary_reference(
            self.dictionary_id,
            self.dictionary_version,
            self.dictionary_digest,
        )
        return self

    @model_validator(mode="after")
    def _has_section(self) -> FieldRuleProfile:
        if all(
            section is None
            for section in (
                self.cameras,
                self.timing,
                self.signals,
                self.metadata,
                self.instructions,
            )
        ):
            raise ValueError("field rule profile must declare at least one check section")
        return self

    @model_validator(mode="after")
    def _cross_references(self) -> FieldRuleProfile:
        camera_names = None if self.cameras is None else set(self.cameras.cameras)

        for name, rules in (("signals", self.signals), ("metadata", self.metadata)):
            selectors: dict[str, list[set[int] | None]] = {}
            for rule in rules or ():
                camera = getattr(rule, "camera", None)
                if camera is not None and (camera_names is None or camera not in camera_names):
                    raise ValueError(
                        f"{name}.{rule.path}.camera {camera!r} is not declared under cameras"
                    )
                indices = None if rule.indices is None else set(rule.indices)
                for previous in selectors.get(rule.path, ()):
                    if indices is None or previous is None or indices & previous:
                        raise ValueError(
                            f"{name}.{rule.path}: duplicate field path or overlapping indices"
                        )
                selectors.setdefault(rule.path, []).append(indices)

        if self.signals:
            commands = {
                rule.path for rule in self.signals if rule.semantics == "gripper_command"
            }
            for rule in self.signals:
                if rule.semantics == "gripper" and (rule.command_path or "") not in commands:
                    raise ValueError(
                        f"signals.{rule.path}.command_path must reference a gripper_command signal"
                    )
        return self

    def content_digest(self) -> str:
        payload = self.model_dump(mode="json")
        if self.dictionary_id is None:
            for key in DICTIONARY_REFERENCE_KEYS:
                payload.pop(key, None)
        encoded = json.dumps(
            payload,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    def configured_checks(self) -> tuple[str, ...]:
        """Return the check identifiers whose rule section is present."""
        return tuple(
            check_id
            for check_id, sections in CHECK_RULE_SECTIONS.items()
            if all(getattr(self, section) is not None for section in sections)
        )
