"""Acceptance fixtures for the deterministic quality checks.

The committed manifest is the source of truth: these tests rebuild every
fixture from its recorded recipe, parameters and seed, verify the content hash,
and compare the detected code and evidence coordinates with the expected ones.
"""

from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from robot_data_studio.audit import events
from robot_data_studio.quality.audit_adapter import EventContext
from robot_data_studio.quality.check_runner import run_deterministic_checks
from robot_data_studio.quality.declaration_snapshot import DeclarationSnapshotStore

from scripts.quality_fixture_corpus import (
    RECIPES,
    build_acceptance_report,
    build_fixture,
    build_manifest,
    episode_check_data,
    evaluate_entry,
    full_profile,
    load_manifest,
    render_acceptance_markdown,
)

MANIFEST_PATH = Path(__file__).with_name("fixtures") / "quality_checks_manifest.json"
REPORT_PATH = Path(__file__).resolve().parents[2] / "docs" / "DETERMINISTIC_CHECKS_ACCEPTANCE.md"
CONTRACT_PATH = (
    Path(__file__).resolve().parents[3]
    / "contracts"
    / "audit-provenance"
    / "v1"
    / "audit-event.schema.json"
)
VALIDATOR = Draft202012Validator(json.loads(CONTRACT_PATH.read_text()))
CLEAN_CONTROL_TARGET = 60
INJECTED_TARGET = 250

CLASS_MINIMUMS = {
    "camera_swap_left_right": 10,
    "camera_swap_front_back": 10,
    "camera_duplicate": 20,
    "video_speed_1_2": 10,
    "video_speed_1_5": 10,
    "video_speed_2_0": 10,
    "video_dropped_frames": 10,
    "video_repeated_frames": 10,
    "pose_jump": 20,
    "frozen_gripper": 20,
    "wrong_unit": 20,
    "out_of_range_value": 20,
    "wrong_axis": 10,
    "extrinsic_mismatch": 10,
    "missing_declaration": 10,
    "instruction_language": 10,
    "instruction_task_type": 10,
    "instruction_conflict": 10,
}


def _manifest() -> dict[str, Any]:
    return load_manifest(MANIFEST_PATH)


def _findings(results: list[Any]) -> list[Any]:
    return [finding for result in results for finding in getattr(result, "findings", ())]


def _matches(finding: Any, expected: dict[str, Any]) -> bool:
    if "cameras" in expected and list(finding.cameras) != expected["cameras"]:
        return False
    if "camera" in expected and finding.camera != expected["camera"]:
        return False
    if "signal" in expected and finding.path != expected["signal"]:
        return False
    if "episode_id" in expected and finding.episode_id != expected["episode_id"]:
        return False
    if expected.get("interval") is not None:
        interval = finding.interval
        if interval is None:
            return False
        target = expected["interval"]
        if len(interval) != len(target):
            return False
        if any(abs(left - right) > 1e-6 for left, right in zip(interval, target, strict=True)):
            return False
    return True


@pytest.fixture(scope="module")
def corpus_results(
    tmp_path_factory: pytest.TempPathFactory,
) -> list[tuple[dict[str, Any], list[Any]]]:
    store = DeclarationSnapshotStore(tmp_path_factory.mktemp("fixture-declarations"))
    manifest = _manifest()
    runs: list[tuple[dict[str, Any], list[Any]]] = []
    for entry in manifest["fixtures"]:
        results, _episode, _profile = evaluate_entry(entry, store)
        runs.append((entry, results))
    return runs


def test_manifest_records_generator_identity_and_spec_counts() -> None:
    manifest = _manifest()

    assert manifest["manifest_version"] == "1"
    assert manifest["generator"]["name"]
    assert manifest["generator"]["version"] == "1"
    assert manifest["generator"]["seed"] == 20240101
    counts = manifest["counts"]
    assert counts["injected"] >= INJECTED_TARGET
    assert counts["clean_control"] >= CLEAN_CONTROL_TARGET
    assert sum(counts["by_check"].values()) == counts["injected"]
    assert counts["by_check"]["instruction_consistency"] == 90
    assert {
        defect_class: counts["by_defect_class"][defect_class]
        for defect_class in (
            "instruction_language",
            "instruction_task_type",
            "instruction_conflict",
        )
    } == {
        "instruction_language": 30,
        "instruction_task_type": 30,
        "instruction_conflict": 30,
    }
    instruction_suite = [
        entry
        for entry in manifest["fixtures"]
        if entry.get("suite") == "instruction-consistency"
    ]
    assert len(instruction_suite) == 60
    assert Counter(entry["defect_class"] for entry in instruction_suite) == {
        "instruction_language": 20,
        "instruction_task_type": 20,
        "instruction_conflict": 20,
    }
    for defect_class, minimum in CLASS_MINIMUMS.items():
        assert counts["by_defect_class"][defect_class] >= minimum
    assert len({item["fixture_id"] for item in manifest["fixtures"]}) == len(manifest["fixtures"])


