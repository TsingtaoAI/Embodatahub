"""Acceptance checks for the LabelTimeline v1 constructed-fixture corpus."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

from robot_data_studio.labeling.evidence import collect_evidence_paths
from robot_data_studio.labeling.export import build_json_export
from robot_data_studio.labeling.validator import validate_document

from scripts.label_timeline_fixture_corpus import (
    CORPUS_DIR,
    MANIFEST_PATH,
    REPORT_PATH,
    ROOT,
    build_acceptance_report,
    build_fixtures,
    build_manifest,
    canonical_json,
    evaluate_manifest,
    load_fixture,
    load_manifest,
    main,
    render_acceptance_markdown,
)

DOCS = ROOT / "docs" / "LABEL_TIMELINE.md"
DOC_COMMAND = "python scripts/generate_label_timeline_acceptance_report.py"
REQUIRED_SCENARIOS = {
    "v1_validation",
    "deterministic_stages",
    "subgoal_statuses",
    "outcome_progress",
    "mistake_types_recovery",
    "instruction_verdicts",
    "evidence_references",
    "event_linkage",
    "cross_reference_validation",
    "unavailable_semantics",
    "legacy_read",
}
METRICS = {
    "stage_boundary_error",
    "subgoal_agreement",
    "instruction_agreement",
    "instruction_mismatch_recall",
    "mistake_recall",
}


def test_manifest_records_generator_identity_and_scenario_coverage() -> None:
    manifest = load_manifest()

    assert MANIFEST_PATH.read_text(encoding="utf-8").endswith("\n")
    assert manifest["manifest_version"] == "1"
    assert manifest["generator"]["name"] == "rds-label-timeline-fixtures"
    assert manifest["generator"]["version"] == "1"
    assert manifest["generator"]["seed"] == 20240101
    fixture_ids = [entry["fixture_id"] for entry in manifest["fixtures"]]
    assert fixture_ids and len(fixture_ids) == len(set(fixture_ids))
    assert {entry["scenario"] for entry in manifest["fixtures"]} == REQUIRED_SCENARIOS
    assert all(entry["expected"] in {"accept", "reject"} for entry in manifest["fixtures"])


def test_regeneration_is_byte_stable() -> None:
    manifest = load_manifest()
    assert build_manifest() == manifest
    assert MANIFEST_PATH.read_text(encoding="utf-8") == canonical_json(manifest)

    fixtures = build_fixtures()
    expected_files = {"manifest.json", *(entry["file"] for entry in manifest["fixtures"])}
    assert {path.name for path in CORPUS_DIR.glob("*.json")} == expected_files
    for entry in manifest["fixtures"]:
        path = CORPUS_DIR / entry["file"]
        text = canonical_json(fixtures[entry["fixture_id"]]["document"])
        assert path.read_text(encoding="utf-8") == text
        assert entry["sha256"] == hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_python_validator_agrees_with_every_fixture() -> None:
    results = evaluate_manifest(load_manifest())

    assert results
    failures = [result for result in results if not result["passed"]]
    assert failures == [], failures


def test_typescript_validator_agrees_with_every_fixture() -> None:
    environment = dict(os.environ)
    environment["LABEL_TIMELINE_FIXTURES_DIR"] = str(CORPUS_DIR)
    completed = subprocess.run(
        [
            "node",
            "--experimental-strip-types",
            "--test",
            "backend/tests/label-timeline/validate-fixtures.ts",
        ],
        cwd=ROOT.parent,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_constructed_semantics_are_exercised() -> None:
    manifest = load_manifest()
    fixtures = build_fixtures()
    assertions = {
        entry["fixture_id"]: entry["assertions"] for entry in manifest["fixtures"]
    }

    deterministic = fixtures["deterministic_stages"]["document"]
    assert [
        [stage["start_frame"], stage["end_frame"]] for stage in deterministic["stages"]
    ] == assertions["deterministic_stages"]["stage_intervals"]
    assert [stage["name"] for stage in deterministic["stages"]] == assertions[
        "deterministic_stages"
    ]["stage_names"]

    subgoals = fixtures["subgoal_statuses"]["document"]["subgoals"]
    assert [item["status"] for item in subgoals] == assertions["subgoal_statuses"][
        "subgoal_statuses"
    ]
    assert set(assertions["subgoal_statuses"]["subgoal_statuses"]) == {
        "achieved",
        "partial",
        "failed",
        "indeterminate",
    }

    outcome = fixtures["outcome_progress"]["document"]["outcome"]
    assert outcome["status"] == assertions["outcome_progress"]["outcome_status"]
    assert outcome["progress"] == assertions["outcome_progress"]["progress"]
    assert 0 <= outcome["progress"] <= 1

    mistakes = fixtures["mistake_types_recovery"]["document"]["mistakes"]
    assert [item["type"] for item in mistakes] == assertions["mistake_types_recovery"][
        "mistake_types"
    ]
    assert sum(1 for item in mistakes if item["recovery"]) == assertions[
        "mistake_types_recovery"
    ]["recovery_count"]
    assert set(assertions["mistake_types_recovery"]["mistake_types"]) == {
        "drop",
        "slip",
        "missed_grasp",
        "ineffective_attempt",
        "repeated_attempt",
        "collision",
    }

    instructions = fixtures["instruction_verdicts"]["document"]["instruction_verifications"]
    assert [item["verdict"] for item in instructions] == assertions["instruction_verdicts"][
        "verdicts"
    ]
    assert set(assertions["instruction_verdicts"]["verdicts"]) == {
        "match",
        "partial_match",
        "mismatch",
        "indeterminate",
    }

    evidence = assertions["evidence_references"]
    assert evidence["resolved"] is True
    assert evidence["evidence_paths"] == ["artifacts/label-timeline/thumb.png"]

    unresolved = assertions["evidence_unresolved"]
    assert unresolved["resolved"] is False
    assert unresolved["semantic_name"] == "indeterminate"
    assert unresolved["unresolved_reference"] == "artifacts/label-timeline/missing.png"

    unavailable = assertions["unavailable_semantics"]
    assert unavailable["verdicts"] == ["indeterminate", "indeterminate"]
    assert unavailable["stage_names"] == ["indeterminate"]
    assert unavailable["score_value"] is None

    legacy = fixtures["legacy_read_valid"]["document"]
    assert legacy["subtasks"] == assertions["legacy_read_valid"]["subtasks"]
    assert legacy["missing_v1_fields"]


def test_report_records_golden_targets_as_unavailable() -> None:
    manifest = load_manifest()
    report = build_acceptance_report(manifest, evaluate_manifest(manifest))
    metrics = {item["metric"]: item for item in report["metrics"]}

    assert set(metrics) == METRICS
    assert all(
        item["value"] == "unavailable"
        and item["status"] == "unverified"
        and "golden set is missing" in item["reason"]
        for item in metrics.values()
    )
    target_text = " ".join(item["target"] for item in metrics.values())
    for expected in ("0.5s", "3 frames", "50", "85%", "90%"):
        assert expected in target_text

    text = render_acceptance_markdown(report)
    assert "no production-accuracy claim" in text
    assert "no claim of eight-dimension standard conformity" in text
    assert "constructed fixtures validate the contract and pipeline only" in text


def test_committed_acceptance_report_is_current() -> None:
    manifest = load_manifest()
    report = build_acceptance_report(manifest, evaluate_manifest(manifest))

    assert REPORT_PATH.read_text(encoding="utf-8") == render_acceptance_markdown(report)


def test_documented_regeneration_command_reproduces_the_report(tmp_path: Path) -> None:
    assert DOC_COMMAND in DOCS.read_text(encoding="utf-8")

    corpus_dir = tmp_path / "corpus"
    shutil.copytree(CORPUS_DIR, corpus_dir)
    output = tmp_path / "LABEL_TIMELINE_ACCEPTANCE.md"

    assert main(["--corpus-dir", str(corpus_dir), "--report", str(output)]) == 0
    assert output.read_text(encoding="utf-8") == REPORT_PATH.read_text(encoding="utf-8")


def test_exported_json_packages_keep_fixture_timelines_valid_in_shared_context() -> None:
    manifest = load_manifest()
    accepted = [
        entry
        for entry in manifest["fixtures"]
        if entry["expected"] == "accept"
        and load_fixture(entry).get("view") == "v1"
    ]
    assert accepted

    for entry in accepted:
        document = load_fixture(entry)
        reference = f"artifacts/label-timeline/{entry['fixture_id']}.json"
        producer_versions = {
            "kind": "deterministic",
            "taxonomy_version": "label-timeline-v1",
            "version": "acceptance-fixture/v1",
        }
        package = build_json_export(
            document,
            reference=reference,
            producer_identity=str(document["producer_identity"]),
            producer_versions=producer_versions,
        )
        serialized = json.loads(
            json.dumps(package, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        )
        available = frozenset(entry["available_artifacts"])
        validation = validate_document(
            serialized["timeline"],
            known_event_ids=entry["known_event_ids"],
            artifact_exists=available.__contains__,
            frame_count=entry["frame_count"],
        )
        assert validation.valid, (entry["fixture_id"], validation.errors)
        assert serialized["timeline"] == document
        assert serialized["manifest"]["episode_id"] == document["episode_id"]
        assert serialized["manifest"]["label_version"] == document["label_version"]
        assert serialized["manifest"]["reference"] == reference
        assert serialized["manifest"]["producer_identity"] == document["producer_identity"]
        assert serialized["manifest"]["producer_versions"] == producer_versions
        assert serialized["manifest"]["canonical_inputs"] == document["canonical_inputs"]
        assert serialized["manifest"]["linked_event_ids"] == document["linked_event_ids"]
        assert serialized["manifest"]["execution_score"] == document["execution_score"]
        assert serialized["manifest"]["evidence_paths"] == list(
            collect_evidence_paths(document)
        )
        assert serialized["manifest"]["annotation_count"] >= 1
