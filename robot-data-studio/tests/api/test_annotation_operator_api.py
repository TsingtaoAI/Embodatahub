from pathlib import Path

from fastapi.testclient import TestClient

from apps.api.main import create_app
from tests.lerobot.test_reader import write_agibot_v2_episode_fixture


def _manifest() -> dict:
    from tests.quality.test_annotation_operator_registry import manifest

    return manifest()


def test_operator_registry_routes_list_register_read_and_toggle(tmp_path: Path) -> None:
    sample = write_agibot_v2_episode_fixture(tmp_path / "dataset")
    client = TestClient(create_app(artifact_root=tmp_path / "artifacts"))
    project = client.post(
        "/api/projects", json={"path": str(sample), "format_hint": "lerobot_v2_1"}
    ).json()
    root = f"/api/projects/{project['id']}/annotation-operators"

    initial = client.get(root)
    assert initial.status_code == 200
    assert {item["operator_id"] for item in initial.json()["operators"]} >= {
        "deterministic-stage",
        "label-timeline-vlm",
    }

    created = client.post(root, json=_manifest())
    assert created.status_code == 201
    assert created.json()["active"] is False
    assert created.json()["manifest_complete"] is True
    assert created.json()["capabilities"]["signal"] is True
    version_path = f"{root}/test-stage/versions/1.2.0"
    resolved = client.get(version_path).json()
    assert resolved["manifest"]["operator_id"] == "test-stage"
    assert resolved["manifest_complete"] is True
    resolver_path = f"{version_path}/resolve"
    inactive = client.post(resolver_path, json={"input_types": ["signal"]})
    assert inactive.status_code == 404
    assert client.post(f"{version_path}/activate").json()["active"] is True
    accepted = client.post(resolver_path, json={"input_types": ["signal"]})
    assert accepted.status_code == 200
    rejected = client.post(resolver_path, json={"input_types": ["visual"]})
    assert rejected.status_code == 400
    assert client.post(f"{version_path}/deactivate").json()["active"] is False
    inactive_again = client.post(resolver_path, json={"input_types": ["signal"]})
    assert inactive_again.status_code == 404

    invalid = client.post(root, json={**_manifest(), "inputs": []})
    assert invalid.status_code == 400
    collision = client.post(
        root, json={**_manifest(), "description": "different version meaning"}
    )
    assert collision.status_code == 409
