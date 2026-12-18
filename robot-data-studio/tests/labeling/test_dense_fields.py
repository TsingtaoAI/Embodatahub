from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from robot_data_studio.labeling import (
    build_multimodal_evidence,
    build_object_state_record,
    build_object_state_transition,
    build_target_frame,
    read_dense_fields,
    validate_document,
)
from robot_data_studio.labeling.models import (
    EvidenceRef,
    MultimodalEvidenceRecord,
    ObjectStateRecord,
    ObjectStateTransition,
    ProducerDeclaration,
    TargetFrameRecord,
)
from robot_data_studio.labeling.store import TimelinePackageStore


def _producer(kind: str = "deterministic") -> dict[str, Any]:
    return ProducerDeclaration(
        name="test-producer",
        kind=kind,
        inputs=("observation.state",),
        output="annotation",
        confidence_semantics="deterministic anchor strength",
        source="tests",
        model="vlm" if kind == "model" else None,
        model_version="v1" if kind == "model" else None,
        prompt_version="p1" if kind == "model" else None,
    ).as_dict()


def _evidence(
    *,
    frame: int | None = 1,
    start_frame: int | None = 0,
    end_frame: int | None = 2,
    start_seconds: float | None = 0.0,
    end_seconds: float | None = 0.2,
    artifact_ref: str | None = "artifacts/label-timeline/thumb.png",
    resolved: bool = True,
    unresolved_references: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "frame": frame,
        "start_frame": start_frame,
        "end_frame": end_frame,
        "start_seconds": start_seconds,
        "end_seconds": end_seconds,
        "artifact_ref": artifact_ref,
        "resolved": resolved,
        "unresolved_references": list(
            unresolved_references
            if unresolved_references is not None
            else ([] if resolved else ["unresolved reference"])
        ),
    }


def _annotation(**overrides: Any) -> dict[str, Any]:
    value: dict[str, Any] = {
        "confidence": 0.9,
        "limitation": "constructed fixture",
        "producer": _producer(),
        "evidence": _evidence(),
    }
    value.update(overrides)
    return value


def _timeline() -> dict[str, Any]:
    return {
        "view": "v1",
        "episode_id": "proj/ep-0",
        "label_version": "a" * 64,
        "artifact_ref": "artifacts/label-timeline/label.json",
        "producer_identity": "deterministic-v1",
        "canonical_inputs": ["dataset://proj/ep-0/frames"],
        "stages": [
            {
                **_annotation(),
                "name": "approach",
                "start_frame": 0,
                "end_frame": 2,
                "start_seconds": 0.0,
                "end_seconds": 0.2,
            }
        ],
        "subgoals": [],
        "mistakes": [],
        "outcome": {
            **_annotation(),
            "status": "success",
            "progress": 1.0,
        },
        "execution_score": {
            "value": None,
            "producer_name": None,
            "limitation": "no score producer was recorded",
        },
        "linked_event_ids": [],
        "instruction_verifications": [],
    }


def _transition(**overrides: Any) -> dict[str, Any]:
    parameters: dict[str, Any] = {
        "from_state": "on_table",
        "to_state": "grasped",
        "status": "confirmed",
        "start_frame": 2,
        "end_frame": 3,
        "start_seconds": 0.2,
        "end_seconds": 0.3,
        "producer": _producer(),
        "evidence": _evidence(
            frame=2,
            start_frame=2,
            end_frame=3,
            start_seconds=0.2,
            end_seconds=0.3,
        ),
        "confidence": 0.9,
        "limitation": "constructed fixture",
    }
    parameters.update(overrides)
    return build_object_state_transition(**parameters)


def _artifact_exists(ref: str) -> bool:
    return ref == "artifacts/label-timeline/thumb.png"


def test_old_v1_timeline_reads_not_recorded_dense_fields() -> None:
    document = _timeline()
    original = deepcopy(document)

    fields = read_dense_fields(document)

    assert fields == {
        "object_states": {"status": "not_recorded", "items": []},
        "target_frames": {"status": "not_recorded", "items": []},
        "multimodal_evidence": {"status": "not_recorded", "items": []},
    }
    assert document == original
    assert validate_document(document).valid

    present_empty = deepcopy(document)
    present_empty["object_states"] = []
    assert read_dense_fields(present_empty)["object_states"] == {
        "status": "not_recorded",
        "items": [],
    }

    with pytest.raises(TypeError):
        read_dense_fields([])  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        read_dense_fields({**document, "target_frames": {}})


