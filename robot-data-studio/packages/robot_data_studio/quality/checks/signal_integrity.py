"""Deterministic pose-jump and frozen-gripper checks.

Both checks address signals by configured path and explicit dimension indices;
they never infer semantics from a field name or array position. A rule that
cannot be evaluated against the supplied samples reports ``unavailable`` or
``indeterminate`` instead of a pass.
"""

from __future__ import annotations

import math
from bisect import bisect_left
from collections.abc import Iterable

from robot_data_studio.quality.field_rules import FieldRuleProfile, SignalRule

from .models import (
    CheckCoverage,
    CheckIdentity,
    CheckMeasurement,
    CheckScope,
    CheckStatus,
    SignalIntegrityCheckResult,
    SignalIntegrityFinding,
    SignalSeries,
    aggregate_status,
)
from .selection import SelectionError, select_components

SIGNAL_INTEGRITY_CHECK_ID = "signal_integrity"

_POSE_LIMITATION = (
    "Pose jumps are measured on the configured path and explicit dimension indices; "
    "no semantic meaning is inferred from the field name or array position."
)
_GRIPPER_LIMITATION = (
    "Frozen-gripper findings require configured command evidence; a stationary "
    "gripper without that evidence is reported as indeterminate, not frozen."
)


def _select(
    series: SignalSeries, indices: tuple[int, ...] | None, label: str
) -> tuple[tuple[float, ...], ...]:
    return select_components(series, indices, label)


def _step(first: tuple[float, ...], second: tuple[float, ...]) -> float:
    return math.sqrt(sum((left - right) ** 2 for left, right in zip(first, second, strict=True)))


def _pose_outcome(
    rule: SignalRule, series: SignalSeries
) -> tuple[list[SignalIntegrityFinding], CheckStatus, str | None, bool]:
    label = f"pose signal {rule.path}"
    if not series.values:
        return [], "unavailable", f"{label} has no samples", False
    try:
        samples = _select(series, None if rule.indices is None else tuple(rule.indices), label)
    except SelectionError as error:
        return [], "unavailable", str(error), False

    window = rule.step_window_frames
    threshold = float(rule.step_threshold or 0.0)
    if len(samples) <= window:
        return [], "unavailable", f"{label} has too few samples for a {window}-frame step", False

    breaches: list[tuple[int, float]] = []
    for index in range(window, len(samples)):
        step = max(
            _step(samples[index], samples[index - offset])
            for offset in range(1, window + 1)
        )
        if step > threshold:
            breaches.append((index, step))

    findings: list[SignalIntegrityFinding] = []
    run: list[tuple[int, float]] = []
    for breach in breaches:
        if run and breach[0] != run[-1][0] + 1:
            findings.append(_pose_finding(rule, series, window, threshold, run))
            run = []
        run.append(breach)
    if run:
        findings.append(_pose_finding(rule, series, window, threshold, run))
    return findings, ("finding" if findings else "passed"), None, True


def _pose_finding(
    rule: SignalRule,
    series: SignalSeries,
    window: int,
    threshold: float,
    run: list[tuple[int, float]],
) -> SignalIntegrityFinding:
    first_index = run[0][0] - window
    last_index = run[-1][0]
    measured = max(step for _, step in run)
    indices = None if rule.indices is None else tuple(rule.indices)
    return SignalIntegrityFinding(
        code="action_jump",
        path=rule.path,
        indices=indices,
        interval=(series.timestamps[first_index], series.timestamps[last_index]),
        sample_interval=(first_index, last_index),
        measurements=(
            CheckMeasurement(
                name="pose_step", value=measured, threshold=threshold, signal=rule.path
            ),
        ),
        summary=(
            f"Pose signal {rule.path} changed by {measured:.6g} within {window} frame(s), "
            f"above the configured step threshold {threshold:.6g}"
        ),
        limitation=_POSE_LIMITATION,
    )


