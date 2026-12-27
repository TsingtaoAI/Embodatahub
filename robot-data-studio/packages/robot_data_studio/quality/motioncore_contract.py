"""MotionCore v1 task state contract helpers."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

TASK_STATES = frozenset({"queued", "running", "succeeded", "failed", "cancelled"})
TERMINAL_STATES = frozenset({"succeeded", "failed", "cancelled"})
TRANSITIONS = {
    "queued": frozenset({"running", "failed", "cancelled"}),
    "running": frozenset({"succeeded", "failed", "cancelled"}),
    "succeeded": frozenset(),
    "failed": frozenset(),
    "cancelled": frozenset(),
}


class MotionCoreProtocolError(ValueError):
    """The provider returned an unknown state or invalid transition."""


def validate_state(state: str) -> str:
    if state not in TASK_STATES:
        raise MotionCoreProtocolError(f"unknown MotionCore task state: {state}")
    return state


def validate_transition(current: str, next_state: str) -> str:
    validate_state(current)
    validate_state(next_state)
    if next_state not in TRANSITIONS[current]:
        raise MotionCoreProtocolError(
            f"invalid MotionCore task state transition: {current} -> {next_state}"
        )
    return next_state


def validate_task_request(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, Mapping):
        raise MotionCoreProtocolError("MotionCore task request must be an object")
    if set(payload) != {"client_task_id", "scope", "pipeline", "inputs"}:
        raise MotionCoreProtocolError(
            "MotionCore task request requires client_task_id, scope, pipeline and inputs"
        )
    client_task_id = payload["client_task_id"]
    scope = payload["scope"]
    pipeline = payload["pipeline"]
    inputs = payload["inputs"]
    if not isinstance(client_task_id, str) or not client_task_id.strip():
        raise MotionCoreProtocolError("client_task_id must be a non-empty string")
    if not isinstance(scope, Mapping) or not scope:
        raise MotionCoreProtocolError("scope must be a non-empty object")
    if (
        not isinstance(pipeline, list)
        or not pipeline
        or any(not isinstance(stage, str) or not stage.strip() for stage in pipeline)
    ):
        raise MotionCoreProtocolError("pipeline must be a non-empty list of stage names")
    if (
        not isinstance(inputs, list)
        or not inputs
        or any(not isinstance(item, Mapping) or not item for item in inputs)
    ):
        raise MotionCoreProtocolError("inputs must be a non-empty list of objects")
    return dict(payload)
