"""Archive evidence bundle contracts, immutable storage, and validation.

The audit report is a deterministic snapshot of persisted quality facts and the
existing audit adapter output. Bundle members and manifests are content
addressed under the RDS project artifact scope; writes are immutable and
verification fails closed on missing, tampered, or invalid content.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from robot_data_studio.audit import events, policy, provenance

__all__ = [
    "ARCHIVE_BUNDLE_TYPE",
    "ARCHIVE_BUNDLE_VERSION",
    "ARCHIVE_REPORT_TYPE",
    "ARCHIVE_REPORT_VERSION",
    "ArchiveBundle",
    "ArchiveEvidenceError",
    "ArchiveEvidenceStore",
    "archive_bundle_ref",
    "archive_provenance_ref",
    "archive_report_ref",
    "assemble_archive_bundle",
    "build_archive_report",
    "canonical_bytes",
    "validate_archive_report",
    "validate_bundle_manifest",
    "validate_provenance_member",
]

ARCHIVE_REPORT_VERSION = "1.0"
ARCHIVE_REPORT_TYPE = "archive_audit_report"
ARCHIVE_BUNDLE_VERSION = "1.0"
ARCHIVE_BUNDLE_TYPE = "archive_evidence_bundle"
REQUIRED_MEMBER_ROLES = ("audit_report", "label_package", "provenance")
_REPORT_REQUIRED_FIELDS = (
    "schema_version",
    "report_type",
    "project_id",
    "episode_index",
    "episode_id",
    "quality_version",
    "quality_updated_at",
    "quality_status",
    "quality_source",
    "quality_result",
    "audit_events",
)
_MANIFEST_REQUIRED_FIELDS = (
    "schema_version",
    "bundle_type",
    "project_id",
    "episode_index",
    "episode_id",
    "mission_uuid",
    "archived_at",
    "quality_version",
    "label_version",
    "provenance_sha256",
    "members",
)
_QUALITY_STATUSES = frozenset({"passed", "review", "excluded", "unscored"})
_QUALITY_SOURCES = frozenset({"auto", "manual"})
_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_SAFE_PROJECT_ID = re.compile(r"^[A-Za-z0-9._-]+$")


class ArchiveEvidenceError(ValueError):
    """A bundle member, manifest, or stored artifact failed validation."""

    def __init__(
        self,
        message: str,
        *,
        missing_members: Sequence[str] = (),
    ) -> None:
        super().__init__(message)
        self.missing_members = tuple(missing_members)


@dataclass(frozen=True)
class ArchiveBundle:
    manifest: dict[str, Any]
    manifest_bytes: bytes
    bundle_ref: str
    bundle_sha256: str
    report_document: dict[str, Any]
    report_bytes: bytes
    report_ref: str
    report_sha256: str
    provenance_document: dict[str, Any]
    provenance_bytes: bytes
    provenance_ref: str
    provenance_sha256: str
    label_package_ref: str
    label_version: str
    label_sha256: str
    archived_at: datetime
    motioncore_document: dict[str, Any] | None = None
    motioncore_bytes: bytes | None = None
    motioncore_ref: str | None = None
    motioncore_sha256: str | None = None


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _require_project_id(project_id: str) -> str:
    if not isinstance(project_id, str) or not _SAFE_PROJECT_ID.fullmatch(project_id):
        raise ArchiveEvidenceError(
            f"invalid project id for archive evidence: {project_id!r}"
        )
    return project_id


def canonical_bytes(document: Mapping[str, Any]) -> bytes:
    """Canonical UTF-8 JSON used for every content-addressed bundle document."""
    try:
        encoded = json.dumps(
            document,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError) as error:
        raise ArchiveEvidenceError(f"document is not canonical JSON encodable: {error}") from error
    return encoded.encode("utf-8")


def archive_report_ref(project_id: str, sha256: str) -> str:
    return f"projects/{_require_project_id(project_id)}/archive-evidence/audit-report-{sha256}.json"


def archive_provenance_ref(project_id: str, sha256: str) -> str:
    return (
        f"projects/{_require_project_id(project_id)}/archive-evidence/"
        f"provenance-{sha256}.json"
    )


def archive_bundle_ref(project_id: str, sha256: str) -> str:
    return f"projects/{_require_project_id(project_id)}/archive-evidence/bundle-{sha256}.json"


def archive_motioncore_ref(project_id: str, sha256: str) -> str:
    return f"projects/{_require_project_id(project_id)}/archive-evidence/motioncore-{sha256}.json"


def _require_nonempty_string(value: object, field: str, *, prefix: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ArchiveEvidenceError(f"{prefix}: {field} must be a non-empty string")
    return value


def _require_episode_index(value: object, field: str, *, prefix: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ArchiveEvidenceError(f"{prefix}: {field} must be a non-negative integer")
    return value


def _require_sha256(value: object, field: str, *, prefix: str) -> str:
    if not isinstance(value, str) or not _SHA256_PATTERN.fullmatch(value):
        raise ArchiveEvidenceError(f"{prefix}: {field} must be a SHA-256 hex digest")
    return value


def _decode_canonical_document(data: bytes, *, prefix: str) -> dict[str, Any]:
    if not isinstance(data, bytes):
        raise ArchiveEvidenceError(f"{prefix}: content must be bytes")
    try:
        document = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise ArchiveEvidenceError(f"{prefix}: content is not valid UTF-8 JSON: {error}") from error
    if not isinstance(document, dict):
        raise ArchiveEvidenceError(f"{prefix}: content must be a JSON object")
    if canonical_bytes(document) != data:
        raise ArchiveEvidenceError(f"{prefix}: content is not canonical JSON")
    return document


def _validate_quality_snapshot(value: object) -> None:
    prefix = "audit_report"
    if not isinstance(value, Mapping):
        raise ArchiveEvidenceError(f"{prefix}: quality_result must be an object")
    for key in ("status", "source", "updated_at", "findings"):
        if key not in value:
            raise ArchiveEvidenceError(f"{prefix}: quality_result.{key} is required")
    if value.get("status") not in _QUALITY_STATUSES:
        raise ArchiveEvidenceError(f"{prefix}: quality_result.status is invalid")
    if value.get("source") not in _QUALITY_SOURCES:
        raise ArchiveEvidenceError(f"{prefix}: quality_result.source is invalid")
    if not isinstance(value.get("updated_at"), str) or not value["updated_at"]:
        raise ArchiveEvidenceError(f"{prefix}: quality_result.updated_at must be a string")
    if not isinstance(value.get("findings"), list):
        raise ArchiveEvidenceError(f"{prefix}: quality_result.findings must be an array")


def _validate_audit_events(value: object) -> None:
    prefix = "audit_report"
    if not isinstance(value, list):
        raise ArchiveEvidenceError(f"{prefix}: audit_events must be an array")
    for index, item in enumerate(value):
        if not isinstance(item, Mapping):
            raise ArchiveEvidenceError(f"{prefix}: audit_events[{index}] must be an object")
        event_document = item.get("event")
        if not isinstance(event_document, Mapping):
            raise ArchiveEvidenceError(
                f"{prefix}: audit_events[{index}].event must be an object"
            )
        try:
            events.parse_event_document(dict(event_document))
        except ValueError as error:
            raise ArchiveEvidenceError(
                f"{prefix}: audit_events[{index}].event is invalid: {error}"
            ) from error


def build_archive_report(
    *,
    project_id: str,
    episode_index: int,
    episode_id: str,
    quality: Any,
    quality_version: str,
    audit_events: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, Any], bytes, str]:
    """Build the deterministic audit report v1 snapshot from persisted evidence."""
    quality_result = quality.model_dump(mode="json")
    if not isinstance(quality_result, Mapping):
        raise ArchiveEvidenceError("audit_report: quality result could not be serialized")
    status = quality_result.get("status")
    source = quality_result.get("source")
    updated_at = quality_result.get("updated_at")
    ordered_events = sorted(
        (dict(event) if isinstance(event, Mapping) else event for event in audit_events),
        key=lambda item: (
            canonical_bytes(item) if isinstance(item, Mapping) else b""
        ),
    )
    document: dict[str, Any] = {
        "schema_version": ARCHIVE_REPORT_VERSION,
        "report_type": ARCHIVE_REPORT_TYPE,
        "project_id": project_id,
        "episode_index": episode_index,
        "episode_id": episode_id,
        "quality_version": quality_version,
        "quality_updated_at": updated_at,
        "quality_status": status,
        "quality_source": source,
        "quality_result": dict(quality_result),
        "audit_events": ordered_events,
    }
    data = canonical_bytes(document)
    return document, data, _sha256(data)


def validate_archive_report(
    data: bytes,
    *,
    expected_sha256: str | None = None,
    project_id: str | None = None,
    episode_index: int | None = None,
    episode_id: str | None = None,
    quality_version: str | None = None,
) -> dict[str, Any]:
    """Validate canonical audit report bytes, required fields, identity, and digest."""
    prefix = "audit_report"
    if expected_sha256 is not None:
        expected_sha256 = _require_sha256(expected_sha256, "sha256", prefix=prefix)
        if _sha256(data) != expected_sha256:
            raise ArchiveEvidenceError(f"{prefix}: content hash mismatch")
    try:
        document = _decode_canonical_document(data, prefix=prefix)
    except ArchiveEvidenceError as error:
        message = str(error)
        if not message.startswith(f"{prefix}:"):
            raise ArchiveEvidenceError(f"{prefix}: {message}") from error
        raise
    for field in _REPORT_REQUIRED_FIELDS:
        if field not in document:
            raise ArchiveEvidenceError(f"{prefix}: {field} is required")
    if document.get("schema_version") != ARCHIVE_REPORT_VERSION:
        raise ArchiveEvidenceError(f"{prefix}: schema_version must be '1.0'")
    if document.get("report_type") != ARCHIVE_REPORT_TYPE:
        raise ArchiveEvidenceError(f"{prefix}: report_type must be 'archive_audit_report'")
    project_value = _require_nonempty_string(document.get("project_id"), "project_id", prefix=prefix)
    episode_value = _require_episode_index(
        document.get("episode_index"), "episode_index", prefix=prefix
    )
    episode_id_value = _require_nonempty_string(
        document.get("episode_id"), "episode_id", prefix=prefix
    )
    quality_version_value = _require_nonempty_string(
        document.get("quality_version"), "quality_version", prefix=prefix
    )
    _require_nonempty_string(
        document.get("quality_updated_at"), "quality_updated_at", prefix=prefix
    )
    if document.get("quality_status") not in _QUALITY_STATUSES:
        raise ArchiveEvidenceError(f"{prefix}: quality_status is invalid")
    if document.get("quality_source") not in _QUALITY_SOURCES:
        raise ArchiveEvidenceError(f"{prefix}: quality_source is invalid")
    _validate_quality_snapshot(document.get("quality_result"))
    _validate_audit_events(document.get("audit_events"))
    if project_id is not None and project_value != project_id:
        raise ArchiveEvidenceError(f"{prefix}: project_id does not match archive context")
    if episode_index is not None and episode_value != episode_index:
        raise ArchiveEvidenceError(f"{prefix}: episode_index does not match archive context")
    if episode_id is not None and episode_id_value != episode_id:
        raise ArchiveEvidenceError(f"{prefix}: episode_id does not match archive context")
    if quality_version is not None and quality_version_value != quality_version:
        raise ArchiveEvidenceError(f"{prefix}: quality_version does not match archive context")
    return document


def validate_provenance_member(
    document: Mapping[str, Any],
    *,
    expected_sha256: str,
    expected_origin: str | None = None,
) -> dict[str, Any]:
    """Revalidate the stored provenance document with the active provenance gate."""
    prefix = "provenance"
    expected_sha256 = _require_sha256(expected_sha256, "sha256", prefix=prefix)
    payload = dict(document)
    try:
        typed = policy.validate_provenance_document(payload)
    except ValueError as error:
        raise ArchiveEvidenceError(f"{prefix}: {error}") from error
    if not isinstance(typed, provenance.AssetProvenance):
        raise ArchiveEvidenceError(f"{prefix}: document must be an AssetProvenance document")
    if typed.source.value not in provenance.NEW_ORIGINS:
        raise ArchiveEvidenceError(
            f"{prefix}: provenance source {typed.source.value!r} is not allowed for archive"
        )
    if expected_origin is not None and typed.source.value != expected_origin:
        raise ArchiveEvidenceError(
            f"{prefix}: provenance source {typed.source.value!r} does not match "
            f"recorded origin {expected_origin!r}"
        )
    data = canonical_bytes(payload)
    if _sha256(data) != expected_sha256:
        raise ArchiveEvidenceError(f"{prefix}: content hash mismatch")
    return payload


def assemble_archive_bundle(
    *,
    project_id: str,
    episode_index: int,
    episode_id: str,
    mission_uuid: str,
    quality_version: str,
    quality: Any,
    audit_events: Sequence[Mapping[str, Any]],
    label_package_ref: str,
    label_version: str,
    label_sha256: str,
    provenance_record: Mapping[str, Any] | None,
    archived_at: datetime,
    motioncore_record: Mapping[str, Any] | None = None,
    motioncore_required: bool = False,
) -> ArchiveBundle:
    """Validate all three evidence members and build the immutable bundle data."""
    _require_project_id(project_id)
    _require_nonempty_string(mission_uuid, "mission_uuid", prefix="bundle")
    _require_nonempty_string(quality_version, "quality_version", prefix="bundle")
    _require_nonempty_string(episode_id, "episode_id", prefix="bundle")
    _require_nonempty_string(label_package_ref, "label_package_ref", prefix="label_package")
    _require_nonempty_string(label_version, "label_version", prefix="label_package")
    label_sha256 = _require_sha256(label_sha256, "sha256", prefix="label_package")

    report_document, report_bytes, report_sha256 = build_archive_report(
        project_id=project_id,
        episode_index=episode_index,
        episode_id=episode_id,
        quality=quality,
        quality_version=quality_version,
        audit_events=audit_events,
    )
    validate_archive_report(
        report_bytes,
        expected_sha256=report_sha256,
        project_id=project_id,
        episode_index=episode_index,
        episode_id=episode_id,
        quality_version=quality_version,
    )

    if provenance_record is None or not isinstance(provenance_record, Mapping):
        raise ArchiveEvidenceError(
            "provenance: validated provenance document is missing",
            missing_members=("provenance",),
        )
    provenance_document = provenance_record.get("provenance_document")
    provenance_sha256 = provenance_record.get("provenance_sha256")
    if not isinstance(provenance_document, Mapping) or not isinstance(provenance_sha256, str):
        raise ArchiveEvidenceError(
            "provenance: validated provenance document is missing",
            missing_members=("provenance",),
        )
    origin = provenance_record.get("origin")
    if not isinstance(origin, str) or origin == provenance.AssetOrigin.UNCLASSIFIED.value:
        raise ArchiveEvidenceError(
            "provenance: legacy unclassified provenance is not accepted for archive",
            missing_members=("provenance",),
        )
    provenance_payload = validate_provenance_member(
        provenance_document,
        expected_sha256=provenance_sha256,
        expected_origin=origin,
    )
    provenance_bytes = canonical_bytes(provenance_payload)
    provenance_sha256 = _sha256(provenance_bytes)

    report_ref = archive_report_ref(project_id, report_sha256)
    provenance_ref = archive_provenance_ref(project_id, provenance_sha256)
    members: dict[str, Any] = {
        "audit_report": {"ref": report_ref, "sha256": report_sha256},
        "label_package": {
            "ref": label_package_ref,
            "sha256": label_sha256,
            "label_version": label_version,
        },
        "provenance": {"ref": provenance_ref, "sha256": provenance_sha256},
    }
    motioncore_document: dict[str, Any] | None = None
    motioncore_bytes: bytes | None = None
    motioncore_ref: str | None = None
    motioncore_sha256: str | None = None
    if motioncore_required and (
        not isinstance(motioncore_record, Mapping)
        or motioncore_record.get("mode") != "production"
    ):
        raise ArchiveEvidenceError(
            "motioncore: production artifact is missing",
            missing_members=("motioncore",),
        )
    if isinstance(motioncore_record, Mapping) and motioncore_record.get("mode") == "production":
        motioncore_document = _motioncore_archive_document(
            motioncore_record, episode_index=episode_index
        )
        motioncore_bytes = canonical_bytes(motioncore_document)
        motioncore_sha256 = _sha256(motioncore_bytes)
        motioncore_ref = archive_motioncore_ref(project_id, motioncore_sha256)
        members["motioncore"] = {
            "ref": motioncore_ref,
            "sha256": motioncore_sha256,
            "mode": "production",
            "remote_task_id": motioncore_document["lineage"]["remote_task_id"],
        }
    manifest: dict[str, Any] = {
        "schema_version": ARCHIVE_BUNDLE_VERSION,
        "bundle_type": ARCHIVE_BUNDLE_TYPE,
        "project_id": project_id,
        "episode_index": episode_index,
        "episode_id": episode_id,
        "mission_uuid": mission_uuid,
        "archived_at": archived_at.isoformat(),
        "quality_version": quality_version,
        "label_version": label_version,
        "provenance_sha256": provenance_sha256,
        "members": members,
    }
    manifest_bytes = canonical_bytes(manifest)
    bundle_sha256 = _sha256(manifest_bytes)
    bundle_ref = archive_bundle_ref(project_id, bundle_sha256)
    return ArchiveBundle(
        manifest=manifest,
        manifest_bytes=manifest_bytes,
        bundle_ref=bundle_ref,
        bundle_sha256=bundle_sha256,
        report_document=report_document,
        report_bytes=report_bytes,
        report_ref=report_ref,
        report_sha256=report_sha256,
        provenance_document=provenance_payload,
        provenance_bytes=provenance_bytes,
        provenance_ref=provenance_ref,
        provenance_sha256=provenance_sha256,
        label_package_ref=label_package_ref,
        label_version=label_version,
        label_sha256=label_sha256,
        archived_at=archived_at,
        motioncore_document=motioncore_document,
        motioncore_bytes=motioncore_bytes,
        motioncore_ref=motioncore_ref,
        motioncore_sha256=motioncore_sha256,
    )


def _motioncore_archive_document(
    record: Mapping[str, Any], *, episode_index: int
) -> dict[str, Any]:
    if record.get("episode_index") != episode_index:
        raise ArchiveEvidenceError("motioncore: episode index does not match archive scope")
    signals = record.get("signals")
    lineage = record.get("lineage")
    if not isinstance(signals, Mapping) or not signals:
        raise ArchiveEvidenceError("motioncore: production signal values are missing")
    if not isinstance(lineage, Mapping):
        raise ArchiveEvidenceError("motioncore: production lineage is missing")
    for key in ("remote_task_id", "artifact_id", "provenance_ref", "provenance_hash"):
        if not isinstance(lineage.get(key), str) or not lineage[key].strip():
            raise ArchiveEvidenceError(f"motioncore: lineage {key} is missing")
    if not _SHA256_PATTERN.fullmatch(str(lineage["provenance_hash"])):
        raise ArchiveEvidenceError("motioncore: lineage provenance_hash is invalid")
    if lineage.get("mode") != "production":
        raise ArchiveEvidenceError("motioncore: mock artifacts are excluded from production archive evidence")
    return {
        "episode_index": episode_index,
        "mode": "production",
        "signals": dict(signals),
        "lineage": dict(lineage),
    }


def _parse_timestamp(value: object, field: str, *, prefix: str) -> datetime:
    if not isinstance(value, str) or not value:
        raise ArchiveEvidenceError(f"{prefix}: {field} must be an RFC 3339 timestamp")
    candidate = value[:-1] + "+00:00" if value.endswith(("Z", "z")) else value
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as error:
        raise ArchiveEvidenceError(f"{prefix}: {field} must be an RFC 3339 timestamp") from error
    if parsed.tzinfo is None:
        raise ArchiveEvidenceError(f"{prefix}: {field} must include a timezone")
    return parsed


def _validate_manifest_member(
    role: str,
    value: object,
    *,
    project_id: str,
    prefix: str,
) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ArchiveEvidenceError(f"{prefix}: members.{role} must be an object")
    ref = _require_nonempty_string(value.get("ref"), f"members.{role}.ref", prefix=prefix)
    sha = _require_sha256(
        value.get("sha256"), f"members.{role}.sha256", prefix=prefix
    )
    if role == "audit_report" and ref != archive_report_ref(project_id, sha):
        raise ArchiveEvidenceError(f"{prefix}: members.audit_report.ref is not content-addressed")
    if role == "provenance" and ref != archive_provenance_ref(project_id, sha):
        raise ArchiveEvidenceError(f"{prefix}: members.provenance.ref is not content-addressed")
    if role == "motioncore" and ref != archive_motioncore_ref(project_id, sha):
        raise ArchiveEvidenceError(f"{prefix}: members.motioncore.ref is not content-addressed")
    member = {"ref": ref, "sha256": sha}
    if role == "label_package":
        member["label_version"] = _require_nonempty_string(
            value.get("label_version"), "members.label_package.label_version", prefix=prefix
        )
    if role == "motioncore":
        mode = _require_nonempty_string(value.get("mode"), "members.motioncore.mode", prefix=prefix)
        if mode != "production":
            raise ArchiveEvidenceError(f"{prefix}: mock MotionCore member is not valid production evidence")
        member["mode"] = mode
        member["remote_task_id"] = _require_nonempty_string(
            value.get("remote_task_id"), "members.motioncore.remote_task_id", prefix=prefix
        )
    return member


def validate_bundle_manifest(
    data: bytes,
    *,
    expected_sha256: str | None = None,
    project_id: str | None = None,
    episode_index: int | None = None,
    episode_id: str | None = None,
    mission_uuid: str | None = None,
    quality_version: str | None = None,
    label_version: str | None = None,
    provenance_sha256: str | None = None,
    archived_at: datetime | None = None,
) -> dict[str, Any]:
    """Validate a canonical bundle manifest and its bound archive context."""
    prefix = "bundle"
    if expected_sha256 is not None and _sha256(data) != expected_sha256:
        raise ArchiveEvidenceError(f"{prefix}: content hash mismatch")
    try:
        document = _decode_canonical_document(data, prefix=prefix)
    except ArchiveEvidenceError as error:
        message = str(error)
        if not message.startswith(f"{prefix}:"):
            raise ArchiveEvidenceError(f"{prefix}: {message}") from error
        raise
    for field in _MANIFEST_REQUIRED_FIELDS:
        if field not in document:
            raise ArchiveEvidenceError(f"{prefix}: {field} is required")
    if document.get("schema_version") != ARCHIVE_BUNDLE_VERSION:
        raise ArchiveEvidenceError(f"{prefix}: schema_version must be '1.0'")
    if document.get("bundle_type") != ARCHIVE_BUNDLE_TYPE:
        raise ArchiveEvidenceError(f"{prefix}: bundle_type must be 'archive_evidence_bundle'")
    manifest_project = _require_project_id(document.get("project_id"))
    manifest_episode = _require_episode_index(
        document.get("episode_index"), "episode_index", prefix=prefix
    )
    manifest_episode_id = _require_nonempty_string(
        document.get("episode_id"), "episode_id", prefix=prefix
    )
    manifest_mission = _require_nonempty_string(
        document.get("mission_uuid"), "mission_uuid", prefix=prefix
    )
    manifest_quality = _require_nonempty_string(
        document.get("quality_version"), "quality_version", prefix=prefix
    )
    manifest_label = _require_nonempty_string(
        document.get("label_version"), "label_version", prefix=prefix
    )
    manifest_provenance = _require_sha256(
        document.get("provenance_sha256"), "provenance_sha256", prefix=prefix
    )
    manifest_archived_at = _parse_timestamp(
        document.get("archived_at"), "archived_at", prefix=prefix
    )
    members_value = document.get("members")
    if not isinstance(members_value, Mapping):
        raise ArchiveEvidenceError(f"{prefix}: members must be an object")
    member_roles = set(members_value)
    allowed_roles = set(REQUIRED_MEMBER_ROLES) | {"motioncore"}
    if not set(REQUIRED_MEMBER_ROLES).issubset(member_roles) or member_roles - allowed_roles:
        raise ArchiveEvidenceError(
            f"{prefix}: members must contain audit_report, label_package, provenance, and optional motioncore"
        )
    if "motioncore" in members_value and not isinstance(members_value["motioncore"], Mapping):
        raise ArchiveEvidenceError(f"{prefix}: members.motioncore must be an object")
    ordered_roles = list(REQUIRED_MEMBER_ROLES)
    if "motioncore" in member_roles:
        ordered_roles.append("motioncore")
    members = {
        role: _validate_manifest_member(
            role, members_value.get(role), project_id=manifest_project, prefix=prefix
        )
        for role in ordered_roles
    }
    if members["label_package"]["label_version"] != manifest_label:
        raise ArchiveEvidenceError(f"{prefix}: label_version does not match label member")
    if members["provenance"]["sha256"] != manifest_provenance:
        raise ArchiveEvidenceError(f"{prefix}: provenance_sha256 does not match member")
    if project_id is not None and manifest_project != project_id:
        raise ArchiveEvidenceError(f"{prefix}: project_id does not match archive context")
    if episode_index is not None and manifest_episode != episode_index:
        raise ArchiveEvidenceError(f"{prefix}: episode_index does not match archive context")
    if episode_id is not None and manifest_episode_id != episode_id:
        raise ArchiveEvidenceError(f"{prefix}: episode_id does not match archive context")
    if mission_uuid is not None and manifest_mission != mission_uuid:
        raise ArchiveEvidenceError(f"{prefix}: mission_uuid does not match archive context")
    if quality_version is not None and manifest_quality != quality_version:
        raise ArchiveEvidenceError(f"{prefix}: quality_version does not match archive context")
    if label_version is not None and manifest_label != label_version:
        raise ArchiveEvidenceError(f"{prefix}: label_version does not match archive context")
    if provenance_sha256 is not None and manifest_provenance != provenance_sha256:
        raise ArchiveEvidenceError(
            f"{prefix}: provenance_sha256 does not match archive context"
        )
    if archived_at is not None and manifest_archived_at != archived_at:
        raise ArchiveEvidenceError(f"{prefix}: archived_at does not match archive context")
    return document


class ArchiveEvidenceStore:
    """Content-addressed immutable storage for archive evidence artifacts."""

    def __init__(self, artifact_root: Path) -> None:
        self._root = Path(artifact_root).resolve()

    def _target(self, reference: str) -> Path:
        if not isinstance(reference, str) or not reference.strip():
            raise ArchiveEvidenceError("bundle artifact reference is required")
        if reference != reference.strip() or "\x00" in reference or "\\" in reference:
            raise ArchiveEvidenceError(f"invalid bundle artifact reference: {reference!r}")
        candidate = Path(reference)
        if candidate.is_absolute() or ".." in candidate.parts:
            raise ArchiveEvidenceError(f"bundle artifact reference escapes the artifact root: {reference!r}")
        target = (self._root / candidate).resolve()
        if target == self._root or self._root not in target.parents:
            raise ArchiveEvidenceError(f"bundle artifact reference escapes the artifact root: {reference!r}")
        return target

    def _write_immutable(self, reference: str, data: bytes) -> None:
        target = self._target(reference)
        if target.exists():
            try:
                if target.read_bytes() != data:
                    raise ArchiveEvidenceError(
                        f"bundle artifact is immutable: {reference}"
                    )
            except OSError as error:
                raise ArchiveEvidenceError(
                    f"bundle artifact could not be verified: {reference}: {error}"
                ) from error
            return
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
        except FileExistsError:
            try:
                if target.read_bytes() != data:
                    raise ArchiveEvidenceError(
                        f"bundle artifact is immutable: {reference}"
                    )
            except OSError as error:
                raise ArchiveEvidenceError(
                    f"bundle artifact could not be verified: {reference}: {error}"
                ) from error
        except OSError as error:
            raise ArchiveEvidenceError(
                f"bundle artifact could not be written: {reference}: {error}"
            ) from error

    def persist(self, bundle: ArchiveBundle) -> None:
        self._write_immutable(bundle.report_ref, bundle.report_bytes)
        self._write_immutable(bundle.provenance_ref, bundle.provenance_bytes)
        if bundle.motioncore_ref is not None and bundle.motioncore_bytes is not None:
            self._write_immutable(bundle.motioncore_ref, bundle.motioncore_bytes)
        self._write_immutable(bundle.bundle_ref, bundle.manifest_bytes)

    def read_bytes(
        self,
        reference: str,
        *,
        expected_sha256: str | None = None,
        label: str = "bundle artifact",
    ) -> bytes:
        target = self._target(reference)
        try:
            data = target.read_bytes()
        except OSError as error:
            raise ArchiveEvidenceError(
                f"{label}: artifact is missing or unreadable: {reference}"
            ) from error
        if expected_sha256 is not None and (
            not isinstance(expected_sha256, str) or _sha256(data) != expected_sha256
        ):
            raise ArchiveEvidenceError(f"{label}: content hash mismatch for {reference}")
        return data