def test_regeneration_reproduces_the_manifest() -> None:
    manifest = _manifest()
    regenerated = build_manifest(
        seed=manifest["generator"]["seed"],
        clean_count=manifest["generator"]["clean_control_count"],
    )

    assert regenerated == manifest


def test_every_fixture_reproduces_its_recorded_input(
    corpus_results: list[tuple[dict[str, Any], list[Any]]],
) -> None:
    for entry, _results in corpus_results:
        episode, profile = build_fixture(entry)
        assert episode.input_hash(profile) == entry["input_hash"]
        assert profile.content_digest() == entry["profile"]["digest"]
        assert entry["profile"]["profile_id"] == profile.profile_id


def test_injected_fixtures_emit_their_expected_evidence(
    corpus_results: list[tuple[dict[str, Any], list[Any]]],
) -> None:
    for entry, results in corpus_results:
        if entry["split"] != "injected":
            continue
        expected = entry["expected"]
        matched = [
            finding
            for finding in _findings(results)
            if finding.code == expected["code"] and _matches(finding, expected)
        ]
        assert matched, (
            f"{entry['fixture_id']} did not produce {expected['code']} "
            "at its expected location"
        )


def test_clean_controls_have_no_findings(
    corpus_results: list[tuple[dict[str, Any], list[Any]]],
) -> None:
    clean = [entry for entry, _results in corpus_results if entry["split"] == "clean_control"]
    assert len(clean) >= CLEAN_CONTROL_TARGET
    for entry, results in corpus_results:
        if entry["split"] != "clean_control":
            continue
        assert _findings(results) == [], entry["fixture_id"]
        assert {result.status for result in results} == {"passed"}, entry["fixture_id"]


def test_acceptance_counts_and_false_positive_bound(
    corpus_results: list[tuple[dict[str, Any], list[Any]]],
) -> None:
    manifest = _manifest()
    detected: dict[str, int] = {}
    for entry, results in corpus_results:
        if entry["split"] != "injected":
            continue
        codes = {finding.code for finding in _findings(results)}
        if entry["expected"]["code"] in codes:
            detected[entry["check_id"]] = detected.get(entry["check_id"], 0) + 1

    assert detected == manifest["counts"]["by_check"]
    instruction_suite = [
        entry for entry in manifest["fixtures"] if entry.get("suite") == "instruction-consistency"
    ]
    assert len(instruction_suite) >= 60
    clean_controls = manifest["counts"]["clean_control"]
    upper_bound = 1.0 - 0.05 ** (1.0 / clean_controls)
    assert upper_bound < 0.05


def test_repeated_inspection_returns_identical_results(tmp_path: Path) -> None:
    manifest = _manifest()
    representatives: dict[str, dict[str, Any]] = {}
    for entry in manifest["fixtures"]:
        representatives.setdefault(entry["defect_class"], entry)
    repeats = list(representatives.values())
    assert len(repeats) == len(CLASS_MINIMUMS) + 1

    first_store = DeclarationSnapshotStore(tmp_path / "first")
    second_store = DeclarationSnapshotStore(tmp_path / "second")
    for entry in repeats:
        first, _episode, _profile = evaluate_entry(entry, first_store)
        second, _episode, _profile = evaluate_entry(entry, second_store)
        assert first == second, entry["fixture_id"]


def test_manifest_file_is_valid_json_with_newline() -> None:
    text = MANIFEST_PATH.read_text(encoding="utf-8")

    assert text.endswith("\n")
    assert json.loads(text)["manifest_version"] == "1"


def test_committed_acceptance_report_is_current(
    corpus_results: list[tuple[dict[str, Any], list[Any]]],
) -> None:
    report = build_acceptance_report(_manifest(), corpus_results)

    assert render_acceptance_markdown(report) == REPORT_PATH.read_text(encoding="utf-8")


