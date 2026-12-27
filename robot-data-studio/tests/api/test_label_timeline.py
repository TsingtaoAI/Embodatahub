from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from robot_data_studio.labeling.generator import MistakeObservation
from robot_data_studio.labeling.instructions import SemanticVerdict
from robot_data_studio.labeling.models import EvidenceRef, ProducerDeclaration, Recovery
from robot_data_studio.labeling.operator_registry import OperatorNotFound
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
    assert "object_states" not in body["timeline"]
    assert "target_frames" not in body["timeline"]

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
        name="label-timeline-vlm",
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
        lambda self, project_id, episode_index, anchors, frames, declarations, dense_scopes=(), execution_binding=None: semantic,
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
    assert timeline["execution_score"]["producer_name"] == "label-timeline-vlm"
    assert timeline["linked_event_ids"] == ["evt-semantic"]
    assert artifact_ref in body["evidence_paths"]
    provenance = body["artifact"]["producer_versions"]
    assert provenance["operator"] == {
        "operator_id": "label-timeline-vlm",
        "manifest_version": "1.0.0",
    }
    assert provenance["model_version"] == "v1"
    assert provenance["prompt_version"] == "p1"
    assert provenance["input_scope"]["episode_id"] == f"{project_id}/ep-0"
    assert provenance["input_scope"]["frame_start"] == 0
    assert provenance["input_scope"]["frame_end"] > 0
    assert all(
        item["evidence"]["artifact_ref"] == artifact_ref
        for item in timeline["stages"] + timeline["mistakes"]
    )

    replay = client.post(f"{base}/label-timeline/replay", json={"model_version": "missing"})
    assert replay.status_code == 200, replay.text
    assert replay.json()["replay"]["available"] is False


def test_manifest_refusal_happens_before_vlm_adapter_call(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project_id = _create_project(client)
    base = f"/api/projects/{project_id}/episodes/0"
    calls = 0

    def reject_vlm(self, project_id: str, operator_id: str, *, version: str = "1.0.0") -> dict:
        if operator_id == "label-timeline-vlm":
            raise OperatorNotFound("label-timeline-vlm@1.0.0 is inactive")
        return original_resolve(self, project_id, operator_id, version=version)

    def call_vlm(*args, **kwargs):
        nonlocal calls
        calls += 1
        raise AssertionError("VLM adapter must not run after manifest refusal")

    original_resolve = LabelingBoundaryService._resolve_operator
    monkeypatch.setattr(LabelingBoundaryService, "_resolve_operator", reject_vlm)
    monkeypatch.setattr(LabelingBoundaryService, "_semantic_result", call_vlm)

    response = client.post(f"{base}/label-timeline")
    assert response.status_code == 404
    assert calls == 0


def test_requested_dense_scopes_are_published_with_operator_provenance(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project_id = _create_project(client)
    base = f"/api/projects/{project_id}/episodes/0"
    evidence_ref = "artifacts/label-timeline/evidence/dense.jpg"
    evidence_path = tmp_path / evidence_ref
    evidence_path.parent.mkdir(parents=True, exist_ok=True)
    evidence_path.write_bytes(b"dense evidence")
    producer = ProducerDeclaration(
        name="label-timeline-vlm",
        kind="model",
        inputs=("frame",),
        output="dense annotations",
        confidence_semantics="model confidence",
        source="test",
        model="test-model",
        model_version="v1",
        prompt_version="p1",
    )
    semantic = LabelTimelineSemanticResult(
        available=True,
        producer=producer,
        object_states=(
            {
                "object_id": "cup-1",
                "category": "grasp_target",
                "transitions": [
                    {
                        "from_state": "on table",
                        "to_state": "held",
                        "start_frame": 0,
                        "end_frame": 1,
                        "confidence": 0.8,
                        "reason": "cup visibly moves into the gripper",
                    }
                ],
            },
        ),
        target_frames=(
            {
                "object_id": "cup-1",
                "kind": "first_target",
                "status": "recorded",
                "frame": 0,
                "confidence": 0.9,
                "reason": "cup first appears as the grasp target",
            },
        ),
    )
    monkeypatch.setattr(
        LabelingBoundaryService,
        "_semantic_result",
        lambda self, project_id, episode_index, anchors, frames, declarations, dense_scopes=(), execution_binding=None: semantic,
    )
    monkeypatch.setattr(
        LabelingBoundaryService,
        "_write_thumbnail",
        lambda self, video_path, timestamp, cache: evidence_ref,
    )

    response = client.post(
        f"{base}/label-timeline",
        json={"dense_scopes": ["object_states", "target_frames"]},
    )

    assert response.status_code == 201, response.text
    body = response.json()
    timeline = body["timeline"]
    assert timeline["object_states"][0]["object_id"] == "cup-1"
    transition = timeline["object_states"][0]["transitions"][0]
    assert transition["status"] == "indeterminate"
    assert transition["producer"]["name"] == "label-timeline-vlm"
    assert transition["evidence"]["artifact_ref"] == evidence_ref
    assert timeline["target_frames"][0]["frame"] == 0
    assert body["artifact"]["producer_versions"]["operator"] == {
        "operator_id": "label-timeline-vlm",
        "manifest_version": "1.0.0",
    }


def test_dense_scope_failure_does_not_publish_partial_package(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project_id = _create_project(client)
    base = f"/api/projects/{project_id}/episodes/0"
    producer = ProducerDeclaration(
        name="label-timeline-vlm",
        kind="model",
        inputs=("frame",),
        output="dense annotations",
        confidence_semantics="model confidence",
        source="test",
        model="test-model",
        model_version="v1",
        prompt_version="p1",
    )
    semantic = LabelTimelineSemanticResult(available=True, producer=producer)
    monkeypatch.setattr(
        LabelingBoundaryService,
        "_semantic_result",
        lambda self, project_id, episode_index, anchors, frames, declarations, dense_scopes=(), execution_binding=None: semantic,
    )

    response = client.post(f"{base}/label-timeline", json={"dense_scopes": ["object_states"]})

    assert response.status_code == 400
    assert client.get(f"{base}/label-timeline").status_code == 404
