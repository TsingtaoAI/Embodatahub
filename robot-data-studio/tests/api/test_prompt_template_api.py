from __future__ import annotations

import hashlib
import json
from pathlib import Path

from fastapi.testclient import TestClient
from robot_data_studio.labeling.models import ProducerDeclaration
from robot_data_studio.projects.labeling_vlm import (
    LabelTimelineSemanticResult,
    LabelTimelineVlmAdapter,
)

from apps.api.main import create_app
from tests.lerobot.test_reader import write_agibot_v2_episode_fixture


def test_prompt_template_api_registers_lifecycle_and_binds_labeling_run(
    tmp_path: Path, monkeypatch
) -> None:
    client = TestClient(create_app(artifact_root=tmp_path / "artifacts"))
    dataset = write_agibot_v2_episode_fixture(tmp_path / "dataset")
    project_response = client.post(
        "/api/projects",
        json={"path": str(dataset), "format_hint": "lerobot_v2_1"},
    )
    assert project_response.status_code == 201, project_response.text
    project = project_response.json()
    project_id = project["id"]
    base = f"/api/projects/{project_id}/prompt-templates"
    episode_url = f"/api/projects/{project_id}/episodes/0/label-timeline"
    content = "Use the registered project prompt for this labeling run."
    observed_prompts: list[str] = []

    settings = client.get(f"/api/projects/{project_id}/vlm-settings").json()
    settings.update({"enabled": True, "model_version": "model-v1"})
    updated = client.patch(
        f"/api/projects/{project_id}/vlm-settings", json=settings
    )
    assert updated.status_code == 200, updated.text

    def fake_analyze(adapter: LabelTimelineVlmAdapter) -> LabelTimelineSemanticResult:
        observed_prompts.append(adapter._settings.prompt)
        producer = ProducerDeclaration(
            name="label-timeline-vlm",
            kind="model",
            inputs=("frame",),
            output="stage labels",
            confidence_semantics="model-reported confidence",
            source="test",
            model=adapter._settings.model,
            model_version=adapter._settings.model_version,
            prompt_version="unbound",
        )
        return LabelTimelineSemanticResult(available=True, producer=producer)

    monkeypatch.setattr(LabelTimelineVlmAdapter, "analyze", fake_analyze)
    missing = client.post(episode_url)
    assert missing.status_code == 400
    assert "no active version" in missing.json()["detail"]
    assert client.get(episode_url).status_code == 404

    registered = client.post(
        base,
        json={
            "template_id": "label-timeline-vlm",
            "version": "1.0.0",
            "content": content,
        },
    )
    assert registered.status_code == 201, registered.text
    revision = registered.json()
    assert revision["content_hash"] == hashlib.sha256(content.encode()).hexdigest()
    assert revision["status"] == "registered"
    assert revision["created_by"]

    # Prompt activation is gated by a passing frozen golden evaluation.
    gates_path = (
        tmp_path
        / "artifacts"
        / "projects"
        / project_id
        / "governance"
        / "model-governance"
        / "gates.json"
    )
    gates_path.parent.mkdir(parents=True, exist_ok=True)
    gates_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "gates": [
                    {
                        "gate_id": "gate-1.0.0",
                        "candidate_version": "1.0.0",
                        "status": "passed",
                        "corpus_status": "available",
                    }
                ],
                "audits": [],
            }
        ),
        encoding="utf-8",
    )

    activate = client.post(
        f"{base}/label-timeline-vlm/versions/1.0.0/activate"
    )
    assert activate.status_code == 200, activate.text
    assert activate.json()["status"] == "active"

    produced = client.post(episode_url)
    assert produced.status_code == 201, produced.text
    assert observed_prompts == [content]
    artifact_versions = produced.json()["artifact"]["producer_versions"]
    assert artifact_versions["prompt_version"] == "1.0.0"
    assert artifact_versions["prompt_template"] == {
        "template_id": "label-timeline-vlm",
        "version": "1.0.0",
        "content_hash": revision["content_hash"],
    }

    unknown = client.get(f"{base}/missing/versions/1.0.0")
    assert unknown.status_code == 404
    conflict = client.post(
        base,
        json={
            "template_id": "label-timeline-vlm",
            "version": "1.0.0",
            "content": "changed content",
        },
    )
    assert conflict.status_code == 409
