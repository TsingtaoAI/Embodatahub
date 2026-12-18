"""Deterministic declared-metadata checks for configured signal fields.

Units, axes and extrinsics are textual comparisons, so every finding cites a
content-addressed declaration snapshot artifact instead of inventing a numeric
measurement. Range violations are numeric and additionally carry measurements.
Fields without a configured rule stay unchecked; rules without an expected value
never produce a mismatch.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

from robot_data_studio.quality.declaration_snapshot import (
    DeclarationSnapshotError,
    DeclarationSnapshotStore,
)
from robot_data_studio.quality.field_dictionary import (
    FieldDeclaration,
    FieldDictionary,
)
from robot_data_studio.quality.field_rules import (
    FieldMetadataRule,
    FieldRuleProfile,
    RangeRule,
)

from .models import (
    CheckCoverage,
    CheckIdentity,
    CheckMeasurement,
    CheckScope,
    CheckStatus,
    FieldMetadataCheckResult,
    FieldMetadataFinding,
    SignalSeries,
    aggregate_status,
    profile_snapshot_payload,
)
from .selection import SelectionError, select_components

FIELD_METADATA_CHECK_ID = "field_metadata"
_DECLARATION_NAMES = ("unit", "axis", "extrinsic")
_METADATA_LIMITATION = (
    "Declared metadata findings cite a content-addressed declaration snapshot; "
    "fields without a configured rule are not validated."
)

_DraftCode = Literal[
    "field_unit_mismatch",
    "field_axis_mismatch",
    "extrinsic_mismatch",
    "field_metadata_missing",
    "extreme_value",
]


@dataclass(frozen=True)
class _Draft:
    code: _DraftCode
    rule: FieldMetadataRule
    expected: dict[str, object]
    observed: dict[str, object] | None
    summary: str
    declarations: dict[str, object] | None = None
    indices: tuple[int, ...] | None = None
    interval: tuple[float, float] | None = None
    measurements: tuple[CheckMeasurement, ...] = ()


def _declarations(signal: SignalSeries | None) -> dict[str, object] | None:
    if signal is None:
        return None
    return {"unit": signal.unit, "axis": signal.axis, "extrinsic": signal.extrinsic}


def _expected_for(rule: FieldMetadataRule, name: str) -> dict[str, object]:
    expected: dict[str, object] = {"required": True}
    if name == "unit" and rule.expected_unit is not None:
        expected["unit"] = rule.expected_unit
    if name == "axis" and rule.expected_axis is not None:
        expected["axis"] = rule.expected_axis
    if name == "extrinsic" and rule.extrinsic is not None and rule.extrinsic.expected:
        expected["extrinsic"] = rule.extrinsic.expected
    return expected


def _missing_draft(rule: FieldMetadataRule, name: str, signal: SignalSeries | None) -> _Draft:
    return _Draft(
        code="field_metadata_missing",
        rule=rule,
        expected=_expected_for(rule, name),
        observed=_declarations(signal),
        summary=f"Field {rule.path} omits the required {name} declaration",
        declarations=_declarations(signal),
    )


def _unit_drafts(
    rule: FieldMetadataRule, signal: SignalSeries
) -> tuple[list[_Draft], list[str], CheckStatus | None]:
    if rule.expected_unit is None:
        return [], [], None
    if signal.unit is None:
        if "unit" in rule.required_declarations:
            return [], [], None  # the required-declaration pass already reported it
        note = (
            f"field {rule.path} declares no unit while the rule expects "
            f"{rule.expected_unit!r}; a mismatch is not established"
        )
        return [], [note], "indeterminate"
    if signal.unit == rule.expected_unit:
        return [], [], None
    return (
        [
            _Draft(
                code="field_unit_mismatch",
                rule=rule,
                expected={"unit": rule.expected_unit},
                observed={"unit": signal.unit},
                summary=(
                    f"Field {rule.path} declares unit {signal.unit!r}, expected {rule.expected_unit!r}"
                ),
                declarations=_declarations(signal),
            )
        ],
        [],
        None,
    )


def _axis_drafts(
    rule: FieldMetadataRule, signal: SignalSeries
) -> tuple[list[_Draft], list[str], CheckStatus | None]:
    if rule.expected_axis is None:
        return [], [], None
    if signal.axis is None:
        if "axis" in rule.required_declarations:
            return [], [], None
        note = (
            f"field {rule.path} declares no axis while the rule expects "
            f"{rule.expected_axis!r}; a mismatch is not established"
        )
        return [], [note], "indeterminate"
    if signal.axis == rule.expected_axis:
        return [], [], None
    return (
        [
            _Draft(
                code="field_axis_mismatch",
                rule=rule,
                expected={"axis": rule.expected_axis},
                observed={"axis": signal.axis},
                summary=(
                    f"Field {rule.path} declares axis {signal.axis!r}, expected {rule.expected_axis!r}"
                ),
                declarations=_declarations(signal),
            )
        ],
        [],
        None,
    )


def _extrinsic_drafts(
    rule: FieldMetadataRule, signal: SignalSeries
) -> tuple[list[_Draft], list[str], CheckStatus | None]:
    if rule.extrinsic is None or not rule.extrinsic.expected:
        return [], [], None
    if signal.extrinsic is None:
        if "extrinsic" in rule.required_declarations:
            return [], [], None
        note = (
            f"field {rule.path} declares no extrinsic while the rule expects "
            f"{sorted(rule.extrinsic.expected)}; a mismatch is not established"
        )
        return [], [note], "indeterminate"
    tolerance = rule.extrinsic.tolerance
    mismatched: list[str] = []
    observed: dict[str, object] = {}
    for key, expected in sorted(rule.extrinsic.expected.items()):
        value = signal.extrinsic.get(key)
        observed[key] = value
        if value is None or abs(value - expected) > tolerance:
            mismatched.append(key)
    if not mismatched:
        return [], [], None
    return (
        [
            _Draft(
                code="extrinsic_mismatch",
                rule=rule,
                expected={
                    "extrinsic": rule.extrinsic.expected,
                    "tolerance": tolerance,
                },
                observed={
                    "extrinsic": observed,
                    "mismatched_keys": sorted(mismatched),
                },
                summary=(
                    f"Field {rule.path} extrinsic declaration mismatches the configured "
                    f"expectation on {sorted(mismatched)} within tolerance {tolerance:.6g}"
                ),
                declarations=_declarations(signal),
            )
        ],
        [],
        None,
    )


def _component_columns(
    rule: FieldMetadataRule, signal: SignalSeries
) -> tuple[list[tuple[tuple[int, ...] | None, list[float]]], str | None]:
    if not signal.values:
        return [], f"field {rule.path} has no samples, so its configured range cannot be checked"
    label = f"range field {rule.path}"
    try:
        components = select_components(
            signal, None if rule.indices is None else tuple(rule.indices), label
        )
    except SelectionError as error:
        return [], str(error)
    if rule.indices is None:
        return [(None, [sample[0] for sample in components])], None
    columns: list[tuple[tuple[int, ...] | None, list[float]]] = []
    for position, index in enumerate(rule.indices):
        columns.append(((index,), [sample[position] for sample in components]))
    return columns, None


def _range_drafts(
    rule: FieldMetadataRule, signal: SignalSeries
) -> tuple[list[_Draft], list[str], CheckStatus | None]:
    if rule.range is None:
        return [], [], None
    lower = rule.range.min
    upper = rule.range.max
    columns, note = _component_columns(rule, signal)
    if note is not None:
        return [], [note], "unavailable"
    drafts: list[_Draft] = []
    for indices, values in columns:
        drafts.extend(
            _range_column_drafts(
                rule, signal, column_indices=indices, values=values, lower=lower, upper=upper
            )
        )
    return drafts, [], None


def _range_column_drafts(
    rule: FieldMetadataRule,
    signal: SignalSeries,
    *,
    column_indices: tuple[int, ...] | None,
    values: Sequence[float],
    lower: float,
    upper: float,
) -> list[_Draft]:
    drafts: list[_Draft] = []
    run: list[int] = []

    def flush() -> None:
        if not run:
            return
        start, end = run[0], run[-1]
        window = values[start : end + 1]
        extreme = _furthest(window, lower, upper)
        extreme_index = start + window.index(extreme)
        bound = upper if extreme > upper else lower
        drafts.append(
            _Draft(
                code="extreme_value",
                rule=rule,
                expected={"range": {"min": lower, "max": upper}},
                observed={
                    "value": extreme,
                    "sample_index": extreme_index,
                    "timestamp": signal.timestamps[extreme_index],
                },
                summary=(
                    f"Field {rule.path} value {extreme:.6g} at "
                    f"{signal.timestamps[extreme_index]:.6g}s violates the configured "
                    f"inclusive range [{lower:.6g}, {upper:.6g}]"
                ),
                indices=column_indices,
                interval=(signal.timestamps[start], signal.timestamps[end]),
                measurements=(
                    CheckMeasurement(
                        name="field_value",
                        value=extreme,
                        threshold=bound,
                        signal=rule.path,
                    ),
                    CheckMeasurement(name="range_min", value=lower, signal=rule.path),
                    CheckMeasurement(name="range_max", value=upper, signal=rule.path),
                ),
                declarations=_declarations(signal),
            )
        )
        run.clear()

    for index, value in enumerate(values):
        if value < lower or value > upper:
            run.append(index)
        else:
            flush()
    flush()
    return drafts


def _furthest(values: Sequence[float], lower: float, upper: float) -> float:
    return max(values, key=lambda value: max(lower - value, value - upper))


def _materialize(
    draft: _Draft, store: DeclarationSnapshotStore, identity: CheckIdentity
) -> FieldMetadataFinding:
    indices = draft.indices if draft.indices is not None else draft.rule.indices
    payload: dict[str, object] = {
        "check": FIELD_METADATA_CHECK_ID,
        "profile": profile_snapshot_payload(identity),
        "path": draft.rule.path,
        "indices": None if indices is None else list(indices),
        "code": draft.code,
        "expected": draft.expected,
        "observed": draft.observed,
        "declarations": draft.declarations,
        "summary": draft.summary,
        "interval": None if draft.interval is None else list(draft.interval),
    }
    artifact_ref = store.write(payload)
    store.resolve(artifact_ref)
    return FieldMetadataFinding(
        code=draft.code,
        path=draft.rule.path,
        indices=None if indices is None else tuple(indices),
        artifact_ref=artifact_ref,
        expected=draft.expected,
        observed=draft.observed,
        summary=draft.summary,
        limitation=_METADATA_LIMITATION,
        interval=draft.interval,
        measurements=draft.measurements,
    )


def _dictionary_conflicts(
    rule: FieldMetadataRule, declaration: FieldDeclaration
) -> list[str]:
    conflicts: list[str] = []
    if rule.expected_unit is not None and rule.expected_unit != declaration.unit:
        conflicts.append("expected_unit")
    if rule.expected_axis is not None and rule.expected_axis != declaration.axis:
        conflicts.append("expected_axis")
    if rule.range is not None and (
        rule.range.min != declaration.range.min
        or rule.range.max != declaration.range.max
    ):
        conflicts.append("range")
    return conflicts


def _dictionary_rule(
    rule: FieldMetadataRule, declaration: FieldDeclaration
) -> FieldMetadataRule:
    return rule.model_copy(
        update={
            "expected_unit": declaration.unit,
            "expected_axis": declaration.axis,
            "range": RangeRule(
                min=declaration.range.min,
                max=declaration.range.max,
            ),
        }
    )


def evaluate_field_metadata_check(
    profile: FieldRuleProfile,
    signals: Iterable[SignalSeries],
    *,
    snapshot_store: DeclarationSnapshotStore | None,
    scope: CheckScope = "episode",
    field_dictionary: FieldDictionary | None = None,
    dictionary_error: str | None = None,
) -> FieldMetadataCheckResult:
    """Evaluate every configured metadata rule against supplied declarations.

    When a resolved field dictionary is supplied its declarations are the only
    source of expected unit, axis and range values. Missing declarations or
    unresolved dictionary references return ``indeterminate`` or ``unavailable``
    instead of falling back to profile values.
    """
    identity = CheckIdentity(
        profile_id=profile.profile_id,
        version=profile.version,
        digest=profile.content_digest(),
        dictionary_id=profile.dictionary_id,
        dictionary_version=profile.dictionary_version,
        dictionary_digest=profile.dictionary_digest,
    )
    empty_coverage = CheckCoverage(
        evaluated=0,
        total=len(profile.metadata or ()),
    )
    if dictionary_error is not None:
        return FieldMetadataCheckResult(
            check_id=FIELD_METADATA_CHECK_ID,
            status="unavailable",
            identity=identity,
            scope=scope,
            reason=dictionary_error,
            coverage=empty_coverage,
            limitations=(dictionary_error,),
        )

    by_path: dict[str, SignalSeries] = {}
    for signal in signals:
        if signal.path in by_path:
            raise ValueError(f"signal series {signal.path!r} was supplied more than once")
        by_path[signal.path] = signal

    rules: list[FieldMetadataRule]
    if profile.metadata is not None:
        rules = list(profile.metadata)
    elif field_dictionary is not None:
        rules = [
            FieldMetadataRule(
                path=declaration.path,
                expected_unit=declaration.unit,
                expected_axis=declaration.axis,
                range=RangeRule(
                    min=declaration.range.min,
                    max=declaration.range.max,
                ),
            )
            for declaration in field_dictionary.fields
            if declaration.path in by_path
        ]
        if not rules:
            return FieldMetadataCheckResult(
                check_id=FIELD_METADATA_CHECK_ID,
                status="unavailable",
                identity=identity,
                scope=scope,
                reason=(
                    f"field dictionary {field_dictionary.dictionary_id}@"
                    f"{field_dictionary.version} declares no supplied signal path"
                ),
                coverage=empty_coverage,
                limitations=(
                    "No configured metadata rule or dictionary declaration matched the supplied signals.",
                ),
            )
    else:
        return FieldMetadataCheckResult(
            check_id=FIELD_METADATA_CHECK_ID,
            status="unconfigured",
            identity=identity,
            scope=scope,
            reason="the metadata rule section is absent from the field-rule profile",
            coverage=empty_coverage,
            limitations=("Field-metadata checks are unconfigured; no metadata rule exists.",),
        )

    drafts: list[_Draft] = []
    statuses: list[CheckStatus] = []
    limitations: list[str] = []
    evaluated = 0
    for rule in rules:
        active_rule = rule
        if field_dictionary is not None:
            declaration = field_dictionary.declaration_for(rule.path)
            if declaration is None:
                limitations.append(
                    f"field {rule.path} has no declaration in field dictionary "
                    f"{field_dictionary.dictionary_id}@{field_dictionary.version}"
                )
                statuses.append("indeterminate")
                continue
            conflicts = _dictionary_conflicts(rule, declaration)
            if conflicts:
                limitations.append(
                    f"field {rule.path} configured rule conflicts with field dictionary "
                    f"{field_dictionary.dictionary_id}@{field_dictionary.version} on "
                    f"{', '.join(conflicts)}"
                )
                statuses.append("indeterminate")
                continue
            active_rule = _dictionary_rule(rule, declaration)
        signal = by_path.get(active_rule.path)
        if signal is None:
            rule_missing = [
                _missing_draft(active_rule, name, None)
                for name in active_rule.required_declarations
            ]
            drafts.extend(rule_missing)
            statuses.append("finding" if rule_missing else "unavailable")
            limitations.append(
                f"field {active_rule.path} is configured but no declaration or samples were supplied"
            )
            continue

        evaluated += 1
        declarations = _declarations(signal) or {}
        missing = [
            name
            for name in _DECLARATION_NAMES
            if name in active_rule.required_declarations and declarations[name] is None
        ]
        rule_status: CheckStatus = "finding" if missing else "passed"
        for name in missing:
            drafts.append(_missing_draft(active_rule, name, signal))

        for bridge in (_unit_drafts, _axis_drafts, _extrinsic_drafts, _range_drafts):
            rule_drafts, notes, note_status = bridge(active_rule, signal)
            drafts.extend(rule_drafts)
            if rule_drafts:
                rule_status = "finding"
            for note in notes:
                limitations.append(note)
                if rule_status == "passed":
                    rule_status = note_status or "indeterminate"
        statuses.append(rule_status)

    rule_paths = {rule.path for rule in rules}
    unchecked = [path for path in by_path if path not in rule_paths]
    for path in unchecked:
        limitations.append(f"field {path} has no configured metadata rule and was not validated")

    if snapshot_store is None:
        return FieldMetadataCheckResult(
            check_id=FIELD_METADATA_CHECK_ID,
            status="unavailable",
            identity=identity,
            scope=scope,
            reason=(
                "declaration snapshots are required to publish metadata findings, "
                "but no snapshot store was supplied"
            ),
            coverage=CheckCoverage(
                evaluated=evaluated,
                total=len(rules),
                detail={"unchecked_fields": len(unchecked)},
            ),
            limitations=tuple(limitations),
        )

    try:
        findings = tuple(_materialize(draft, snapshot_store, identity) for draft in drafts)
    except DeclarationSnapshotError as error:
        return FieldMetadataCheckResult(
            check_id=FIELD_METADATA_CHECK_ID,
            status="unavailable",
            identity=identity,
            scope=scope,
            reason=f"declaration snapshots could not be published: {error}",
            coverage=CheckCoverage(
                evaluated=evaluated,
                total=len(rules),
                detail={"unchecked_fields": len(unchecked)},
            ),
            limitations=tuple(limitations),
        )

    status = aggregate_status(statuses) if statuses else "unconfigured"
    return FieldMetadataCheckResult(
        check_id=FIELD_METADATA_CHECK_ID,
        status=status,
        identity=identity,
        scope=scope,
        reason=_metadata_reason(status, findings, len(unchecked)),
        coverage=CheckCoverage(
            evaluated=evaluated,
            total=len(rules),
            detail={"unchecked_fields": len(unchecked)},
        ),
        limitations=tuple(limitations),
        findings=findings,
    )


def _metadata_reason(
    status: CheckStatus, findings: tuple[FieldMetadataFinding, ...], unchecked: int
) -> str:
    if status == "finding":
        counts: dict[str, int] = {}
        for finding in findings:
            counts[finding.code] = counts.get(finding.code, 0) + 1
        parts = ", ".join(f"{count} {code}" for code, count in sorted(counts.items()))
        return f"field metadata check found {parts}"
    if status == "passed":
        checked = "all configured fields"
        if unchecked:
            checked = f"{checked} ({unchecked} unconfigured field(s) remain unchecked)"
        return f"field metadata check passed: {checked} match their declared expectations"
    if status == "unconfigured":
        return "field metadata check is unconfigured"
    if status == "indeterminate":
        return "field metadata check is indeterminate: the available declarations cannot decide it"
    return "field metadata check is unavailable: required declarations or samples are missing"
