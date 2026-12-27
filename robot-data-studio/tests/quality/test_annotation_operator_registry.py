import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from robot_data_studio.labeling.operator_registry import (
    AnnotationOperatorManifest,
    AnnotationOperatorRegistry,
    OperatorCapabilityError,
    OperatorNotFound,
    OperatorVersionConflict,
    builtin_operator_manifests,
)


def manifest() -> dict:
    return {
        "manifest_version": "1",
        "operator_id": "test-stage",
        "version": "1.2.0",
        "name": "Test stage operator",
        "description": "Produces stage labels from trajectory signals.",
        "inputs": ["observation.state", "action"],
        "outputs": [
            {
                "field_path": "stages",
                "value_type": "array",
                "description": "Stage intervals",
            }
        ],
        "confidence": {
            "minimum": 0.0,
            "maximum": 1.0,
            "meaning": "deterministic evidence completeness",
        },
        "provenance_requirements": ["producer", "version", "scope", "inputs"],
        "capabilities": {
            "windowed": True,
            "multi_frame": True,
            "signal": True,
            "visual": False,
            "gpu": False,
        },
    }


def test_operator_revision_persists_and_activation_is_explicit(tmp_path: Path) -> None:
    first = AnnotationOperatorRegistry(tmp_path)
    created = first.register(manifest())
    assert created["active"] is False

    reopened = AnnotationOperatorRegistry(tmp_path)
    assert reopened.get("test-stage", "1.2.0")["manifest"] == manifest()
    with pytest.raises(KeyError):
        reopened.get("test-stage", "1.2.0", require_active=True)

    active = reopened.set_active("test-stage", "1.2.0", True)
    assert active["active"] is True
    assert reopened.get("test-stage", "1.2.0", require_active=True)["active"] is True
    assert AnnotationOperatorRegistry(tmp_path).set_active("test-stage", "1.2.0", False)[
        "active"
    ] is False


def test_operator_versions_are_immutable(tmp_path: Path) -> None:
    registry = AnnotationOperatorRegistry(tmp_path)
    original = manifest()
    registry.register(original)
    changed = {**original, "description": "changed meaning"}

    with pytest.raises(OperatorVersionConflict):
        registry.register(changed)

    assert registry.get("test-stage", "1.2.0")["manifest"]["description"] == original[
        "description"
    ]


def test_builtin_operators_have_valid_v1_manifests() -> None:
    builtins = builtin_operator_manifests()

    assert {item.operator_id for item in builtins} == {
        "deterministic-stage",
        "label-timeline-vlm",
    }
    assert all(isinstance(item, AnnotationOperatorManifest) for item in builtins)
    assert all(item.inputs and item.outputs and item.provenance_requirements for item in builtins)
    assert next(item for item in builtins if item.operator_id == "label-timeline-vlm").capabilities.windowed
    assert not next(item for item in builtins if item.operator_id == "deterministic-stage").capabilities.windowed


def test_manifest_contract_accepts_builtin_manifests() -> None:
    schema_path = (
        Path(__file__).resolve().parents[3]
        / "contracts/annotation-operator/v1/manifest.schema.json"
    )
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema)

    for builtin in builtin_operator_manifests():
        validator.validate(builtin.model_dump(mode="json"))


def test_resolution_requires_active_revision_and_records_capability_refusal(
    tmp_path: Path,
) -> None:
    registry = AnnotationOperatorRegistry(tmp_path)
    registry.register(manifest())

    with pytest.raises(OperatorNotFound):
        registry.resolve("test-stage", "1.2.0", input_types=["signal"])
    registry.set_active("test-stage", "1.2.0", True)
    assert registry.resolve("test-stage", "1.2.0", input_types=["signal"])["active"]
    with pytest.raises(OperatorCapabilityError, match="visual"):
        registry.resolve("test-stage", "1.2.0", input_types=["visual"])

    refusals = list((tmp_path / "annotation-operators" / "refusals").glob("*.json"))
    assert len(refusals) == 2
