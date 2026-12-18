from __future__ import annotations

import csv
import io
import json
from copy import deepcopy
from typing import Any

import pytest
from robot_data_studio.labeling.export import (
    CSV_COLUMNS,
    EXPORT_SCHEMA_VERSION,
    TIMELINE_SCHEMA_VERSION,
    UNAVAILABLE,
    UnresolvedEvidenceError,
    build_annotation_records,
    build_json_export,
    build_jsonl_export,
    build_lerobot_csv,
    collect_evidence_paths,
    export_filename,
    export_timeline,
    require_resolved_dense_evidence,
)
from robot_data_studio.sidecar_notes import COMPANION_SCHEMA_VERSION

LABEL_VERSION = "a" * 64
REFERENCE = f"artifacts/label-timeline/label-{LABEL_VERSION}.json"
PRODUCER_VERSIONS = {
    "kind": "deterministic",
    "taxonomy_version": "label-timeline-v1",
    "version": "deterministic/deterministic-stage/label-timeline-v1",
}


def _producer(name: str = "deterministic-stage") -> dict[str, Any]:
    return {
        "name": name,
        "kind": "deterministic",
        "inputs": ["observation.state", "frame"],
        "output": "annotation",
        "confidence_semantics": "gripper and displacement anchors",
        "provenance": {
            "source": "tests",
            "model": None,
            "model_version": None,
            "prompt_version": None,
            "taxonomy_version": "label-timeline-v1",
        },
    }


def _evidence(
    *,
    frame: int | None = 1,
    start_frame: int | None = 0,
    end_frame: int | None = 2,
    start_seconds: float | None = 0.0,
    end_seconds: float | None = 0.2,
    artifact_ref: str | None = "artifacts/label-timeline/evidence/thumb.jpg",
) -> dict[str, Any]:
    return {
        "frame": frame,
        "start_frame": start_frame,
        "end_frame": end_frame,
        "start_seconds": start_seconds,
        "end_seconds": end_seconds,
        "artifact_ref": artifact_ref,
        "resolved": True,
        "unresolved_references": [],
    }


def _timeline() -> dict[str, Any]:
    return {
        "view": "v1",
        "episode_id": "proj/ep-0",
        "label_version": LABEL_VERSION,
        "artifact_ref": REFERENCE,
        "producer_identity": "deterministic-stage",
        "canonical_inputs": ["dataset://proj/ep-0/frames"],
        "stages": [
            {
                "name": "approach",
                "confidence": 0.9,
                "limitation": "deterministic anchor",
                "producer": _producer(),
                "evidence": _evidence(),
                "start_frame": 0,
                "end_frame": 2,
                "start_seconds": 0.0,
                "end_seconds": 0.2,
            }
        ],
        "subgoals": [
            {
                "name": "reach",
                "status": "achieved",
                "confidence": 0.8,
                "limitation": "derived from stage",
                "producer": _producer(),
                "evidence": _evidence(),
                "start_frame": 0,
                "end_frame": 2,
                "start_seconds": 0.0,
                "end_seconds": 0.2,
            }
        ],
        "mistakes": [
            {
                "type": "slip",
                "confidence": 0.7,
                "limitation": "model reported slip",
                "producer": _producer("test-vlm"),
                "evidence": _evidence(),
                "start_frame": 1,
                "end_frame": 2,
                "start_seconds": 0.1,
                "end_seconds": 0.2,
                "recovery": {
                    "start_frame": 2,
                    "end_frame": 3,
                    "start_seconds": 0.2,
                    "end_seconds": 0.3,
                    "evidence": _evidence(
                        frame=2,
                        start_frame=2,
                        end_frame=3,
                        start_seconds=0.2,
                        end_seconds=0.3,
                        artifact_ref="artifacts/label-timeline/evidence/recovery.jpg",
                    ),
                },
            }
        ],
        "outcome": {
            "status": "success",
            "progress": 1.0,
            "confidence": 0.8,
            "limitation": "derived from subgoals",
            "producer": _producer(),
            "evidence": _evidence(
                frame=2,
                start_frame=0,
                end_frame=3,
                start_seconds=0.0,
                end_seconds=0.3,
                artifact_ref=None,
            ),
        },
        "execution_score": {
            "value": 0.85,
            "producer_name": "deterministic-stage",
            "limitation": "computed from supported subgoals",
        },
        "linked_event_ids": ["evt-01"],
        "instruction_verifications": [
            {
                "reference": "task-0",
                "verdict": "match",
                "reason": "visible cup placement",
                "declared_language": "zh",
                "declared_task_type": "pick_place",
                "confidence": 0.85,
                "limitation": "instruction evidence",
                "producer": _producer("test-vlm"),
                "evidence": _evidence(
                    frame=1,
                    start_frame=1,
                    end_frame=2,
                    start_seconds=0.1,
                    end_seconds=0.2,
                    artifact_ref="artifacts/label-timeline/evidence/instruction.jpg",
                ),
            }
        ],
    }


