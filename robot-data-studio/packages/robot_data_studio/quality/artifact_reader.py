"""Read stored project artifacts as normalized v1 audit findings.

The module deliberately depends only on the standard library, the isolated
audit domain, and the local adapter.  It never imports pydantic or any producer
package, so historical artifacts stay readable in minimal environments.

Source finding dictionaries are copied verbatim into ``ConvertedFinding.original``.
Stored v1 event documents are routed through ``events.parse_event_document`` and
are not rewritten; legacy findings are passed to ``audit_adapter.finding_to_event``
so unknown codes and records lacking mandatory v1 evidence remain legacy views.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from robot_data_studio.audit import events, taxonomy

from .audit_adapter import (
    STAGE_LOCATION_RULES,
    ConvertedFinding,
    EventContext,
    finding_to_event,
)

_READER_VERSION = "1.0"
_CLEANING_STAGE = "cleaning_state"
_FILTER_SUMMARY_STAGE = "filter_summary"

__all__ = [
    "ConvertedFinding",
    "load_filter_summary_artifact",
    "read_cleaning_state",
    "read_filter_summary",
]


def _record(value: object) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    return {}


def _text(value: object) -> str | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, (int, float)):
        return str(value)
    return None


def _is_stored_event(value: Mapping[str, Any]) -> bool:
    """True for a stored v1 event document or a stored legacy view."""
    return (
        value.get("view") == "legacy"
        or value.get("schema_version") == events.SCHEMA_VERSION
        or ("event_id" in value and "detail_target" in value)
    )


def _stage_id(finding: Mapping[str, Any], default: str) -> str:
    explicit = _text(finding.get("stage_id")) or _text(finding.get("stage"))
    if explicit is not None:
        return explicit
    code = _text(finding.get("code")) or _text(finding.get("type"))
    if code is not None:
        canonical = taxonomy.classify_code(code).canonical_code or code
        if canonical in STAGE_LOCATION_RULES:
            return canonical
    return default


def _episode_id(finding: Mapping[str, Any], parent: Mapping[str, Any]) -> str | None:
    return (
        _text(finding.get("episode_id"))
        or _text(parent.get("episode_id"))
        or _text(parent.get("episode_index"))
    )


def _episode_index(finding: Mapping[str, Any], parent: Mapping[str, Any]) -> int | str | None:
    value = finding.get("episode_index", parent.get("episode_index"))
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, str)):
        return value
    return None


def _reader_producer(name: str, version: str | None) -> events.EventProducer:
    """Identify the normalization step when evidence is stored but provenance is not."""
    return events.EventProducer(
        kind="deterministic",
        name=name,
        version=version or _READER_VERSION,
    )


def _stored_legacy_view(original: dict[str, Any]) -> events.LegacyView:
    code = _text(original.get("code")) or _text(original.get("type"))
    status = (
        taxonomy.classify_code(code).taxonomy_status
        if code is not None
        else taxonomy.TaxonomyStatus.LEGACY_UNCLASSIFIED
    )
    if status is taxonomy.TaxonomyStatus.STATUS_ONLY:
        return events.validate_legacy_view(
            {
                "view": "legacy",
                "original": original,
                "taxonomy_status": status.value,
                "missing_fields": [],
            }
        )
    return events.validate_legacy_view(
        {
            "view": "legacy",
            "original": original,
            "taxonomy_status": status.value,
            "missing_fields": ["event"],
        }
    )


def _convert_finding(
    finding: Mapping[str, Any],
    *,
    context: EventContext,
    producer_name: str,
    producer_version: str | None,
) -> ConvertedFinding:
    original = dict(finding)
    if _is_stored_event(original):
        try:
            parsed = events.parse_event_document(original)
        except ValueError:
            parsed = _stored_legacy_view(original)
        return ConvertedFinding(event=parsed, original=original)

    evidence = original.get("evidence", ())
    producer = original.get("producer")
    if producer is None and evidence:
        producer = _reader_producer(producer_name, producer_version)

    converted = finding_to_event(
        original,
        context,
        evidence=evidence if evidence is not None else (),
        producer=producer,
        confidence=original.get("confidence"),
        limitation=original.get("limitation"),
        start_seconds=original.get("start_seconds"),
        end_seconds=original.get("end_seconds"),
        created_at=original.get("created_at"),
    )
    return ConvertedFinding(event=converted.event, original=original, notes=converted.notes)


def read_cleaning_state(
    payload: object,
    *,
    project_id: str,
    run_id: str,
    dataset_id: str,
    scorer_version: str | None = None,
) -> list[ConvertedFinding]:
    """Return normalized findings from a stored cleaning-state document."""
    if not isinstance(payload, Mapping):
        return []
    if _is_stored_event(payload):
        context = EventContext(
            project_id=project_id,
            run_id=run_id,
            dataset_id=dataset_id,
            stage_id=_stage_id(payload, _CLEANING_STAGE),
            episode_id=_text(payload.get("episode_id")),
            episode_index=_episode_index(payload, {}),
        )
        return [
            _convert_finding(
                payload,
                context=context,
                producer_name="cleaning-state-reader",
                producer_version=scorer_version,
            )
        ]

    converted: list[ConvertedFinding] = []
    for result in payload.get("results") or ():
        result_record = _record(result)
        for finding in result_record.get("findings") or ():
            finding_record = _record(finding)
            if not finding_record:
                continue
            context = EventContext(
                project_id=project_id,
                run_id=run_id,
                dataset_id=dataset_id,
                stage_id=_stage_id(finding_record, _CLEANING_STAGE),
                episode_id=_episode_id(finding_record, result_record),
                episode_index=_episode_index(finding_record, result_record),
            )
            converted.append(
                _convert_finding(
                    finding_record,
                    context=context,
                    producer_name="cleaning-state-reader",
                    producer_version=scorer_version,
                )
            )
    return converted


def read_filter_summary(
    payload: object,
    *,
    project_id: str,
    run_id: str,
    dataset_id: str,
) -> list[ConvertedFinding]:
    """Return normalized critical findings from a stored filter-summary document."""
    if not isinstance(payload, Mapping):
        return []
    if _is_stored_event(payload):
        context = EventContext(
            project_id=project_id,
            run_id=run_id,
            dataset_id=dataset_id,
            stage_id=_stage_id(payload, _FILTER_SUMMARY_STAGE),
            episode_id=_text(payload.get("episode_id")),
            episode_index=_episode_index(payload, {}),
        )
        return [
            _convert_finding(
                payload,
                context=context,
                producer_name="filter-summary-reader",
                producer_version=None,
            )
        ]

    converted: list[ConvertedFinding] = []
    for episode in payload.get("episodes") or ():
        episode_record = _record(episode)
        for finding in episode_record.get("critical_findings") or ():
            finding_record = _record(finding)
            if not finding_record:
                continue
            context = EventContext(
                project_id=project_id,
                run_id=run_id,
                dataset_id=dataset_id,
                stage_id=_stage_id(finding_record, _FILTER_SUMMARY_STAGE),
                episode_id=_episode_id(finding_record, episode_record),
                episode_index=_episode_index(finding_record, episode_record),
            )
            converted.append(
                _convert_finding(
                    finding_record,
                    context=context,
                    producer_name="filter-summary-reader",
                    producer_version=None,
                )
            )
    return converted


def load_filter_summary_artifact(
    path: str | Path,
    *,
    project_id: str,
    run_id: str,
    dataset_id: str,
) -> list[ConvertedFinding] | None:
    """Read a filter-summary artifact, returning None when it does not exist."""
    artifact = Path(path)
    if not artifact.is_file():
        return None
    try:
        payload = json.loads(artifact.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    return read_filter_summary(
        payload,
        project_id=project_id,
        run_id=run_id,
        dataset_id=dataset_id,
    )
