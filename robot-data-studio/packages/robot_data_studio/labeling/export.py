"""Deterministic, stdlib-only serializers for LabelTimeline exports.

The service boundary validates the timeline and resolves artifact context before
calling these builders. Builders never perform IO or mutate their input.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from robot_data_studio.sidecar_notes import COMPANION_SCHEMA_VERSION

from .evidence import collect_evidence_paths

EXPORT_SCHEMA_VERSION = "label-timeline-export/v1"
TIMELINE_SCHEMA_VERSION = "label-timeline/v1"
SUPPORTED_EXPORT_FORMATS = ("json", "jsonl", "lerobot")
EXPORT_MEDIA_TYPES = {
    "json": "application/json",
    "jsonl": "application/x-ndjson",
    "lerobot": "text/csv; charset=utf-8",
}
_EXPORT_SUFFIXES = {"json": "json", "jsonl": "jsonl", "lerobot": "csv"}
UNAVAILABLE = "unavailable"

_INTERVAL_KEYS = ("start_frame", "end_frame", "start_seconds", "end_seconds")
_KIND_FIELDS = {
    "stage": ("name",),
    "subgoal": ("name", "status"),
    "mistake": ("type",),
    "recovery": (),
    "instruction_verification": (
        "reference",
        "verdict",
        "reason",
        "declared_language",
        "declared_task_type",
    ),
    "outcome": ("status", "progress"),
}
_CSV_MANIFEST_COLUMNS = (
    "format",
    "export_schema_version",
    "timeline_schema_version",
    "episode_id",
    "label_version",
    "timeline_reference",
    "producer_identity",
    "producer_versions_json",
    "canonical_inputs_json",
    "linked_event_ids_json",
    "execution_score_json",
    "field_dictionary_json",
    "evidence_paths_json",
    "annotation_count",
)
_CSV_EVENT_COLUMNS = (
    "event_id",
    "event_kind",
    "parent_event_id",
    "interval_start_frame",
    "interval_end_frame",
    "interval_start_seconds",
    "interval_end_seconds",
    "evidence_frame",
    "evidence_start_frame",
    "evidence_end_frame",
    "evidence_start_seconds",
    "evidence_end_seconds",
    "evidence_artifact_ref",
    "evidence_resolved",
    "evidence_unresolved_references_json",
    "confidence",
    "limitation",
    "producer_name",
    "producer_kind",
    "producer_inputs_json",
    "producer_output",
    "producer_confidence_semantics",
    "producer_source",
    "producer_model",
    "producer_model_version",
    "producer_prompt_version",
    "producer_taxonomy_version",
    "annotation_fields_json",
    "field_limitations",
)
CSV_COLUMNS = _CSV_MANIFEST_COLUMNS + _CSV_EVENT_COLUMNS
_EVIDENCE_COLUMNS = (
    ("evidence_frame", "frame"),
    ("evidence_start_frame", "start_frame"),
    ("evidence_end_frame", "end_frame"),
    ("evidence_start_seconds", "start_seconds"),
    ("evidence_end_seconds", "end_seconds"),
    ("evidence_artifact_ref", "artifact_ref"),
)
_PRODUCER_COLUMNS = (
    ("producer_name", "name"),
    ("producer_kind", "kind"),
    ("producer_output", "output"),
    ("producer_confidence_semantics", "confidence_semantics"),
)
_MISSING = object()


@dataclass(frozen=True)
class ExportArtifact:
    format: str
    media_type: str
    filename: str
    manifest: dict[str, Any]
    content: bytes


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )


def _canonical_bytes(value: Any) -> bytes:
    return (_canonical_json(value) + "\n").encode("utf-8")


def _sidecar_companion(payload: Mapping[str, Any] | None) -> dict[str, Any]:
    if payload is None:
        return {
            "schema_version": COMPANION_SCHEMA_VERSION,
            "notes": [],
            "issues": [],
        }
    schema_version = payload.get("schema_version")
    notes = payload.get("notes")
    issues = payload.get("issues")
    if (
        not isinstance(schema_version, str)
        or not schema_version
        or not isinstance(notes, list)
        or not isinstance(issues, list)
    ):
        raise ValueError(
            "sidecar_notes payload must contain schema_version, notes and issues"
        )
    return deepcopy(
        {"schema_version": schema_version, "notes": notes, "issues": issues}
    )


def _sidecar_record(
    record_type: str,
    schema_version: str,
    value: Any,
) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise TypeError("sidecar_notes entries must be objects")
    record = deepcopy(dict(value))
    record["record_type"] = record_type
    record["schema_version"] = schema_version
    return record


def _event_id(label_version: Any, kind: str, source_index_path: str) -> str:
    return f"{label_version}:{kind}:{source_index_path}"


def _annotation_record(
    timeline: Mapping[str, Any],
    *,
    kind: str,
    source_index_path: str,
    item: Mapping[str, Any],
    parent_event_id: str | None = None,
) -> dict[str, Any]:
    label_version = timeline.get("label_version")
    record: dict[str, Any] = {
        "record_type": "annotation",
        "event_id": _event_id(label_version, kind, source_index_path),
        "kind": kind,
        "episode_id": timeline.get("episode_id"),
        "label_version": label_version,
        "evidence": deepcopy(item.get("evidence")),
    }
    if parent_event_id is not None:
        record["parent_event_id"] = parent_event_id
    for key in ("confidence", "limitation", "producer"):
        if key in item:
            record[key] = deepcopy(item[key])
    for key in _INTERVAL_KEYS:
        if key in item:
            record[key] = item[key]
    for key in _KIND_FIELDS[kind]:
        if key in item:
            record[key] = deepcopy(item[key])
    return record


def build_annotation_records(timeline: Mapping[str, Any]) -> tuple[dict[str, Any], ...]:
    """Build deterministic annotation event records from a validated timeline."""
    if not isinstance(timeline, Mapping) or timeline.get("view") != "v1":
        raise ValueError("label timeline export requires a v1 timeline document")

    records: list[dict[str, Any]] = []
    for index, item in enumerate(timeline.get("stages") or []):
        records.append(
            _annotation_record(
                timeline,
                kind="stage",
                source_index_path=f"stages:{index}",
                item=item,
            )
        )
    for index, item in enumerate(timeline.get("subgoals") or []):
        records.append(
            _annotation_record(
                timeline,
                kind="subgoal",
                source_index_path=f"subgoals:{index}",
                item=item,
            )
        )
    for index, item in enumerate(timeline.get("mistakes") or []):
        mistake_path = f"mistakes:{index}"
        mistake_id = _event_id(timeline.get("label_version"), "mistake", mistake_path)
        records.append(
            _annotation_record(
                timeline,
                kind="mistake",
                source_index_path=mistake_path,
                item=item,
            )
        )
        recovery = item.get("recovery") if isinstance(item, Mapping) else None
        if isinstance(recovery, Mapping):
            records.append(
                _annotation_record(
                    timeline,
                    kind="recovery",
                    source_index_path=f"{mistake_path}:recovery",
                    item=recovery,
                    parent_event_id=mistake_id,
                )
            )
    for index, item in enumerate(timeline.get("instruction_verifications") or []):
        records.append(
            _annotation_record(
                timeline,
                kind="instruction_verification",
                source_index_path=f"instruction_verifications:{index}",
                item=item,
            )
        )
    outcome = timeline.get("outcome")
    if not isinstance(outcome, Mapping):
        raise TypeError("label timeline export requires an outcome object")
    records.append(
        _annotation_record(
            timeline,
            kind="outcome",
            source_index_path="outcome",
            item=outcome,
        )
    )
    return tuple(records)


class UnresolvedEvidenceError(ValueError):
    """An optional dense-field evidence reference cannot be resolved for export."""


def _require_resolved_evidence(item: Any, path: str) -> None:
    if not isinstance(item, Mapping):
        raise UnresolvedEvidenceError(f"timeline.{path} must be an object")
    evidence = item.get("evidence")
    if evidence is None:
        return
    if not isinstance(evidence, Mapping):
        raise UnresolvedEvidenceError(f"timeline.{path}.evidence must be an object")
    if evidence.get("resolved") is not True:
        reasons = [
            str(reason)
            for reason in (evidence.get("unresolved_references") or [])
            if str(reason).strip()
        ]
        detail = f": {'; '.join(reasons)}" if reasons else ""
        raise UnresolvedEvidenceError(
            f"timeline.{path}.evidence is unresolved; export is blocked{detail}"
        )


def require_resolved_dense_evidence(timeline: Mapping[str, Any]) -> None:
    """Block export when any optional dense-field evidence is unresolved."""
    if not isinstance(timeline, Mapping):
        return
    for field in ("object_states", "target_frames", "multimodal_evidence"):
        raw = timeline.get(field)
        if raw is None:
            continue
        if not isinstance(raw, list):
            raise UnresolvedEvidenceError(f"timeline.{field} must be an array")
        for index, item in enumerate(raw):
            path = f"{field}[{index}]"
            if field != "object_states":
                _require_resolved_evidence(item, path)
                continue
            if not isinstance(item, Mapping):
                raise UnresolvedEvidenceError(f"timeline.{path} must be an object")
            transitions = item.get("transitions")
            if transitions is None:
                continue
            if not isinstance(transitions, list):
                raise UnresolvedEvidenceError(f"timeline.{path}.transitions must be an array")
            for transition_index, transition in enumerate(transitions):
                _require_resolved_evidence(
                    transition, f"{path}.transitions[{transition_index}]"
                )


def require_resolved_multimodal_evidence(timeline: Mapping[str, Any]) -> None:
    """Backward-compatible name for the dense evidence export gate."""
    require_resolved_dense_evidence(timeline)


def build_manifest(
    timeline: Mapping[str, Any],
    *,
    reference: str,
    producer_identity: str,
    producer_versions: Mapping[str, Any],
    format: str,
) -> dict[str, Any]:
    """Build the export manifest for a validated timeline package."""
    require_resolved_dense_evidence(timeline)
    annotations = build_annotation_records(timeline)
    field_dictionary = timeline.get("field_dictionary")
    return {
        "export_schema_version": EXPORT_SCHEMA_VERSION,
        "timeline_schema_version": TIMELINE_SCHEMA_VERSION,
        "format": format,
        "episode_id": timeline.get("episode_id"),
        "label_version": timeline.get("label_version"),
        "reference": reference,
        "producer_identity": producer_identity,
        "producer_versions": deepcopy(dict(producer_versions)),
        "canonical_inputs": deepcopy(list(timeline.get("canonical_inputs") or [])),
        "linked_event_ids": deepcopy(list(timeline.get("linked_event_ids") or [])),
        "execution_score": deepcopy(dict(timeline.get("execution_score") or {})),
        "field_dictionary": (
            deepcopy(dict(field_dictionary))
            if isinstance(field_dictionary, Mapping)
            else None
        ),
        "evidence_paths": list(collect_evidence_paths(timeline)),
        "annotation_count": len(annotations),
    }


def build_json_export(
    timeline: Mapping[str, Any],
    *,
    reference: str,
    producer_identity: str,
    producer_versions: Mapping[str, Any],
    sidecar_notes: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    manifest = build_manifest(
        timeline,
        reference=reference,
        producer_identity=producer_identity,
        producer_versions=producer_versions,
        format="json",
    )
    return {
        "manifest": manifest,
        "timeline": deepcopy(dict(timeline)),
        "sidecar_notes": _sidecar_companion(sidecar_notes),
    }


def build_jsonl_export(
    timeline: Mapping[str, Any],
    *,
    reference: str,
    producer_identity: str,
    producer_versions: Mapping[str, Any],
    sidecar_notes: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], ...]:
    manifest = build_manifest(
        timeline,
        reference=reference,
        producer_identity=producer_identity,
        producer_versions=producer_versions,
        format="jsonl",
    )
    manifest_record = {"record_type": "manifest", **manifest}
    companion = _sidecar_companion(sidecar_notes)
    companion_records = tuple(
        _sidecar_record("sidecar_note", companion["schema_version"], note)
        for note in companion["notes"]
    ) + tuple(
        _sidecar_record("sidecar_issue", companion["schema_version"], issue)
        for issue in companion["issues"]
    )
    return (
        manifest_record,
        *build_annotation_records(timeline),
        *companion_records,
    )


def _csv_value(
    value: Any,
    column: str,
    limitations: list[str],
    *,
    missing_reason: str = "not-present-in-source",
) -> str:
    if value is _MISSING:
        limitations.append(f"{column}={missing_reason}")
        return UNAVAILABLE
    if value is None:
        limitations.append(f"{column}=null")
        return UNAVAILABLE
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        return _canonical_json(value)
    return str(value)


def _csv_interval_value(record: Mapping[str, Any], key: str) -> Any:
    if key in record:
        return record[key]
    evidence = record.get("evidence")
    if isinstance(evidence, Mapping) and key in evidence:
        return evidence[key]
    return _MISSING


def _csv_row_from_record(
    manifest: Mapping[str, Any],
    record: Mapping[str, Any],
) -> dict[str, str]:
    limitations: list[str] = []
    row: dict[str, str] = {
        "format": str(manifest["format"]),
        "export_schema_version": str(manifest["export_schema_version"]),
        "timeline_schema_version": str(manifest["timeline_schema_version"]),
        "episode_id": str(manifest["episode_id"]),
        "label_version": str(manifest["label_version"]),
        "timeline_reference": str(manifest["reference"]),
        "producer_identity": str(manifest["producer_identity"]),
        "producer_versions_json": _canonical_json(manifest["producer_versions"]),
        "canonical_inputs_json": _canonical_json(manifest["canonical_inputs"]),
        "linked_event_ids_json": _canonical_json(manifest["linked_event_ids"]),
        "execution_score_json": _canonical_json(manifest["execution_score"]),
        "field_dictionary_json": _csv_value(
            manifest.get("field_dictionary"),
            "field_dictionary_json",
            limitations,
        ),
        "evidence_paths_json": _canonical_json(manifest["evidence_paths"]),
        "annotation_count": str(manifest["annotation_count"]),
        "event_id": str(record["event_id"]),
        "event_kind": str(record["kind"]),
        "parent_event_id": _csv_value(
            record.get("parent_event_id", _MISSING), "parent_event_id", limitations,
            missing_reason="not-applicable",
        ),
    }
    for column in (
        "interval_start_frame",
        "interval_end_frame",
        "interval_start_seconds",
        "interval_end_seconds",
    ):
        key = column.removeprefix("interval_")
        value = _csv_interval_value(record, key)
        row[column] = _csv_value(
            value,
            column,
            limitations,
            missing_reason="not-present-in-source-or-evidence",
        )

    evidence = record.get("evidence")
    evidence_map = evidence if isinstance(evidence, Mapping) else None
    for column, key in _EVIDENCE_COLUMNS:
        value = evidence_map.get(key, _MISSING) if evidence_map is not None else _MISSING
        row[column] = _csv_value(
            value,
            column,
            limitations,
            missing_reason="not-present-in-evidence",
        )
    if evidence_map is None:
        row["evidence_resolved"] = _csv_value(
            _MISSING, "evidence_resolved", limitations, missing_reason="not-present-in-evidence"
        )
        row["evidence_unresolved_references_json"] = _csv_value(
            _MISSING,
            "evidence_unresolved_references_json",
            limitations,
            missing_reason="not-present-in-evidence",
        )
    else:
        row["evidence_resolved"] = _csv_value(
            evidence_map.get("resolved", _MISSING),
            "evidence_resolved",
            limitations,
            missing_reason="not-present-in-evidence",
        )
        row["evidence_unresolved_references_json"] = _csv_value(
            evidence_map.get("unresolved_references", _MISSING),
            "evidence_unresolved_references_json",
            limitations,
            missing_reason="not-present-in-evidence",
        )

    for column in ("confidence", "limitation"):
        row[column] = _csv_value(
            record.get(column, _MISSING),
            column,
            limitations,
            missing_reason="not-present-in-source",
        )

    producer = record.get("producer")
    producer_map = producer if isinstance(producer, Mapping) else None
    for column, key in _PRODUCER_COLUMNS:
        value = producer_map.get(key, _MISSING) if producer_map is not None else _MISSING
        row[column] = _csv_value(
            value,
            column,
            limitations,
            missing_reason="not-present-in-source",
        )
    row["producer_inputs_json"] = _csv_value(
        producer_map.get("inputs", _MISSING) if producer_map is not None else _MISSING,
        "producer_inputs_json",
        limitations,
        missing_reason="not-present-in-source",
    )
    provenance = (
        producer_map.get("provenance")
        if producer_map is not None and isinstance(producer_map.get("provenance"), Mapping)
        else None
    )
    for column, key in (
        ("producer_source", "source"),
        ("producer_model", "model"),
        ("producer_model_version", "model_version"),
        ("producer_prompt_version", "prompt_version"),
        ("producer_taxonomy_version", "taxonomy_version"),
    ):
        value = provenance.get(key, _MISSING) if provenance is not None else _MISSING
        row[column] = _csv_value(
            value,
            column,
            limitations,
            missing_reason="not-present-in-source",
        )

    annotation_fields = {
        key: deepcopy(record[key]) for key in _KIND_FIELDS[str(record["kind"])] if key in record
    }
    row["annotation_fields_json"] = _canonical_json(annotation_fields)
    row["field_limitations"] = "; ".join(limitations)
    return row


def build_lerobot_csv(
    timeline: Mapping[str, Any],
    *,
    reference: str,
    producer_identity: str,
    producer_versions: Mapping[str, Any],
) -> str:
    manifest = build_manifest(
        timeline,
        reference=reference,
        producer_identity=producer_identity,
        producer_versions=producer_versions,
        format="lerobot",
    )
    records = build_annotation_records(timeline)
    output = io.StringIO(newline="")
    writer = csv.DictWriter(
        output,
        fieldnames=list(CSV_COLUMNS),
        lineterminator="\n",
        quoting=csv.QUOTE_MINIMAL,
    )
    writer.writeheader()
    for record in records:
        writer.writerow(_csv_row_from_record(manifest, record))
    return output.getvalue()


def export_filename(episode_index: int, label_version: str, format: str) -> str:
    if format not in _EXPORT_SUFFIXES:
        raise ValueError(f"unsupported export format: {format}")
    version_prefix = str(label_version)[:12]
    return f"label-timeline-ep-{int(episode_index)}-{version_prefix}.{_EXPORT_SUFFIXES[format]}"


def export_timeline(
    timeline: Mapping[str, Any],
    *,
    reference: str,
    producer_identity: str,
    producer_versions: Mapping[str, Any],
    format: str = "json",
    episode_index: int,
    sidecar_notes: Mapping[str, Any] | None = None,
) -> ExportArtifact:
    """Build one export artifact; callers must validate the timeline first."""
    if format not in SUPPORTED_EXPORT_FORMATS:
        raise ValueError(f"unsupported export format: {format}")
    manifest = build_manifest(
        timeline,
        reference=reference,
        producer_identity=producer_identity,
        producer_versions=producer_versions,
        format=format,
    )
    if format == "json":
        package = build_json_export(
            timeline,
            reference=reference,
            producer_identity=producer_identity,
            producer_versions=producer_versions,
            sidecar_notes=sidecar_notes,
        )
        content = _canonical_bytes(package)
    elif format == "jsonl":
        records = build_jsonl_export(
            timeline,
            reference=reference,
            producer_identity=producer_identity,
            producer_versions=producer_versions,
            sidecar_notes=sidecar_notes,
        )
        content = b"".join(_canonical_bytes(record) for record in records)
    else:
        content = build_lerobot_csv(
            timeline,
            reference=reference,
            producer_identity=producer_identity,
            producer_versions=producer_versions,
        ).encode("utf-8")
    return ExportArtifact(
        format=format,
        media_type=EXPORT_MEDIA_TYPES[format],
        filename=export_filename(
            episode_index, str(timeline.get("label_version", "")), format
        ),
        manifest=manifest,
        content=content,
    )
