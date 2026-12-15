from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from robot_data_studio.audit import events
from robot_data_studio.quality.audit_adapter import (
    EventContext,
    instruction_consistency_finding_to_event,
)
from robot_data_studio.quality.checks import (
    InstructionDeclaration,
    InstructionEpisode,
    evaluate_instruction_consistency_check,
)
from robot_data_studio.quality.declaration_snapshot import DeclarationSnapshotStore
from robot_data_studio.quality.field_rules import FieldRuleProfile

CONTRACT = (
    Path(__file__).resolve().parents[3] / "contracts/audit-provenance/v1/audit-event.schema.json"
)
VALIDATOR = Draft202012Validator(json.loads(CONTRACT.read_text()))


def instruction_rule(
    rule_id: str,
    language: str = "en",
    task_type: str | None = None,
    forms: list[str] | None = None,
) -> dict[str, object]:
    return {
        "id": rule_id,
        "language": language,
        "task_type": task_type or rule_id,
        "forms": forms or [f"do {rule_id}"],
    }


def profile(
    *rules: dict[str, object], incompatible_pairs: list[list[str]] | None = None
) -> FieldRuleProfile:
    return FieldRuleProfile.model_validate(
        {
            "profile_id": "instruction-fixture",
            "version": "1",
            "instructions": {
                "rules": list(rules),
                "incompatible_pairs": incompatible_pairs or [],
            },
        }
    )


def declaration(
    text: str,
    reference: str = "episode.tasks[0]",
    *,
    language: str | None = None,
    task_type: str | None = None,
) -> InstructionDeclaration:
    return InstructionDeclaration(
        text=text,
        reference=reference,
        language=language,
        task_type=task_type,
    )


