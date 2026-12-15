from __future__ import annotations

from copy import deepcopy
from typing import Any

from robot_data_studio.labeling.models import EvidenceRef, ProducerDeclaration
from robot_data_studio.labeling.validator import validate_document


def _producer(kind: str = "deterministic") -> dict[str, Any]:
    model = None
    model_version = None
    prompt_version = None
    if kind == "model":
        model = "vlm-test"
        model_version = "v1"
        prompt_version = "p1"
    return ProducerDeclaration(
        name="test-producer",
        kind=kind,
        inputs=("observation.state",),
        output="stage",
        confidence_semantics="deterministic anchor strength",
        source="tests",
        model=model,
        model_version=model_version,
        prompt_version=prompt_version,
    ).as_dict()


def _annotation() -> dict[str, Any]:
    return {
        "confidence": 0.9,
        "limitation": "constructed fixture",
        "producer": _producer(),
        "evidence": EvidenceRef(start_frame=0, end_frame=2, start_seconds=0.0, end_seconds=0.2).as_dict(),
    }


def _timeline() -> dict[str, Any]:
    stage = {
        **_annotation(),
        "name": "approach",
        "start_frame": 0,
        "end_frame": 2,
        "start_seconds": 0.0,
        "end_seconds": 0.2,
    }
    subgoal = {
        **_annotation(),
        "name": "grasp",
        "status": "achieved",
        "start_frame": 0,
        "end_frame": 2,
        "start_seconds": 0.0,
        "end_seconds": 0.2,
    }
    outcome = {**_annotation(), "status": "success", "progress": 1.0}
    return {
        "view": "v1",
        "episode_id": "proj/ep-0",
        "label_version": "a" * 64,
        "artifact_ref": "artifacts/label-timeline/label.json",
        "producer_identity": "deterministic-v1",
        "canonical_inputs": ["dataset://proj/ep-0/frames"],
        "stages": [stage],
        "subgoals": [subgoal],
        "mistakes": [],
        "outcome": outcome,
        "execution_score": {
            "value": None,
            "producer_name": None,
            "limitation": "no score producer was recorded",
        },
        "linked_event_ids": [],
        "instruction_verifications": [],
    }


def test_complete_timeline_is_accepted() -> None:
    result = validate_document(_timeline())
    assert result.valid, result.errors


def test_missing_required_field_is_reported() -> None:
    document = _timeline()
    del document["outcome"]
    result = validate_document(document)
    assert not result.valid
    assert any("timeline.outcome is required" in error for error in result.errors)


def test_inverted_interval_is_rejected() -> None:
    document = _timeline()
    document["stages"][0]["end_seconds"] = -1
    result = validate_document(document)
    assert not result.valid
    assert any("end_seconds must be non-negative" in error for error in result.errors)


def test_overlapping_stages_are_rejected() -> None:
    document = _timeline()
    second = deepcopy(document["stages"][0])
    second["start_seconds"] = 0.1
    second["end_seconds"] = 0.3
    document["stages"].append(second)
    result = validate_document(document)
    assert not result.valid
    assert any("overlaps the previous stage" in error for error in result.errors)


def test_negative_evidence_frame_is_rejected() -> None:
    document = _timeline()
    document["stages"][0]["evidence"]["frame"] = -2
    result = validate_document(document)
    assert not result.valid
    assert any("evidence.frame must be non-negative" in error for error in result.errors)


def test_model_producer_requires_versions() -> None:
    document = _timeline()
    document["stages"][0]["producer"]["kind"] = "model"
    result = validate_document(document)
    assert not result.valid
    assert any("producer.provenance.model must be a string" in error for error in result.errors)


def test_unknown_linked_event_is_reported_when_context_is_supplied() -> None:
    document = _timeline()
    document["linked_event_ids"] = ["evt-unknown"]
    result = validate_document(document, known_event_ids={"evt-known"})
    assert not result.valid
    assert any("evt-unknown" in error for error in result.errors)


def test_unresolved_artifact_reference_is_reported_by_boundary() -> None:
    document = _timeline()
    document["stages"][0]["evidence"]["artifact_ref"] = "artifacts/label-timeline/missing.json"
    result = validate_document(document, artifact_exists=lambda _ref: False)
    assert not result.valid
    assert any("does not resolve" in error for error in result.errors)


def test_legacy_view_reports_missing_fields_without_mutation() -> None:
    document = {
        "view": "legacy",
        "episode_id": "proj/ep-0",
        "subtasks": [
            {
                "start_frame": 0,
                "end_frame": 2,
                "start_seconds": 0.0,
                "end_seconds": 0.2,
                "prompt": "reach",
                "is_mistake": False,
            }
        ],
        "missing_v1_fields": ["confidence", "limitation", "producer", "evidence", "status"],
    }
    before = deepcopy(document)
    result = validate_document(document)
    assert result.valid, result.errors
    assert document == before
    assert "status" in document["missing_v1_fields"]
