"""Versioned multimodal ingestion, truth alignment and contact/slip decisions.

No v2 sensor-truth mapping is guessed. A missing adapter contract, threshold config or
calibration returns ``unavailable`` / ``indeterminate`` with the missing item named.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MODALITIES = ("depth", "tactile", "force_torque")
ALIGNMENT_STATUSES = ("success", "partial", "failed", "indeterminate")
DECISION_STATUSES = ("recorded", "indeterminate")
DECISIONS = ("contact", "slip", "no_contact")


class MultimodalEvidenceError(ValueError):
    """Base error for multimodal evidence violations."""


class InvalidStreamError(MultimodalEvidenceError):
    """A stream is missing required unit, rate, sensor identity or calibration."""


class AdapterUnavailableError(MultimodalEvidenceError):
    """No declared v2 sensor-truth adapter contract can be resolved."""


class ThresholdUnavailableError(MultimodalEvidenceError):
    """No declared match-quality/time-tolerance configuration can be resolved."""


def _nonempty_text(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise MultimodalEvidenceError(f"{label} must be a non-empty string")
    return value.strip()


def _canonical_json(payload: Mapping[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


@dataclass(frozen=True)
class SensorSample:
    timestamp_seconds: float
    values: Mapping[str, float]

    def __post_init__(self) -> None:
        import math

        if (
            isinstance(self.timestamp_seconds, bool)
            or not isinstance(self.timestamp_seconds, (int, float))
            or not math.isfinite(float(self.timestamp_seconds))
            or self.timestamp_seconds < 0
        ):
            raise InvalidStreamError("sample timestamp must be a finite non-negative number")
        if not isinstance(self.values, Mapping) or not self.values:
            raise InvalidStreamError("sample values must be a non-empty mapping")
        for key, value in self.values.items():
            if not isinstance(key, str) or not key:
                raise InvalidStreamError("sample channel names must be non-empty strings")
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise InvalidStreamError("sample values must be numeric")

    def as_dict(self) -> dict[str, Any]:
        return {
            "timestamp_seconds": float(self.timestamp_seconds),
            "values": dict(self.values),
        }


@dataclass(frozen=True)
class SensorStream:
    modality: str
    sensor_id: str
    unit: str
    sampling_rate_hz: float
    calibration_ref: str
    samples: tuple[SensorSample, ...]

    def __post_init__(self) -> None:
        import math

        if self.modality not in MODALITIES:
            raise InvalidStreamError(f"modality must be one of {MODALITIES}")
        _nonempty_text(self.sensor_id, "sensor_id")
        _nonempty_text(self.unit, "unit")
        _nonempty_text(self.calibration_ref, "calibration_ref")
        if (
            isinstance(self.sampling_rate_hz, bool)
            or not isinstance(self.sampling_rate_hz, (int, float))
            or not math.isfinite(float(self.sampling_rate_hz))
            or self.sampling_rate_hz <= 0
        ):
            raise InvalidStreamError("sampling_rate_hz must be a finite positive number")
        if not self.samples:
            raise InvalidStreamError("a stream must contain at least one sample")

    def as_dict(self) -> dict[str, Any]:
        return {
            "modality": self.modality,
            "sensor_id": self.sensor_id,
            "unit": self.unit,
            "sampling_rate_hz": self.sampling_rate_hz,
            "calibration_ref": self.calibration_ref,
            "samples": [sample.as_dict() for sample in self.samples],
        }


def parse_sensor_stream(raw: Mapping[str, Any]) -> SensorStream:
    """Reject streams without unit or calibration rather than guessing defaults."""
    if not isinstance(raw, Mapping):
        raise InvalidStreamError("stream must be an object")
    missing = [
        key
        for key in ("modality", "sensor_id", "unit", "sampling_rate_hz", "calibration_ref")
        if key not in raw or raw[key] in (None, "", [], {})
    ]
    if missing:
        raise InvalidStreamError("missing stream metadata: " + ", ".join(missing))
    raw_samples = raw.get("samples")
    if not isinstance(raw_samples, list) or not raw_samples:
        raise InvalidStreamError("missing stream samples")
    samples = tuple(
        SensorSample(
            timestamp_seconds=item["timestamp_seconds"],
            values=dict(item["values"]),
        )
        for item in raw_samples
        if isinstance(item, Mapping)
    )
    return SensorStream(
        modality=str(raw["modality"]),
        sensor_id=str(raw["sensor_id"]),
        unit=str(raw["unit"]),
        sampling_rate_hz=float(raw["sampling_rate_hz"]),
        calibration_ref=str(raw["calibration_ref"]),
        samples=samples,
    )


# --- versioned v2 sensor-truth adapter contract ---

@dataclass(frozen=True)
class SensorTruthAdapterContract:
    version: str
    truth_schema: str
    required_fields: tuple[str, ...]
    modality_bindings: Mapping[str, str]

    def as_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "truth_schema": self.truth_schema,
            "required_fields": list(self.required_fields),
            "modality_bindings": dict(self.modality_bindings),
        }


class SensorTruthAdapterStore:
    """File-backed registry of declared v2 sensor-truth adapter contracts."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()

    def _path(self, adapter_id: str) -> Path:
        name = _nonempty_text(adapter_id, "adapter_id")
        if not all(char.isalnum() or char in "._-" for char in name):
            raise MultimodalEvidenceError("adapter_id contains unsupported characters")
        return self.root / "sensor-truth-adapters" / f"{name}.json"

    def register(self, adapter_id: str, contract: SensorTruthAdapterContract) -> None:
        path = self._path(adapter_id)
        if path.exists():
            raise MultimodalEvidenceError(f"adapter {adapter_id} is already registered")
        if not isinstance(contract.required_fields, tuple) or not contract.required_fields:
            raise MultimodalEvidenceError("adapter requires declared required_fields")
        unknown = [
            modality
            for modality in contract.modality_bindings
            if modality not in MODALITIES
        ]
        if unknown:
            raise MultimodalEvidenceError(f"unknown modality bindings: {unknown}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_canonical_json(contract.as_dict()) + "\n", encoding="utf-8")

    def resolve(
        self, adapter_id: str, *, version: str
    ) -> SensorTruthAdapterContract:
        path = self._path(adapter_id)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except OSError as error:
            raise AdapterUnavailableError(
                f"sensor-truth adapter {adapter_id} has no registered contract: {error}"
            ) from error
        except json.JSONDecodeError as error:
            raise AdapterUnavailableError(
                f"sensor-truth adapter {adapter_id} has a corrupt contract: {error}"
            ) from error
        if not isinstance(raw, Mapping) or raw.get("version") != version:
            raise AdapterUnavailableError(
                f"sensor-truth adapter {adapter_id}@{version} is unavailable"
            )
        return SensorTruthAdapterContract(
            version=str(raw["version"]),
            truth_schema=str(raw["truth_schema"]),
            required_fields=tuple(str(item) for item in raw.get("required_fields", [])),
            modality_bindings=dict(raw.get("modality_bindings", {})),
        )


# --- match-quality thresholds ---

@dataclass(frozen=True)
class AlignmentThresholds:
    version: str
    min_match_quality: float
    time_tolerance_seconds: float

    def as_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "min_match_quality": self.min_match_quality,
            "time_tolerance_seconds": self.time_tolerance_seconds,
        }


