# Multimodal evidence, v2 sensor truth and contact/slip decisions

Depth, tactile and force-torque streams carry a sensor id, unit, sampling rate and
calibration reference from ingestion. Missing unit, sampling rate, calibration or samples is
rejected; no default is assumed.

```python
from robot_data_studio.quality import (
    InvalidStreamError,
    MultimodalSensorStream as SensorStream,
    SensorSample,
    parse_sensor_stream,
)

raw = {
    "modality": "tactile",
    "sensor_id": "ft-0",
    "unit": "N",
    "sampling_rate_hz": 100.0,
    "calibration_ref": "cal-1",
    "samples": [
        {"timestamp_seconds": 0.0, "values": {"force": 0.1}},
        {"timestamp_seconds": 0.1, "values": {"force": 1.2}},
    ],
}
stream = parse_sensor_stream(raw)
assert stream.calibration_ref == "cal-1"
try:
    parse_sensor_stream({**raw, "unit": ""})
except InvalidStreamError:
    unit_rejected = True
else:
    raise AssertionError("missing unit was accepted")
assert unit_rejected
```

## Versioned v2 truth adapter and alignment configuration

A v2 sensor-truth adapter must be declared by version. Missing or corrupt contracts return
`unavailable`; no mapping is guessed. Match-quality and time tolerance come from versioned
configuration, and missing configuration yields `indeterminate`.

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from robot_data_studio.quality import (
    AdapterUnavailableError,
    AlignmentThresholds,
    AlignmentThresholdStore,
    SensorTruthAdapterContract,
    SensorTruthAdapterStore,
    ThresholdUnavailableError,
    TruthReference,
    align_to_truth,
)

contract = SensorTruthAdapterContract(
    version="v1",
    truth_schema="v2-sensor-truth@1",
    required_fields=("sensor_id", "timestamp_seconds"),
    modality_bindings={"tactile": "ft-0"},
)
truth = TruthReference(
    sensor_id="ft-0", timestamps_seconds=(0.0, 0.1), values={"force": 1.0}
)
thresholds = AlignmentThresholds(
    version="t1", min_match_quality=0.8, time_tolerance_seconds=0.02
)
aligned = align_to_truth(
    stream, truth, thresholds=thresholds, adapter=contract
)
assert aligned.status == "success"
assert aligned.match_quality == 1.0
assert aligned.threshold_version == "t1"
assert aligned.adapter_version == "v1"

unmapped = align_to_truth(stream, truth, thresholds=thresholds, adapter=None)
assert unmapped.status == "indeterminate"
assert "adapter contract" in unmapped.reason

with TemporaryDirectory() as directory:
    adapters = SensorTruthAdapterStore(Path(directory))
    try:
        adapters.resolve("missing", version="v1")
    except AdapterUnavailableError:
        adapter_missing = True
    else:
        adapter_missing = False
    adapters.register("mc-truth", contract)
    assert adapters.resolve("mc-truth", version="v1").version == "v1"

    config = AlignmentThresholdStore(Path(directory))
    try:
        config.current("project-1")
    except ThresholdUnavailableError:
        config_missing = True
    else:
        config_missing = False
    config.save("project-1", thresholds)
    assert config.current("project-1").version == "t1"
assert adapter_missing and config_missing
```

## Contact/slip decisions and export guard

Only successfully aligned, calibrated streams produce a recorded decision. Missing
alignment or calibration yields `indeterminate`, never a fabricated contact result. Optional
multimodal evidence references are valid additions to `LabelTimeline v1`, but an unresolved
reference blocks export while legacy v1 documents remain valid.

```python
from robot_data_studio.labeling import (
    UnresolvedEvidenceError,
    read_dense_fields,
)
from robot_data_studio.labeling.export import build_json_export
from robot_data_studio.quality import decide_contact_slip

decision = decide_contact_slip(
    stream, aligned, force_threshold=1.0, evidence_refs=("artifact-1",)
)
assert decision.status == "recorded"
assert decision.decision == "contact"

legacy = read_dense_fields({"stages": []})
assert legacy["multimodal_evidence"]["status"] == "not_recorded"

unresolved_timeline = {
    "episode_id": "ep-1",
    "label_version": "v1",
    "multimodal_evidence": [
        {
            "evidence_id": "depth-1",
            "modality": "depth",
            "sensor_id": "depth-0",
            "reference_kind": "frame",
            "signal_path": None,
            "evidence": {
                "resolved": False,
                "unresolved_references": ["missing.png"],
            },
        }
    ],
}
try:
    build_json_export(
        unresolved_timeline,
        reference="artifacts/label-timeline/label-ep-1.json",
        producer_identity="producer-1",
        producer_versions={"version": "v1"},
    )
except UnresolvedEvidenceError:
    export_blocked = True
else:
    export_blocked = False
assert export_blocked
```

Real production truth schemas, calibration data and threshold ownership are external
prerequisites; this module validates the contract only and makes no production claim.