def _export(
    timeline: dict[str, Any],
    format: str = "json",
    sidecar_notes: dict[str, Any] | None = None,
) -> Any:
    return export_timeline(
        timeline,
        reference=REFERENCE,
        producer_identity="deterministic-stage",
        producer_versions=PRODUCER_VERSIONS,
        format=format,
        episode_index=0,
        sidecar_notes=sidecar_notes,
    )


def test_json_export_is_deterministic_and_preserves_manifest_context() -> None:
    timeline = _timeline()
    original = deepcopy(timeline)
    first = _export(timeline, "json")
    second = _export(timeline, "json")

    assert first.content == second.content
    assert first.content.endswith(b"\n")
    assert first.media_type == "application/json"
    assert first.filename == "label-timeline-ep-0-aaaaaaaaaaaa.json"
    assert timeline == original

    package = json.loads(first.content)
    assert set(package) == {"manifest", "timeline", "sidecar_notes"}
    assert package["sidecar_notes"] == {
        "schema_version": COMPANION_SCHEMA_VERSION,
        "notes": [],
        "issues": [],
    }
    assert package["timeline"] == timeline
    manifest = package["manifest"]
    assert manifest == first.manifest
    assert set(manifest) == {
        "export_schema_version",
        "timeline_schema_version",
        "format",
        "episode_id",
        "label_version",
        "reference",
        "producer_identity",
        "producer_versions",
        "canonical_inputs",
        "linked_event_ids",
        "execution_score",
        "field_dictionary",
        "evidence_paths",
        "annotation_count",
    }
    assert manifest["export_schema_version"] == EXPORT_SCHEMA_VERSION
    assert manifest["timeline_schema_version"] == TIMELINE_SCHEMA_VERSION
    assert manifest["format"] == "json"
    assert manifest["episode_id"] == "proj/ep-0"
    assert manifest["label_version"] == LABEL_VERSION
    assert manifest["reference"] == REFERENCE
    assert manifest["producer_identity"] == "deterministic-stage"
    assert manifest["producer_versions"] == PRODUCER_VERSIONS
    assert manifest["canonical_inputs"] == ["dataset://proj/ep-0/frames"]
    assert manifest["linked_event_ids"] == ["evt-01"]
    assert manifest["execution_score"] == timeline["execution_score"]
    assert manifest["field_dictionary"] is None
    assert manifest["evidence_paths"] == [
        "artifacts/label-timeline/evidence/thumb.jpg",
        "artifacts/label-timeline/evidence/recovery.jpg",
        "artifacts/label-timeline/evidence/instruction.jpg",
    ]
    assert manifest["annotation_count"] == 6
    assert "generated_at" not in manifest
    assert "exported_at" not in manifest


def test_dense_evidence_paths_and_gate_cover_object_transitions() -> None:
    timeline = _timeline()
    transition_ref = "artifacts/label-timeline/evidence/transition.png"
    timeline["object_states"] = [
        {
            "object_id": "cup-1",
            "category": "grasp_target",
            "transitions": [
                {
                    "status": "confirmed",
                    "from_state": "on_table",
                    "to_state": "grasped",
                    "producer": _producer(),
                    "confidence": 0.9,
                    "limitation": "gripper contact",
                    "evidence": _evidence(artifact_ref=transition_ref),
                }
            ],
        }
    ]
    require_resolved_dense_evidence(timeline)
    artifact = build_json_export(
        timeline,
        reference=REFERENCE,
        producer_identity="deterministic-stage",
        producer_versions=PRODUCER_VERSIONS,
    )
    assert transition_ref in artifact["manifest"]["evidence_paths"]

    timeline["object_states"][0]["transitions"][0]["evidence"]["resolved"] = False
    timeline["object_states"][0]["transitions"][0]["evidence"][
        "unresolved_references"
    ] = ["transition evidence unavailable"]
    with pytest.raises(UnresolvedEvidenceError, match="object_states"):
        require_resolved_dense_evidence(timeline)
    assert transition_ref in collect_evidence_paths(timeline)