class AlignmentThresholdStore:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()

    def _path(self, project_id: str) -> Path:
        name = _nonempty_text(project_id, "project_id")
        if not all(char.isalnum() or char in "._-" for char in name):
            raise MultimodalEvidenceError("project_id contains unsupported characters")
        return self.root / "alignment-thresholds" / f"{name}.json"

    def save(self, project_id: str, thresholds: AlignmentThresholds) -> AlignmentThresholds:
        if (
            isinstance(thresholds.min_match_quality, bool)
            or not isinstance(thresholds.min_match_quality, (int, float))
            or not 0 <= thresholds.min_match_quality <= 1
        ):
            raise MultimodalEvidenceError("min_match_quality must be within [0, 1]")
        if (
            isinstance(thresholds.time_tolerance_seconds, bool)
            or not isinstance(thresholds.time_tolerance_seconds, (int, float))
            or thresholds.time_tolerance_seconds < 0
        ):
            raise MultimodalEvidenceError("time_tolerance_seconds must be non-negative")
        _nonempty_text(thresholds.version, "version")
        path = self._path(project_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_canonical_json(thresholds.as_dict()) + "\n", encoding="utf-8")
        return thresholds

    def current(self, project_id: str) -> AlignmentThresholds:
        try:
            raw = json.loads(self._path(project_id).read_text(encoding="utf-8"))
        except OSError as error:
            raise ThresholdUnavailableError(
                f"alignment thresholds for {project_id} are unavailable: {error}"
            ) from error
        except json.JSONDecodeError as error:
            raise ThresholdUnavailableError(
                f"alignment thresholds for {project_id} are corrupt: {error}"
            ) from error
        if not isinstance(raw, Mapping):
            raise ThresholdUnavailableError("alignment threshold file must be an object")
        return AlignmentThresholds(
            version=str(raw["version"]),
            min_match_quality=float(raw["min_match_quality"]),
            time_tolerance_seconds=float(raw["time_tolerance_seconds"]),
        )


# --- alignment and contact/slip decisions ---

@dataclass(frozen=True)
class TruthReference:
    sensor_id: str
    timestamps_seconds: tuple[float, ...]
    values: Mapping[str, float]

    def as_dict(self) -> dict[str, Any]:
        return {
            "sensor_id": self.sensor_id,
            "timestamps_seconds": list(self.timestamps_seconds),
            "values": dict(self.values),
        }


