from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from robot_data_studio.quality.cross_modal_alignment import CrossModalResult

from apps.api.main import create_app

SAMPLE = Path("data/samples/lerobot-pusht").resolve()
ENDPOINT = "/api/alignment/cross-modal"


@pytest.fixture()
def client_and_project(tmp_path: Path) -> tuple[TestClient, str]:
    client = TestClient(create_app(artifact_root=tmp_path))
    project = client.post("/api/projects", json={"path": str(SAMPLE)}).json()
    return client, project["id"]


def test_cross_modal_api_rejects_malformed_requests_and_invalid_config(
    client_and_project: tuple[TestClient, str],
) -> None:
    client, project_id = client_and_project

    malformed_requests = [
        {"episode_index": 0},
        {"project_id": project_id},
        {"project_id": " ", "episode_index": 0},
        {"project_id": project_id, "episode_index": -1},
        {"project_id": project_id, "episode_index": "0"},
        {"project_id": project_id, "episode_index": 0, "file_path": "/etc/passwd"},
        {"project_id": project_id, "episode_index": 0, "video_path": "videos/x.mp4"},
    ]
    for payload in malformed_requests:
        response = client.post(ENDPOINT, json=payload)
        assert response.status_code == 422, payload

    invalid_configs = [
        {"unknown_field": True},
        {"target_fps": 0},
        {"similarity_threshold": 1.5},
        {"dtw_radius": 0},
        {"device": "tpu"},
        {"interpolation": "spline"},
        {"video_path": "/etc/passwd"},
    ]
    for config in invalid_configs:
        response = client.post(
            ENDPOINT,
            json={
                "project_id": project_id,
                "episode_index": 0,
                "config": config,
            },
        )
        assert response.status_code == 422, config

    missing_project = client.post(
        ENDPOINT,
        json={"project_id": "missing-project", "episode_index": 0},
    )
    assert missing_project.status_code == 404
    missing_episode = client.post(
        ENDPOINT,
        json={"project_id": project_id, "episode_index": 99999},
    )
    assert missing_episode.status_code == 404


