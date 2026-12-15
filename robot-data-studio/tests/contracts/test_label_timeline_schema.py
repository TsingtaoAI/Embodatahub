"""Schema-level checks for the LabelTimeline v1 contract."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator, FormatChecker

REPO_ROOT = Path(__file__).resolve().parents[3]
SCHEMA_PATH = REPO_ROOT / "contracts" / "label-timeline" / "v1" / "label-timeline.schema.json"


@pytest.fixture(scope="module")
def validator() -> Draft202012Validator:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FormatChecker())


def _producer() -> dict[str, Any]:
    return {
        "name": "deterministic-stage",
        "kind": "deterministic",
        "inputs": ["observation.state"],
        "output": "stage",
        "confidence_semantics": "anchor strength",
        "provenance": {
            "source": "tests",
            "model": None,
            "model_version": None,
            "prompt_version": None,
            "taxonomy_version": "label-timeline-v1",
        },
    }


def _evidence() -> dict[str, Any]:
    return {
        "frame": 1,
        "start_frame": 0,
        "end_frame": 2,
        "start_seconds": 0.0,
        "end_seconds": 0.2,
        "artifact_ref": None,
        "resolved": True,
        "unresolved_references": [],
    }


def _annotation() -> dict[str, Any]:
    return {
        "confidence": 0.9,
        "limitation": "constructed fixture",
        "producer": _producer(),
        "evidence": _evidence(),
    }


def _timeline() -> dict[str, Any]:
    return {
        "view": "v1",
        "episode_id": "proj/ep-0",
        "label_version": "b" * 64,
        "artifact_ref": "artifacts/label-timeline/label.json",
        "producer_identity": "deterministic-v1",
        "canonical_inputs": ["dataset://proj/ep-0"],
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
        "outcome": {**_annotation(), "status": "indeterminate", "progress": 0.0},
        "execution_score": {"value": None, "producer_name": None, "limitation": "not produced"},
        "linked_event_ids": [],
        "instruction_verifications": [],
    }


def test_schema_accepts_complete_timeline(validator: Draft202012Validator) -> None:
    assert validator.is_valid(_timeline())


def test_schema_accepts_legacy_view(validator: Draft202012Validator) -> None:
    legacy = {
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
        "missing_v1_fields": ["confidence", "producer"],
    }
    assert validator.is_valid(legacy)


def test_schema_rejects_missing_required_field(validator: Draft202012Validator) -> None:
    document = _timeline()
    del document["execution_score"]
    assert not validator.is_valid(document)


def test_schema_rejects_model_producer_without_versions(validator: Draft202012Validator) -> None:
    document = _timeline()
    document["stages"][0]["producer"]["kind"] = "model"
    assert not validator.is_valid(document)
