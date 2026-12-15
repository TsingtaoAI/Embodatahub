from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from robot_data_studio.audit import events
from robot_data_studio.quality.audit_adapter import (
    EventContext,
    signal_integrity_finding_to_event,
)
from robot_data_studio.quality.checks import (
    SignalSeries,
    evaluate_signal_integrity_check,
)
from robot_data_studio.quality.field_rules import FieldRuleProfile

CONTRACT = (
    Path(__file__).resolve().parents[3] / "contracts/audit-provenance/v1/audit-event.schema.json"
)
VALIDATOR = Draft202012Validator(json.loads(CONTRACT.read_text()))


def pose_rule(**overrides: object) -> dict[str, object]:
    rule: dict[str, object] = {
        "path": "state.arm.q",
        "semantics": "pose",
        "step_threshold": 0.5,
        "step_window_frames": 1,
    }
    rule.update(overrides)
    return rule


def gripper_rule(**overrides: object) -> dict[str, object]:
    rule: dict[str, object] = {
        "path": "state.gripper.position",
        "semantics": "gripper",
        "position_tolerance": 0.001,
        "freeze_duration_seconds": 0.5,
        "command_path": "action.gripper.command",
        "command_delta": 0.5,
    }
    rule.update(overrides)
    return rule


def profile(*rules: dict[str, object]) -> FieldRuleProfile:
    signals = list(rules) or [pose_rule()]
    declared = {rule.get("path") for rule in signals}
    for rule in list(signals):
        command_path = rule.get("command_path")
        if rule.get("semantics") == "gripper" and command_path not in declared:
            signals.append({"path": command_path, "semantics": "gripper_command"})
            declared.add(command_path)
    return FieldRuleProfile.model_validate(
        {
            "profile_id": "signal-fixture",
            "version": "1",
            "signals": signals,
        }
    )


def scalar_series(path: str, values: list[float], **overrides: object) -> SignalSeries:
    return SignalSeries(
        path=path,
        timestamps=tuple(index * 0.1 for index in range(len(values))),
        values=tuple((float(value),) for value in values),
        **overrides,  # type: ignore[arg-type]
    )


def context(*, dataset_level: bool = False) -> EventContext:
    return EventContext(
        project_id="project-1",
        run_id="run-1",
        dataset_id="dataset-1",
        stage_id="metadata_completeness",
        episode_id="ep-007",
        episode_index=7,
        dataset_level=dataset_level,
    )


@pytest.mark.parametrize(
    ("amplitude", "window", "index"),
    [
        (0.6, 1, 2),
        (0.9, 1, 3),
        (1.2, 1, 4),
        (2.0, 1, 5),
        (5.0, 1, 6),
        (0.7, 1, 7),
        (0.55, 1, 8),
        (1.8, 1, 2),
        (0.8, 2, 3),
        (1.1, 2, 4),
        (1.5, 2, 5),
        (3.0, 2, 6),
        (7.0, 2, 7),
        (6.0, 2, 8),
        (0.9, 3, 4),
        (1.3, 3, 5),
        (2.5, 3, 6),
        (4.0, 3, 7),
        (0.65, 3, 8),
        (2.2, 3, 3),
    ],
)
def test_twenty_injected_pose_jumps_are_detected(amplitude: float, window: int, index: int) -> None:
    values = [0.0] * 10
    values[index] = amplitude
    result = evaluate_signal_integrity_check(
        profile(pose_rule(step_window_frames=window)),
        [scalar_series("state.arm.q", values)],
    )

    assert result.status == "finding"
    jumps = [finding for finding in result.findings if finding.code == "action_jump"]
    assert len(jumps) == 1
    assert jumps[0].path == "state.arm.q"
    assert jumps[0].measurements[0].name == "pose_step"
    assert jumps[0].measurements[0].value >= amplitude
    assert jumps[0].measurements[0].threshold == 0.5
    assert jumps[0].interval[0] <= index * 0.1 <= jumps[0].interval[1]


def test_pose_within_threshold_passes() -> None:
    result = evaluate_signal_integrity_check(
        profile(pose_rule(step_threshold=0.5)),
        [scalar_series("state.arm.q", [0.0, 0.2, 0.4, 0.5, 0.3])],
    )

    assert result.status == "passed"
    assert result.findings == ()
    assert result.coverage.evaluated == 1
    assert result.coverage.total == 1


