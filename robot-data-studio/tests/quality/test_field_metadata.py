from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from robot_data_studio.audit import events
from robot_data_studio.quality import declaration_snapshot
from robot_data_studio.quality.audit_adapter import (
    EventContext,
    field_metadata_finding_to_event,
)
from robot_data_studio.quality.checks import (
    SignalSeries,
    evaluate_field_metadata_check,
)
from robot_data_studio.quality.declaration_snapshot import (
    DeclarationSnapshotError,
    DeclarationSnapshotStore,
)
from robot_data_studio.quality.field_dictionary import validate_field_dictionary
from robot_data_studio.quality.field_rules import FieldRuleProfile

CONTRACT = (
    Path(__file__).resolve().parents[3] / "contracts/audit-provenance/v1/audit-event.schema.json"
)
VALIDATOR = Draft202012Validator(json.loads(CONTRACT.read_text()))


def profile(*rules: dict[str, object]) -> FieldRuleProfile:
    return FieldRuleProfile.model_validate(
        {"profile_id": "metadata-fixture", "version": "1", "metadata": list(rules)}
    )


def scalar(path: str, values: list[float], **overrides: object) -> SignalSeries:
    return SignalSeries(
        path=path,
        timestamps=tuple(index * 0.1 for index in range(len(values))),
        values=tuple((float(value),) for value in values),
        **overrides,  # type: ignore[arg-type]
    )


def store(tmp_path: Path) -> DeclarationSnapshotStore:
    return DeclarationSnapshotStore(tmp_path / "snapshots")


def context(*, dataset_level: bool = False) -> EventContext:
    return EventContext(
        project_id="project-1",
        run_id="run-1",
        dataset_id="dataset-1",
        stage_id="sudden_change",
        episode_id="ep-007",
        episode_index=7,
        dataset_level=dataset_level,
    )


def test_unit_mismatch_is_reported_with_a_resolvable_snapshot(tmp_path: Path) -> None:
    result = evaluate_field_metadata_check(
        profile({"path": "state.arm.q", "expected_unit": "rad"}),
        [scalar("state.arm.q", [0.0, 0.1], unit="deg")],
        snapshot_store=store(tmp_path),
    )

    assert result.status == "finding"
    assert len(result.findings) == 1
    finding = result.findings[0]
    assert finding.code == "field_unit_mismatch"
    assert finding.expected == {"unit": "rad"}
    assert finding.observed == {"unit": "deg"}
    assert finding.artifact_ref.startswith("artifacts/field_rules/declarations-")
    payload = declaration_snapshot.DeclarationSnapshotStore(tmp_path / "snapshots").resolve(
        finding.artifact_ref
    )
    assert payload["code"] == "field_unit_mismatch"
    assert payload["profile"]["profile_id"] == "metadata-fixture"
    assert payload["expected"] == {"unit": "rad"}
    assert payload["observed"] == {"unit": "deg"}


def test_matching_unit_passes(tmp_path: Path) -> None:
    result = evaluate_field_metadata_check(
        profile({"path": "state.arm.q", "expected_unit": "rad"}),
        [scalar("state.arm.q", [0.0, 0.1], unit="rad")],
        snapshot_store=store(tmp_path),
    )

    assert result.status == "passed"
    assert result.findings == ()
    assert result.coverage.evaluated == 1


def test_axis_mismatch_is_reported(tmp_path: Path) -> None:
    result = evaluate_field_metadata_check(
        profile({"path": "state.arm.q", "expected_axis": "z"}),
        [scalar("state.arm.q", [0.0, 0.1], axis="x")],
        snapshot_store=store(tmp_path),
    )

    assert result.status == "finding"
    assert result.findings[0].code == "field_axis_mismatch"
    assert result.findings[0].observed == {"axis": "x"}


def test_extrinsic_within_tolerance_passes(tmp_path: Path) -> None:
    result = evaluate_field_metadata_check(
        profile(
            {
                "path": "camera.front",
                "extrinsic": {"expected": {"tx": 0.1}, "tolerance": 0.05},
            }
        ),
        [SignalSeries(path="camera.front", extrinsic={"tx": 0.13})],
        snapshot_store=store(tmp_path),
    )

    assert result.status == "passed"
    assert result.findings == ()


