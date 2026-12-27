"""Deterministic LabelTimeline v1 acceptance corpus and unavailable-metrics report."""

from __future__ import annotations

import argparse
import hashlib
import json
from copy import deepcopy
from pathlib import Path
from typing import Any

if __package__:
    from . import generate_label_timeline_contract_fixtures as contract
else:
    import generate_label_timeline_contract_fixtures as contract

from robot_data_studio.labeling.evidence import collect_evidence_paths, resolve_evidence
from robot_data_studio.labeling.generator import (
    MistakeObservation,
    TrajectoryFrame,
    annotate_mistakes,
    build_execution_score,
    derive_outcome,
    derive_stage_anchors,
    stages_from_anchors,
    StageSignalConfig,
)
from robot_data_studio.labeling.instructions import (
    InstructionDeclaration,
    SemanticVerdict,
    StubVerifier,
    verify_instructions,
)
from robot_data_studio.labeling.models import EvidenceRef, ProducerDeclaration, Recovery, Subgoal
from robot_data_studio.labeling.validator import validate_document

ROOT = Path(__file__).resolve().parent.parent
CORPUS_DIR = ROOT / "tests" / "acceptance" / "fixtures" / "label_timeline"
MANIFEST_PATH = CORPUS_DIR / "manifest.json"
REPORT_PATH = ROOT / "docs" / "LABEL_TIMELINE_ACCEPTANCE.md"
GENERATOR = {"name": "rds-label-timeline-fixtures", "version": "1", "seed": 20240101}
CONTEXT = {
    "known_event_ids": ["evt-01", "evt-02"],
    "available_artifacts": ["artifacts/label-timeline/thumb.png"],
    "frame_count": 100,
}
UNAVAILABLE_REASON = "golden set is missing; constructed fixtures validate contract and pipeline only"
TARGETS = (
    {
        "metric": "stage_boundary_error",
        "target": "at most 0.5s or 3 frames on 50 golden episodes",
    },
    {
        "metric": "subgoal_agreement",
        "target": "at least 85% agreement on the golden set",
    },
    {
        "metric": "instruction_agreement",
        "target": "at least 85% agreement on the golden set",
    },
    {
        "metric": "instruction_mismatch_recall",
        "target": "at least 90% recall on the golden set",
    },
    {
        "metric": "mistake_recall",
        "target": "at least 90% recall on the golden set",
    },
)


def canonical_json(value: Any) -> str:
    return json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _producer(name: str = "deterministic-stage") -> ProducerDeclaration:
    return ProducerDeclaration(
        name=name,
        kind="deterministic",
        inputs=("observation.state", "frame"),
        output="annotation",
        confidence_semantics="gripper and displacement anchors",
        source="label-timeline-acceptance",
    )


def _evidence_ref(start_frame: int, end_frame: int) -> EvidenceRef:
    return EvidenceRef(
        frame=start_frame,
        start_frame=start_frame,
        end_frame=end_frame,
        start_seconds=start_frame * 0.1,
        end_seconds=end_frame * 0.1,
        artifact_ref=CONTEXT["available_artifacts"][0],
    )


def _trajectory_frames() -> tuple[TrajectoryFrame, ...]:
    positions = (
        (0.0, 0.0, 0.0, 1.0),
        (0.0, 0.0, 0.0, 1.0),
        (0.1, 0.0, 0.0, 0.0),
        (0.2, 0.0, 0.0, 0.0),
        (0.3, 0.0, 0.0, 0.0),
        (0.3, 0.0, 0.0, 1.0),
        (0.3, 0.0, 0.0, 1.0),
    )
    return tuple(
        TrajectoryFrame(
            index,
            index * 0.1,
            values,
            signals={"robot.pose": values[:3], "robot.gripper": (values[3],)},
        )
        for index, values in enumerate(positions)
    )


def _document(**overrides: Any) -> dict[str, Any]:
    document = contract.timeline()
    for key in ("subgoals", "mistakes", "linked_event_ids", "instruction_verifications"):
        document[key] = []
    document.update(deepcopy(overrides))
    return document


class _SequenceVerifier:
    def __init__(self, verdicts: tuple[str, ...]) -> None:
        self._verdicts = verdicts
        self._index = 0

    def verify(self, declaration: InstructionDeclaration) -> SemanticVerdict:
        verdict = self._verdicts[self._index]
        self._index += 1
        return SemanticVerdict(
            verdict,
            f"verified {declaration.reference}",
            0.9 if verdict != "indeterminate" else None,
            _evidence_ref(0, 2),
        )