def test_acceptance_report_states_targets_and_limits(
    corpus_results: list[tuple[dict[str, Any], list[Any]]],
) -> None:
    report = build_acceptance_report(_manifest(), corpus_results)

    assert {target["status"] for target in report["targets"]} == {"met"}
    assert all(
        target["numerator"] == target["denominator"] for target in report["targets"]
    )
    assert all(
        control["denominator"] == 60 and control["false_positives"] == 0
        for control in report["clean_controls"]
    )
    assert [summary["check_id"] for summary in report["checks"]] == [
        "camera_stream",
        "video_timing",
        "signal_integrity",
        "field_metadata",
        "instruction_consistency",
    ]
    assert all(
        summary["numerator"] == summary["denominator"]
        and summary["clean_false_positives"] == 0
        for summary in report["checks"]
    )
    aggregate = report["aggregate"]
    assert aggregate["injected_recall"] >= 0.95
    assert aggregate["instruction_suite_denominator"] >= 60
    assert aggregate["instruction_suite_recall"] >= 0.90
    assert report["instruction_defect_classes"] == [
        {
            "defect_class": "instruction_conflict",
            "full_denominator": 30,
            "full_numerator": 30,
            "suite_denominator": 20,
            "suite_numerator": 20,
        },
        {
            "defect_class": "instruction_language",
            "full_denominator": 30,
            "full_numerator": 30,
            "suite_denominator": 20,
            "suite_numerator": 20,
        },
        {
            "defect_class": "instruction_task_type",
            "full_denominator": 30,
            "full_numerator": 30,
            "suite_denominator": 20,
            "suite_numerator": 20,
        },
    ]
    unverified = {note["target"] for note in report["unverified"]}
    assert "production accuracy" in unverified
    assert "eight-dimension standard conformity" in unverified
    assert "instruction language and task type in the service path" not in unverified
    assert "unit, axis and extrinsic declarations in the service path" not in unverified
    text = render_acceptance_markdown(report)
    assert "no production-accuracy claim" in text
    assert "no claim of eight-dimension standard conformity" in text
    assert "Instruction consistency by defect class" in text
    assert "Check semantics exercised" in text
    assert "Primary camera precedence" in text
    assert "consistency.consistent=false" in text


def _run_composed(
    entry: dict[str, Any],
    store: DeclarationSnapshotStore,
) -> tuple[Any, ...]:
    episode, profile = build_fixture(entry)
    composition = run_deterministic_checks(
        profile,
        [episode_check_data(episode)],
        store=store,
        context=EventContext(
            project_id="project-1",
            run_id="run-1",
            dataset_id="dataset-1",
            stage_id="visual_quality",
        ),
    )
    return composition.checks, composition.events


STAGE_BY_CODE = {
    "camera_stream_swap": "visual_quality",
    "camera_stream_duplicate": "visual_quality",
    "video_speed_change": "state_action_alignment",
    "video_dropped_frames": "state_action_alignment",
    "video_repeated_frames": "visual_quality",
    "action_jump": "sudden_change",
    "gripper_frozen": "sudden_change",
    "field_metadata_missing": "metadata_completeness",
    "extreme_value": "extreme_value",
    "instruction_conflict": "metadata_completeness",
    "instruction_language_mismatch": "metadata_completeness",
    "instruction_task_mismatch": "metadata_completeness",
}

EVENT_FIXTURES = (
    "camera-swap-lr-000",
    "camera-duplicate-000",
    "video-speed-1-2-000",
    "video-dropped-000",
    "video-repeated-000",
    "signal-pose-jump-000",
    "signal-gripper-frozen-000",
    "metadata-range-000",
    "metadata-missing-000",
    "instruction-conflict-000",
    "instruction-language-000",
    "instruction-task-000",
)


def test_emitted_events_validate_against_both_contracts(tmp_path: Path) -> None:
    entries = {entry["fixture_id"]: entry for entry in _manifest()["fixtures"]}
    store = DeclarationSnapshotStore(tmp_path / "declarations")
    validated = 0
    codes: set[str] = set()
    for fixture_id in EVENT_FIXTURES:
        checks, documents = _run_composed(entries[fixture_id], store)
        assert any(check.status == "finding" for check in checks), fixture_id
        for document in documents:
            VALIDATOR.validate(document)
            parsed = events.parse_event_document(document)
            assert parsed.detail_target.stage_id == STAGE_BY_CODE[document["code"]]
            codes.add(document["code"])
            validated += 1
    assert validated >= len(EVENT_FIXTURES)
    assert codes <= set(STAGE_BY_CODE)


def test_service_does_not_infer_missing_instruction_declarations(tmp_path: Path) -> None:
    episode = RECIPES["instruction"](
        texts=("pick up the cup",),
        language=None,
        task_type=None,
        expected={"status": "indeterminate", "episode_id": "0"},
    )
    store = DeclarationSnapshotStore(tmp_path / "declarations")
    composition = run_deterministic_checks(
        full_profile(),
        [episode_check_data(episode)],
        store=store,
        context=EventContext(
            project_id="project-1",
            run_id="run-1",
            dataset_id="dataset-1",
            stage_id="metadata_completeness",
        ),
    )

    instruction = next(
        check for check in composition.checks if check.check_id == "instruction_consistency"
    )
    assert instruction.status == "indeterminate"
    assert not any(
        document["code"].startswith("instruction_") for document in composition.events
    )
