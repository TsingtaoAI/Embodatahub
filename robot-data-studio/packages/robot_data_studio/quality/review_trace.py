from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from robot_data_studio.audit import events

from .artifact_reader import ConvertedFinding
from .models import (
    ReviewBasisEvent,
    ReviewProducerSnapshot,
    ReviewVlmSnapshot,
    VlmSettings,
)


@dataclass(frozen=True)
class ReviewTraceParts:
    """Server-authoritative trace fields attached to one accepted decision."""

    basis_event_ids: tuple[str, ...]
    basis_events: tuple[ReviewBasisEvent, ...]
    producer_snapshots: tuple[ReviewProducerSnapshot, ...]
    vlm_snapshot: ReviewVlmSnapshot | None


def _episode_identifiers(project_id: str, episode_index: int) -> set[str]:
    return {
        str(episode_index),
        f"ep-{episode_index}",
        f"{project_id}/ep-{episode_index}",
    }


def finding_matches_episode(
    finding: ConvertedFinding,
    project_id: str,
    episode_index: int,
) -> bool:
    """Match a normalized finding to the selected episode or dataset scope."""
    event = finding.event
    identifiers = _episode_identifiers(project_id, episode_index)
    original = finding.original if isinstance(finding.original, Mapping) else {}
    if isinstance(event, events.AuditEvent):
        if event.dataset_id != project_id:
            return False
        if event.scope == "dataset":
            return True
        if event.scope != "episode":
            return False
        if event.episode_id is not None and str(event.episode_id) in identifiers:
            return True
        original_episode = original.get("episode_id")
        if isinstance(original_episode, str) and original_episode.strip() in identifiers:
            return True
        original_index = original.get("episode_index")
        if original_index is not None and not isinstance(original_index, bool):
            return str(original_index) == str(episode_index)
        return False
    if isinstance(event, events.LegacyView):
        source = original if original else event.original
        if not isinstance(source, Mapping):
            return False
        original_episode = source.get("episode_id")
        if isinstance(original_episode, str) and original_episode.strip() in identifiers:
            return True
        original_index = source.get("episode_index")
        if original_index is not None and not isinstance(original_index, bool):
            return str(original_index) == str(episode_index)
        return False
    return False


def build_basis_event_index(
    project_id: str,
    episode_index: int,
    findings: Iterable[ConvertedFinding],
) -> dict[str, events.AuditEvent]:
    """Build the authoritative citable v1 event index for one episode."""
    index: dict[str, events.AuditEvent] = {}
    for finding in findings:
        if not finding_matches_episode(finding, project_id, episode_index):
            continue
        event = finding.event
        if not isinstance(event, events.AuditEvent):
            continue
        existing = index.get(event.event_id)
        if existing is not None:
            if existing != event:
                raise ValueError(
                    f"conflicting duplicate audit event id {event.event_id!r} "
                    f"for episode {episode_index}"
                )
            continue
        index[event.event_id] = event
    return index


def _producer_snapshot(
    producer: events.EventProducer,
    *,
    source: str = "audit_event",
) -> ReviewProducerSnapshot:
    return ReviewProducerSnapshot(
        source=source,  # type: ignore[arg-type]
        kind=producer.kind,
        name=producer.name,
        version=producer.version,
        model_name=producer.model_name,
        model_version=producer.model_version,
        prompt_version=producer.prompt_version,
    )


def _basis_event_snapshot(event: events.AuditEvent) -> ReviewBasisEvent:
    return ReviewBasisEvent(
        event_id=event.event_id,
        code=event.code,
        severity=event.severity,
        summary=event.summary,
        start_seconds=event.start_seconds,
        end_seconds=event.end_seconds,
        producer=_producer_snapshot(event.producer),
    )


def _optional_text(value: object) -> str | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str):
        return value if value.strip() else None
    return None


