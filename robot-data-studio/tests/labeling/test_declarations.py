from __future__ import annotations

from typing import Any

from robot_data_studio.labeling.declarations import ProducerRegistry, validate_declaration


def _declaration(kind: str = "deterministic") -> dict[str, Any]:
    model = "vlm-test" if kind == "model" else None
    version = "v1" if kind == "model" else None
    prompt = "p1" if kind == "model" else None
    return {
        "name": "producer-1",
        "kind": kind,
        "inputs": ["frame", "observation.state"],
        "output": "stage",
        "confidence_semantics": "anchor strength",
        "provenance": {
            "source": "tests",
            "model": model,
            "model_version": version,
            "prompt_version": prompt,
            "taxonomy_version": "label-timeline-v1",
        },
    }


def test_complete_declaration_is_accepted() -> None:
    assert validate_declaration(_declaration()).valid
    assert validate_declaration(_declaration("model")).valid


def test_each_missing_part_is_named() -> None:
    for part in ("inputs", "output", "confidence_semantics", "provenance"):
        declaration = _declaration()
        del declaration[part]
        result = validate_declaration(declaration)
        assert not result.valid
        assert any(part in error for error in result.errors)


def test_model_declaration_requires_versions() -> None:
    declaration = _declaration("model")
    declaration["provenance"]["prompt_version"] = None
    result = validate_declaration(declaration)
    assert not result.valid
    assert any("prompt_version" in error for error in result.errors)


def test_deterministic_declaration_cannot_invent_versions() -> None:
    declaration = _declaration()
    declaration["provenance"]["model_version"] = "v1"
    result = validate_declaration(declaration)
    assert not result.valid
    assert any("must be null" in error for error in result.errors)


def test_registry_version_and_plan() -> None:
    registry = ProducerRegistry()
    version = registry.register(_declaration("model"))
    assert registry.available("producer-1", version)
    plan = registry.plan_replay(
        {
            "producer_identity": "producer-1",
            "producer_versions": {"version": version},
            "canonical_inputs": ["dataset://ep-0"],
        }
    )
    assert plan.available
    assert plan.inputs == ("dataset://ep-0",)
    unavailable = registry.plan_replay(
        {
            "producer_identity": "producer-1",
            "producer_versions": {"version": "unknown-version"},
            "canonical_inputs": ["dataset://ep-0"],
        }
    )
    assert not unavailable.available
    assert "unavailable" in (unavailable.unavailable_reason or "")