def test_extrinsic_outside_tolerance_is_reported(tmp_path: Path) -> None:
    result = evaluate_field_metadata_check(
        profile(
            {
                "path": "camera.front",
                "extrinsic": {"expected": {"tx": 0.1}, "tolerance": 0.01},
            }
        ),
        [SignalSeries(path="camera.front", extrinsic={"tx": 0.2})],
        snapshot_store=store(tmp_path),
    )

    assert result.status == "finding"
    finding = result.findings[0]
    assert finding.code == "extrinsic_mismatch"
    assert finding.observed["mismatched_keys"] == ["tx"]


def test_extrinsic_missing_key_is_reported_as_a_mismatch(tmp_path: Path) -> None:
    result = evaluate_field_metadata_check(
        profile(
            {
                "path": "camera.front",
                "extrinsic": {"expected": {"tx": 0.1, "ty": 0.2}},
            }
        ),
        [SignalSeries(path="camera.front", extrinsic={"tx": 0.1})],
        snapshot_store=store(tmp_path),
    )

    assert result.status == "finding"
    assert result.findings[0].observed["mismatched_keys"] == ["ty"]
    assert result.findings[0].observed["extrinsic"] == {"tx": 0.1, "ty": None}


def test_required_declarations_that_are_absent_are_reported(tmp_path: Path) -> None:
    result = evaluate_field_metadata_check(
        profile(
            {
                "path": "state.arm.q",
                "required_declarations": ["unit", "axis", "extrinsic"],
            }
        ),
        [scalar("state.arm.q", [0.0, 0.1])],
        snapshot_store=store(tmp_path),
    )

    assert result.status == "finding"
    assert {finding.code for finding in result.findings} == {"field_metadata_missing"}
    assert len(result.findings) == 3
    assert all(finding.observed is not None for finding in result.findings)


def test_required_declaration_present_passes(tmp_path: Path) -> None:
    result = evaluate_field_metadata_check(
        profile({"path": "state.arm.q", "required_declarations": ["unit"]}),
        [scalar("state.arm.q", [0.0, 0.1], unit="rad")],
        snapshot_store=store(tmp_path),
    )

    assert result.status == "passed"
    assert result.findings == ()


def test_rule_without_expected_value_never_produces_a_mismatch(tmp_path: Path) -> None:
    result = evaluate_field_metadata_check(
        profile({"path": "state.arm.q", "required_declarations": ["unit"]}),
        [scalar("state.arm.q", [0.0, 0.1], unit="deg")],
        snapshot_store=store(tmp_path),
    )

    assert result.status == "passed"
    assert result.findings == ()


def test_field_without_a_rule_remains_unchecked(tmp_path: Path) -> None:
    result = evaluate_field_metadata_check(
        profile({"path": "state.arm.q", "expected_unit": "rad"}),
        [
            scalar("state.arm.q", [0.0, 0.1], unit="rad"),
            scalar("state.other", [0.0, 0.1], unit="m"),
        ],
        snapshot_store=store(tmp_path),
    )

    assert result.status == "passed"
    assert result.coverage.detail["unchecked_fields"] == 1
    assert any("state.other" in note and "not validated" in note for note in result.limitations)


def test_absent_rule_field_is_unavailable(tmp_path: Path) -> None:
    result = evaluate_field_metadata_check(
        profile({"path": "state.arm.q", "expected_unit": "rad"}),
        [],
        snapshot_store=store(tmp_path),
    )

    assert result.status == "unavailable"
    assert result.coverage.evaluated == 0
    assert any("no declaration or samples" in note for note in result.limitations)


def test_absent_rule_field_with_required_declaration_is_a_missing_finding(
    tmp_path: Path,
) -> None:
    result = evaluate_field_metadata_check(
        profile({"path": "state.arm.q", "required_declarations": ["unit"]}),
        [],
        snapshot_store=store(tmp_path),
    )

    assert result.status == "finding"
    assert result.findings[0].code == "field_metadata_missing"
    assert result.findings[0].observed is None