def _gripper_outcome(
    rule: SignalRule, series_by_path: dict[str, SignalSeries]
) -> tuple[list[SignalIntegrityFinding], CheckStatus, str | None, bool]:
    label = f"gripper signal {rule.path}"
    gripper = series_by_path.get(rule.path)
    if gripper is None:
        return [], "unavailable", f"{label} is configured but no samples were supplied", False
    command = series_by_path.get(rule.command_path or "")
    if command is None:
        note = (
            f"{label}: command signal {rule.command_path} is absent, so a frozen gripper "
            "cannot be distinguished from a stationary one"
        )
        return [], "indeterminate", note, False
    if not gripper.values or not command.values:
        return [], "unavailable", f"{label} or its command signal has no samples", False
    try:
        gripper_samples = _select(
            gripper, None if rule.indices is None else tuple(rule.indices), label
        )
        command_samples = _select(
            command,
            None if rule.command_indices is None else tuple(rule.command_indices),
            f"command signal {rule.command_path}",
        )
    except SelectionError as error:
        return [], "unavailable", str(error), False

    tolerance = float(rule.position_tolerance or 0.0)
    freeze_threshold = float(rule.freeze_duration_seconds or 0.0)
    command_threshold = float(rule.command_delta or 0.0)

    requested: list[tuple[float, float]] = []
    for index in range(1, len(command_samples)):
        delta = _step(command_samples[index], command_samples[index - 1])
        if delta > 0 and delta >= command_threshold:
            requested.append((command.timestamps[index], delta))

    gripper_times = gripper.timestamps
    findings: list[SignalIntegrityFinding] = []
    limitations: list[str] = []
    responded = 0
    if not requested:
        moved = _moves(gripper_samples, tolerance)
        if moved:
            return [], "passed", None, True
        note = (
            f"{label}: no configured command change was observed, so a stationary "
            "gripper cannot be asserted frozen"
        )
        return [], "indeterminate", note, True

    for requested_at, request_delta in requested:
        start = bisect_left(gripper_times, requested_at)
        if start >= len(gripper_times):
            limitations.append(
                f"{label}: a command change at {requested_at:.6g}s falls after the last "
                "gripper sample and cannot be evaluated"
            )
            continue
        if findings and requested_at <= findings[-1].interval[1]:
            continue
        base = gripper_samples[start]
        response = next(
            (
                index
                for index in range(start + 1, len(gripper_samples))
                if _step(gripper_samples[index], base) > tolerance
            ),
            None,
        )
        if response is not None:
            responded += 1
            continue
        frozen_duration = gripper_times[-1] - gripper_times[start]
        if frozen_duration < freeze_threshold:
            limitations.append(
                f"{label}: the observation after the command change at {requested_at:.6g}s "
                f"lasts {frozen_duration:.6g}s, below the configured freeze duration "
                f"{freeze_threshold:.6g}s, so freezing is not established"
            )
            continue
        findings.append(
            _gripper_finding(
                rule=rule,
                gripper=gripper,
                gripper_samples=gripper_samples,
                start=start,
                last=len(gripper_samples) - 1,
                base=base,
                tolerance=tolerance,
                freeze_threshold=freeze_threshold,
                command_threshold=command_threshold,
                request_delta=request_delta,
            )
        )

    if findings:
        status: CheckStatus = "finding"
        note = None
    elif limitations:
        status = "indeterminate"
        note = limitations[0]
    elif responded == len(requested):
        status = "passed"
        note = None
    else:
        status = "indeterminate"
        note = f"{label}: not every configured command change could be evaluated"
    return findings, status, note, True


def _moves(samples: tuple[tuple[float, ...], ...], tolerance: float) -> bool:
    first = samples[0]
    return any(_step(sample, first) > tolerance for sample in samples[1:])


def _gripper_finding(
    *,
    rule: SignalRule,
    gripper: SignalSeries,
    gripper_samples: tuple[tuple[float, ...], ...],
    start: int,
    last: int,
    base: tuple[float, ...],
    tolerance: float,
    freeze_threshold: float,
    command_threshold: float,
    request_delta: float,
) -> SignalIntegrityFinding:
    delta = max(_step(sample, base) for sample in gripper_samples[start : last + 1])
    frozen_duration = gripper.timestamps[last] - gripper.timestamps[start]
    indices = None if rule.indices is None else tuple(rule.indices)
    command_indices = None if rule.command_indices is None else tuple(rule.command_indices)
    command_path = rule.command_path or ""
    return SignalIntegrityFinding(
        code="gripper_frozen",
        path=rule.path,
        indices=indices,
        interval=(gripper.timestamps[start], gripper.timestamps[last]),
        sample_interval=(start, last),
        measurements=(
            CheckMeasurement(
                name="frozen_duration_seconds",
                value=frozen_duration,
                threshold=freeze_threshold,
                signal=rule.path,
            ),
            CheckMeasurement(
                name="gripper_position_delta",
                value=delta,
                threshold=tolerance,
                signal=rule.path,
            ),
            CheckMeasurement(
                name="command_delta",
                value=request_delta,
                threshold=command_threshold,
                signal=command_path,
            ),
        ),
        summary=(
            f"Gripper signal {rule.path} stayed within {tolerance:.6g} for "
            f"{frozen_duration:.6g}s after a command change of {request_delta:.6g} on "
            f"{command_path}, above the configured freeze duration {freeze_threshold:.6g}s"
        ),
        limitation=_GRIPPER_LIMITATION,
        command_path=command_path,
        command_indices=command_indices,
    )