def test_legacy_v1_package_identity_is_unchanged(tmp_path: Path) -> None:
    store = TimelinePackageStore(tmp_path)
    document = _timeline()
    original = deepcopy(document)
    kwargs = {
        "producer_identity": "deterministic-v1",
        "producer_versions": {
            "kind": "deterministic",
            "taxonomy_version": "label-timeline-v1",
        },
        "canonical_inputs": ("dataset://proj/ep-0/frames",),
    }

    first = store.publish(document, **kwargs)
    fields = read_dense_fields(document)
    second = store.publish(document, **kwargs)

    assert fields["object_states"]["status"] == "not_recorded"
    assert document == original
    assert second.reference == first.reference
    assert second.label_version == first.label_version
    resolved = store.resolve(second.reference)
    assert resolved["label_version"] == first.label_version
    assert "object_states" not in resolved["timeline"]
    assert "target_frames" not in resolved["timeline"]
    assert "multimodal_evidence" not in resolved["timeline"]


def test_object_state_transitions_validate_all_three_categories() -> None:
    document = _timeline()
    document["object_states"] = [
        build_object_state_record(
            "cup-1",
            "grasp_target",
            [_transition()],
        ),
        build_object_state_record(
            "mat-1",
            "placement_location",
            [
                _transition(
                    from_state="empty",
                    to_state="occupied",
                    start_frame=4,
                    end_frame=5,
                    start_seconds=0.4,
                    end_seconds=0.5,
                    evidence=_evidence(
                        frame=4,
                        start_frame=4,
                        end_frame=5,
                        start_seconds=0.4,
                        end_seconds=0.5,
                    ),
                )
            ],
        ),
        build_object_state_record(
            "bottle-1",
            "operated_object",
            [
                build_object_state_transition(
                    from_state="grasped",
                    to_state=None,
                    status="indeterminate",
                    start_frame=6,
                    end_frame=7,
                    start_seconds=0.6,
                    end_seconds=0.7,
                    producer=_producer(),
                    evidence=_evidence(
                        frame=6,
                        start_frame=6,
                        end_frame=7,
                        start_seconds=0.6,
                        end_seconds=0.7,
                    ),
                    confidence=None,
                    limitation="no deterministic evidence supports the transition",
                )
            ],
        ),
    ]

    result = validate_document(document, artifact_exists=_artifact_exists)

    assert result.valid, result.errors
    indeterminate = document["object_states"][2]["transitions"][0]
    assert indeterminate["status"] == "indeterminate"
    assert indeterminate["to_state"] is None


def test_indeterminate_transition_without_reason_is_rejected() -> None:
    with pytest.raises(ValueError, match="requires a limitation"):
        _transition(status="indeterminate", confidence=0.4, limitation="")

    document = _timeline()
    transition = _transition()
    transition.update(
        status="indeterminate",
        confidence=0.4,
        limitation="",
    )
    document["object_states"] = [
        build_object_state_record("cup-1", "grasp_target", [transition])
    ]

    result = validate_document(document, artifact_exists=_artifact_exists)

    assert not result.valid
    assert any(
        "limitation must explain why the transition is indeterminate" in error
        for error in result.errors
    )


def test_confirmed_transition_requires_deterministic_or_human_evidence() -> None:
    with pytest.raises(ValueError, match="deterministic or human"):
        _transition(producer=_producer("model"))

    unresolved_evidence = _evidence(
        resolved=False,
        unresolved_references=["frame evidence unresolved"],
    )
    with pytest.raises(ValueError, match="resolved evidence"):
        _transition(evidence=unresolved_evidence)

    document = _timeline()
    transition = _transition()
    transition["producer"] = _producer("model")
    document["object_states"] = [
        build_object_state_record("cup-1", "grasp_target", [transition])
    ]
    result = validate_document(document, artifact_exists=_artifact_exists)
    assert not result.valid
    assert any("producer.kind" in error for error in result.errors)

    unresolved = _transition()
    unresolved["evidence"] = unresolved_evidence
    document["object_states"] = [
        build_object_state_record("cup-1", "grasp_target", [unresolved])
    ]
    result = validate_document(document, artifact_exists=_artifact_exists)
    assert not result.valid
    assert any("evidence.resolved must be true" in error for error in result.errors)