def test_range_violation_reports_extreme_value_with_measurements(tmp_path: Path) -> None:
    result = evaluate_field_metadata_check(
        profile({"path": "state.arm.q", "range": {"min": -1, "max": 1}}),
        [scalar("state.arm.q", [0.0, 5.0, 6.0, 0.0])],
        snapshot_store=store(tmp_path),
    )

    assert result.status == "finding"
    assert len(result.findings) == 1
    finding = result.findings[0]
    assert finding.code == "extreme_value"
    assert finding.interval == (0.1, 0.2)
    assert finding.observed == {"value": 6.0, "sample_index": 2, "timestamp": 0.2}
    measurements = {item.name: item for item in finding.measurements}
    assert measurements["field_value"].value == 6.0
    assert measurements["field_value"].threshold == 1.0
    assert measurements["range_min"].value == -1.0
    assert measurements["range_max"].value == 1.0


def test_range_boundaries_are_inclusive(tmp_path: Path) -> None:
    result = evaluate_field_metadata_check(
        profile({"path": "state.arm.q", "range": {"min": -1, "max": 1}}),
        [scalar("state.arm.q", [-1.0, 0.0, 1.0])],
        snapshot_store=store(tmp_path),
    )

    assert result.status == "passed"


def test_contiguous_range_violations_merge_into_one_finding(tmp_path: Path) -> None:
    result = evaluate_field_metadata_check(
        profile({"path": "state.arm.q", "range": {"min": -1, "max": 1}}),
        [scalar("state.arm.q", [5.0, 6.0, 7.0])],
        snapshot_store=store(tmp_path),
    )

    assert len(result.findings) == 1
    assert result.findings[0].interval == (0.0, 0.2)


def test_multi_component_range_reports_each_column(tmp_path: Path) -> None:
    signal = SignalSeries(
        path="state.arm.q",
        timestamps=(0.0, 0.1, 0.2),
        values=((0.0, 0.0), (3.0, 0.0), (0.0, 5.0)),
    )
    result = evaluate_field_metadata_check(
        profile(
            {
                "path": "state.arm.q",
                "indices": [0, 1],
                "range": {"min": -1, "max": 1},
            }
        ),
        [signal],
        snapshot_store=store(tmp_path),
    )

    assert result.status == "finding"
    assert {finding.indices for finding in result.findings} == {(0,), (1,)}


def test_multi_component_range_without_indices_is_unavailable(tmp_path: Path) -> None:
    signal = SignalSeries(
        path="state.arm.q",
        timestamps=(0.0, 0.1),
        values=((0.0, 0.0), (3.0, 0.0)),
    )
    result = evaluate_field_metadata_check(
        profile({"path": "state.arm.q", "range": {"min": -1, "max": 1}}),
        [signal],
        snapshot_store=store(tmp_path),
    )

    assert result.status == "unavailable"
    assert result.findings == ()
    assert any("no indices" in note for note in result.limitations)


def test_metadata_rule_without_samples_is_unavailable(tmp_path: Path) -> None:
    result = evaluate_field_metadata_check(
        profile({"path": "state.arm.q", "range": {"min": -1, "max": 1}}),
        [SignalSeries(path="state.arm.q", unit="rad")],
        snapshot_store=store(tmp_path),
    )

    assert result.status == "unavailable"
    assert any("no samples" in note for note in result.limitations)


def test_missing_snapshot_store_is_unavailable() -> None:
    result = evaluate_field_metadata_check(
        profile({"path": "state.arm.q", "expected_unit": "rad"}),
        [scalar("state.arm.q", [0.0], unit="deg")],
        snapshot_store=None,
    )

    assert result.status == "unavailable"
    assert result.findings == ()
    assert "snapshot store" in result.reason


def test_unwritable_snapshot_store_is_unavailable(tmp_path: Path) -> None:
    (tmp_path / "snapshots" / "artifacts").mkdir(parents=True)
    (tmp_path / "snapshots" / "artifacts" / "field_rules").write_text("blocked")

    result = evaluate_field_metadata_check(
        profile({"path": "state.arm.q", "expected_unit": "rad"}),
        [scalar("state.arm.q", [0.0], unit="deg")],
        snapshot_store=DeclarationSnapshotStore(tmp_path / "snapshots"),
    )

    assert result.status == "unavailable"
    assert result.findings == ()
    assert "could not be written" in result.reason