def build_fixtures() -> dict[str, dict[str, Any]]:
    """Build every acceptance fixture from deterministic domain inputs."""
    producer = _producer()
    fixtures: dict[str, dict[str, Any]] = {}

    def add(
        fixture_id: str,
        scenario: str,
        file_name: str,
        document: dict[str, Any],
        *,
        expected: str = "accept",
        assertions: dict[str, Any] | None = None,
    ) -> None:
        fixtures[fixture_id] = {
            "scenario": scenario,
            "file": file_name,
            "expected": expected,
            "document": document,
            "assertions": assertions or {},
        }

    full = contract.timeline()
    full["stages"][0]["producer"] = contract.producer("model")
    add(
        "v1_validation",
        "v1_validation",
        "timeline_valid_full.json",
        full,
        assertions={"view": full["view"], "stage_count": len(full["stages"])},
    )

    frames = _trajectory_frames()
    anchors = derive_stage_anchors(
        frames,
        signal_config=StageSignalConfig(
            "robot.pose", (0, 1, 2), 0.02, "robot.gripper", 0, 0.5
        ),
    )
    deterministic_stages = [stage.as_dict() for stage in stages_from_anchors(anchors, producer)]
    add(
        "deterministic_stages",
        "deterministic_stages",
        "timeline_valid_deterministic_stages.json",
        _document(stages=deterministic_stages),
        assertions={
            "stage_intervals": [
                [anchor.start_frame, anchor.end_frame] for anchor in anchors
            ],
            "stage_names": [anchor.name for anchor in anchors],
        },
    )

    status_sequence = ("achieved", "partial", "failed", "indeterminate")
    subgoal_documents = []
    for index, status in enumerate(status_sequence):
        subgoal_documents.append(
            {
                **contract.annotation(),
                "name": f"subgoal-{status}",
                "status": status,
                "start_frame": index * 2,
                "end_frame": index * 2 + 1,
                "start_seconds": index * 0.2,
                "end_seconds": index * 0.2 + 0.1,
            }
        )
        if status == "indeterminate":
            subgoal_documents[-1]["confidence"] = None
            subgoal_documents[-1]["limitation"] = "no evidence supports this status"
    add(
        "subgoal_statuses",
        "subgoal_statuses",
        "timeline_valid_subgoal_statuses.json",
        _document(subgoals=subgoal_documents),
        assertions={"subgoal_statuses": list(status_sequence)},
    )

    outcome_subgoals = tuple(
        Subgoal(
            confidence=0.9,
            limitation="deterministic stage support",
            producer=producer,
            evidence=_evidence_ref(0, 2),
            name=name,
            status=status,
            start_frame=0,
            end_frame=2,
            start_seconds=0.0,
            end_seconds=0.2,
        )
        for name, status in (("grasp", "achieved"), ("release", "partial"))
    )
    outcome = derive_outcome(outcome_subgoals, producer).as_dict()
    add(
        "outcome_progress",
        "outcome_progress",
        "timeline_valid_outcome_progress.json",
        _document(
            subgoals=[item.as_dict() for item in outcome_subgoals],
            outcome=outcome,
        ),
        assertions={"outcome_status": outcome["status"], "progress": outcome["progress"]},
    )

    mistake_types = (
        "drop",
        "slip",
        "missed_grasp",
        "ineffective_attempt",
        "repeated_attempt",
        "collision",
    )
    observations = tuple(
        MistakeObservation(
            type=mistake_type,
            start_frame=index * 4,
            end_frame=index * 4 + 2,
            start_seconds=index * 0.4,
            end_seconds=index * 0.4 + 0.2,
            evidence=_evidence_ref(index * 4, index * 4 + 2),
            confidence=None if index >= 3 else 0.9,
            limitation="constructed mistake observation",
            recovery=Recovery(
                index * 4 + 2,
                index * 4 + 3,
                index * 0.4 + 0.2,
                index * 0.4 + 0.3,
                _evidence_ref(index * 4 + 2, index * 4 + 3),
            )
            if index < 3
            else None,
        )
        for index, mistake_type in enumerate(mistake_types)
    )
    mistakes = [mistake.as_dict() for mistake in annotate_mistakes(observations, producer)]
    add(
        "mistake_types_recovery",
        "mistake_types_recovery",
        "timeline_valid_mistake_types_recovery.json",
        _document(mistakes=mistakes),
        assertions={
            "mistake_types": [mistake["type"] for mistake in mistakes],
            "recovery_count": sum(1 for mistake in mistakes if mistake["recovery"]),
        },
    )

    verdicts = ("match", "partial_match", "mismatch", "indeterminate")
    declarations = tuple(
        InstructionDeclaration(
            reference=f"instruction-{verdict}",
            text="place the cup on the mat",
            declared_language="en",
            declared_task_type="pick_and_place",
        )
        for verdict in verdicts
    )
    instructions = tuple(
        item.as_dict()
        for item in verify_instructions(declarations, _SequenceVerifier(verdicts), producer)
    )
    add(
        "instruction_verdicts",
        "instruction_verdicts",
        "timeline_valid_instruction_verdicts.json",
        _document(instruction_verifications=list(instructions)),
        assertions={"verdicts": [item["verdict"] for item in instructions]},
    )

    resolved_stage = contract.stage("approach", 0.0, 0.2, 0, 2)
    resolution = resolve_evidence(
        resolved_stage,
        artifact_exists=CONTEXT["available_artifacts"].__contains__,
        frame_count=CONTEXT["frame_count"],
    )
    resolved_stage = resolution.apply(resolved_stage)
    resolved_document = _document(stages=[resolved_stage])
    add(
        "evidence_references",
        "evidence_references",
        "timeline_valid_evidence_resolved.json",
        resolved_document,
        assertions={
            "resolved": resolved_stage["evidence"]["resolved"],
            "evidence_paths": collect_evidence_paths(resolved_document),
        },
    )

    unresolved_stage = contract.stage("approach", 0.0, 0.2, 0, 2)
    unresolved_stage["evidence"]["artifact_ref"] = "artifacts/label-timeline/missing.png"
    resolution = resolve_evidence(
        unresolved_stage,
        artifact_exists=CONTEXT["available_artifacts"].__contains__,
        frame_count=CONTEXT["frame_count"],
    )
    unresolved_stage = resolution.apply(unresolved_stage, "name")
    unresolved_document = _document(stages=[unresolved_stage])
    add(
        "evidence_unresolved",
        "evidence_references",
        "timeline_invalid_unresolved_evidence.json",
        unresolved_document,
        expected="reject",
        assertions={
            "resolved": unresolved_stage["evidence"]["resolved"],
            "semantic_name": unresolved_stage["name"],
            "unresolved_reference": "artifacts/label-timeline/missing.png",
        },
    )

    add(
        "event_linkage_valid",
        "event_linkage",
        "timeline_valid_event_linkage.json",
        _document(linked_event_ids=list(CONTEXT["known_event_ids"])),
        assertions={"event_ids": list(CONTEXT["known_event_ids"])},
    )
    add(
        "event_linkage_unresolved",
        "event_linkage",
        "timeline_invalid_unresolved_event.json",
        _document(linked_event_ids=["evt-unknown"]),
        expected="reject",
        assertions={"unresolved_event": "evt-unknown"},
    )

    inverted = contract.timeline()
    inverted["stages"][0]["start_seconds"] = 0.5
    add(
        "cross_reference_inverted",
        "cross_reference_validation",
        "timeline_invalid_inverted_stage.json",
        inverted,
        expected="reject",
    )

    overlapping = contract.timeline()
    extra_stage = deepcopy(overlapping["stages"][0])
    extra_stage["name"] = "overlap"
    extra_stage["start_seconds"] = 0.1
    extra_stage["end_seconds"] = 0.3
    overlapping["stages"].append(extra_stage)
    add(
        "cross_reference_overlap",
        "cross_reference_validation",
        "timeline_invalid_overlapping_stages.json",
        overlapping,
        expected="reject",
    )

    negative_frame = contract.timeline()
    negative_frame["stages"][0]["evidence"]["frame"] = -1
    add(
        "cross_reference_negative_frame",
        "cross_reference_validation",
        "timeline_invalid_negative_frame.json",
        negative_frame,
        expected="reject",
    )

    bad_versions = contract.timeline()
    bad_versions["stages"][0]["producer"] = contract.producer("model")
    bad_versions["stages"][0]["producer"]["provenance"]["prompt_version"] = None
    add(
        "cross_reference_producer_versions",
        "cross_reference_validation",
        "timeline_invalid_model_producer_versions.json",
        bad_versions,
        expected="reject",
    )

    unavailable_stages = [stage.as_dict() for stage in stages_from_anchors(
        derive_stage_anchors(()), producer
    )]
    unavailable_outcome = derive_outcome((), producer).as_dict()
    unavailable_instructions = list(
        verify_instructions(
            (InstructionDeclaration("instruction-unavailable"),), None, producer
        )
    ) + list(
        verify_instructions(
            (InstructionDeclaration("instruction-stub"),), StubVerifier(), producer
        )
    )
    unavailable_document = _document(
        stages=unavailable_stages,
        outcome=unavailable_outcome,
        execution_score=build_execution_score(None, None).as_dict(),
        instruction_verifications=[item.as_dict() for item in unavailable_instructions],
    )
    add(
        "unavailable_semantics",
        "unavailable_semantics",
        "timeline_valid_unavailable_semantics.json",
        unavailable_document,
        assertions={
            "verdicts": [item.verdict for item in unavailable_instructions],
            "stage_names": [stage["name"] for stage in unavailable_stages],
            "score_value": unavailable_document["execution_score"]["value"],
        },
    )

    legacy_document = contract.legacy()
    add(
        "legacy_read_valid",
        "legacy_read",
        "legacy_valid_subtasks.json",
        legacy_document,
        assertions={"subtasks": deepcopy(legacy_document["subtasks"])},
    )
    bad_legacy = contract.legacy()
    bad_legacy["missing_v1_fields"] = []
    add(
        "legacy_read_missing_fields",
        "legacy_read",
        "legacy_invalid_missing_fields.json",
        bad_legacy,
        expected="reject",
    )

    return fixtures