def test_target_frames_support_recorded_and_explicit_unavailable_status() -> None:
    document = _timeline()
    document["target_frames"] = [
        build_target_frame(
            object_id="cup-1",
            kind="first_target",
            status="recorded",
            frame=2,
            producer=_producer(),
            evidence=_evidence(frame=2, start_frame=2, end_frame=2, start_seconds=0.2, end_seconds=0.2),
            limitation="first grasp target frame",
        ),
        build_target_frame(
            object_id="cup-1",
            kind="final_result",
            status="unavailable",
            frame=None,
            producer=_producer(),
            evidence=_evidence(
                frame=None,
                start_frame=None,
                end_frame=None,
                start_seconds=None,
                end_seconds=None,
                artifact_ref=None,
                resolved=False,
                unresolved_references=["final result frame unavailable in source video"],
            ),
            confidence=None,
            limitation="final result frame was not captured",
        ),
    ]

    result = validate_document(document, artifact_exists=_artifact_exists)

    assert result.valid, result.errors
    unavailable = document["target_frames"][1]
    assert unavailable["status"] == "unavailable"
    assert unavailable["frame"] is None
    assert unavailable["limitation"]


def test_unresolved_recorded_target_frame_is_rejected() -> None:
    document = _timeline()
    record = build_target_frame(
        object_id="cup-1",
        kind="first_target",
        status="recorded",
        frame=2,
        producer=_producer(),
        evidence=_evidence(),
        limitation="target frame evidence",
    )
    record["evidence"] = _evidence(
        resolved=False,
        unresolved_references=["target frame artifact unresolved"],
    )
    document["target_frames"] = [record]

    result = validate_document(document, artifact_exists=_artifact_exists)

    assert not result.valid
    assert any("evidence.resolved must be true" in error for error in result.errors)

    with pytest.raises(ValueError, match="resolved evidence"):
        build_target_frame(
            object_id="cup-1",
            kind="first_target",
            status="recorded",
            frame=2,
            producer=_producer(),
            evidence=_evidence(resolved=False),
            limitation="target frame evidence",
        )
    with pytest.raises(ValueError, match="must not carry a frame"):
        build_target_frame(
            object_id="cup-1",
            kind="final_result",
            status="unavailable",
            frame=2,
            producer=_producer(),
            evidence=_evidence(),
            limitation="not recorded",
        )
    with pytest.raises(ValueError, match="requires a limitation"):
        build_target_frame(
            object_id="cup-1",
            kind="final_result",
            status="unavailable",
            frame=None,
            producer=_producer(),
            evidence=_evidence(),
            limitation="",
        )

    no_frame = _timeline()
    unavailable = build_target_frame(
        object_id="cup-1",
        kind="final_result",
        status="unavailable",
        frame=None,
        producer=_producer(),
        evidence=_evidence(),
        limitation="missing final frame",
    )
    no_frame["target_frames"] = [
        {**unavailable, "frame": 2},
    ]
    assert not validate_document(no_frame, artifact_exists=_artifact_exists).valid


def test_target_frame_duplicates_and_out_of_range_frames_are_rejected() -> None:
    document = _timeline()
    first = build_target_frame(
        object_id="cup-1",
        kind="first_target",
        status="recorded",
        frame=2,
        producer=_producer(),
        evidence=_evidence(),
        limitation="first grasp target frame",
    )
    document["target_frames"] = [first, deepcopy(first)]

    result = validate_document(
        document, artifact_exists=_artifact_exists, frame_count=2
    )

    assert not result.valid
    assert any("duplicates target frame kind" in error for error in result.errors)
    assert any("outside the episode" in error for error in result.errors)


def test_multimodal_evidence_validates_all_reference_kinds() -> None:
    document = _timeline()
    document["multimodal_evidence"] = [
        build_multimodal_evidence(
            evidence_id="depth-1",
            modality="depth",
            sensor_id="camera-depth-0",
            reference_kind="frame",
            evidence=_evidence(
                frame=3,
                start_frame=None,
                end_frame=None,
                start_seconds=None,
                end_seconds=None,
            ),
        ),
        build_multimodal_evidence(
            evidence_id="tactile-1",
            modality="tactile",
            sensor_id="tactile-left",
            reference_kind="time_interval",
            evidence=_evidence(
                frame=None,
                start_frame=2,
                end_frame=4,
                start_seconds=0.2,
                end_seconds=0.4,
            ),
        ),
        build_multimodal_evidence(
            evidence_id="wrench-1",
            modality="force_torque",
            sensor_id="ft-sensor-0",
            reference_kind="signal_segment",
            signal_path="signals/wrench",
            evidence=_evidence(
                frame=None,
                start_frame=4,
                end_frame=6,
                start_seconds=0.4,
                end_seconds=0.6,
            ),
        ),
    ]

    result = validate_document(document, artifact_exists=_artifact_exists)

    assert result.valid, result.errors
    fields = read_dense_fields(document)
    assert fields["multimodal_evidence"]["status"] == "recorded"
    assert fields["object_states"]["status"] == "not_recorded"