def test_annotation_records_keep_order_ids_and_source_fields() -> None:
    timeline = _timeline()
    records = build_annotation_records(timeline)

    assert [record["kind"] for record in records] == [
        "stage",
        "subgoal",
        "mistake",
        "recovery",
        "instruction_verification",
        "outcome",
    ]
    assert [record["event_id"] for record in records] == [
        f"{LABEL_VERSION}:stage:stages:0",
        f"{LABEL_VERSION}:subgoal:subgoals:0",
        f"{LABEL_VERSION}:mistake:mistakes:0",
        f"{LABEL_VERSION}:recovery:mistakes:0:recovery",
        f"{LABEL_VERSION}:instruction_verification:instruction_verifications:0",
        f"{LABEL_VERSION}:outcome:outcome",
    ]
    mistake, recovery = records[2], records[3]
    assert recovery["parent_event_id"] == mistake["event_id"]
    assert "recovery" not in mistake
    assert "confidence" not in recovery
    assert "limitation" not in recovery
    assert "producer" not in recovery
    assert recovery["evidence"] == timeline["mistakes"][0]["recovery"]["evidence"]

    assert records[0]["name"] == "approach"
    assert records[0]["confidence"] == 0.9
    assert records[0]["producer"] == timeline["stages"][0]["producer"]
    assert records[1]["status"] == "achieved"
    assert records[2]["type"] == "slip"
    assert records[4]["verdict"] == "match"
    assert records[4]["declared_task_type"] == "pick_place"
    assert records[5]["status"] == "success"
    assert records[5]["progress"] == 1.0


def test_jsonl_export_starts_with_manifest_and_preserves_records() -> None:
    timeline = _timeline()
    artifact = _export(timeline, "jsonl")
    repeated = _export(timeline, "jsonl")

    assert artifact.media_type == "application/x-ndjson"
    assert artifact.filename == "label-timeline-ep-0-aaaaaaaaaaaa.jsonl"
    assert artifact.content == repeated.content
    assert artifact.content.endswith(b"\n")
    lines = artifact.content.decode("utf-8").splitlines()
    assert len(lines) == 7
    parsed = [json.loads(line) for line in lines]
    assert parsed[0]["record_type"] == "manifest"
    assert parsed[0]["format"] == "jsonl"
    assert parsed[0]["annotation_count"] == 6
    assert parsed[0]["execution_score"] == timeline["execution_score"]
    assert parsed[0]["linked_event_ids"] == ["evt-01"]
    assert "generated_at" not in parsed[0]
    assert all(record["record_type"] == "annotation" for record in parsed[1:])
    assert parsed[1]["event_id"] == f"{LABEL_VERSION}:stage:stages:0"
    assert parsed[4]["parent_event_id"] == parsed[3]["event_id"]
    assert parsed[4]["evidence"] == timeline["mistakes"][0]["recovery"]["evidence"]
    assert "confidence" not in parsed[4]
    assert "limitation" not in parsed[4]
    assert "producer" not in parsed[4]
    assert parsed[6]["progress"] == 1.0

    package = build_jsonl_export(
        timeline,
        reference=REFERENCE,
        producer_identity="deterministic-stage",
        producer_versions=PRODUCER_VERSIONS,
    )
    assert package == tuple(parsed)