def test_cross_modal_api_reports_unavailable_instead_of_fake_success(
    client_and_project: tuple[TestClient, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, project_id = client_and_project
    monkeypatch.setattr(
        "robot_data_studio.quality.filter_service.sample_video_frames",
        lambda *_args, **_kwargs: [],
    )

    response = client.post(
        ENDPOINT,
        json={
            "project_id": project_id,
            "episode_index": 0,
            "config": {
                "enable_vision_tactile": False,
                "enable_action_vision": True,
            },
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "unavailable"
    assert body["project_id"] == project_id
    assert body["episode_index"] == 0
    assert body["modality_pairs"] == []
    assert body["enabled_pairs"] == ["action_vision"]
    assert body["unavailable_pairs"] == ["action_vision"]
    assert body["results"] == {}
    assert body["overall_score"] is None
    assert "decode_failed" in body["reasons"]
    assert "video_evidence_unavailable" in body["reasons"]
    assert body["issues"]
    assert body["limitations"]
    assert not any("请通过清洗流水线" in issue for issue in body["issues"])

    disabled = client.post(
        ENDPOINT,
        json={
            "project_id": project_id,
            "episode_index": 0,
            "config": {"enable_cross_modal": False},
        },
    )
    assert disabled.status_code == 200
    disabled_body = disabled.json()
    assert disabled_body["status"] == "unavailable"
    assert disabled_body["modality_pairs"] == []
    assert disabled_body["results"] == {}
    assert disabled_body["overall_score"] is None
    assert "cross_modal_disabled" in disabled_body["reasons"]

    no_pairs = client.post(
        ENDPOINT,
        json={
            "project_id": project_id,
            "episode_index": 0,
            "config": {
                "enable_vision_tactile": False,
                "enable_action_vision": False,
                "enable_audio_text": False,
            },
        },
    )
    assert no_pairs.status_code == 200
    no_pairs_body = no_pairs.json()
    assert no_pairs_body["status"] == "unavailable"
    assert "no_cross_modal_pairs" in no_pairs_body["reasons"]


def _stub_video_and_action(monkeypatch: pytest.MonkeyPatch) -> None:
    frames = [np.zeros((4, 4, 3), dtype=np.uint8) for _ in range(32)]
    monkeypatch.setattr(
        "robot_data_studio.quality.filter_service.sample_video_frames",
        lambda *_args, **_kwargs: frames,
    )

    def fake_action(self, joint_positions, video_timestamps, joint_timestamps):
        del self, joint_timestamps
        return CrossModalResult(
            modality_pair="action_vision",
            source_count=len(joint_positions),
            target_count=len(video_timestamps),
            similarity_matrix=np.ones(
                (len(joint_positions), len(video_timestamps)),
                dtype=np.float32,
            ),
            mean_similarity=0.95,
            alignment_score=0.95,
            matched_pairs=[{"source_idx": 0, "target_idx": 0, "similarity": 0.95}],
        )

    monkeypatch.setattr(
        "robot_data_studio.quality.cross_modal_alignment.CrossModalAligner.align_action_vision",
        fake_action,
    )


def test_cross_modal_api_partial_evidence_is_not_reported_as_full_success(
    client_and_project: tuple[TestClient, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, project_id = client_and_project
    _stub_video_and_action(monkeypatch)

    response = client.post(
        ENDPOINT,
        json={
            "project_id": project_id,
            "episode_index": 0,
            "config": {
                "enable_vision_tactile": True,
                "enable_action_vision": True,
            },
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "partial"
    assert body["modality_pairs"] == ["action_vision"]
    assert body["unavailable_pairs"] == ["vision_tactile"]
    assert body["overall_score"] is None
    assert set(body["results"]) == {"action_vision"}
    result = body["results"]["action_vision"]
    assert result["source_count"] == 161
    assert result["target_count"] == 32
    assert result["mean_similarity"] == 0.95
    assert result["alignment_score"] == 0.95
    assert result["matched_pairs"] == [
        {"source_idx": 0, "target_idx": 0, "similarity": 0.95}
    ]
    assert "tactile_evidence_unavailable" in body["reasons"]
    assert body["limitations"]
    assert any(
        "tactile" in issue.lower() or "读" in issue or "证据" in issue
        for issue in body["issues"] + body["limitations"]
    )
    assert "tactile_evidence_unavailable" in body["unavailable_checks"].get(
        "vision_tactile", []
    )


def test_cross_modal_api_returns_computed_success_report(
    client_and_project: tuple[TestClient, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, project_id = client_and_project
    _stub_video_and_action(monkeypatch)

    response = client.post(
        ENDPOINT,
        json={
            "project_id": project_id,
            "episode_index": 0,
            "config": {
                "enable_vision_tactile": False,
                "enable_action_vision": True,
            },
        },
    )

    assert response.status_code == 200
    body = response.json()
    expected_fields = {
        "status",
        "project_id",
        "episode_index",
        "modality_pairs",
        "enabled_pairs",
        "unavailable_pairs",
        "results",
        "overall_score",
        "issues",
        "recommendations",
        "limitations",
        "reasons",
        "available_checks",
        "unavailable_checks",
        "parameters",
    }
    assert expected_fields <= set(body)
    assert body["status"] == "success"
    assert body["modality_pairs"] == ["action_vision"]
    assert body["enabled_pairs"] == ["action_vision"]
    assert body["unavailable_pairs"] == []
    assert body["overall_score"] == 0.95
    assert body["results"]["action_vision"]["source_count"] == 161
    assert body["results"]["action_vision"]["target_count"] == 32
    assert body["limitations"] == []
    assert body["reasons"] == []
    assert "action_vision" in body["available_checks"]