def test_snapshots_are_content_addressed_and_detect_tampering(tmp_path: Path) -> None:
    snapshots = store(tmp_path)
    first = snapshots.write({"check": "field_metadata", "value": 1})
    same = snapshots.write({"check": "field_metadata", "value": 1})
    other = snapshots.write({"check": "field_metadata", "value": 2})

    assert first == same
    assert first != other
    target = tmp_path / "snapshots" / first
    target.write_text('{"check":"field_metadata","value":9}')
    with pytest.raises(DeclarationSnapshotError):
        snapshots.resolve(first)


def test_snapshot_reference_cannot_escape_its_root(tmp_path: Path) -> None:
    with pytest.raises(DeclarationSnapshotError):
        store(tmp_path).resolve("../declarations-evil.json")
    with pytest.raises(DeclarationSnapshotError):
        store(tmp_path).resolve("artifacts/field_rules/declarations-deadbeef.json")


def test_unit_mismatch_event_targets_metadata_completeness(tmp_path: Path) -> None:
    result = evaluate_field_metadata_check(
        profile({"path": "state.arm.q", "expected_unit": "rad"}),
        [scalar("state.arm.q", [0.0], unit="deg")],
        snapshot_store=store(tmp_path),
    )
    converted = field_metadata_finding_to_event(
        result.findings[0], context(), created_at="2026-01-01T00:00:00Z"
    )
    document = events.event_to_document(converted.event)

    assert document["code"] == "field_unit_mismatch"
    assert document["detail_target"]["stage_id"] == "metadata_completeness"
    artifact = [item for item in document["evidence"] if item["kind"] == "artifact"]
    assert artifact and artifact[0]["artifact_ref"] == result.findings[0].artifact_ref
    assert document["producer"]["name"] == "field_metadata_check"
    assert list(VALIDATOR.iter_errors(document)) == []


def test_extreme_value_event_targets_extreme_value_stage(tmp_path: Path) -> None:
    result = evaluate_field_metadata_check(
        profile({"path": "state.arm.q", "range": {"min": -1, "max": 1}}),
        [scalar("state.arm.q", [0.0, 6.0])],
        snapshot_store=store(tmp_path),
    )
    converted = field_metadata_finding_to_event(
        result.findings[0], context(), created_at="2026-01-01T00:00:00Z"
    )
    document = events.event_to_document(converted.event)

    assert document["code"] == "extreme_value"
    assert document["detail_target"]["stage_id"] == "extreme_value"
    interval = [item for item in document["evidence"] if item["kind"] == "interval"]
    assert interval and interval[0]["signal"] == "state.arm.q"
    assert list(VALIDATOR.iter_errors(document)) == []


def test_metadata_event_ids_are_stable(tmp_path: Path) -> None:
    result = evaluate_field_metadata_check(
        profile({"path": "state.arm.q", "expected_unit": "rad"}),
        [scalar("state.arm.q", [0.0], unit="deg")],
        snapshot_store=store(tmp_path),
    )
    first = field_metadata_finding_to_event(
        result.findings[0], context(), created_at="2026-01-01T00:00:00Z"
    )
    second = field_metadata_finding_to_event(
        result.findings[0], context(), created_at="2026-02-02T00:00:00Z"
    )

    assert first.event.event_id == second.event.event_id


def test_malformed_metadata_finding_is_rejected() -> None:
    with pytest.raises(ValueError):
        field_metadata_finding_to_event({"code": "field_unit_mismatch"}, context())
    with pytest.raises(ValueError):
        field_metadata_finding_to_event({"code": "unknown_code", "path": "x"}, context())
    with pytest.raises(ValueError):
        field_metadata_finding_to_event(
            {"code": "field_unit_mismatch", "path": "x", "artifact_ref": "artifact"},
            context(dataset_level=True),
        )


def test_absent_metadata_section_is_unconfigured() -> None:
    unconfigured = FieldRuleProfile.model_validate(
        {
            "profile_id": "metadata-fixture",
            "version": "1",
            "signals": [{"path": "state.arm.q", "semantics": "pose", "step_threshold": 1}],
        }
    )

    result = evaluate_field_metadata_check(
        unconfigured, [], snapshot_store=store(Path("/tmp/unused-metadata"))
    )

    assert result.status == "unconfigured"
    assert result.coverage.total == 0