def test_pose_at_threshold_is_not_a_jump() -> None:
    result = evaluate_signal_integrity_check(
        profile(pose_rule(step_threshold=0.5)),
        [scalar_series("state.arm.q", [0.0, 0.5, 0.0])],
    )

    assert result.status == "passed"
    assert result.findings == ()


def test_consecutive_breaches_collapse_into_one_finding() -> None:
    result = evaluate_signal_integrity_check(
        profile(pose_rule(step_window_frames=2, step_threshold=0.5)),
        [scalar_series("state.arm.q", [0.0, 0.0, 4.0, 4.0, 0.0, 0.0])],
    )

    jumps = [finding for finding in result.findings if finding.code == "action_jump"]
    assert len(jumps) == 1
    assert jumps[0].sample_interval == (0, 5)


def test_vector_pose_uses_explicit_dimension_index() -> None:
    series = SignalSeries(
        path="state.arm.q",
        timestamps=(0.0, 0.1, 0.2, 0.3),
        values=((0.0, 1.0), (0.1, 1.0), (0.2, 3.0), (0.3, 3.0)),
    )

    result = evaluate_signal_integrity_check(profile(pose_rule(indices=[1])), [series])

    assert result.status == "finding"
    assert result.findings[0].indices == (1,)
    assert result.findings[0].measurements[0].value == 2.0


def test_vector_pose_without_indices_is_unavailable() -> None:
    series = SignalSeries(
        path="state.arm.q",
        timestamps=(0.0, 0.1, 0.2),
        values=((0.0, 0.0), (0.1, 0.2), (0.2, 0.4)),
    )

    result = evaluate_signal_integrity_check(profile(pose_rule()), [series])

    assert result.status == "unavailable"
    assert result.findings == ()
    assert any("no indices" in limitation for limitation in result.limitations)


def test_indices_beyond_sample_width_are_unavailable() -> None:
    series = SignalSeries(
        path="state.arm.q",
        timestamps=(0.0, 0.1, 0.2),
        values=((0.0,), (0.1,), (0.2,)),
    )

    result = evaluate_signal_integrity_check(profile(pose_rule(indices=[2])), [series])

    assert result.status == "unavailable"
    assert any("cannot be selected" in limitation for limitation in result.limitations)


def test_missing_pose_series_is_unavailable() -> None:
    result = evaluate_signal_integrity_check(profile(pose_rule()), [])

    assert result.status == "unavailable"
    assert result.coverage.evaluated == 0
    assert any("no samples" in limitation for limitation in result.limitations)


def test_absent_signal_section_is_unconfigured() -> None:
    empty = FieldRuleProfile.model_validate(
        {
            "profile_id": "empty",
            "version": "1",
            "metadata": [{"path": "x", "range": {"min": 0, "max": 1}}],
        }
    )

    result = evaluate_signal_integrity_check(empty, [])

    assert result.status == "unconfigured"
    assert result.coverage.total == 0


def test_command_only_section_is_unconfigured() -> None:
    command_only = profile(
        {
            "path": "action.gripper.command",
            "semantics": "gripper_command",
        }
    )

    result = evaluate_signal_integrity_check(command_only, [])

    assert result.status == "unconfigured"
    assert any("nothing is checked" in limitation for limitation in result.limitations)


GRIPPER_CASES = [
    (1, 0.1, 0.001),
    (1, 0.2, 0.001),
    (1, 0.3, 0.001),
    (1, 0.4, 0.001),
    (1, 0.5, 0.001),
    (1, 0.6, 0.001),
    (1, 0.7, 0.001),
    (2, 0.1, 0.001),
    (2, 0.2, 0.001),
    (2, 0.3, 0.001),
    (2, 0.4, 0.001),
    (2, 0.5, 0.001),
    (2, 0.6, 0.001),
    (3, 0.1, 0.001),
    (3, 0.2, 0.001),
    (3, 0.3, 0.001),
    (3, 0.4, 0.001),
    (4, 0.1, 0.001),
    (4, 0.2, 0.001),
    (4, 0.3, 0.001),
]


