"""Confirmation validation, structured errors and server-side audit records."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, TypeVar

from pydantic import BaseModel, ConfigDict, ValidationError

SCHEMA_VERSION = 1
MAX_TEXT = 4096
ModelT = TypeVar("ModelT", bound=BaseModel)


class GovernanceError(ValueError):
    """Base error carrying a structured HTTP status and error code."""

    status_code = 422
    code = "governance_error"

    def __init__(
        self,
        message: str,
        *,
        field: str | None = None,
        missing: Sequence[str] = (),
        conflicts: Sequence[str] = (),
        reasons: Sequence[str] = (),
        status_code: int | None = None,
        code: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.field = field
        self.missing = tuple(missing)
        self.conflicts = tuple(conflicts)
        self.reasons = tuple(reasons)
        if status_code is not None:
            self.status_code = status_code
        if code is not None:
            self.code = code

    def detail(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "error": self.code,
            "message": self.message,
        }
        if self.field is not None:
            payload["field"] = self.field
        if self.missing:
            payload["missing"] = list(self.missing)
        if self.conflicts:
            payload["conflicts"] = list(self.conflicts)
        if self.reasons:
            payload["reasons"] = list(self.reasons)
        return payload


class GovernanceValidationError(GovernanceError):
    status_code = 422
    code = "validation_error"


class GovernanceConflictError(GovernanceError):
    status_code = 409
    code = "conflict"


class GovernanceNotFoundError(GovernanceError):
    status_code = 404
    code = "not_found"


class GovernanceForbiddenError(GovernanceError):
    status_code = 403
    code = "forbidden"


class GovernanceUnavailableError(GovernanceError):
    status_code = 409
    code = "unavailable"


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def canonical_json(payload: Mapping[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class ConfirmationPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    action: str
    target: str
    acknowledged: bool = False
    accepted_estimate: float | None = None


class GovernanceWritePayload(BaseModel):
    """Fields shared by all governance writes; client actor/time are ignored."""

    model_config = ConfigDict(extra="ignore")

    reason: str = ""
    confirmation: ConfirmationPayload | None = None


@dataclass(frozen=True)
class ConfirmationDecision:
    action: str
    target: str
    reason: str
    acknowledged: bool
    accepted_estimate: float | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "target": self.target,
            "reason": self.reason,
            "acknowledged": self.acknowledged,
            "accepted_estimate": self.accepted_estimate,
        }


@dataclass(frozen=True)
class AuditEvent:
    action: str
    confirmation_action: str
    target: str
    actor: str
    actor_uuid: str | None
    actor_email: str | None
    at: str
    reason: str
    before: Any = None
    after: Any = None
    accepted_estimate: float | None = None
    details: Mapping[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "action": self.action,
            "confirmation_action": self.confirmation_action,
            "target": self.target,
            "actor": self.actor,
            "operator": self.actor,
            "actor_uuid": self.actor_uuid,
            "actor_email": self.actor_email,
            "at": self.at,
            "reason": self.reason,
            "before": self.before,
            "after": self.after,
            "accepted_estimate": self.accepted_estimate,
        }
        if self.details:
            payload["details"] = dict(self.details)
        return payload


def parse_write_payload(payload: object) -> GovernanceWritePayload:
    return parse_model_payload(GovernanceWritePayload, payload)


def parse_model_payload(model: type[ModelT], payload: object) -> ModelT:
    if not isinstance(payload, Mapping):
        raise GovernanceValidationError("request body must be an object", field="body")
    try:
        return model.model_validate(payload)
    except ValidationError as error:
        first = error.errors()[0]
        field = ".".join(str(part) for part in first.get("loc", ())) or "body"
        raise GovernanceValidationError(
            f"{field}: {first.get('msg', 'invalid value')}", field=field
        ) from error


def validate_confirmation(
    payload: GovernanceWritePayload,
    *,
    allowed_actions: Sequence[str],
    allowed_targets: Sequence[str],
    canonical_action: str,
    require_reason: bool = True,
    require_estimate: bool = False,
    minimum_estimate: float | None = None,
) -> ConfirmationDecision:
    confirmation = payload.confirmation
    if confirmation is None:
        raise GovernanceValidationError(
            "explicit confirmation is required", field="confirmation"
        )
    if confirmation.acknowledged is not True:
        raise GovernanceValidationError(
            "confirmation.acknowledged must be true", field="confirmation.acknowledged"
        )
    action = confirmation.action.strip() if isinstance(confirmation.action, str) else ""
    if action not in allowed_actions:
        raise GovernanceValidationError(
            f"confirmation.action must be one of {tuple(allowed_actions)}",
            field="confirmation.action",
        )
    target = confirmation.target.strip() if isinstance(confirmation.target, str) else ""
    targets = {item.strip() for item in allowed_targets if item and item.strip()}
    if not target or target not in targets:
        raise GovernanceValidationError(
            f"confirmation.target does not match {canonical_action} target",
            field="confirmation.target",
            conflicts=sorted(targets),
        )
    reason = payload.reason.strip() if isinstance(payload.reason, str) else ""
    if require_reason and not reason:
        raise GovernanceValidationError("reason is required", field="reason")
    accepted = confirmation.accepted_estimate
    if accepted is not None:
        if isinstance(accepted, bool) or not isinstance(accepted, (int, float)):
            raise GovernanceValidationError(
                "accepted_estimate must be a number",
                field="confirmation.accepted_estimate",
            )
        accepted = float(accepted)
        if not math.isfinite(accepted) or accepted < 0:
            raise GovernanceValidationError(
                "accepted_estimate must be a non-negative finite number",
                field="confirmation.accepted_estimate",
            )
    if require_estimate:
        if accepted is None:
            raise GovernanceValidationError(
                "accepted_estimate is required before continuing",
                field="confirmation.accepted_estimate",
            )
        if minimum_estimate is not None and accepted + 1e-9 < minimum_estimate:
            raise GovernanceValidationError(
                f"accepted_estimate {accepted} is below the current paused estimate "
                f"{minimum_estimate}",
                field="confirmation.accepted_estimate",
            )
    return ConfirmationDecision(
        action=canonical_action,
        target=target,
        reason=reason,
        acknowledged=True,
        accepted_estimate=accepted,
    )


def actor_identity(actor: Any) -> tuple[str, str | None, str | None]:
    label = (
        getattr(actor, "name", None)
        or getattr(actor, "email", None)
        or getattr(actor, "uuid", None)
        or "authenticated-user"
    )
    return (
        str(label),
        getattr(actor, "uuid", None),
        getattr(actor, "email", None),
    )


def build_audit_event(
    *,
    action: str,
    target: str,
    actor: Any,
    at: str | None,
    reason: str,
    confirmation_action: str | None = None,
    before: Any = None,
    after: Any = None,
    accepted_estimate: float | None = None,
    details: Mapping[str, Any] | None = None,
) -> AuditEvent:
    label, actor_uuid, actor_email = actor_identity(actor)
    return AuditEvent(
        action=action,
        confirmation_action=confirmation_action or action,
        target=target,
        actor=label,
        actor_uuid=actor_uuid,
        actor_email=actor_email,
        at=at or utc_now(),
        reason=reason,
        before=before,
        after=after,
        accepted_estimate=accepted_estimate,
        details=details,
    )


def audit_fingerprint(entry: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_json(entry).encode("utf-8")).hexdigest()
