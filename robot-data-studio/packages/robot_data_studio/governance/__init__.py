"""Shared contracts for project-scoped governance APIs.

This package contains the application-service layer used by the HTTP routes in
``apps/api/governance_routes.py``.  Domain rules stay in ``quality``/``labeling``/
``formats``; this layer only handles request validation, confirmation, server-side
identity and time, persistence and explicit unavailable/blocked states.
"""

from .common import (
    SCHEMA_VERSION,
    AuditEvent,
    ConfirmationDecision,
    GovernanceConflictError,
    GovernanceError,
    GovernanceForbiddenError,
    GovernanceNotFoundError,
    GovernanceUnavailableError,
    GovernanceValidationError,
    build_audit_event,
    utc_now,
)
from .storage import (
    ArtifactRead,
    GovernanceJsonStore,
    ProjectBindingResolver,
    project_lock,
    read_json_artifact,
)
from .acceptance import AcceptanceRecordStore, AcceptanceRecordType

__all__ = [
    "SCHEMA_VERSION",
    "ArtifactRead",
    "AcceptanceRecordStore",
    "AcceptanceRecordType",
    "AuditEvent",
    "ConfirmationDecision",
    "GovernanceConflictError",
    "GovernanceError",
    "GovernanceForbiddenError",
    "GovernanceJsonStore",
    "GovernanceNotFoundError",
    "GovernanceUnavailableError",
    "GovernanceValidationError",
    "ProjectBindingResolver",
    "build_audit_event",
    "project_lock",
    "read_json_artifact",
    "utc_now",
]
