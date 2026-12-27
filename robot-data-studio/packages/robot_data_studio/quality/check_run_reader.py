"""Read and validate immutable deterministic check-run artifacts."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from robot_data_studio.audit import events

from .filter_models import FilterCheckReport

_EPISODE_ID = re.compile(r"(?:ep-)?(0|[1-9][0-9]*)\Z")
_CANONICAL_EPISODE_ID = re.compile(r"([^/]+)/ep-(0|[1-9][0-9]*)\Z")


@dataclass(frozen=True)
class CheckRunArtifact:
    """Validated check report with episode events indexed within one project."""

    report: FilterCheckReport
    events_by_episode: dict[int, tuple[dict[str, object], ...]]
    dataset_events: tuple[dict[str, object], ...]


@dataclass(frozen=True)
class CheckRunReadResult:
    status: Literal["available", "unavailable"]
    artifact: CheckRunArtifact | None = None
    reason: str | None = None


def _episode_index(episode_id: object, project_id: str) -> int | None:
    if not isinstance(episode_id, str):
        raise ValueError("episode-scoped event is missing episode_id")
    canonical = _CANONICAL_EPISODE_ID.fullmatch(episode_id)
    if canonical is not None:
        if canonical.group(1) != project_id:
            raise ValueError("event episode_id belongs to another project")
        return int(canonical.group(2))
    historical = _EPISODE_ID.fullmatch(episode_id)
    if historical is None:
        raise ValueError("event episode_id is not a supported episode identifier")
    return int(historical.group(1))


def _event_episode_index(document: dict[str, object], event: events.AuditEvent, project_id: str) -> int | None:
    if event.dataset_id != project_id or event.detail_target.project_id != project_id:
        raise ValueError("event belongs to another project")
    if event.scope == "dataset":
        if "episode_index" in document:
            raise ValueError("dataset-scoped event cannot carry episode_index")
        return None

    stored_index = document.get("episode_index")
    if stored_index is not None and (
        isinstance(stored_index, bool) or not isinstance(stored_index, int) or stored_index < 0
    ):
        raise ValueError("event episode_index must be a non-negative integer")
    id_index = _episode_index(event.episode_id, project_id)
    if stored_index is not None and stored_index != id_index:
        raise ValueError("event episode_index conflicts with episode_id")
    return stored_index if stored_index is not None else id_index


def read_check_run_document(payload: object, *, project_id: str) -> CheckRunReadResult:
    """Validate a stored checks.json document without changing its contents."""
    try:
        report = FilterCheckReport.model_validate(payload)
        event_documents: dict[str, dict[str, object]] = {}
        events_by_episode: dict[int, list[dict[str, object]]] = {}
        dataset_events: list[dict[str, object]] = []

        for raw_document in report.events:
            document = dict(raw_document)
            parsed = events.parse_event_document(document)
            if not isinstance(parsed, events.AuditEvent):
                raise ValueError("check-run events must use audit event schema v1")
            if parsed.event_id in event_documents:
                raise ValueError(f"duplicate event_id: {parsed.event_id}")
            event_documents[parsed.event_id] = document
            index = _event_episode_index(document, parsed, project_id)
            if index is None:
                dataset_events.append(document)
            else:
                events_by_episode.setdefault(index, []).append(document)

        referenced_ids = {
            event_id for check in report.checks for event_id in check.event_ids
        }
        missing_ids = referenced_ids - event_documents.keys()
        if missing_ids:
            raise ValueError("check result references missing events: " + ", ".join(sorted(missing_ids)))
    except (ValidationError, ValueError, TypeError) as error:
        return CheckRunReadResult(status="unavailable", reason=str(error))

    return CheckRunReadResult(
        status="available",
        artifact=CheckRunArtifact(
            report=report,
            events_by_episode={index: tuple(items) for index, items in events_by_episode.items()},
            dataset_events=tuple(dataset_events),
        ),
    )


def load_check_run_artifact(path: Path, *, project_id: str) -> CheckRunReadResult:
    """Load one checks.json file, reporting missing and unreadable files explicitly."""
    if not path.is_file():
        return CheckRunReadResult(status="unavailable", reason="checks.json is missing")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        return CheckRunReadResult(status="unavailable", reason=f"checks.json is unreadable: {error}")
    return read_check_run_document(payload, project_id=project_id)