def build_manifest() -> dict[str, Any]:
    manifest: dict[str, Any] = {
        "manifest_version": "1",
        "generator": dict(GENERATOR),
        "fixtures": [],
    }
    for fixture_id, fixture in build_fixtures().items():
        document_text = canonical_json(fixture["document"])
        manifest["fixtures"].append(
            {
                "fixture_id": fixture_id,
                "scenario": fixture["scenario"],
                "schema": "label-timeline.schema.json",
                "file": fixture["file"],
                "expected": fixture["expected"],
                "sha256": content_hash(document_text),
                "assertions": json.loads(json.dumps(fixture["assertions"], sort_keys=True)),
                **deepcopy(CONTEXT),
            }
        )
    return manifest


def load_manifest(path: Path = MANIFEST_PATH) -> dict[str, Any]:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def load_fixture(entry: dict[str, Any], corpus_dir: Path = CORPUS_DIR) -> dict[str, Any]:
    with (corpus_dir / entry["file"]).open(encoding="utf-8") as handle:
        return json.load(handle)


def evaluate_manifest(
    manifest: dict[str, Any],
    corpus_dir: Path = CORPUS_DIR,
) -> list[dict[str, Any]]:
    """Run the Python domain validator over every committed corpus fixture."""
    results: list[dict[str, Any]] = []
    for entry in manifest["fixtures"]:
        document = load_fixture(entry, corpus_dir)
        available = frozenset(entry["available_artifacts"])
        result = validate_document(
            document,
            known_event_ids=entry["known_event_ids"],
            artifact_exists=available.__contains__,
            frame_count=entry["frame_count"],
        )
        actual = "accept" if result.valid else "reject"
        results.append(
            {
                "fixture_id": entry["fixture_id"],
                "expected": entry["expected"],
                "actual": actual,
                "passed": actual == entry["expected"],
                "errors": list(result.errors),
            }
        )
    return results