def dictionary(*declarations: dict[str, object]):
    return validate_field_dictionary(
        {
            "schema_version": "1.0",
            "dictionary_id": "rds-canonical-fields",
            "version": "1.0.0",
            "fields": list(declarations),
        }
    )


def declaration(path: str, **overrides: object) -> dict[str, object]:
    document: dict[str, object] = {
        "path": path,
        "semantics": "pose",
        "unit": "rad",
        "axis": "z",
        "sampling_rate_hz": 50.0,
        "range": {"min": -1.0, "max": 1.0},
        "action_target": False,
    }
    document.update(overrides)
    return document


def test_resolved_dictionary_supplies_expected_metadata_and_range(
    tmp_path: Path,
) -> None:
    result = evaluate_field_metadata_check(
        profile({"path": "state.arm.q", "required_declarations": ["unit"]}),
        [scalar("state.arm.q", [0.0, 5.0], unit="deg", axis="x")],
        snapshot_store=store(tmp_path),
        field_dictionary=dictionary(declaration("state.arm.q")),
    )

    assert result.status == "finding"
    by_code = {finding.code: finding for finding in result.findings}
    assert set(by_code) == {
        "field_unit_mismatch",
        "field_axis_mismatch",
        "extreme_value",
    }
    assert by_code["field_unit_mismatch"].expected == {"unit": "rad"}
    assert by_code["field_axis_mismatch"].expected == {"axis": "z"}
    assert by_code["extreme_value"].expected == {"range": {"min": -1.0, "max": 1.0}}
    assert result.coverage.evaluated == 1


def test_missing_dictionary_declaration_is_indeterminate(tmp_path: Path) -> None:
    result = evaluate_field_metadata_check(
        profile({"path": "state.arm.q", "expected_unit": "rad"}),
        [scalar("state.arm.q", [0.0, 0.1], unit="rad", axis="z")],
        snapshot_store=store(tmp_path),
        field_dictionary=dictionary(declaration("camera.front")),
    )

    assert result.status == "indeterminate"
    assert result.findings == ()
    assert result.coverage.evaluated == 0
    assert any(
        "state.arm.q" in note and "no declaration in field dictionary" in note
        for note in result.limitations
    )


def test_dictionary_rule_conflict_is_indeterminate_not_passed(
    tmp_path: Path,
) -> None:
    result = evaluate_field_metadata_check(
        profile({"path": "state.arm.q", "expected_unit": "deg"}),
        [scalar("state.arm.q", [0.0, 0.1], unit="deg", axis="z")],
        snapshot_store=store(tmp_path),
        field_dictionary=dictionary(declaration("state.arm.q", unit="rad")),
    )

    assert result.status == "indeterminate"
    assert result.findings == ()
    assert any("conflicts with field dictionary" in note for note in result.limitations)


def test_dictionary_reference_error_is_unavailable(tmp_path: Path) -> None:
    result = evaluate_field_metadata_check(
        profile({"path": "state.arm.q", "required_declarations": ["unit"]}),
        [scalar("state.arm.q", [0.0, 0.1], unit="rad", axis="z")],
        snapshot_store=store(tmp_path),
        dictionary_error="field dictionary rds-canonical-fields@1.0.0 is unavailable",
    )

    assert result.status == "unavailable"
    assert result.findings == ()
    assert result.coverage.evaluated == 0
    assert "unavailable" in result.reason


def test_dictionary_declaration_does_not_fabricate_observed_metadata(
    tmp_path: Path,
) -> None:
    result = evaluate_field_metadata_check(
        profile({"path": "state.arm.q", "expected_axis": "z"}),
        [scalar("state.arm.q", [0.0, 0.1])],
        snapshot_store=store(tmp_path),
        field_dictionary=dictionary(declaration("state.arm.q")),
    )

    assert result.status == "indeterminate"
    assert result.findings == ()
    assert any(
        "declares no unit" in note and "mismatch is not established" in note
        for note in result.limitations
    )
    assert any(
        "declares no axis" in note and "mismatch is not established" in note
        for note in result.limitations
    )
