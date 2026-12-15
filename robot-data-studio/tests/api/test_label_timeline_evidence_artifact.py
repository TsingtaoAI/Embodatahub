from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from robot_data_studio.labeling.store import TimelinePackageStore
from robot_data_studio.projects.labeling_service import LabelingBoundaryService
from robot_data_studio.projects.service import ProjectService

from apps.api.main import create_app

SAMPLE = Path("data/samples/lerobot-pusht").resolve()
VALID_VERSIONS = {
    "kind": "deterministic",
    "taxonomy_version": "label-timeline-v1",
    "version": "deterministic/deterministic-stage/label-timeline-v1",
}


def _create_project(client: TestClient) -> str:
    response = client.post("/api/projects", json={"path": str(SAMPLE)})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _write(root: Path, reference: str, content: bytes) -> Path:
    target = root / reference
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return target


def _produce_with_artifact(
    client: TestClient,
    base: str,
    artifact_root: Path,
    reference: str,
    content: bytes = b"image-bytes",
) -> None:
    _write(artifact_root, reference, content)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            LabelingBoundaryService,
            "_write_thumbnail",
            lambda self, video_path, timestamp, cache: reference,
        )
        patch.setattr(
            ProjectService,
            "persist_timeline_summary",
            lambda self, project_id, episode_index, summary: {
                "status": "skipped",
                "reason": "test",
            },
        )
        produced = client.post(f"{base}/label-timeline")
    assert produced.status_code == 201, produced.text


def _write_filter_summary(
    artifact_root: Path,
    project_id: str,
    episode_id: str,
    reference: str,
) -> None:
    path = artifact_root / "projects" / project_id / "filter_summary.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "episodes": [
                    {
                        "episode_index": 0,
                        "episode_id": episode_id,
                        "critical_findings": [
                            {
                                "code": "state_action_alignment",
                                "severity": "warn",
                                "message": "state and action streams drifted",
                                "episode_id": episode_id,
                                "stage_id": "state_action_alignment",
                                "created_at": "2026-01-01T00:00:00Z",
                                "confidence": 0.9,
                                "limitation": "deterministic check",
                                "producer": {
                                    "kind": "deterministic",
                                    "name": "quality-checker",
                                    "version": "1.0",
                                },
                                "evidence": [
                                    {
                                        "kind": "artifact",
                                        "artifact_ref": reference,
                                    }
                                ],
                            }
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )


def test_serves_recorded_timeline_and_event_evidence_artifacts(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project_id = _create_project(client)
    base = f"/api/projects/{project_id}/episodes/0"
    timeline_ref = "artifacts/label-timeline/evidence/timeline.png"
    event_ref = "artifacts/events/frame.jpg"
    _produce_with_artifact(client, base, tmp_path, timeline_ref, b"timeline-png")
    _write(tmp_path, event_ref, b"event-jpeg")
    _write_filter_summary(tmp_path, project_id, "ep-0", event_ref)

    timeline_response = client.get(f"{base}/evidence/artifact", params={"reference": timeline_ref})
    assert timeline_response.status_code == 200, timeline_response.text
    assert timeline_response.headers["content-type"] == "image/png"
    assert timeline_response.content == b"timeline-png"
    assert timeline_response.headers["cache-control"] == "private, max-age=3600"

    event_response = client.get(f"{base}/evidence/artifact", params={"reference": event_ref})
    assert event_response.status_code == 200, event_response.text
    assert event_response.headers["content-type"] == "image/jpeg"
    assert event_response.content == b"event-jpeg"


def test_rejects_unrecorded_missing_traversal_and_non_image_references(
    tmp_path: Path,
) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project_id = _create_project(client)
    base = f"/api/projects/{project_id}/episodes/0"
    timeline_ref = "artifacts/label-timeline/evidence/timeline.png"
    _produce_with_artifact(client, base, tmp_path, timeline_ref)

    unrecorded_ref = "artifacts/unrecorded.jpg"
    _write(tmp_path, unrecorded_ref, b"jpg")
    response = client.get(f"{base}/evidence/artifact", params={"reference": unrecorded_ref})
    assert response.status_code == 404

    (tmp_path / timeline_ref).unlink()
    response = client.get(f"{base}/evidence/artifact", params={"reference": timeline_ref})
    assert response.status_code == 404

    (tmp_path / "secret.jpg").write_bytes(b"secret")
    for reference in ("../secret.jpg", "/etc/passwd", "artifacts\\..\\secret.jpg"):
        response = client.get(f"{base}/evidence/artifact", params={"reference": reference})
        assert response.status_code == 400, response.text

    non_image_ref = "artifacts/label-timeline/evidence/note.json"
    _write(tmp_path, non_image_ref, b"{}")
    response = client.get(f"{base}/evidence/artifact", params={"reference": non_image_ref})
    assert response.status_code == 400, response.text
    response = client.get(
        f"{base}/evidence/artifact", params={"reference": "artifacts/events/note.txt"}
    )
    assert response.status_code == 400, response.text


def test_rejects_foreign_and_cross_episode_evidence_references(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project_id = _create_project(client)
    base = f"/api/projects/{project_id}/episodes/0"
    foreign_ref = "artifacts/label-timeline/evidence/foreign.jpg"
    _produce_with_artifact(client, base, tmp_path, "artifacts/label-timeline/evidence/own.png")
    _write(tmp_path, foreign_ref, b"jpg")
    store = TimelinePackageStore(tmp_path)
    store.publish(
        {
            "view": "v1",
            "episode_id": "other-project/ep-0",
            "label_version": "0" * 64,
            "artifact_ref": "artifacts/label-timeline/placeholder.json",
            "producer_identity": "deterministic-stage",
            "canonical_inputs": ["dataset://other-project/ep-0/frames"],
            "stages": [{"evidence": {"artifact_ref": foreign_ref}}],
        },
        producer_identity="deterministic-stage",
        producer_versions=VALID_VERSIONS,
        canonical_inputs=("dataset://other-project/ep-0/frames",),
    )
    response = client.get(f"{base}/evidence/artifact", params={"reference": foreign_ref})
    assert response.status_code == 404

    event_ref = "artifacts/events/other-episode.jpg"
    _write(tmp_path, event_ref, b"jpg")
    _write_filter_summary(tmp_path, project_id, "ep-1", event_ref)
    response = client.get(f"{base}/evidence/artifact", params={"reference": event_ref})
    assert response.status_code == 404