@pytest.mark.parametrize(("command_index", "freeze_seconds", "tolerance"), GRIPPER_CASES)
def test_twenty_injected_frozen_grippers_are_detected(
    command_index: int, freeze_seconds: float, tolerance: float
) -> None:
    gripper = [0.0] * 10
    command = [0.0] * 10
    for index in range(command_index, 10):
        command[index] = 1.0

    result = evaluate_signal_integrity_check(
        profile(
            gripper_rule(
                freeze_duration_seconds=freeze_seconds,
                position_tolerance=tolerance,
            )
        ),
        [
            scalar_series("state.gripper.position", gripper),
            scalar_series("action.gripper.command", command),
        ],
    )

    assert result.status == "finding"
    frozen = [finding for finding in result.findings if finding.code == "gripper_frozen"]
    assert len(frozen) == 1
    finding = frozen[0]
    assert finding.path == "state.gripper.position"
    assert finding.command_path == "action.gripper.command"
    assert finding.interval[0] == command_index * 0.1
    assert finding.interval[1] == 0.9
    names = {measurement.name for measurement in finding.measurements}
    assert {"frozen_duration_seconds", "gripper_position_delta", "command_delta"} <= names


def test_gripper_responding_to_command_passes() -> None:
    gripper = [0.0, 0.0, 0.0, 1.0, 1.0, 1.0]
    command = [0.0, 0.0, 1.0, 1.0, 1.0, 1.0]

    result = evaluate_signal_integrity_check(
        profile(gripper_rule(freeze_duration_seconds=0.2)),
        [
            scalar_series("state.gripper.position", gripper),
            scalar_series("action.gripper.command", command),
        ],
    )

    assert result.status == "passed"
    assert result.findings == ()


def test_stationary_gripper_without_command_series_is_indeterminate() -> None:
    result = evaluate_signal_integrity_check(
        profile(gripper_rule()),
        [scalar_series("state.gripper.position", [0.0] * 8)],
    )

    assert result.status == "indeterminate"
    assert result.findings == ()
    assert any("command signal" in limitation for limitation in result.limitations)


def test_stationary_gripper_without_command_change_is_indeterminate() -> None:
    result = evaluate_signal_integrity_check(
        profile(gripper_rule()),
        [
            scalar_series("state.gripper.position", [0.0] * 8),
            scalar_series("action.gripper.command", [0.0] * 8),
        ],
    )

    assert result.status == "indeterminate"
    assert result.findings == ()
    assert any("no configured command change" in limitation for limitation in result.limitations)


def test_moving_gripper_without_command_change_passes() -> None:
    result = evaluate_signal_integrity_check(
        profile(gripper_rule()),
        [
            scalar_series("state.gripper.position", [0.0, 0.5, 1.0, 1.0]),
            scalar_series("action.gripper.command", [0.0, 0.0, 0.0, 0.0]),
        ],
    )

    assert result.status == "passed"


def test_short_observation_after_command_is_indeterminate() -> None:
    command = [0.0] * 9 + [1.0]
    result = evaluate_signal_integrity_check(
        profile(gripper_rule(freeze_duration_seconds=0.5)),
        [
            scalar_series("state.gripper.position", [0.0] * 10),
            scalar_series("action.gripper.command", command),
        ],
    )

    assert result.status == "indeterminate"
    assert result.findings == ()
    assert any("below the configured freeze duration" in note for note in result.limitations)


def test_gripper_freezes_after_responding_to_a_later_command() -> None:
    gripper = [0.0, 0.0, 0.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0]
    command = [0.0, 0.0, 1.0, 1.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0]

    result = evaluate_signal_integrity_check(
        profile(gripper_rule(freeze_duration_seconds=0.3)),
        [
            scalar_series("state.gripper.position", gripper),
            scalar_series("action.gripper.command", command),
        ],
    )

    frozen = [finding for finding in result.findings if finding.code == "gripper_frozen"]
    assert len(frozen) == 1
    assert frozen[0].interval == (0.5, 0.9)


def test_vector_gripper_uses_command_indices() -> None:
    gripper = SignalSeries(
        path="state.gripper.position",
        timestamps=(0.0, 0.1, 0.2, 0.3, 0.4),
        values=((0.0, 0.0), (0.0, 0.0), (0.0, 0.0), (0.0, 0.0), (0.0, 0.0)),
    )
    command = SignalSeries(
        path="action.gripper.command",
        timestamps=(0.0, 0.1, 0.2, 0.3, 0.4),
        values=((0.0, 0.0), (0.0, 0.0), (0.0, 1.0), (0.0, 1.0), (0.0, 1.0)),
    )

    result = evaluate_signal_integrity_check(
        profile(
            gripper_rule(
                indices=[0],
                command_indices=[1],
                freeze_duration_seconds=0.1,
            )
        ),
        [gripper, command],
    )

    assert result.status == "finding"
    assert result.findings[0].indices == (0,)
    assert result.findings[0].command_indices == (1,)


