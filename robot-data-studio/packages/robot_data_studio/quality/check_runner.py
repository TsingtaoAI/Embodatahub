"""Compose the deterministic checks with the existing filter stages.

The runner adapts already-loaded episode arrays, sampled camera frames and
declared metadata to the pure detectors, converts their findings to v1 audit
events, and returns one legacy-compatible result per check. A detector that
cannot run reports ``unavailable`` with the reason instead of failing the whole
filter run.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from itertools import pairwise
from typing import Any

import numpy as np

from robot_data_studio.audit import events
from robot_data_studio.quality.audit_adapter import (
    EventContext,
    camera_stream_finding_to_event,
    field_metadata_finding_to_event,
    instruction_consistency_finding_to_event,
    signal_integrity_finding_to_event,
    video_timing_finding_to_event,
)
from robot_data_studio.quality.checks import (
    CameraFrameSample,
    CameraIdentityReference,
    CameraStreamView,
    CheckCoverage,
    CheckResult,
    FrameTimestamp,
    FreezeCondition,
    InstructionDeclaration,
    InstructionEpisode,
    SampledFrame,
    SignalSeries,
    TimebaseReference,
    aggregate_status,
    evaluate_camera_stream_check,
    evaluate_field_metadata_check,
    evaluate_instruction_consistency_check,
    evaluate_signal_integrity_check,
    evaluate_video_timing_check,
)
from robot_data_studio.quality.checks.optical_flow import estimate_optical_flow
from robot_data_studio.quality.declaration_snapshot import DeclarationSnapshotStore
from robot_data_studio.quality.field_dictionary import FieldDictionary
from robot_data_studio.quality.field_rules import FieldRuleProfile
from robot_data_studio.quality.filter_models import ALL_FILTER_CHECK_IDS, FilterCheckResult

_CHECK_IDS = ALL_FILTER_CHECK_IDS


@dataclass(frozen=True)
class SignalDeclaration:
    """Observed field declarations carried alongside episode samples."""

    unit: str | None = None
    axis: str | None = None
    extrinsic: dict[str, float] | None = None


@dataclass(frozen=True)
class EpisodeCheckData:
    """Normalized per-episode inputs shared by the deterministic checks."""

    episode_index: int
    states: np.ndarray
    actions: np.ndarray
    timestamps: tuple[float, ...]
    duration_seconds: float
    signal_arrays: Mapping[str, np.ndarray] | None = None
    tasks: tuple[str, ...] = ()
    camera_frames: Mapping[str, tuple[CameraFrameSample, ...]] | None = None
    camera_identities: Mapping[str, CameraIdentityReference | None] | None = None
    camera_spans: Mapping[str, float] | None = None
    freeze: FreezeCondition | None = None
    signal_declarations: Mapping[str, SignalDeclaration] | None = None
    instruction_language: str | None = None
    instruction_task_type: str | None = None
    primary_camera: str | None = None
    camera_names: tuple[str, ...] = ()


@dataclass(frozen=True)
class CheckComposition:
    checks: tuple[FilterCheckResult, ...] = ()
    events: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class _EpisodeResult:
    result: CheckResult
    event_ids: tuple[str, ...] = ()
    documents: tuple[dict[str, Any], ...] = ()


def _profile_fields(identity: object) -> dict[str, str | None]:
    if identity is None:
        return {
            "profile_id": None,
            "profile_version": None,
            "profile_digest": None,
            "dictionary_id": None,
            "dictionary_version": None,
            "dictionary_digest": None,
            "primary_camera": None,
            "primary_camera_source": None,
        }
    return {
        "profile_id": getattr(identity, "profile_id", None),
        "profile_version": getattr(identity, "version", None),
        "profile_digest": getattr(identity, "digest", None),
        "dictionary_id": getattr(identity, "dictionary_id", None),
        "dictionary_version": getattr(identity, "dictionary_version", None),
        "dictionary_digest": getattr(identity, "dictionary_digest", None),
        "primary_camera": getattr(identity, "primary_camera", None),
        "primary_camera_source": getattr(identity, "primary_camera_source", None),
    }


def _episode_context(base: EventContext | None, index: int) -> EventContext | None:
    if base is None:
        return None
    return replace(
        base,
        episode_id=str(index),
        episode_index=index,
        dataset_level=False,
    )


def _unavailable(check_id: str, reason: str) -> CheckResult:
    return CheckResult(
        check_id=check_id,  # type: ignore[arg-type]
        status="unavailable",
        identity=None,
        scope="dataset",
        reason=reason,
        coverage=CheckCoverage(evaluated=0, total=0),
        limitations=(reason,),
    )


def _unconfigured(check_id: str, reason: str) -> CheckResult:
    return CheckResult(
        check_id=check_id,  # type: ignore[arg-type]
        status="unconfigured",
        identity=None,
        scope="dataset",
        reason=reason,
        coverage=CheckCoverage(evaluated=0, total=0),
        limitations=(reason,),
    )


def _convert(
    result: CheckResult,
    converter: object,
    context: EventContext | None,
) -> _EpisodeResult:
    if context is None:
        return _EpisodeResult(result=result)
    event_ids: list[str] = []
    documents: list[dict[str, Any]] = []
    for finding in getattr(result, "findings", ()):
        converted = converter(finding, context)  # type: ignore[operator]
        event_ids.append(converted.event.event_id)
        documents.append(events.event_to_document(converted.event))
    return _EpisodeResult(
        result=result,
        event_ids=tuple(event_ids),
        documents=tuple(documents),
    )


def _merge_results(
    check_id: str,
    parts: Iterable[_EpisodeResult],
    *,
    reason_prefix: str,
) -> FilterCheckResult:
    collected = [part for part in parts if part.result.check_id == check_id]
    if not collected:
        return FilterCheckResult(
            check_id=check_id,  # type: ignore[arg-type]
            status="unconfigured",
            scope="dataset",
            reason=f"{reason_prefix} is unconfigured",
        )
    identity = next(
        (part.result.identity for part in collected if part.result.identity is not None),
        None,
    )
    status = aggregate_status(part.result.status for part in collected)
    findings = sum(len(getattr(part.result, "findings", ())) for part in collected)
    limitations: list[str] = []
    for part in collected:
        for limitation in part.result.limitations:
            if limitation not in limitations:
                limitations.append(limitation)
    motion_evidence = [
        part.result.motion_evidence
        for part in collected
        if part.result.motion_evidence is not None
    ]
    evaluated = sum(part.result.coverage.evaluated for part in collected)
    total = sum(part.result.coverage.total for part in collected)
    samples = sum(part.result.coverage.samples for part in collected)
    sampling_rate = next(
        (
            part.result.coverage.sampling_rate
            for part in collected
            if part.result.coverage.sampling_rate is not None
        ),
        None,
    )
    first_reason = next(
        (part.result.reason for part in collected if part.result.status == status),
        next(
            (part.result.reason for part in collected if part.result.status != "passed"),
            collected[0].result.reason,
        ),
    )
    if status == "finding":
        reason = f"{reason_prefix} found {findings} finding(s)"
    elif status == "passed":
        reason = collected[0].result.reason
    else:
        reason = first_reason
    event_ids: list[str] = []
    for part in collected:
        for event_id in part.event_ids:
            if event_id not in event_ids:
                event_ids.append(event_id)
    return FilterCheckResult(
        check_id=check_id,  # type: ignore[arg-type]
        status=status,
        scope="dataset",
        **_profile_fields(identity),
        evaluated=evaluated,
        total=total,
        samples=samples,
        sampling_rate=sampling_rate,
        reason=reason,
        limitations=limitations,
        event_ids=event_ids,
        motion_evidence=motion_evidence,
    )


def _series_for(
    data: EpisodeCheckData,
    path: str,
) -> SignalSeries | None:
    array = (data.signal_arrays or {}).get(path)
    if array is None:
        return None
    if array.ndim != 2 or array.shape[0] != len(data.timestamps) or array.shape[1] == 0:
        return None
    timestamps = data.timestamps
    if any(value < 0 or not np.isfinite(value) for value in timestamps):
        return None
    if any(current <= previous for previous, current in pairwise(timestamps)):
        return None
    values = tuple(tuple(float(component) for component in row) for row in array)
    declaration = (data.signal_declarations or {}).get(path)
    try:
        return SignalSeries(
            path=path,
            timestamps=timestamps,
            values=values,
            unit=declaration.unit if declaration is not None else None,
            axis=declaration.axis if declaration is not None else None,
            extrinsic=dict(declaration.extrinsic) if declaration and declaration.extrinsic else None,
        )
    except ValueError:
        return None


def _signal_paths(profile: FieldRuleProfile) -> list[str]:
    paths: list[str] = []
    for rule in profile.signals or ():
        for path in (rule.path, rule.command_path):
            if path is not None and path not in paths:
                paths.append(path)
    for rule in profile.metadata or ():
        if rule.path not in paths:
            paths.append(rule.path)
    return paths


def _signal_rule_paths(profile: FieldRuleProfile) -> list[str]:
    paths: list[str] = []
    for rule in profile.signals or ():
        for path in (rule.path, rule.command_path):
            if path is not None and path not in paths:
                paths.append(path)
    return paths


def _signal_series(
    data: EpisodeCheckData,
    profile: FieldRuleProfile,
) -> list[SignalSeries]:
    series = []
    for path in _signal_paths(profile):
        item = _series_for(data, path)
        if item is not None:
            series.append(item)
    return series


def _camera_views(
    data: EpisodeCheckData, profile: FieldRuleProfile
) -> dict[str, CameraStreamView]:
    views: dict[str, CameraStreamView] = {}
    frames_by_camera = data.camera_frames or {}
    identities = data.camera_identities or {}
    for camera in (profile.cameras.cameras if profile.cameras else {}):
        frames = frames_by_camera.get(camera)
        if not frames:
            continue
        views[camera] = CameraStreamView(
            camera=camera,
            frames=frames,
            identity=identities.get(camera),
        )
    return views


def _run_camera(
    data: EpisodeCheckData, profile: FieldRuleProfile, context: EventContext | None
) -> _EpisodeResult:
    result = evaluate_camera_stream_check(
        _camera_views(data, profile),
        profile,
        sampling_rate=None,
        dataset_primary_camera=data.primary_camera,
        stream_names=data.camera_names,
    )
    return _convert(result, camera_stream_finding_to_event, context)


def _run_video(
    data: EpisodeCheckData, profile: FieldRuleProfile, context: EventContext | None
) -> list[_EpisodeResult]:
    frames_by_camera = data.camera_frames or {}
    spans = data.camera_spans or {}
    if profile.timing is None:
        return [
            _EpisodeResult(
                result=evaluate_video_timing_check(
                    frame_timestamps=None,
                    sampled_frames=None,
                    timebase=None,
                    video_span_seconds=None,
                    profile=profile,
                )
            )
        ]
    frame_timestamps = [
        FrameTimestamp(index, timestamp)
        for index, timestamp in enumerate(data.timestamps)
        if np.isfinite(timestamp) and timestamp >= 0
    ]
    if len(frame_timestamps) != len(data.timestamps):
        frame_timestamps = []
    timebase = _timebase(profile, data)
    results: list[_EpisodeResult] = []
    for camera, frames in frames_by_camera.items():
        if not frames:
            continue
        sampled = tuple(
            SampledFrame(frame=item.frame, timestamp=item.timestamp, image=item.image)
            for item in frames
        )
        flow = estimate_optical_flow(
            tuple(item.image for item in sampled),
            motion_threshold_px=profile.timing.flow_motion_threshold_px,
            minimum_coverage=profile.timing.flow_minimum_coverage,
        )
        flow_record = {**flow.as_dict(), "episode_index": data.episode_index, "camera": camera}
        result = evaluate_video_timing_check(
            frame_timestamps=frame_timestamps or None,
            sampled_frames=sampled,
            timebase=timebase,
            video_span_seconds=spans.get(camera),
            profile=profile,
            freeze=data.freeze,
            camera=camera,
            sampling_rate=None,
            motion_evidence=flow_record,
        )
        results.append(_convert(result, video_timing_finding_to_event, context))
    if not results:
        flow = estimate_optical_flow([])
        results.append(
            _EpisodeResult(
                result=evaluate_video_timing_check(
                    frame_timestamps=None,
                    sampled_frames=None,
                    timebase=timebase,
                    video_span_seconds=None,
                    profile=profile,
                    camera="video",
                    motion_evidence={
                        **flow.as_dict(),
                        "episode_index": data.episode_index,
                        "camera": "video",
                    },
                )
            )
        )
    return results


def _timebase(profile: FieldRuleProfile, data: EpisodeCheckData) -> TimebaseReference | None:
    timing = profile.timing
    if timing is None:
        return None
    if timing.reference_timebase == "episode_duration":
        span = data.duration_seconds
    elif timing.reference_timebase == "state_action_timestamps":
        if len(data.timestamps) < 2:
            return None
        span = data.timestamps[-1] - data.timestamps[0]
    else:
        return None
    if not np.isfinite(span) or span <= 0:
        return None
    return TimebaseReference(
        source=timing.reference_timebase,
        span_seconds=float(span),
        sample_count=len(data.timestamps),
    )


def _run_signal(
    data: EpisodeCheckData,
    profile: FieldRuleProfile,
    context: EventContext | None,
    field_dictionary: FieldDictionary | None,
    dictionary_error: str | None,
) -> _EpisodeResult:
    if profile.dictionary_id is None:
        return _EpisodeResult(result=_unconfigured(
            "signal_integrity", "signal integrity requires a field dictionary reference"
        ))
    if field_dictionary is None:
        return _EpisodeResult(result=_unconfigured(
            "signal_integrity", dictionary_error or "configured field dictionary is unavailable"
        ))
    missing = [
        path for path in _signal_rule_paths(profile)
        if field_dictionary.declaration_for(path) is None
    ]
    if missing:
        return _EpisodeResult(result=_unconfigured(
            "signal_integrity", f"signal paths are missing from field dictionary: {', '.join(missing)}"
        ))
    result = evaluate_signal_integrity_check(profile, _signal_series(data, profile))
    return _convert(result, signal_integrity_finding_to_event, context)


def _run_field_metadata(
    data: EpisodeCheckData,
    profile: FieldRuleProfile,
    store: DeclarationSnapshotStore | None,
    context: EventContext | None,
    field_dictionary: FieldDictionary | None = None,
    dictionary_error: str | None = None,
) -> _EpisodeResult:
    result = evaluate_field_metadata_check(
        profile,
        _signal_series(data, profile),
        snapshot_store=store,
        field_dictionary=field_dictionary,
        dictionary_error=dictionary_error,
    )
    return _convert(result, field_metadata_finding_to_event, context)


def _instruction_episodes(episodes: Iterable[EpisodeCheckData]) -> list[InstructionEpisode]:
    items: list[InstructionEpisode] = []
    for data in episodes:
        declarations = tuple(
            InstructionDeclaration(
                text=task,
                reference=f"episodes/{data.episode_index}/tasks/{position}",
                language=data.instruction_language,
                task_type=data.instruction_task_type,
            )
            for position, task in enumerate(task.strip() for task in data.tasks)
            if task
        )
        items.append(
            InstructionEpisode(
                episode_id=str(data.episode_index),
                instructions=declarations,
                language=data.instruction_language,
                task_type=data.instruction_task_type,
            )
        )
    return items


def _run_instruction(
    episodes: list[EpisodeCheckData],
    profile: FieldRuleProfile,
    store: DeclarationSnapshotStore | None,
    base: EventContext | None,
) -> list[_EpisodeResult]:
    result = evaluate_instruction_consistency_check(
        profile,
        _instruction_episodes(episodes),
        snapshot_store=store,
    )
    if base is None:
        return [_EpisodeResult(result=result)]
    event_ids: list[str] = []
    documents: list[dict[str, Any]] = []
    for finding in result.findings:
        try:
            index = int(finding.episode_id)
        except (TypeError, ValueError):
            continue
        context = _episode_context(base, index)
        if context is None:
            continue
        converted = instruction_consistency_finding_to_event(finding, context)
        event_ids.append(converted.event.event_id)
        documents.append(events.event_to_document(converted.event))
    return [
        _EpisodeResult(
            result=result,
            event_ids=tuple(event_ids),
            documents=tuple(documents),
        )
    ]


def run_deterministic_checks(
    profile: FieldRuleProfile | None,
    episodes: Iterable[EpisodeCheckData],
    *,
    store: DeclarationSnapshotStore | None,
    context: EventContext | None,
    episode_errors: Mapping[int, str] | None = None,
    field_dictionary: FieldDictionary | None = None,
    dictionary_error: str | None = None,
) -> CheckComposition:
    """Run every configured check and compose one result per check."""
    data = list(episodes)
    if profile is None:
        checks = tuple(
            FilterCheckResult(
                check_id=check_id,  # type: ignore[arg-type]
                status="unconfigured",
                scope="dataset",
                reason=f"{check_id} is unconfigured: no field-rule profile is configured",
            )
            for check_id in _CHECK_IDS
        )
        return CheckComposition(checks=checks)

    if not data and not episode_errors:
        checks = tuple(
            FilterCheckResult(
                check_id=check_id,  # type: ignore[arg-type]
                status="unavailable",
                scope="dataset",
                reason=f"{check_id} is unavailable: no episode was supplied",
            )
            for check_id in _CHECK_IDS
        )
        return CheckComposition(checks=checks)

    camera_parts: list[_EpisodeResult] = []
    video_parts: list[_EpisodeResult] = []
    signal_parts: list[_EpisodeResult] = []
    metadata_parts: list[_EpisodeResult] = []
    for item in data:
        episode_context = _episode_context(context, item.episode_index)
        try:
            camera_parts.append(_run_camera(item, profile, episode_context))
        except Exception as error:  # noqa: BLE001
            camera_parts.append(
                _EpisodeResult(
                    result=_unavailable(
                        "camera_stream", f"camera check could not run: {error}"
                    )
                )
            )
        try:
            video_parts.extend(_run_video(item, profile, episode_context))
        except Exception as error:  # noqa: BLE001
            video_parts.append(
                _EpisodeResult(
                    result=_unavailable("video_timing", f"video timing check could not run: {error}")
                )
            )
        try:
            signal_parts.append(
                _run_signal(item, profile, episode_context, field_dictionary, dictionary_error)
            )
        except Exception as error:  # noqa: BLE001
            signal_parts.append(
                _EpisodeResult(
                    result=_unavailable(
                        "signal_integrity", f"signal check could not run: {error}"
                    )
                )
            )
        try:
            metadata_parts.append(
                _run_field_metadata(
                    item,
                    profile,
                    store,
                    episode_context,
                    field_dictionary,
                    dictionary_error,
                )
            )
        except Exception as error:  # noqa: BLE001
            metadata_parts.append(
                _EpisodeResult(
                    result=_unavailable(
                        "field_metadata", f"field metadata check could not run: {error}"
                    )
                )
            )
    try:
        instruction_parts = _run_instruction(data, profile, store, context)
    except Exception as error:  # noqa: BLE001
        instruction_parts = [
            _EpisodeResult(
                result=_unavailable(
                    "instruction_consistency", f"instruction check could not run: {error}"
                )
            )
        ]
    for index, error in sorted((episode_errors or {}).items()):
        message = f"episode {index} check inputs could not be prepared: {error}"
        for check_id, collection in (
            ("camera_stream", camera_parts),
            ("video_timing", video_parts),
            ("signal_integrity", signal_parts),
            ("field_metadata", metadata_parts),
            ("instruction_consistency", instruction_parts),
        ):
            collection.append(_EpisodeResult(result=_unavailable(check_id, message)))

    checks = (
        _merge_results("camera_stream", camera_parts, reason_prefix="camera stream check"),
        _merge_results("video_timing", video_parts, reason_prefix="video timing check"),
        _merge_results("signal_integrity", signal_parts, reason_prefix="signal integrity check"),
        _merge_results("field_metadata", metadata_parts, reason_prefix="field metadata check"),
        _merge_results(
            "instruction_consistency",
            instruction_parts,
            reason_prefix="instruction consistency check",
        ),
    )
    if episode_errors:
        failure = "; ".join(
            f"episode {index}: {error}" for index, error in sorted(episode_errors.items())
        )
        checks = tuple(
            check.model_copy(
                update={
                    "reason": (
                        f"{check.reason} (check inputs could not be prepared: {failure})"
                    )
                }
            )
            if check.status == "unavailable"
            else check
            for check in checks
        )
    documents: list[dict[str, Any]] = []
    for part in [*camera_parts, *video_parts, *signal_parts, *metadata_parts, *instruction_parts]:
        documents.extend(part.documents)
    return CheckComposition(checks=checks, events=tuple(documents))