def test_multimodal_evidence_rejects_unresolved_or_malformed_references() -> None:
    with pytest.raises(ValueError, match="must be resolved"):
        build_multimodal_evidence(
            evidence_id="tactile-1",
            modality="tactile",
            sensor_id="tactile-left",
            reference_kind="time_interval",
            evidence=_evidence(resolved=False),
        )
    with pytest.raises(ValueError, match="artifact_ref"):
        build_multimodal_evidence(
            evidence_id="tactile-1",
            modality="tactile",
            sensor_id="tactile-left",
            reference_kind="time_interval",
            evidence=_evidence(artifact_ref=None),
        )
    with pytest.raises(ValueError, match="signal_path"):
        build_multimodal_evidence(
            evidence_id="wrench-1",
            modality="force_torque",
            sensor_id="ft-0",
            reference_kind="signal_segment",
            signal_path=None,
            evidence=_evidence(),
        )
    with pytest.raises(ValueError, match="provided together"):
        build_multimodal_evidence(
            evidence_id="tactile-1",
            modality="tactile",
            sensor_id="tactile-left",
            reference_kind="time_interval",
            evidence=_evidence(start_frame=2, end_frame=None),
        )
    with pytest.raises(ValueError, match="complete frame or seconds interval"):
        build_multimodal_evidence(
            evidence_id="tactile-1",
            modality="tactile",
            sensor_id="tactile-left",
            reference_kind="time_interval",
            evidence=_evidence(
                start_frame=None,
                end_frame=None,
                start_seconds=None,
                end_seconds=None,
            ),
        )

    document = _timeline()
    unresolved = build_multimodal_evidence(
        evidence_id="tactile-1",
        modality="tactile",
        sensor_id="tactile-left",
        reference_kind="time_interval",
        evidence=_evidence(
            frame=None,
            start_frame=2,
            end_frame=4,
            start_seconds=0.2,
            end_seconds=0.4,
        ),
    )
    unresolved["evidence"]["artifact_ref"] = "artifacts/label-timeline/missing.png"
    document["multimodal_evidence"] = [unresolved]
    result = validate_document(document, artifact_exists=_artifact_exists)
    assert not result.valid
    assert any("does not resolve" in error for error in result.errors)

    duplicate = deepcopy(document["multimodal_evidence"][0])
    duplicate["evidence"]["artifact_ref"] = "artifacts/label-timeline/thumb.png"
    bad_signal = {
        **duplicate,
        "reference_kind": "frame",
        "signal_path": "signals/unexpected",
    }
    document["multimodal_evidence"] = [duplicate, bad_signal]
    result = validate_document(document, artifact_exists=_artifact_exists)
    assert not result.valid
    assert any("signal_path must be null" in error for error in result.errors)
    assert any("evidence_id duplicates" in error for error in result.errors)


def test_dense_model_records_serialize_additively() -> None:
    producer = ProducerDeclaration(
        name="deterministic-producer",
        kind="deterministic",
        inputs=("observation.state",),
        output="annotation",
        confidence_semantics="deterministic anchor",
        source="tests",
    )
    transition = ObjectStateTransition(
        confidence=0.9,
        limitation="constructed fixture",
        producer=producer,
        evidence=EvidenceRef(frame=2, start_frame=2, end_frame=3),
        status="confirmed",
        from_state="on_table",
        to_state="grasped",
        start_frame=2,
        end_frame=3,
        start_seconds=0.2,
        end_seconds=0.3,
    )
    objects = ObjectStateRecord("cup-1", "grasp_target", (transition,))
    target = TargetFrameRecord(
        confidence=0.9,
        limitation="constructed fixture",
        producer=producer,
        evidence=EvidenceRef(frame=2),
        object_id="cup-1",
        kind="first_target",
        status="recorded",
        frame=2,
    )
    multimodal = MultimodalEvidenceRecord(
        evidence_id="depth-1",
        modality="depth",
        sensor_id="camera-depth-0",
        reference_kind="frame",
        evidence=EvidenceRef(frame=3),
    )

    assert objects.as_dict()["transitions"][0]["to_state"] == "grasped"
    assert target.as_dict()["kind"] == "first_target"
    assert multimodal.as_dict()["sensor_id"] == "camera-depth-0"