@dataclass(frozen=True)
class AlignmentResult:
    status: str
    offset_seconds: float | None
    match_quality: float | None
    unaligned_intervals: tuple[tuple[float, float], ...]
    threshold_version: str | None
    adapter_version: str | None
    reason: str | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "offset_seconds": self.offset_seconds,
            "match_quality": self.match_quality,
            "unaligned_intervals": [list(item) for item in self.unaligned_intervals],
            "threshold_version": self.threshold_version,
            "adapter_version": self.adapter_version,
            "reason": self.reason,
        }


def align_to_truth(
    stream: SensorStream,
    truth: TruthReference,
    *,
    thresholds: AlignmentThresholds | None,
    adapter: SensorTruthAdapterContract | None,
) -> AlignmentResult:
    """Align a stream to declared truth; missing inputs are never silently mapped."""
    if adapter is None:
        return AlignmentResult(
            status="indeterminate",
            offset_seconds=None,
            match_quality=None,
            unaligned_intervals=(),
            threshold_version=None,
            adapter_version=None,
            reason="no v2 sensor-truth adapter contract is declared",
        )
    if thresholds is None:
        return AlignmentResult(
            status="indeterminate",
            offset_seconds=None,
            match_quality=None,
            unaligned_intervals=(),
            threshold_version=None,
            adapter_version=adapter.version,
            reason="match-quality/time-tolerance configuration is missing",
        )
    if stream.sensor_id != truth.sensor_id:
        return AlignmentResult(
            status="failed",
            offset_seconds=None,
            match_quality=None,
            unaligned_intervals=(),
            threshold_version=thresholds.version,
            adapter_version=adapter.version,
            reason="stream and truth sensor identities differ; no mapping is inferred",
        )
    timestamps = tuple(sorted(truth.timestamps_seconds))
    if not timestamps:
        return AlignmentResult(
            status="indeterminate",
            offset_seconds=None,
            match_quality=None,
            unaligned_intervals=(),
            threshold_version=thresholds.version,
            adapter_version=adapter.version,
            reason="truth reference has no timestamps",
        )
    matched: list[float] = []
    unaligned: list[tuple[float, float]] = []
    for sample in stream.samples:
        nearest = min(timestamps, key=lambda value: abs(value - sample.timestamp_seconds))
        delta = abs(nearest - sample.timestamp_seconds)
        if delta <= thresholds.time_tolerance_seconds:
            matched.append(1.0)
        else:
            unaligned.append(
                (
                    round(sample.timestamp_seconds, 6),
                    round(sample.timestamp_seconds + delta, 6),
                )
            )
    quality = len(matched) / len(stream.samples)
    offset = (
        round(
            sum(
                min(
                    timestamps,
                    key=lambda value: abs(value - sample.timestamp_seconds),
                )
                - sample.timestamp_seconds
                for sample in stream.samples
            )
            / len(stream.samples),
            6,
        )
        if matched
        else None
    )
    if matched and not unaligned and quality >= thresholds.min_match_quality:
        status = "success"
    elif matched:
        status = "partial" if quality >= thresholds.min_match_quality else "failed"
    else:
        status = "failed"
    return AlignmentResult(
        status=status,
        offset_seconds=offset,
        match_quality=round(quality, 6),
        unaligned_intervals=tuple(unaligned),
        threshold_version=thresholds.version,
        adapter_version=adapter.version,
        reason=None if unaligned else "all samples matched within tolerance",
    )


@dataclass(frozen=True)
class ContactSlipDecision:
    status: str
    decision: str | None
    evidence_refs: tuple[str, ...]
    reason: str | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "decision": self.decision,
            "evidence_refs": list(self.evidence_refs),
            "reason": self.reason,
        }


def decide_contact_slip(
    stream: SensorStream,
    alignment: AlignmentResult,
    *,
    force_threshold: float | None,
    evidence_refs: Sequence[str],
) -> ContactSlipDecision:
    """Only successfully aligned, calibrated tactile streams produce decisions."""
    if alignment.status != "success":
        return ContactSlipDecision(
            status="indeterminate",
            decision=None,
            evidence_refs=tuple(evidence_refs),
            reason=f"tactile stream alignment is {alignment.status}",
        )
    if not stream.calibration_ref:
        return ContactSlipDecision(
            status="indeterminate",
            decision=None,
            evidence_refs=tuple(evidence_refs),
            reason="tactile calibration reference is missing",
        )
    if (
        isinstance(force_threshold, bool)
        or not isinstance(force_threshold, (int, float))
    ):
        return ContactSlipDecision(
            status="indeterminate",
            decision=None,
            evidence_refs=tuple(evidence_refs),
            reason="force threshold is not configured",
        )
    peak = max(
        value
        for sample in stream.samples
        for value in sample.values.values()
    )
    decision = "contact" if peak >= float(force_threshold) else "no_contact"
    return ContactSlipDecision(
        status="recorded",
        decision=decision,
        evidence_refs=tuple(evidence_refs),
        reason=None,
    )
