from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from apps.api.main import create_app

SAMPLE = Path("data/samples/lerobot-pusht").resolve()


def test_motioncore_signal_registration_import_rejection_and_read(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project_response = client.post("/api/projects", json={"path": str(SAMPLE)})
    assert project_response.status_code == 201, project_response.text
    project_id = project_response.json()["id"]
    collection = f"/api/projects/{project_id}/motioncore/signals"
    episode = f"/api/projects/{project_id}/episodes/0/motioncore/signals"

    invalid_registration = client.post(
        collection,
        json={"name": "action", "value_type": "scalar", "derivation": "recorded"},
    )
    assert invalid_registration.status_code == 400
    registered = client.post(
        collection,
        json={"name": "mc.speed", "value_type": "scalar", "derivation": "estimated"},
    )
    assert registered.status_code == 201, registered.text

    lineage = {
        "provenance_ref": "motioncore/task-1/artifact-1",
        "provenance_hash": "a" * 64,
        "remote_task_id": "task-1",
        "artifact_id": "artifact-1",
        "mode": "production",
    }
    rejected = client.post(
        f"/api/projects/{project_id}/motioncore/signals/import",
        json={
            "episode_index": 0,
            "signals": [
                {"name": "mc.speed", "values": [1.0] * 161},
                {"name": "mc.unregistered", "values": [2.0] * 161},
            ],
            "lineage": lineage,
        },
    )
    assert rejected.status_code == 400
    assert client.get(episode).json()["signals"] == {}

    imported = client.post(
        f"/api/projects/{project_id}/motioncore/signals/import",
        json={
            "episode_index": 0,
            "signals": [{"name": "mc.speed", "values": [0.25] * 161}],
            "lineage": lineage,
        },
    )
    assert imported.status_code == 201, imported.text
    assert imported.json()["mode"] == "production"
    assert client.get(episode).json()["signals"]["mc.speed"][0] == 0.25
    frames = client.get(f"/api/projects/{project_id}/episodes/0/frames")
    assert frames.status_code == 200
    assert frames.json()[0]["derived_signals"] == {"mc.speed": 0.25}
