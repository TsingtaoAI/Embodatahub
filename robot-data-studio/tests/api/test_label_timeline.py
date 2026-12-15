from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from robot_data_studio.labeling.generator import MistakeObservation
from robot_data_studio.labeling.instructions import SemanticVerdict
from robot_data_studio.labeling.models import EvidenceRef, ProducerDeclaration, Recovery
from robot_data_studio.projects.labeling_service import (
    LabelingBoundaryService,
    LabelTimelineSemanticResult,
)

from apps.api.main import create_app

SAMPLE = Path("data/samples/lerobot-pusht").resolve()


def _create_project(client: TestClient) -> str:
    response = client.post("/api/projects", json={"path": str(SAMPLE)})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_produce_read_replay_and_legacy_view(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project_id = _create_project(client)
    base = f"/api/projects/{project_id}/episodes/0"

    before = client.get(f"{base}/subtasks/legacy")
    assert before.status_code == 200
    original_subtasks = before.json()["subtasks"]

    produced = client.post(f"{base}/label-timeline")
    assert produced.status_code == 201, produced.text
    body = produced.json()
    assert body["timeline"]["view"] == "v1"
    assert body["timeline"]["label_version"] == body["label_version"]
    assert body["reference"].startswith("artifacts/label-timeline/label-")
    assert body["artifact"]["timeline"]["episode_id"] == f"{project_id}/ep-0"
    assert body["evidence_paths"] == []

    read = client.get(f"{base}/label-timeline")
    assert read.status_code == 200
    assert read.json()["label_version"] == body["label_version"]
    assert read.json()["stages"] == body["timeline"]["stages"]

    replay = client.post(f"{base}/label-timeline/replay", json={})
    assert replay.status_code == 200, replay.text
    replay_body = replay.json()
    assert replay_body["replay"]["available"] is True
    assert replay_body["reference"].startswith("artifacts/label-timeline/label-")
    assert replay_body["current_ref"] == body["reference"]
    assert "available" in replay_body["semantic"]

    after = client.get(f"{base}/subtasks/legacy")
    assert after.status_code == 200
    legacy = after.json()
    assert legacy["view"] == "legacy"
    assert legacy["subtasks"] == original_subtasks
    assert "confidence" in legacy["missing_v1_fields"]


def test_read_without_a_timeline_is_404(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project_id = _create_project(client)
    response = client.get(f"/api/projects/{project_id}/episodes/0/label-timeline")
    assert response.status_code == 404


def test_production_endpoint_uses_model_semantics_and_exports_evidence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project_id = _create_project(client)
    base = f"/api/projects/{project_id}/episodes/0"

    artifact_ref = "artifacts/label-timeline/evidence/produced.jpg"
    target = tmp_path / artifact_ref
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"evidence")
    producer = ProducerDeclaration(
        name="test-vlm",
        kind="model",
        inputs=("frame",),
        output="semantics",
        confidence_semantics="model confidence",
        source="test",
        model="test-model",
        model_version="v1",
        prompt_version="p1",
    )
    evidence = EvidenceRef(start_frame=1, end_frame=2, start_seconds=0.1, end_seconds=0.2)
    semantic = LabelTimelineSemanticResult(
        available=True,
        producer=producer,
        verdicts={
            "task-0": SemanticVerdict("match", "visible cup placement", 0.85, evidence)
        },
        mistakes=(
            MistakeObservation(
                "slip",
                1,
                2,
                0.1,
                0.2,
                evidence,
                0.8,
                "cup slipped",
                Recovery(2, 3, 0.2, 0.3, evidence),
            ),
        ),
        score=(0.8, "task completed"),
    )
    monkeypatch.setattr(
        LabelingBoundaryService,
        "_semantic_result",
        lambda self, project_id, episode_index, anchors, frames, declarations: semantic,
    )
    monkeypatch.setattr(
        LabelingBoundaryService,
        "_episode_event_ids",
        lambda self, project_id, episode_index: ("evt-semantic",),
    )
    monkeypatch.setattr(
        LabelingBoundaryService,
        "_known_event_ids",
        lambda self, project_id: {"evt-semantic"},
    )
    monkeypatch.setattr(
        LabelingBoundaryService,
        "_write_thumbnail",
        lambda self, video_path, timestamp, cache: artifact_ref,
    )

    response = client.post(f"{base}/label-timeline")
    assert response.status_code == 201, response.text
    body = response.json()
    timeline = body["timeline"]

    assert [item["verdict"] for item in timeline["instruction_verifications"]] == ["match"]
    assert [item["type"] for item in timeline["mistakes"]] == ["slip"]
    assert timeline["mistakes"][0]["recovery"]["end_frame"] == 3
    assert timeline["execution_score"]["value"] == 0.8
    assert timeline["execution_score"]["producer_name"] == "test-vlm"
    assert timeline["linked_event_ids"] == ["evt-semantic"]
    assert artifact_ref in body["evidence_paths"]
    assert all(
        item["evidence"]["artifact_ref"] == artifact_ref
        for item in timeline["stages"] + timeline["mistakes"]
    )

    replay = client.post(f"{base}/label-timeline/replay", json={"model_version": "missing"})
    assert replay.status_code == 200, replay.text
    assert replay.json()["replay"]["available"] is False
