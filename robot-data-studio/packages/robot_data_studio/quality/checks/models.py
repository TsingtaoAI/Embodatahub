"""Typed results shared by the deterministic quality checks.

A check returns one result per check identifier with the status precedence,
coverage and profile identity required by the quality-audit-events delta.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal

from robot_data_studio.quality.field_dictionary import validate_dictionary_reference

CheckStatus = Literal["passed", "finding", "unconfigured", "unavailable", "indeterminate"]
CheckId = Literal[
    "camera_stream",
    "video_timing",
    "signal_integrity",
    "field_metadata",
    "instruction_consistency",
]
CheckScope = Literal["dataset", "episode"]

# `finding` wins over every other outcome, then `indeterminate`, then `unavailable`,
# then `unconfigured`, and `passed` only when nothing else applies.
STATUS_PRECEDENCE: tuple[CheckStatus, ...] = (
    "finding",
    "indeterminate",
    "unavailable",
    "unconfigured",
    "passed",
)


def aggregate_status(statuses: Iterable[CheckStatus]) -> CheckStatus:
    """Resolve one check status from its per-item outcomes."""
    present = set(statuses)
    for status in STATUS_PRECEDENCE:
        if status in present:
            return status
    return "unconfigured"


@dataclass(frozen=True)
class CheckCoverage:
    """How much of the in-scope work a check actually evaluated."""

    evaluated: int
    total: int
    samples: int = 0
    sampling_rate: float | None = None
    detail: dict[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.evaluated < 0 or self.total < 0 or self.samples < 0:
            raise ValueError("coverage counts must be non-negative")
        if self.evaluated > self.total:
            raise ValueError("evaluated coverage must not exceed its total")
        if self.sampling_rate is not None and (
            not math.isfinite(self.sampling_rate) or self.sampling_rate <= 0
        ):
            raise ValueError("coverage sampling_rate must be finite and positive")


@dataclass(frozen=True)
class CheckIdentity:
    """The resolved rule profile a result was produced with."""

    profile_id: str
    version: str
    digest: str
    dictionary_id: str | None = None
    dictionary_version: str | None = None
    dictionary_digest: str | None = None
    primary_camera: str | None = None
    primary_camera_source: str | None = None

    def __post_init__(self) -> None:
        validate_dictionary_reference(
            self.dictionary_id,
            self.dictionary_version,
            self.dictionary_digest,
        )


def profile_snapshot_payload(identity: CheckIdentity) -> dict[str, object]:
    """Return the profile reference stored in declaration snapshots.

    Legacy profiles without a dictionary reference keep their exact payload so
    previously content-addressed snapshots remain unchanged.
    """
    payload: dict[str, object] = {
        "profile_id": identity.profile_id,
        "version": identity.version,
        "digest": identity.digest,
    }
    if identity.dictionary_id is not None:
        payload.update(
            {
                "dictionary_id": identity.dictionary_id,
                "dictionary_version": identity.dictionary_version,
                "dictionary_digest": identity.dictionary_digest,
            }
        )
    if identity.primary_camera is not None:
        payload["primary_camera"] = identity.primary_camera
    if identity.primary_camera_source is not None:
        payload["primary_camera_source"] = identity.primary_camera_source
    return payload


@dataclass(frozen=True)
class CheckResult:
    check_id: CheckId
    status: CheckStatus
    identity: CheckIdentity | None
    scope: CheckScope
    reason: str
    coverage: CheckCoverage
    limitations: tuple[str, ...] = ()
    event_ids: tuple[str, ...] = ()
    motion_evidence: dict[str, object] | None = None

    def __post_init__(self) -> None:
        if self.check_id not in (
            "camera_stream",
            "video_timing",
            "signal_integrity",
            "field_metadata",
            "instruction_consistency",
        ):
            raise ValueError(f"unknown check_id {self.check_id!r}")
        if self.status not in STATUS_PRECEDENCE:
            raise ValueError(f"unknown check status {self.status!r}")
        if self.scope not in ("dataset", "episode"):
            raise ValueError(f"unknown check scope {self.scope!r}")
        if not self.reason.strip():
            raise ValueError("check result reason must not be empty")


@dataclass(frozen=True)
class CheckFrame:
    """A camera/frame reference carried as event evidence."""

    camera: str
    frame: int
    timestamp: float

    def __post_init__(self) -> None:
        if not self.camera.strip():
            raise ValueError("check frame camera must not be empty")
        if self.frame < 0:
            raise ValueError("check frame index must be non-negative")
        if not math.isfinite(self.timestamp) or self.timestamp < 0:
            raise ValueError("check frame timestamp must be finite and non-negative")


@dataclass(frozen=True)
class CheckMeasurement:
    """A numeric measurement with the configured threshold that judged it."""

    name: str
    value: float
    threshold: float | None = None
    camera: str | None = None
    signal: str | None = None

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("check measurement name must not be empty")
        if not math.isfinite(self.value):
            raise ValueError("check measurement value must be finite")
        if self.threshold is not None and not math.isfinite(self.threshold):
            raise ValueError("check measurement threshold must be finite")
        if self.signal is not None and not self.signal.strip():
            raise ValueError("check measurement signal must not be empty")


@dataclass(frozen=True)
class SignalSeries:
    """Samples and optional declarations for one configured field path.

    Signals keep their declared unit, axis and extrinsic metadata next to the
    values so the metadata check can compare declarations without re-reading a
    mutable source. An empty sample list is allowed when only declarations
    exist; value-based comparisons then report ``unavailable``.
    """

    path: str
    timestamps: tuple[float, ...] = ()
    values: tuple[tuple[float, ...], ...] = ()
    camera: str | None = None
    unit: str | None = None
    axis: str | None = None
    extrinsic: dict[str, float] | None = None

    def __post_init__(self) -> None:
        if not self.path.strip():
            raise ValueError("signal path must not be empty")
        if len(self.timestamps) != len(self.values):
            raise ValueError("signal timestamps and values must have the same length")
        previous = None
        for timestamp in self.timestamps:
            if not math.isfinite(timestamp) or timestamp < 0:
                raise ValueError("signal timestamps must be finite and non-negative")
            if previous is not None and timestamp <= previous:
                raise ValueError("signal timestamps must strictly increase")
            previous = timestamp
        for sample in self.values:
            if not sample:
                raise ValueError("signal samples must not be empty")
            if not all(math.isfinite(component) for component in sample):
                raise ValueError("signal sample values must be finite")
        for name, text in (("camera", self.camera), ("unit", self.unit), ("axis", self.axis)):
            if text is not None and not text.strip():
                raise ValueError(f"signal {name} must not be empty")
        if self.extrinsic is not None:
            if not self.extrinsic:
                raise ValueError("signal extrinsic declaration must not be empty")
            for key, value in self.extrinsic.items():
                if not key.strip():
                    raise ValueError("signal extrinsic keys must not be empty")
                if not math.isfinite(value):
                    raise ValueError("signal extrinsic values must be finite")


@dataclass(frozen=True)
class CameraStreamFinding:
    """One swap or duplicate finding for an unordered camera pair."""

    code: Literal["camera_stream_swap", "camera_stream_duplicate"]
    cameras: tuple[str, str]
    interval: tuple[float, float]
    frames: tuple[CheckFrame, CheckFrame]
    measurements: tuple[CheckMeasurement, ...]
    summary: str
    limitation: str
    confidence: float | None = None

    def __post_init__(self) -> None:
        if len(self.cameras) != 2 or self.cameras[0] == self.cameras[1]:
            raise ValueError("a camera finding must name two distinct cameras")
        if not all(camera.strip() for camera in self.cameras):
            raise ValueError("camera finding names must not be empty")
        if len(self.frames) != 2:
            raise ValueError("a camera finding requires two frame references")
        if not all(math.isfinite(bound) and bound >= 0 for bound in self.interval):
            raise ValueError("camera finding interval must be finite and non-negative")
        if self.interval[0] > self.interval[1]:
            raise ValueError("camera finding interval must be ordered")
        if not self.measurements:
            raise ValueError("a camera finding requires at least one measurement")
        if self.confidence is not None and not 0 <= self.confidence <= 1:
            raise ValueError("camera finding confidence must be in [0, 1]")


@dataclass(frozen=True)
class CameraStreamCheckResult(CheckResult):
    findings: tuple[CameraStreamFinding, ...] = ()


@dataclass(frozen=True)
class VideoTimingFinding:
    """One speed, dropped-frame or repeated-frame finding for a video stream."""

    code: Literal["video_speed_change", "video_dropped_frames", "video_repeated_frames"]
    camera: str
    interval: tuple[float, float]
    frames: tuple[CheckFrame, ...]
    measurements: tuple[CheckMeasurement, ...]
    summary: str
    limitation: str
    confidence: float | None = None

    def __post_init__(self) -> None:
        if not self.camera.strip():
            raise ValueError("video timing finding camera must not be empty")
        if len(self.frames) > 2:
            raise ValueError("video timing findings carry at most two frame references")
        if any(frame.camera != self.camera for frame in self.frames):
            raise ValueError("video timing frame references must use the finding camera")
        if not all(math.isfinite(bound) and bound >= 0 for bound in self.interval):
            raise ValueError("video timing interval must be finite and non-negative")
        if self.interval[0] > self.interval[1]:
            raise ValueError("video timing interval must be ordered")
        if not self.measurements:
            raise ValueError("a video timing finding requires at least one measurement")
        if self.confidence is not None and not 0 <= self.confidence <= 1:
            raise ValueError("video timing finding confidence must be in [0, 1]")


@dataclass(frozen=True)
class VideoTimingCheckResult(CheckResult):
    findings: tuple[VideoTimingFinding, ...] = ()


@dataclass(frozen=True)
class SignalIntegrityFinding:
    """One pose jump or frozen-gripper finding for a configured signal path."""

    code: Literal["action_jump", "gripper_frozen"]
    path: str
    indices: tuple[int, ...] | None
    interval: tuple[float, float]
    sample_interval: tuple[int, int]
    measurements: tuple[CheckMeasurement, ...]
    summary: str
    limitation: str
    command_path: str | None = None
    command_indices: tuple[int, ...] | None = None
    confidence: float | None = None

    def __post_init__(self) -> None:
        if self.code not in ("action_jump", "gripper_frozen"):
            raise ValueError(f"unsupported signal finding code {self.code!r}")
        if not self.path.strip():
            raise ValueError("signal finding path must not be empty")
        if self.indices is not None and (not self.indices or any(i < 0 for i in self.indices)):
            raise ValueError("signal finding indices must be non-empty and non-negative")
        if not all(math.isfinite(bound) and bound >= 0 for bound in self.interval):
            raise ValueError("signal finding interval must be finite and non-negative")
        if self.interval[0] > self.interval[1]:
            raise ValueError("signal finding interval must be ordered")
        start, end = self.sample_interval
        if start < 0 or end < start:
            raise ValueError("signal finding sample interval must be ordered and non-negative")
        if not self.measurements:
            raise ValueError("a signal finding requires at least one measurement")
        if self.code == "gripper_frozen" and not (self.command_path or "").strip():
            raise ValueError("a frozen-gripper finding requires a command reference")
        if self.code == "action_jump" and self.command_path is not None:
            raise ValueError("a pose-jump finding has no command reference")
        if self.command_indices is not None and self.command_path is None:
            raise ValueError("command indices require a command path")
        if self.confidence is not None and not 0 <= self.confidence <= 1:
            raise ValueError("signal finding confidence must be in [0, 1]")


@dataclass(frozen=True)
class SignalIntegrityCheckResult(CheckResult):
    findings: tuple[SignalIntegrityFinding, ...] = ()


@dataclass(frozen=True)
class FieldMetadataFinding:
    """One declared-metadata mismatch, missing declaration or range violation."""

    code: Literal[
        "field_unit_mismatch",
        "field_axis_mismatch",
        "extrinsic_mismatch",
        "field_metadata_missing",
        "extreme_value",
    ]
    path: str
    indices: tuple[int, ...] | None
    artifact_ref: str
    expected: dict[str, object]
    observed: dict[str, object] | None
    summary: str
    limitation: str
    interval: tuple[float, float] | None = None
    measurements: tuple[CheckMeasurement, ...] = ()
    confidence: float | None = None

    def __post_init__(self) -> None:
        if self.code not in (
            "field_unit_mismatch",
            "field_axis_mismatch",
            "extrinsic_mismatch",
            "field_metadata_missing",
            "extreme_value",
        ):
            raise ValueError(f"unsupported field metadata code {self.code!r}")
        if not self.path.strip():
            raise ValueError("field metadata finding path must not be empty")
        if self.indices is not None and (not self.indices or any(i < 0 for i in self.indices)):
            raise ValueError("field metadata indices must be non-empty and non-negative")
        if not self.artifact_ref.strip():
            raise ValueError("field metadata findings require a declaration snapshot reference")
        if not self.expected:
            raise ValueError("field metadata findings must record the expected rule")
        if not self.summary.strip():
            raise ValueError("field metadata finding summary must not be empty")
        if self.interval is not None:
            if not all(math.isfinite(bound) and bound >= 0 for bound in self.interval):
                raise ValueError("field metadata interval must be finite and non-negative")
            if self.interval[0] > self.interval[1]:
                raise ValueError("field metadata interval must be ordered")
        if self.code == "extreme_value" and self.interval is None:
            raise ValueError("range violations require an affected interval")
        if self.confidence is not None and not 0 <= self.confidence <= 1:
            raise ValueError("field metadata finding confidence must be in [0, 1]")


@dataclass(frozen=True)
class FieldMetadataCheckResult(CheckResult):
    findings: tuple[FieldMetadataFinding, ...] = ()


@dataclass(frozen=True)
class InstructionDeclaration:
    """One instruction text with its declared language, task type and reference."""

    text: str
    reference: str
    language: str | None = None
    task_type: str | None = None

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("instruction text must not be empty")
        if not self.reference.strip():
            raise ValueError("instruction reference must not be empty")
        for name, value in (("language", self.language), ("task_type", self.task_type)):
            if value is not None and not value.strip():
                raise ValueError(f"instruction {name} must not be empty")


@dataclass(frozen=True)
class InstructionEpisode:
    """Instructions declared for one episode with dataset or project metadata."""

    episode_id: str
    instructions: tuple[InstructionDeclaration, ...]
    language: str | None = None
    task_type: str | None = None

    def __post_init__(self) -> None:
        if not self.episode_id.strip():
            raise ValueError("instruction episode id must not be empty")
        for name, value in (("language", self.language), ("task_type", self.task_type)):
            if value is not None and not value.strip():
                raise ValueError(f"instruction episode {name} must not be empty")
        references = [item.reference for item in self.instructions]
        if len(set(references)) != len(references):
            raise ValueError("instruction references must be unique within an episode")


@dataclass(frozen=True)
class InstructionConsistencyFinding:
    """One language, task-type or intra-episode conflict finding."""

    code: Literal[
        "instruction_language_mismatch",
        "instruction_task_mismatch",
        "instruction_conflict",
    ]
    episode_id: str
    artifact_ref: str
    expected: dict[str, object]
    observed: dict[str, object]
    references: tuple[str, ...]
    summary: str
    limitation: str
    confidence: float | None = None

    def __post_init__(self) -> None:
        if self.code not in (
            "instruction_language_mismatch",
            "instruction_task_mismatch",
            "instruction_conflict",
        ):
            raise ValueError(f"unsupported instruction finding code {self.code!r}")
        if not self.episode_id.strip():
            raise ValueError("instruction finding episode id must not be empty")
        if not self.artifact_ref.strip():
            raise ValueError("instruction findings require a declaration snapshot reference")
        if not self.expected or not self.observed:
            raise ValueError("instruction findings must record expected and observed declarations")
        if not self.references or any(not item.strip() for item in self.references):
            raise ValueError("instruction findings require non-empty instruction references")
        required = 2 if self.code == "instruction_conflict" else 1
        if len(self.references) < required:
            raise ValueError(f"{self.code} findings require at least {required} reference(s)")
        if not self.summary.strip():
            raise ValueError("instruction finding summary must not be empty")
        if self.confidence is not None and not 0 <= self.confidence <= 1:
            raise ValueError("instruction finding confidence must be in [0, 1]")


@dataclass(frozen=True)
class InstructionConsistencyCheckResult(CheckResult):
    findings: tuple[InstructionConsistencyFinding, ...] = ()