def _timeline_producer_snapshot(
    value: Mapping[str, Any] | ReviewProducerSnapshot | None,
) -> ReviewProducerSnapshot | None:
    if value is None:
        return None
    if isinstance(value, ReviewProducerSnapshot):
        raw: Mapping[str, Any] = value.model_dump()
    elif isinstance(value, Mapping):
        raw = value
    else:
        return None
    snapshot = ReviewProducerSnapshot(
        source="label_timeline",
        kind=_optional_text(raw.get("kind")),
        name=_optional_text(raw.get("name")),
        version=_optional_text(raw.get("version")),
        model_name=_optional_text(raw.get("model_name")),
        model_version=_optional_text(raw.get("model_version")),
        prompt_version=_optional_text(raw.get("prompt_version")),
    )
    if not any((snapshot.kind, snapshot.name, snapshot.version)):
        return None
    return snapshot


def _prompt_version(prompt: object) -> str | None:
    if not isinstance(prompt, str) or not prompt.strip():
        return None
    digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def build_vlm_snapshot(vlm: VlmSettings | Mapping[str, Any] | None) -> ReviewVlmSnapshot | None:
    """Snapshot only a stored, enabled VLM scoring configuration."""
    if vlm is None:
        return None
    if isinstance(vlm, Mapping):
        enabled = vlm.get("enabled") is True
        provider = vlm.get("provider")
        model = vlm.get("model")
        model_version = vlm.get("model_version")
        prompt = vlm.get("prompt")
    else:
        enabled = bool(vlm.enabled)
        provider = vlm.provider
        model = vlm.model
        model_version = vlm.model_version
        prompt = vlm.prompt
    if not enabled:
        return None
    return ReviewVlmSnapshot(
        provider=_optional_text(provider),
        model=_optional_text(model),
        model_version=_optional_text(model_version),
        prompt_version=_prompt_version(prompt),
    )


def validate_citation_ids(basis_event_ids: Iterable[str] | None) -> tuple[str, ...]:
    if basis_event_ids is None:
        return ()
    seen: set[str] = set()
    ordered: list[str] = []
    for value in basis_event_ids:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("basis_event_ids must contain non-empty event IDs")
        if value in seen:
            raise ValueError(f"duplicate basis event id {value!r}")
        seen.add(value)
        ordered.append(value)
    return tuple(ordered)


def _deduplicate_producers(
    snapshots: Iterable[ReviewProducerSnapshot],
) -> tuple[ReviewProducerSnapshot, ...]:
    seen: set[tuple[object, ...]] = set()
    unique: list[ReviewProducerSnapshot] = []
    for snapshot in snapshots:
        key = (
            snapshot.source,
            snapshot.kind,
            snapshot.name,
            snapshot.version,
            snapshot.model_name,
            snapshot.model_version,
            snapshot.prompt_version,
        )
        if key in seen:
            continue
        seen.add(key)
        unique.append(snapshot)
    return tuple(unique)


def build_review_trace_parts(
    *,
    basis_event_ids: Iterable[str] | None,
    findings: Iterable[ConvertedFinding],
    project_id: str,
    episode_index: int,
    vlm_config: VlmSettings | Mapping[str, Any] | None,
    timeline_producer: Mapping[str, Any] | ReviewProducerSnapshot | None = None,
) -> ReviewTraceParts:
    """Validate cited evidence and build immutable snapshots before mutation."""
    ids = validate_citation_ids(basis_event_ids)
    basis_events: tuple[ReviewBasisEvent, ...] = ()
    if ids:
        index = build_basis_event_index(project_id, episode_index, findings)
        snapshots: list[ReviewBasisEvent] = []
        for event_id in ids:
            event = index.get(event_id)
            if event is None:
                raise ValueError(
                    f"basis event {event_id!r} is not a current v1 audit event "
                    f"for episode {episode_index}"
                )
            snapshots.append(_basis_event_snapshot(event))
        basis_events = tuple(snapshots)

    producers: list[ReviewProducerSnapshot] = [
        basis_event.producer for basis_event in basis_events
    ]
    timeline_snapshot = _timeline_producer_snapshot(timeline_producer)
    if timeline_snapshot is not None:
        producers.append(timeline_snapshot)
    return ReviewTraceParts(
        basis_event_ids=ids,
        basis_events=basis_events,
        producer_snapshots=_deduplicate_producers(producers),
        vlm_snapshot=build_vlm_snapshot(vlm_config),
    )