def build_acceptance_report(
    manifest: dict[str, Any],
    results: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "generator": manifest["generator"],
        "constructed_fixtures": len(manifest["fixtures"]),
        "matching_validator_outcomes": sum(1 for result in results if result["passed"]),
        "scenarios": sorted({entry["scenario"] for entry in manifest["fixtures"]}),
        "metrics": [
            {
                "metric": target["metric"],
                "target": target["target"],
                "value": "unavailable",
                "status": "unverified",
                "reason": UNAVAILABLE_REASON,
            }
            for target in TARGETS
        ],
        "limitations": (
            "constructed fixtures validate the contract and pipeline only",
            "no production accuracy is measured or claimed",
            "no eight-dimension standard conformity is measured or claimed",
        ),
    }


F6_1_FUNCTIONAL_VERIFICATION = [
    "",
    "## F6.1 linked timeline functional verification",
    "",
    "This is functional verification with constructed fixtures, not a golden-set accuracy",
    "measurement. `tests/linked-timeline.test.ts` builds a 1200-second (20-minute) episode with",
    "500 annotation items and verifies that continuous ruler dragging is throttled to animation",
    "frames, does not refetch timeline/event/episode data, and renders only items intersecting",
    "the visible time window rather than one DOM node per frame. Event-click verification uses",
    "a normalized audit event with a filter stage: it seeks the shared clock to the item start,",
    "highlights the interval, selects the same evidence item, and opens the matching filter",
    "detail. No cleaning, review, annotation, archive or audit write request is issued.",
    "",
    "The camera rule is exercised with both a single-camera and a multi-camera episode: a",
    "frame-only v1 item uses the single declared camera key deterministically, while an",
    "ambiguous camera yields `camera-unavailable` instead of guessing. Curve-source checks",
    "cover filter-detail curves for staged items, episode report curves for unstaged items,",
    "and an explicit unavailable reason when neither exists.",
    "",
    "These checks validate synchronized-playback behavior only. They make no production",
    "accuracy claim, report no golden-set accuracy threshold as achieved, and do not change",
    "any golden-set metric from `unavailable` / `unverified`.",
]


