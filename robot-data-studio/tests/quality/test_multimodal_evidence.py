from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from robot_data_studio.labeling import UnresolvedEvidenceError as LabelingUnresolvedError
from robot_data_studio.labeling.export import build_json_export
from robot_data_studio.quality import (
    AdapterUnavailableError,
    AlignmentResult,
    AlignmentThresholds,
    AlignmentThresholdStore,
    InvalidStreamError,
    SensorSample,
    SensorTruthAdapterContract,
    SensorTruthAdapterStore,
    ThresholdUnavailableError,
    TruthReference,
    align_to_truth,
    decide_contact_slip,
    parse_sensor_stream,
)
from robot_data_studio.quality import MultimodalSensorStream as SensorStream


def _stream(**overrides: Any) -> SensorStream:
    parameters: dict[str, Any] = {
        "modality": "tactile",
        "sensor_id": "ft-0",
        "unit": "N",
        "sampling_rate_hz": 100.0,
        "calibration_ref": "cal-1",
        "samples": (
            SensorSample(0.0, {"force": 0.1}),
            SensorSample(0.1, {"force": 1.2}),
        ),
    }
    parameters.update(overrides)
    return SensorStream(**parameters)


def _adapter(version: str = "v1") -> SensorTruthAdapterContract:
    return SensorTruthAdapterContract(
        version=version,
        truth_schema="v2-sensor-truth@1",
        required_fields=("sensor_id", "timestamp_seconds"),
        modality_bindings={"tactile": "ft-0"},
    )


def _thresholds() -> AlignmentThresholds:
    return AlignmentThresholds("t1", min_match_quality=0.8, time_tolerance_seconds=0.02)


def _truth() -> TruthReference:
    return TruthReference(
        sensor_id="ft-0",
        timestamps_seconds=(0.0, 0.1),
        values={"force": 1.0},
    )


def test_stream_ingestion_rejects_missing_unit_or_calibration() -> None:
    valid = parse_sensor_stream(_stream().as_dict())
    assert valid.modality == "tactile"
    with pytest.raises(InvalidStreamError, match="missing stream metadata"):
        raw = _stream().as_dict()
        raw.pop("unit")
        parse_sensor_stream(raw)
    with pytest.raises(InvalidStreamError, match="missing stream metadata"):
        raw = _stream().as_dict()
        raw["calibration_ref"] = ""
        parse_sensor_stream(raw)
    with pytest.raises(InvalidStreamError, match="at least one sample"):
        _stream(samples=())


def test_adapter_and_threshold_registries_fail_closed(tmp_path: Path) -> None:
    adapters = SensorTruthAdapterStore(tmp_path)
    with pytest.raises(AdapterUnavailableError, match="no registered contract"):
        adapters.resolve("missing", version="v1")
    adapters.register("mc-truth", _adapter())
    assert adapters.resolve("mc-truth", version="v1").truth_schema == "v2-sensor-truth@1"
    with pytest.raises(AdapterUnavailableError, match="unavailable"):
        adapters.resolve("mc-truth", version="v9")

    thresholds = AlignmentThresholdStore(tmp_path)
    with pytest.raises(ThresholdUnavailableError, match="unavailable"):
        thresholds.current("project-1")
    thresholds.save("project-1", _thresholds())
    assert thresholds.current("project-1").version == "t1"


def test_alignment_reports_success_partial_and_failure() -> None:
    success = align_to_truth(
        _stream(), _truth(), thresholds=_thresholds(), adapter=_adapter()
    )
    assert isinstance(success, AlignmentResult)
    assert success.status == "success"
    assert success.match_quality == 1.0
    assert success.offset_seconds == 0.0
    assert success.unaligned_intervals == ()

    partial_stream = _stream(
        samples=(
            SensorSample(0.0, {"force": 0.1}),
            SensorSample(0.1, {"force": 1.2}),
            SensorSample(0.5, {"force": 2.0}),
        )
    )
    partial = align_to_truth(
        partial_stream, _truth(), thresholds=_thresholds(), adapter=_adapter()
    )
    assert partial.status == "failed"
    assert partial.match_quality == pytest.approx(2 / 3, abs=1e-6)
    assert len(partial.unaligned_intervals) == 1

    wrong_sensor = align_to_truth(
        _stream(sensor_id="other"), _truth(), thresholds=_thresholds(), adapter=_adapter()
    )
    assert wrong_sensor.status == "failed"
    assert "sensor identities differ" in (wrong_sensor.reason or "")


def test_missing_adapter_or_threshold_is_indeterminate() -> None:
    no_adapter = align_to_truth(
        _stream(), _truth(), thresholds=_thresholds(), adapter=None
    )
    assert no_adapter.status == "indeterminate"
    assert "adapter contract" in (no_adapter.reason or "")
    no_threshold = align_to_truth(
        _stream(), _truth(), thresholds=None, adapter=_adapter()
    )
    assert no_threshold.status == "indeterminate"
    assert "configuration is missing" in (no_threshold.reason or "")


def test_contact_slip_needs_alignment_and_calibration() -> None:
    aligned = align_to_truth(
        _stream(), _truth(), thresholds=_thresholds(), adapter=_adapter()
    )
    decision = decide_contact_slip(
        _stream(), aligned, force_threshold=1.0, evidence_refs=("artifact-1",)
    )
    assert decision.status == "recorded"
    assert decision.decision == "contact"
    assert decision.evidence_refs == ("artifact-1",)

    unaligned = align_to_truth(
        _stream(samples=(SensorSample(0.5, {"force": 1.0}),)),
        _truth(),
        thresholds=_thresholds(),
        adapter=_adapter(),
    )
    assert decide_contact_slip(
        _stream(), unaligned, force_threshold=1.0, evidence_refs=()
    ).status == "indeterminate"
    assert decide_contact_slip(
        _stream(), aligned, force_threshold=None, evidence_refs=()
    ).status == "indeterminate"


def test_multimodal_export_blocks_unresolved_evidence() -> None:
    timeline = {
        "episode_id": "ep-1",
        "label_version": "v1",
        "multimodal_evidence": [
            {
                "evidence_id": "depth-1",
                "modality": "depth",
                "sensor_id": "depth-0",
                "reference_kind": "frame",
                "signal_path": None,
                "evidence": {"resolved": False, "unresolved_references": ["missing.png"]},
            }
        ],
    }
    kwargs = {
        "reference": "artifacts/label-timeline/label-ep-1.json",
        "producer_identity": "producer-1",
        "producer_versions": {"version": "v1"},
    }
    with pytest.raises(LabelingUnresolvedError, match="unresolved"):
        build_json_export(timeline, **kwargs)