def evaluate_signal_integrity_check(
    profile: FieldRuleProfile,
    series: Iterable[SignalSeries],
    *,
    scope: CheckScope = "episode",
) -> SignalIntegrityCheckResult:
    """Evaluate every configured pose and gripper rule against supplied samples."""
    identity = CheckIdentity(
        profile_id=profile.profile_id,
        version=profile.version,
        digest=profile.content_digest(),
        dictionary_id=profile.dictionary_id,
        dictionary_version=profile.dictionary_version,
        dictionary_digest=profile.dictionary_digest,
    )
    if profile.signals is None:
        return SignalIntegrityCheckResult(
            check_id=SIGNAL_INTEGRITY_CHECK_ID,
            status="unconfigured",
            identity=identity,
            scope=scope,
            reason="the signal rule section is absent from the field-rule profile",
            coverage=CheckCoverage(evaluated=0, total=0),
            limitations=("Signal checks are unconfigured; no pose or gripper rule exists.",),
        )

    series_by_path: dict[str, SignalSeries] = {}
    for item in series:
        if item.path in series_by_path:
            raise ValueError(f"signal series {item.path!r} was supplied more than once")
        series_by_path[item.path] = item

    rules = [rule for rule in profile.signals if rule.semantics in ("pose", "gripper")]
    if not rules:
        return SignalIntegrityCheckResult(
            check_id=SIGNAL_INTEGRITY_CHECK_ID,
            status="unconfigured",
            identity=identity,
            scope=scope,
            reason="the signal rule section declares no pose or gripper signal",
            coverage=CheckCoverage(evaluated=0, total=0),
            limitations=("Only gripper-command signals are configured; nothing is checked.",),
        )

    findings: list[SignalIntegrityFinding] = []
    statuses: list[CheckStatus] = []
    notes: list[str] = []
    evaluated = 0
    for rule in rules:
        if rule.semantics == "pose":
            item = series_by_path.get(rule.path)
            if item is None:
                status, note, counted = (
                    "unavailable",
                    (f"pose signal {rule.path} is configured but no samples were supplied"),
                    False,
                )
                rule_findings = []
            else:
                rule_findings, status, note, counted = _pose_outcome(rule, item)
        else:
            rule_findings, status, note, counted = _gripper_outcome(rule, series_by_path)
        findings.extend(rule_findings)
        statuses.append(status)
        if note:
            notes.append(note)
        if counted:
            evaluated += 1

    status = aggregate_status(statuses)
    return SignalIntegrityCheckResult(
        check_id=SIGNAL_INTEGRITY_CHECK_ID,
        status=status,
        identity=identity,
        scope=scope,
        reason=_signal_reason(status, findings),
        coverage=CheckCoverage(evaluated=evaluated, total=len(rules)),
        limitations=tuple(notes),
        findings=tuple(findings),
    )


def _signal_reason(status: CheckStatus, findings: list[SignalIntegrityFinding]) -> str:
    if status == "finding":
        jump = sum(1 for finding in findings if finding.code == "action_jump")
        frozen = len(findings) - jump
        return (
            f"signal integrity check found {jump} pose-jump and {frozen} frozen-gripper finding(s)"
        )
    if status == "passed":
        return (
            "signal integrity check passed: configured pose steps stayed within their "
            "thresholds and every gripper responded to a configured command change"
        )
    if status == "unconfigured":
        return "signal integrity check is unconfigured"
    if status == "indeterminate":
        return "signal integrity check is indeterminate: the available evidence cannot decide it"
    return "signal integrity check is unavailable: required signal samples are missing"