def render_acceptance_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# LabelTimeline v1 acceptance report",
        "",
        (
            "Generated from `tests/acceptance/fixtures/label_timeline/` by "
            "`scripts/generate_label_timeline_acceptance_report.py`."
        ),
        "",
        (
            f"- Generator: `{report['generator']['name']}` version "
            f"`{report['generator']['version']}`"
        ),
        f"- Seed: `{report['generator']['seed']}`",
        f"- Constructed fixtures: {report['constructed_fixtures']}",
        (
            f"- Matching Python validator outcomes: "
            f"{report['matching_validator_outcomes']}/{report['constructed_fixtures']}"
        ),
        "",
        (
            "> These are constructed-fixture results. This report makes no "
            "production-accuracy claim and no claim of eight-dimension standard conformity."
        ),
        "",
        "## Scenario coverage",
        "",
        "| scenario |",
        "| --- |",
    ]
    lines.extend(f"| `{scenario}` |" for scenario in report["scenarios"])
    lines.extend(F6_1_FUNCTIONAL_VERIFICATION)
    lines.extend(
        [
            "",
            "## Golden-set targets",
            "",
            "| metric | recorded target | value | status | reason |",
            "| --- | --- | --- | --- | --- |",
        ]
    )
    for metric in report["metrics"]:
        lines.append(
            f"| `{metric['metric']}` | {metric['target']} | {metric['value']} | "
            f"{metric['status']} | {metric['reason']} |"
        )
    lines.extend(["", "## Unavailable and not claimed", ""])
    for limitation in report["limitations"]:
        lines.append(f"- {limitation}.")
    lines.append("")
    return "\n".join(lines)


def write_corpus(manifest: dict[str, Any], corpus_dir: Path = CORPUS_DIR) -> None:
    corpus_dir.mkdir(parents=True, exist_ok=True)
    fixtures = build_fixtures()
    expected_files = {"manifest.json", *(entry["file"] for entry in manifest["fixtures"])}
    for path in corpus_dir.glob("*.json"):
        if path.name not in expected_files:
            path.unlink()
    for entry in manifest["fixtures"]:
        document_text = canonical_json(fixtures[entry["fixture_id"]]["document"])
        (corpus_dir / entry["file"]).write_text(document_text, encoding="utf-8")
    (corpus_dir / "manifest.json").write_text(canonical_json(manifest), encoding="utf-8")


def write_acceptance_report(report: dict[str, Any], path: Path = REPORT_PATH) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_acceptance_markdown(report), encoding="utf-8")
    return path


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus-dir", type=Path, default=CORPUS_DIR)
    parser.add_argument("--report", type=Path, default=REPORT_PATH)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    manifest = build_manifest()
    write_corpus(manifest, args.corpus_dir)
    results = evaluate_manifest(manifest, args.corpus_dir)
    failed = [result for result in results if not result["passed"]]
    for result in failed:
        print(
            f"FAIL {result['fixture_id']}: expected {result['expected']}, got {result['actual']} "
            f"({'; '.join(result['errors'])})"
        )
    if failed:
        return 1
    report = build_acceptance_report(manifest, results)
    target = write_acceptance_report(report, args.report)
    print(
        f"wrote {len(manifest['fixtures'])} LabelTimeline acceptance fixtures and "
        f"report to {target} ({len(report['metrics'])} unavailable metric(s))"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
