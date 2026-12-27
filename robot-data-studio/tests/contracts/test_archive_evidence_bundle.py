"""Contract tests for archive evidence bundle, audit report, and legacy state."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from robot_data_studio.audit import events
from robot_data_studio.projects import archive_evidence
from robot_data_studio.projects.archive_state import (
    ArchiveEntry,
    ArchiveState,
    ArchiveStateStore,
    archive_completeness_summary,
)
from robot_data_studio.quality.models import EpisodeQualityResult

AT = datetime(2026, 12, 17, 1, 2, 3, tzinfo=UTC)
LABEL_VERSION = "a" * 64
LABEL_REF = f"artifacts/label-timeline/label-{LABEL_VERSION}.json"
LABEL_SHA = "b" * 64


def _quality() -> EpisodeQualityResult:
    return EpisodeQualityResult(
        episode_index=0,
        score=0.9,
        status="passed",
        source="auto",
        per_attribute_scores={"visual_quality": 1.0},
        findings=[],
        updated_at=AT,
    )


def _provenance_record(
    *,
    origin: str = "real",
    document: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if document is None:
        document = {
            "schema_version": "1.0",
            "asset_type": "episode",
            "asset_id": "0",
            "source": origin,
            "signals": [
                {"signal": "observation.state", "derivation": "recorded"},
                {"signal": "action", "derivation": "recorded"},
            ],
        }
    data = archive_evidence.canonical_bytes(document)
    return {
        "episode_index": 0,
        "episode_id": "proj-1/ep-0",
        "origin": origin,
        "provenance_sha256": archive_evidence.canonical_bytes(document).hex()[:0]
        or __import__("hashlib").sha256(data).hexdigest(),
        "provenance_ref": "provenance/sidecar.json",
        "provenance_document": document,
    }


def _assemble(
    *,
    provenance_record: dict[str, Any] | None,
    audit_events: list[dict[str, Any]] | None = None,
    archived_at: datetime = AT,
    motioncore_record: dict[str, Any] | None = None,
    motioncore_required: bool = False,
) -> archive_evidence.ArchiveBundle:
    return archive_evidence.assemble_archive_bundle(
        project_id="proj-1",
        episode_index=0,
        episode_id="proj-1/ep-0",
        mission_uuid="mission-1",
        quality_version="quality-rules-v3",
        quality=_quality(),
        audit_events=audit_events or [],
        label_package_ref=LABEL_REF,
        label_version=LABEL_VERSION,
        label_sha256=LABEL_SHA,
        provenance_record=provenance_record,
        archived_at=archived_at,
        motioncore_record=motioncore_record,
        motioncore_required=motioncore_required,
    )


def _motioncore_record(mode: str = "production") -> dict[str, Any]:
    return {
        "episode_index": 0,
        "mode": mode,
        "signals": {"mc.speed": [0.1, 0.2]},
        "lineage": {
            "provenance_ref": "motioncore/task-1/artifact-1",
            "provenance_hash": "c" * 64,
            "remote_task_id": "task-1",
            "artifact_id": "artifact-1",
            "mode": mode,
        },
    }


def test_audit_report_contract_and_determinism() -> None:
    first = archive_evidence.build_archive_report(
        project_id="proj-1",
        episode_index=0,
        episode_id="proj-1/ep-0",
        quality=_quality(),
        quality_version="quality-rules-v3",
        audit_events=[],
    )
    second = archive_evidence.build_archive_report(
        project_id="proj-1",
        episode_index=0,
        episode_id="proj-1/ep-0",
        quality=_quality(),
        quality_version="quality-rules-v3",
        audit_events=[],
    )
    assert first == second
    document, data, digest = first
    assert {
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
    } <= set(document)
    assert document["schema_version"] == "1.0"
    assert document["report_type"] == "archive_audit_report"
    assert archive_evidence.canonical_bytes(document) == data
    assert archive_evidence.validate_archive_report(
        data,
        expected_sha256=digest,
        project_id="proj-1",
        episode_index=0,
        episode_id="proj-1/ep-0",
        quality_version="quality-rules-v3",
    ) == document

    with pytest.raises(archive_evidence.ArchiveEvidenceError, match="project_id"):
        archive_evidence.validate_archive_report(
            data, project_id="other-project"
        )
    pretty = json.dumps(document, indent=2).encode("utf-8")
    with pytest.raises(archive_evidence.ArchiveEvidenceError, match="canonical"):
        archive_evidence.validate_archive_report(pretty)
    malformed = dict(document)
    malformed.pop("audit_events")
    with pytest.raises(archive_evidence.ArchiveEvidenceError, match="audit_events"):
        archive_evidence.validate_archive_report(archive_evidence.canonical_bytes(malformed))


def test_audit_report_preserves_explicit_legacy_view() -> None:
    view = events.validate_legacy_view(
        {
            "view": "legacy",
            "original": {"code": "future_check", "severity": "warn"},
            "taxonomy_status": "legacy-unclassified",
            "missing_fields": ["event_id", "evidence"],
        }
    )
    report_event = {
        "event": events.legacy_view_to_document(view),
        "original": {"code": "future_check", "severity": "warn"},
        "notes": ["legacy view"],
    }
    document, data, digest = archive_evidence.build_archive_report(
        project_id="proj-1",
        episode_index=0,
        episode_id="proj-1/ep-0",
        quality=_quality(),
        quality_version="quality-rules-v3",
        audit_events=[report_event],
    )
    assert document["audit_events"][0]["event"]["view"] == "legacy"
    assert "event_id" not in document["audit_events"][0]["event"]
    archive_evidence.validate_archive_report(data, expected_sha256=digest)


def test_bundle_manifest_and_immutable_storage(tmp_path: Path) -> None:
    provenance = _provenance_record()
    bundle = _assemble(provenance_record=provenance)

    assert bundle.manifest["schema_version"] == "1.0"
    assert bundle.manifest["bundle_type"] == "archive_evidence_bundle"
    assert set(bundle.manifest["members"]) == {
        "audit_report",
        "label_package",
        "provenance",
    }
    assert bundle.manifest["mission_uuid"] == "mission-1"
    assert bundle.manifest["label_version"] == LABEL_VERSION
    assert bundle.manifest["provenance_sha256"] == provenance["provenance_sha256"]
    assert archive_evidence.validate_bundle_manifest(
        bundle.manifest_bytes,
        expected_sha256=bundle.bundle_sha256,
        project_id="proj-1",
        episode_index=0,
        episode_id="proj-1/ep-0",
        mission_uuid="mission-1",
        quality_version="quality-rules-v3",
        label_version=LABEL_VERSION,
        provenance_sha256=provenance["provenance_sha256"],
        archived_at=AT,
    ) == bundle.manifest
    with pytest.raises(archive_evidence.ArchiveEvidenceError, match="mission_uuid"):
        archive_evidence.validate_bundle_manifest(
            bundle.manifest_bytes, mission_uuid="other-mission"
        )

    store = archive_evidence.ArchiveEvidenceStore(tmp_path)
    store.persist(bundle)
    for reference, data in (
        (bundle.report_ref, bundle.report_bytes),
        (bundle.provenance_ref, bundle.provenance_bytes),
        (bundle.bundle_ref, bundle.manifest_bytes),
    ):
        assert (tmp_path / reference).read_bytes() == data
    store.persist(bundle)

    report_path = tmp_path / bundle.report_ref
    report_path.write_bytes(b"tampered")
    with pytest.raises(archive_evidence.ArchiveEvidenceError, match="immutable"):
        store.persist(bundle)
    with pytest.raises(archive_evidence.ArchiveEvidenceError, match="hash mismatch"):
        store.read_bytes(bundle.report_ref, expected_sha256=bundle.report_sha256)


def test_production_motioncore_member_and_mock_exclusion() -> None:
    production = _assemble(
        provenance_record=_provenance_record(),
        motioncore_record=_motioncore_record(),
        motioncore_required=True,
    )
    member = production.manifest["members"]["motioncore"]
    assert member["mode"] == "production"
    assert member["remote_task_id"] == "task-1"
    assert member["sha256"] == __import__("hashlib").sha256(
        production.motioncore_bytes
    ).hexdigest()
    assert production.motioncore_document["lineage"]["artifact_id"] == "artifact-1"
    assert archive_evidence.validate_bundle_manifest(production.manifest_bytes) == production.manifest

    mock = _assemble(
        provenance_record=_provenance_record(),
        motioncore_record=_motioncore_record("mock"),
    )
    assert "motioncore" not in mock.manifest["members"]

    with pytest.raises(archive_evidence.ArchiveEvidenceError) as missing:
        _assemble(
            provenance_record=_provenance_record(),
            motioncore_record=_motioncore_record("mock"),
            motioncore_required=True,
        )
    assert missing.value.missing_members == ("motioncore",)


def test_provenance_validation_and_legacy_missing_are_fail_closed() -> None:
    record = _provenance_record()
    validated = archive_evidence.validate_provenance_member(
        record["provenance_document"],
        expected_sha256=record["provenance_sha256"],
        expected_origin="real",
    )
    assert validated["source"] == "real"

    with pytest.raises(archive_evidence.ArchiveEvidenceError, match="does not match"):
        archive_evidence.validate_provenance_member(
            record["provenance_document"],
            expected_sha256=record["provenance_sha256"],
            expected_origin="synthetic",
        )
    with pytest.raises(archive_evidence.ArchiveEvidenceError, match="hash mismatch"):
        archive_evidence.validate_provenance_member(
            record["provenance_document"],
            expected_sha256="c" * 64,
        )
    invalid_synthetic = {
        "schema_version": "1.0",
        "asset_type": "episode",
        "asset_id": "0",
        "source": "synthetic",
        "signals": [{"signal": "action", "derivation": "recorded"}],
    }
    with pytest.raises(archive_evidence.ArchiveEvidenceError, match="provenance"):
        archive_evidence.validate_provenance_member(
            invalid_synthetic,
            expected_sha256=__import__("hashlib")
            .sha256(archive_evidence.canonical_bytes(invalid_synthetic))
            .hexdigest(),
        )

    with pytest.raises(archive_evidence.ArchiveEvidenceError) as missing:
        _assemble(provenance_record=None)
    assert missing.value.missing_members == ("provenance",)
    legacy = _provenance_record(origin="unclassified")
    with pytest.raises(archive_evidence.ArchiveEvidenceError, match="unclassified"):
        _assemble(provenance_record=legacy)


def test_legacy_archive_entry_and_completeness_summary(tmp_path: Path) -> None:
    state_path = tmp_path / "archive_state.json"
    state_path.write_text(
        json.dumps(
            {
                "mission_uuid": "mission-1",
                "dataset_name": "ds",
                "items": [
                    {
                        "episode_index": 0,
                        "status": "archived",
                        "filename": "ds_ep000000.hdf5",
                        "mission_uuid": "mission-1",
                        "file_uuid": "old-file",
                        "archived_at": "2026-01-01T00:00:00+00:00",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    state = ArchiveStateStore(state_path).load()
    assert state is not None
    legacy = state.items[0]
    assert legacy.bundle_status == "legacy_unverified"
    assert legacy.bundle_ref is None
    assert legacy.bundle_sha256 is None
    assert legacy.missing_members == []

    complete = ArchiveEntry(
        episode_index=1,
        status="archived",
        filename="ds_ep000001.hdf5",
        bundle_ref="projects/proj-1/archive-evidence/bundle.json",
        bundle_sha256="d" * 64,
        bundle_status="complete",
    )
    failed = ArchiveEntry(
        episode_index=2,
        status="failed",
        filename="ds_ep000002.hdf5",
        bundle_status="incomplete",
        bundle_error="label_package: missing",
        missing_members=["label_package"],
    )
    summary = archive_completeness_summary([legacy, complete, failed])
    assert summary == {
        "archived_episodes": 2,
        "complete_bundles": 1,
        "legacy_unverified": 1,
        "artifact_completeness": 0.5,
    }
    assert archive_completeness_summary([failed])["artifact_completeness"] is None
    assert archive_completeness_summary([complete]) == {
        "archived_episodes": 1,
        "complete_bundles": 1,
        "legacy_unverified": 0,
        "artifact_completeness": 1.0,
    }
    assert ArchiveState(items=[legacy, complete, failed])