def test_mixed_pose_and_gripper_outcomes_aggregate_to_indeterminate() -> None:
    result = evaluate_signal_integrity_check(
        profile(pose_rule(), gripper_rule()),
        [
            scalar_series("state.arm.q", [0.0, 0.2, 0.4]),
            scalar_series("state.gripper.position", [0.0, 0.0, 0.0]),
        ],
    )

    assert result.status == "indeterminate"
    assert result.coverage.total == 2
    assert result.coverage.evaluated == 1


def test_signal_integrity_is_reproducible() -> None:
    inputs = [scalar_series("state.arm.q", [0.0, 0.0, 2.0, 2.0])]
    first = evaluate_signal_integrity_check(profile(pose_rule()), inputs)
    second = evaluate_signal_integrity_check(profile(pose_rule()), inputs)

    assert first == second


def test_pose_jump_event_targets_sudden_change_and_validates() -> None:
    result = evaluate_signal_integrity_check(
        profile(pose_rule()),
        [scalar_series("state.arm.q", [0.0, 0.0, 2.0, 2.0])],
    )
    converted = signal_integrity_finding_to_event(
        result.findings[0], context(), created_at="2026-01-01T00:00:00Z"
    )
    document = events.event_to_document(converted.event)

    assert document["code"] == "action_jump"
    assert document["detail_target"]["stage_id"] == "sudden_change"
    assert document["producer"] == {
        "kind": "deterministic",
        "name": "signal_integrity_check",
        "version": "1.0",
    }
    interval = [item for item in document["evidence"] if item["kind"] == "interval"]
    assert interval and interval[0]["signal"] == "state.arm.q"
    measurement = [item for item in document["evidence"] if item["kind"] == "measurement"]
    assert measurement and measurement[0]["name"] == "pose_step"
    assert list(VALIDATOR.iter_errors(document)) == []


def test_frozen_gripper_event_cites_command_evidence() -> None:
    result = evaluate_signal_integrity_check(
        profile(gripper_rule(freeze_duration_seconds=0.2)),
        [
            scalar_series("state.gripper.position", [0.0] * 8),
            scalar_series("action.gripper.command", [0.0, 0.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0]),
        ],
    )
    converted = signal_integrity_finding_to_event(
        result.findings[0], context(), created_at="2026-01-01T00:00:00Z"
    )
    document = events.event_to_document(converted.event)

    assert document["code"] == "gripper_frozen"
    assert document["detail_target"]["stage_id"] == "sudden_change"
    command = [
        item
        for item in document["evidence"]
        if item["kind"] == "measurement" and item["name"] == "command_delta"
    ]
    assert command and command[0]["signal"] == "action.gripper.command"
    assert list(VALIDATOR.iter_errors(document)) == []


def test_signal_event_ids_are_stable() -> None:
    result = evaluate_signal_integrity_check(
        profile(pose_rule()),
        [scalar_series("state.arm.q", [0.0, 0.0, 2.0, 2.0])],
    )
    first = signal_integrity_finding_to_event(
        result.findings[0], context(), created_at="2026-01-01T00:00:00Z"
    )
    second = signal_integrity_finding_to_event(
        result.findings[0], context(), created_at="2026-02-02T00:00:00Z"
    )

    assert first.event.event_id == second.event.event_id


def test_malformed_signal_finding_is_rejected() -> None:
    with pytest.raises(ValueError):
        signal_integrity_finding_to_event({"code": "action_jump"}, context())
    with pytest.raises(ValueError):
        signal_integrity_finding_to_event({"code": "camera_stream_swap"}, context())


def test_signal_finding_requires_episode_context() -> None:
    result = evaluate_signal_integrity_check(
        profile(pose_rule()),
        [scalar_series("state.arm.q", [0.0, 0.0, 2.0, 2.0])],
    )
    with pytest.raises(ValueError):
        signal_integrity_finding_to_event(result.findings[0], context(dataset_level=True))