def episode(
    episode_id: str,
    declarations: list[InstructionDeclaration],
    *,
    language: str | None = None,
    task_type: str | None = None,
) -> InstructionEpisode:
    return InstructionEpisode(
        episode_id=episode_id,
        instructions=tuple(declarations),
        language=language,
        task_type=task_type,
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


LANGUAGE_CASES = [
    ("en", "fr"),
    ("zh-CN", "en"),
    ("ja", "zh-CN"),
    ("fr", "ja"),
    ("de", "fr"),
    ("ko", "en"),
    ("en", "zh-TW"),
    ("zh-CN", "zh-TW"),
    ("es", "pt"),
    ("en-GB", "en-US"),
]


@pytest.mark.parametrize(("rule_language", "declared_language"), LANGUAGE_CASES)
def test_ten_injected_language_mismatches_are_detected(
    rule_language: str, declared_language: str, tmp_path: Path
) -> None:
    result = evaluate_instruction_consistency_check(
        profile(instruction_rule("pick", language=rule_language, task_type="pick")),
        [episode("ep-1", [declaration("do pick")], language=declared_language, task_type="pick")],
        snapshot_store=store(tmp_path),
    )

    assert result.status == "finding"
    assert len(result.findings) == 1
    finding = result.findings[0]
    assert finding.code == "instruction_language_mismatch"
    assert finding.expected == {"rule": "pick", "language": rule_language}
    assert finding.observed["language"] == declared_language
    assert finding.references == ("episode.tasks[0]",)
    payload = store(tmp_path).resolve(finding.artifact_ref)
    assert payload["code"] == "instruction_language_mismatch"
    assert payload["texts"] == ["do pick"]


TASK_CASES = [
    ("pick", "place"),
    ("place", "pick"),
    ("pick", "open"),
    ("open", "close"),
    ("close", "pick"),
    ("move", "pick"),
    ("pick", "move"),
    ("stack", "unstack"),
    ("unstack", "stack"),
    ("wipe", "sweep"),
]


@pytest.mark.parametrize(("rule_task", "declared_task"), TASK_CASES)
def test_ten_injected_task_type_mismatches_are_detected(
    rule_task: str, declared_task: str, tmp_path: Path
) -> None:
    result = evaluate_instruction_consistency_check(
        profile(instruction_rule("rule", language="en", task_type=rule_task)),
        [episode("ep-1", [declaration("do rule")], language="en", task_type=declared_task)],
        snapshot_store=store(tmp_path),
    )

    assert result.status == "finding"
    assert len(result.findings) == 1
    finding = result.findings[0]
    assert finding.code == "instruction_task_mismatch"
    assert finding.expected == {"rule": "rule", "task_type": rule_task}
    assert finding.observed["task_type"] == declared_task


CONFLICT_CASES = [
    (["pick", "place"], ["pick", "place"], [["pick", "place"]], 1),
    (["pick", "place"], ["place", "pick"], [["pick", "place"]], 1),
    (["a", "b", "c"], ["a", "b", "c"], [["a", "b"], ["b", "c"]], 2),
    (["a", "b", "c"], ["a", "b", "c"], [["a", "b"], ["a", "c"], ["b", "c"]], 3),
    (["a", "b"], ["a", "a", "b"], [["a", "b"]], 1),
    (["a", "b"], ["a", "b"], [], 0),
    (["a", "b"], ["a", "unknown"], [["a", "b"]], 0),
    (["a", "b", "c", "d"], ["a", "b", "c", "d"], [["a", "b"], ["c", "d"]], 2),
    (["a", "b"], ["a", "a"], [["a", "b"]], 0),
]


@pytest.mark.parametrize(
    ("rule_ids", "declared_rules", "incompatible_pairs", "expected"),
    CONFLICT_CASES,
)
def test_ten_injected_conflict_cases_are_detected(
    rule_ids: list[str],
    declared_rules: list[str],
    incompatible_pairs: list[list[str]],
    expected: int,
    tmp_path: Path,
) -> None:
    rules = [instruction_rule(rule_id) for rule_id in rule_ids]
    declarations = [
        declaration(f"do {rule_id}", f"episode.tasks[{index}]")
        for index, rule_id in enumerate(declared_rules)
    ]
    result = evaluate_instruction_consistency_check(
        profile(*rules, incompatible_pairs=incompatible_pairs),
        [episode("ep-1", declarations, language="en", task_type="pick")],
        snapshot_store=store(tmp_path),
    )

    conflicts = [finding for finding in result.findings if finding.code == "instruction_conflict"]
    assert len(conflicts) == expected
    if expected:
        assert result.status == "finding"
        assert len(conflicts[0].references) == 2


def test_conflicts_are_detected_across_episodes(tmp_path: Path) -> None:
    result = evaluate_instruction_consistency_check(
        profile(
            instruction_rule("pick"),
            instruction_rule("place"),
            incompatible_pairs=[["pick", "place"]],
        ),
        [
            episode(
                "ep-1",
                [declaration("do pick"), declaration("do place", "episode.tasks[1]")],
                language="en",
                task_type="pick",
            ),
            episode(
                "ep-2",
                [declaration("do place"), declaration("do pick", "episode.tasks[1]")],
                language="en",
                task_type="place",
            ),
        ],
        snapshot_store=store(tmp_path),
    )

    conflicts = [finding for finding in result.findings if finding.code == "instruction_conflict"]
    assert len(conflicts) == 2
    assert {finding.episode_id for finding in conflicts} == {"ep-1", "ep-2"}
    assert result.coverage.total == 2


def test_matching_instruction_passes(tmp_path: Path) -> None:
    result = evaluate_instruction_consistency_check(
        profile(instruction_rule("pick", language="en", task_type="pick")),
        [episode("ep-1", [declaration("do pick")], language="en", task_type="pick")],
        snapshot_store=store(tmp_path),
    )

    assert result.status == "passed"
    assert result.findings == ()
    assert result.coverage.evaluated == 1
    assert result.coverage.total == 1


def test_language_region_and_separator_normalization(tmp_path: Path) -> None:
    result = evaluate_instruction_consistency_check(
        profile(instruction_rule("pick", language="en-US", task_type="pick")),
        [
            episode(
                "ep-1",
                [declaration("do pick", language="zh_CN", task_type="pick")],
                language="ZH_cn",
            )
        ],
        snapshot_store=store(tmp_path),
    )

    assert result.status == "finding"
    assert result.findings[0].code == "instruction_language_mismatch"

    compatible = evaluate_instruction_consistency_check(
        profile(instruction_rule("pick", language="en", task_type="pick")),
        [episode("ep-1", [declaration("do pick")], language="en-US", task_type="Pick")],
        snapshot_store=store(tmp_path),
    )
    assert compatible.status == "passed"


def test_instruction_text_is_normalized_before_matching(tmp_path: Path) -> None:
    result = evaluate_instruction_consistency_check(
        profile(instruction_rule("pick", language="en", task_type="pick", forms=["Pick  the cup"])),
        [episode("ep-1", [declaration("  pick the   CUP ")], language="en", task_type="pick")],
        snapshot_store=store(tmp_path),
    )

    assert result.status == "passed"


def test_undeclared_language_is_indeterminate(tmp_path: Path) -> None:
    result = evaluate_instruction_consistency_check(
        profile(instruction_rule("pick", language="en", task_type="pick")),
        [episode("ep-1", [declaration("do pick")], task_type="pick")],
        snapshot_store=store(tmp_path),
    )

    assert result.status == "indeterminate"
    assert result.findings == ()
    assert any("no declared language" in note for note in result.limitations)


def test_undeclared_task_type_is_indeterminate(tmp_path: Path) -> None:
    result = evaluate_instruction_consistency_check(
        profile(instruction_rule("pick", language="en", task_type="pick")),
        [episode("ep-1", [declaration("do pick")], language="en")],
        snapshot_store=store(tmp_path),
    )

    assert result.status == "indeterminate"
    assert result.findings == ()
    assert any("no declared task type" in note for note in result.limitations)


def test_no_applicable_rule_is_indeterminate(tmp_path: Path) -> None:
    result = evaluate_instruction_consistency_check(
        profile(instruction_rule("pick")),
        [episode("ep-1", [declaration("unmatched text")], language="en", task_type="pick")],
        snapshot_store=store(tmp_path),
    )

    assert result.status == "indeterminate"
    assert result.findings == ()
    assert any("matches no configured instruction rule" in note for note in result.limitations)


def test_episode_without_instructions_is_unavailable(tmp_path: Path) -> None:
    result = evaluate_instruction_consistency_check(
        profile(instruction_rule("pick")),
        [episode("ep-1", [])],
        snapshot_store=store(tmp_path),
    )

    assert result.status == "unavailable"
    assert result.findings == ()
    assert any("no instruction declaration" in note for note in result.limitations)


def test_no_episodes_is_unavailable(tmp_path: Path) -> None:
    result = evaluate_instruction_consistency_check(
        profile(instruction_rule("pick")),
        [],
        snapshot_store=store(tmp_path),
    )

    assert result.status == "unavailable"
    assert "no episode was supplied" in result.reason


def test_absent_instruction_section_is_unconfigured() -> None:
    unconfigured = FieldRuleProfile.model_validate(
        {
            "profile_id": "instruction-fixture",
            "version": "1",
            "signals": [{"path": "state.arm.q", "semantics": "pose", "step_threshold": 1}],
        }
    )

    result = evaluate_instruction_consistency_check(unconfigured, [], snapshot_store=None)

    assert result.status == "unconfigured"
    assert result.coverage.total == 0


def test_missing_snapshot_store_is_unavailable() -> None:
    result = evaluate_instruction_consistency_check(
        profile(instruction_rule("pick", language="en", task_type="pick")),
        [episode("ep-1", [declaration("do pick")], language="fr", task_type="pick")],
        snapshot_store=None,
    )

    assert result.status == "unavailable"
    assert result.findings == ()
    assert "snapshot store" in result.reason


def test_unwritable_snapshot_store_is_unavailable(tmp_path: Path) -> None:
    (tmp_path / "snapshots" / "artifacts").mkdir(parents=True)
    (tmp_path / "snapshots" / "artifacts" / "field_rules").write_text("blocked")

    result = evaluate_instruction_consistency_check(
        profile(instruction_rule("pick", language="en", task_type="pick")),
        [episode("ep-1", [declaration("do pick")], language="fr", task_type="pick")],
        snapshot_store=DeclarationSnapshotStore(tmp_path / "snapshots"),
    )

    assert result.status == "unavailable"
    assert result.findings == ()
    assert "could not be written" in result.reason


def test_instruction_findings_are_reproducible(tmp_path: Path) -> None:
    inputs = [episode("ep-1", [declaration("do pick")], language="fr", task_type="pick")]
    first = evaluate_instruction_consistency_check(
        profile(instruction_rule("pick", language="en", task_type="pick")),
        inputs,
        snapshot_store=store(tmp_path),
    )
    second = evaluate_instruction_consistency_check(
        profile(instruction_rule("pick", language="en", task_type="pick")),
        inputs,
        snapshot_store=store(tmp_path),
    )

    assert first == second


def test_instruction_event_targets_metadata_completeness(tmp_path: Path) -> None:
    result = evaluate_instruction_consistency_check(
        profile(instruction_rule("pick", language="en", task_type="pick")),
        [episode("ep-1", [declaration("do pick")], language="fr", task_type="pick")],
        snapshot_store=store(tmp_path),
    )
    converted = instruction_consistency_finding_to_event(
        result.findings[0], context(), created_at="2026-01-01T00:00:00Z"
    )
    document = events.event_to_document(converted.event)

    assert document["code"] == "instruction_language_mismatch"
    assert document["detail_target"]["stage_id"] == "metadata_completeness"
    assert document["producer"] == {
        "kind": "deterministic",
        "name": "instruction_consistency_check",
        "version": "1.0",
    }
    artifact = [item for item in document["evidence"] if item["kind"] == "artifact"]
    assert artifact and artifact[0]["artifact_ref"] == result.findings[0].artifact_ref
    assert list(VALIDATOR.iter_errors(document)) == []


def test_conflict_event_cites_both_instructions(tmp_path: Path) -> None:
    result = evaluate_instruction_consistency_check(
        profile(
            instruction_rule("pick"),
            instruction_rule("place"),
            incompatible_pairs=[["pick", "place"]],
        ),
        [
            episode(
                "ep-1",
                [declaration("do pick"), declaration("do place", "episode.tasks[1]")],
                language="en",
                task_type="pick",
            )
        ],
        snapshot_store=store(tmp_path),
    )
    conflict = next(
        finding for finding in result.findings if finding.code == "instruction_conflict"
    )
    converted = instruction_consistency_finding_to_event(
        conflict, context(), created_at="2026-01-01T00:00:00Z"
    )
    document = events.event_to_document(converted.event)

    assert document["code"] == "instruction_conflict"
    assert list(VALIDATOR.iter_errors(document)) == []


def test_instruction_event_ids_are_stable(tmp_path: Path) -> None:
    result = evaluate_instruction_consistency_check(
        profile(instruction_rule("pick", language="en", task_type="pick")),
        [episode("ep-1", [declaration("do pick")], language="fr", task_type="pick")],
        snapshot_store=store(tmp_path),
    )
    first = instruction_consistency_finding_to_event(
        result.findings[0], context(), created_at="2026-01-01T00:00:00Z"
    )
    second = instruction_consistency_finding_to_event(
        result.findings[0], context(), created_at="2026-02-02T00:00:00Z"
    )

    assert first.event.event_id == second.event.event_id


def test_malformed_instruction_finding_is_rejected() -> None:
    with pytest.raises(ValueError):
        instruction_consistency_finding_to_event(
            {"code": "instruction_language_mismatch"}, context()
        )
    with pytest.raises(ValueError):
        instruction_consistency_finding_to_event(
            {"code": "unknown_code", "artifact_ref": "a"}, context()
        )
    with pytest.raises(ValueError):
        instruction_consistency_finding_to_event(
            {
                "code": "instruction_conflict",
                "artifact_ref": "a",
                "references": ["one"],
            },
            context(),
        )
    with pytest.raises(ValueError):
        instruction_consistency_finding_to_event(
            {
                "code": "instruction_language_mismatch",
                "artifact_ref": "a",
                "references": ["one"],
            },
            context(dataset_level=True),
        )