def test_structured_exports_include_sidecar_companions_without_changing_v1_parts() -> None:
    timeline = _timeline()
    companion = {
        "schema_version": COMPANION_SCHEMA_VERSION,
        "notes": [
            {
                "source_path": "notes.md",
                "source_sha256": "0" * 64,
                "scope": "dataset",
                "episode_index": None,
                "format": "md",
                "text": "reviewer note",
                "frame": None,
                "start_seconds": None,
                "end_seconds": None,
                "camera": None,
                "extra_fields": {},
            }
        ],
        "issues": [
            {
                "source_path": "notes.json",
                "reason": "invalid JSON",
                "line": 1,
            }
        ],
    }
    base_json = _export(timeline, "json")
    with_json = _export(timeline, "json", companion)
    base_package = json.loads(base_json.content)
    package = json.loads(with_json.content)

    assert with_json.manifest == base_json.manifest
    assert package["manifest"] == base_package["manifest"]
    assert package["timeline"] == base_package["timeline"]
    serialized_timeline = json.dumps(
        package["timeline"],
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    serialized_base_timeline = json.dumps(
        base_package["timeline"],
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    assert serialized_timeline == serialized_base_timeline
    assert package["sidecar_notes"] == companion

    base_jsonl = _export(timeline, "jsonl")
    with_jsonl = _export(timeline, "jsonl", companion)
    base_lines = base_jsonl.content.splitlines()
    with_lines = with_jsonl.content.splitlines()
    assert with_lines[: len(base_lines)] == base_lines
    companion_records = [
        json.loads(line) for line in with_lines[len(base_lines) :]
    ]
    assert [record["record_type"] for record in companion_records] == [
        "sidecar_note",
        "sidecar_issue",
    ]
    assert companion_records[0]["schema_version"] == COMPANION_SCHEMA_VERSION
    assert companion_records[0]["text"] == "reviewer note"
    assert companion_records[1]["line"] == 1
    filtered = [
        record
        for record in (json.loads(line) for line in with_lines)
        if record["record_type"] in {"manifest", "annotation"}
    ]
    assert filtered == [json.loads(line) for line in base_lines]

    assert _export(timeline, "lerobot", companion).content == (
        _export(timeline, "lerobot").content
    )


def test_lerobot_csv_contains_manifest_columns_and_interval_fallback() -> None:
    timeline = _timeline()
    artifact = _export(timeline, "lerobot")
    repeated = _export(timeline, "lerobot")

    assert artifact.media_type == "text/csv; charset=utf-8"
    assert artifact.filename == "label-timeline-ep-0-aaaaaaaaaaaa.csv"
    assert artifact.content == repeated.content
    assert b"\r\n" not in artifact.content
    assert artifact.content.endswith(b"\n")
    reader = csv.DictReader(io.StringIO(artifact.content.decode("utf-8")))
    assert reader.fieldnames == list(CSV_COLUMNS)
    rows = list(reader)
    assert len(rows) == 6

    first = rows[0]
    assert first["format"] == "lerobot"
    assert first["export_schema_version"] == EXPORT_SCHEMA_VERSION
    assert first["timeline_schema_version"] == TIMELINE_SCHEMA_VERSION
    assert first["episode_id"] == "proj/ep-0"
    assert first["label_version"] == LABEL_VERSION
    assert first["timeline_reference"] == REFERENCE
    assert first["producer_identity"] == "deterministic-stage"
    assert json.loads(first["producer_versions_json"]) == PRODUCER_VERSIONS
    assert json.loads(first["canonical_inputs_json"]) == ["dataset://proj/ep-0/frames"]
    assert json.loads(first["linked_event_ids_json"]) == ["evt-01"]
    assert json.loads(first["execution_score_json"]) == timeline["execution_score"]
    assert json.loads(first["evidence_paths_json"]) == artifact.manifest["evidence_paths"]
    assert first["annotation_count"] == "6"
    assert first["event_kind"] == "stage"
    assert json.loads(first["annotation_fields_json"]) == {"name": "approach"}
    assert first["producer_model"] == UNAVAILABLE
    assert "producer_model=null" in first["field_limitations"]

    recovery = rows[3]
    assert recovery["event_kind"] == "recovery"
    assert recovery["parent_event_id"] == rows[2]["event_id"]
    assert recovery["confidence"] == UNAVAILABLE
    assert recovery["limitation"] == UNAVAILABLE
    assert recovery["producer_name"] == UNAVAILABLE
    assert "confidence=not-present-in-source" in recovery["field_limitations"]
    assert "limitation=not-present-in-source" in recovery["field_limitations"]
    assert "producer_name=not-present-in-source" in recovery["field_limitations"]
    assert json.loads(recovery["annotation_fields_json"]) == {}

    instruction = rows[4]
    assert instruction["interval_start_frame"] == "1"
    assert instruction["interval_end_frame"] == "2"
    assert instruction["interval_start_seconds"] == "0.1"
    assert instruction["interval_end_seconds"] == "0.2"
    assert json.loads(instruction["annotation_fields_json"]) == {
        "declared_language": "zh",
        "declared_task_type": "pick_place",
        "reason": "visible cup placement",
        "reference": "task-0",
        "verdict": "match",
    }
    outcome = rows[5]
    assert outcome["interval_start_frame"] == "0"
    assert outcome["interval_end_frame"] == "3"
    assert outcome["interval_start_seconds"] == "0.0"
    assert outcome["interval_end_seconds"] == "0.3"
    assert outcome["evidence_artifact_ref"] == UNAVAILABLE
    assert "evidence_artifact_ref=null" in outcome["field_limitations"]
    assert json.loads(outcome["annotation_fields_json"]) == {
        "progress": 1.0,
        "status": "success",
    }


def test_lerobot_csv_quotes_source_text_and_marks_missing_interval() -> None:
    timeline = _timeline()
    timeline["stages"][0]["limitation"] = 'quote " and comma, newline\nend'
    timeline["outcome"]["evidence"] = _evidence(
        frame=None,
        start_frame=None,
        end_frame=None,
        start_seconds=None,
        end_seconds=None,
        artifact_ref=None,
    )

    artifact = _export(timeline, "lerobot")
    rows = list(csv.DictReader(io.StringIO(artifact.content.decode("utf-8"))))
    assert rows[0]["limitation"] == 'quote " and comma, newline\nend'
    assert "limitation=" not in rows[0]["field_limitations"]
    outcome = rows[-1]
    assert outcome["interval_start_frame"] == UNAVAILABLE
    assert outcome["interval_end_seconds"] == UNAVAILABLE
    assert "interval_start_frame=null" in outcome["field_limitations"]

    no_interval = deepcopy(timeline)
    no_interval["outcome"]["evidence"] = _evidence(
        frame=None,
        start_frame=None,
        end_frame=None,
        start_seconds=None,
        end_seconds=None,
        artifact_ref=None,
    )
    csv_text = build_lerobot_csv(
        no_interval,
        reference=REFERENCE,
        producer_identity="deterministic-stage",
        producer_versions=PRODUCER_VERSIONS,
    )
    assert "unavailable" in csv_text


def test_exports_preserve_package_context_and_reject_unsupported_inputs() -> None:
    timeline = _timeline()
    artifact = _export(timeline, "json")
    assert artifact == _export(timeline, "json")
    assert export_filename(12, LABEL_VERSION, "json") == (
        "label-timeline-ep-12-aaaaaaaaaaaa.json"
    )
    with pytest.raises(ValueError, match="unsupported export format"):
        _export(timeline, "xml")
    with pytest.raises(ValueError, match="unsupported export format"):
        export_filename(0, LABEL_VERSION, "xml")
    with pytest.raises(ValueError, match="v1 timeline"):
        build_annotation_records({"view": "legacy"})
    with pytest.raises(TypeError, match="outcome object"):
        build_annotation_records({**_timeline(), "outcome": None})

    package = build_json_export(
        timeline,
        reference=REFERENCE,
        producer_identity="deterministic-stage",
        producer_versions=PRODUCER_VERSIONS,
    )
    assert package["timeline"] == timeline
    assert package["manifest"]["annotation_count"] == 6
    with pytest.raises(ValueError, match="sidecar_notes payload"):
        _export(timeline, "json", {"notes": []})


def test_export_manifest_records_field_dictionary_version_and_declarations() -> None:
    timeline = _timeline()
    timeline["field_dictionary"] = {
        "dictionary_id": "rds-canonical-fields",
        "dictionary_version": "1.0.0",
        "dictionary_digest": "a" * 64,
        "status": "resolved",
        "limitation": "",
        "declarations": [
            {
                "path": "observation.state",
                "unit": "rad",
                "axis": "z",
                "sampling_rate_hz": 10.0,
                "action_target": False,
            },
            {
                "path": "action",
                "unit": "rad",
                "axis": "z",
                "sampling_rate_hz": 10.0,
                "action_target": True,
            },
        ],
    }
    artifact = _export(timeline, "json")
    package = json.loads(artifact.content)
    assert package["manifest"]["field_dictionary"] == timeline["field_dictionary"]
    assert artifact.manifest["field_dictionary"] == timeline["field_dictionary"]

    jsonl_records = [
        json.loads(line)
        for line in _export(timeline, "jsonl").content.decode("utf-8").splitlines()
    ]
    assert jsonl_records[0]["field_dictionary"] == timeline["field_dictionary"]

    rows = list(
        csv.DictReader(
            io.StringIO(_export(timeline, "lerobot").content.decode("utf-8"))
        )
    )
    assert json.loads(rows[0]["field_dictionary_json"]) == timeline["field_dictionary"]
    assert "field_dictionary_json=null" not in rows[0]["field_limitations"]
