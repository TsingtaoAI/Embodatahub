from __future__ import annotations

from pathlib import Path

import pytest
from robot_data_studio.audit import events
from robot_data_studio.labeling.store import TimelinePackageStore
from robot_data_studio.projects.labeling_service import LabelingBoundaryService
from robot_data_studio.quality.audit_adapter import ConvertedFinding

VALID_VERSIONS = {
    "kind": "deterministic",
    "taxonomy_version": "label-timeline-v1",
    "version": "deterministic/deterministic-stage/label-timeline-v1",
}


class _Episode:
    length = 10


class _Reader:
    def __init__(self, root: Path) -> None:
        self.root = root

    def episode(self, episode_index: int) -> _Episode:
        if episode_index not in (0, 1):
            raise KeyError(f"episode {episode_index} does not exist")
        return _Episode()


class _ProjectService:
    def __init__(self, root: Path, findings: list[ConvertedFinding] | None = None) -> None:
        self.reader_instance = _Reader(root)
        self.findings = list(findings or [])

    def project(self, project_id: str) -> object:
        if project_id != "proj":
            raise KeyError(f"unknown project {project_id}")
        return object()

    def reader(self, project_id: str) -> _Reader:
        self.project(project_id)
        return self.reader_instance

    def filter_summary_normalized(self, project_id: str) -> list[ConvertedFinding]:
        self.project(project_id)
        return list(self.findings)


def _timeline(episode_id: str, references: tuple[str, ...]) -> dict[str, object]:
    return {
        "view": "v1",
        "episode_id": episode_id,
        "label_version": "0" * 64,
        "artifact_ref": "artifacts/label-timeline/placeholder.json",
        "producer_identity": "deterministic-stage",
        "canonical_inputs": [f"dataset://{episode_id}/frames"],
        "stages": [{"evidence": {"artifact_ref": reference}} for reference in references],
    }


def _event(episode_id: str, reference: str) -> events.AuditEvent:
    return events.new_event(
        event_id=f"evt-{episode_id}-{reference}",
        dataset_id="proj",
        scope="episode",
        code="state_action_alignment",
        summary="state and action streams drifted",
        detail_target=events.DetailTarget(
            project_id="proj",
            run_id="filter-summary",
            stage_id="state_action_alignment",
            episode_id=episode_id,
        ),
        evidence=(events.ArtifactEvidence(artifact_ref=reference),),
        confidence=0.9,
        limitation="deterministic check",
        producer=events.EventProducer(
            kind="deterministic",
            name="quality-checker",
            version="1.0",
        ),
        created_at="2026-01-01T00:00:00Z",
        episode_id=episode_id,
        start_seconds=0.0,
        end_seconds=1.0,
    )


def _service(
    tmp_path: Path,
    findings: list[ConvertedFinding] | None = None,
) -> tuple[LabelingBoundaryService, TimelinePackageStore, Path]:
    root = tmp_path / "artifacts-root"
    root.mkdir(parents=True)
    projects = _ProjectService(root, findings)
    return LabelingBoundaryService(projects, root), TimelinePackageStore(root), root


def _write(root: Path, reference: str, content: bytes = b"image") -> Path:
    target = root / reference
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return target


def _publish(
    store: TimelinePackageStore,
    episode_id: str,
    references: tuple[str, ...],
) -> str:
    timeline = _timeline(episode_id, references)
    return store.publish(
        timeline,
        producer_identity="deterministic-stage",
        producer_versions=VALID_VERSIONS,
        canonical_inputs=tuple(str(item) for item in timeline["canonical_inputs"]),
    ).reference


def test_reads_recorded_timeline_and_event_evidence_images(tmp_path: Path) -> None:
    timeline_ref = "artifacts/label-timeline/evidence/timeline.png"
    event_ref = "artifacts/events/frame.jpg"
    service, store, root = _service(
        tmp_path,
        [ConvertedFinding(event=_event("ep-0", event_ref), original={"episode_id": "ep-0"})],
    )
    _publish(store, "proj/ep-0", (timeline_ref,))
    _write(root, timeline_ref, b"png-bytes")
    _write(root, event_ref, b"jpeg-bytes")

    timeline_artifact = service.evidence_artifact("proj", 0, timeline_ref)
    assert timeline_artifact.reference == timeline_ref
    assert timeline_artifact.content == b"png-bytes"
    assert timeline_artifact.media_type == "image/png"

    event_artifact = service.evidence_artifact("proj", 0, event_ref)
    assert event_artifact.content == b"jpeg-bytes"
    assert event_artifact.media_type == "image/jpeg"


def test_rejects_unrecorded_foreign_and_missing_references(tmp_path: Path) -> None:
    service, store, root = _service(tmp_path)
    timeline_ref = "artifacts/label-timeline/evidence/ep0.jpg"
    foreign_ref = "artifacts/label-timeline/evidence/ep1.jpg"
    event_ref = "artifacts/events/ep1.png"
    _publish(store, "proj/ep-0", (timeline_ref,))
    _publish(store, "proj/ep-1", (foreign_ref,))
    _write(root, timeline_ref)
    _write(root, foreign_ref)
    _write(root, event_ref)

    unrecorded_ref = "artifacts/label-timeline/evidence/unrecorded.jpg"
    _write(root, unrecorded_ref)
    with pytest.raises(KeyError, match="not recorded"):
        service.evidence_artifact("proj", 0, unrecorded_ref)
    with pytest.raises(KeyError, match="not recorded"):
        service.evidence_artifact("proj", 0, foreign_ref)
    with pytest.raises(KeyError, match="not recorded"):
        service.evidence_artifact("proj", 0, event_ref)

    missing_ref = "artifacts/label-timeline/evidence/missing.webp"
    _publish(store, "proj/ep-0", (missing_ref,))
    with pytest.raises(KeyError, match="not found"):
        service.evidence_artifact("proj", 0, missing_ref)

    with pytest.raises(KeyError, match="episode"):
        service.evidence_artifact("proj", 9, timeline_ref)


def test_rejects_cross_episode_event_evidence(tmp_path: Path) -> None:
    event_ref = "artifacts/events/ep1.png"
    service, _store, root = _service(
        tmp_path,
        [ConvertedFinding(event=_event("ep-1", event_ref), original={"episode_id": "ep-1"})],
    )
    _write(root, event_ref, b"png")
    with pytest.raises(KeyError, match="not recorded"):
        service.evidence_artifact("proj", 0, event_ref)
    artifact = service.evidence_artifact("proj", 1, event_ref)
    assert artifact.media_type == "image/png"


def test_rejects_traversal_and_non_image_references(tmp_path: Path) -> None:
    service, store, root = _service(tmp_path)
    secret = tmp_path / "secret.jpg"
    secret.write_bytes(b"secret")
    json_ref = "artifacts/label-timeline/evidence/note.json"
    _publish(store, "proj/ep-0", (json_ref,))
    _write(root, json_ref, b"{}")

    for reference in (
        "../secret.jpg",
        "artifacts/../../secret.jpg",
        "/etc/passwd",
        "artifacts\\..\\secret.jpg",
        " ",
    ):
        with pytest.raises(ValueError):
            service.evidence_artifact("proj", 0, reference)

    with pytest.raises(ValueError, match="supported image"):
        service.evidence_artifact("proj", 0, json_ref)
    with pytest.raises(ValueError, match="supported image"):
        service.evidence_artifact("proj", 0, "artifacts/events/note.txt")
