from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from robot_data_studio.identity import Actor

from apps.api.main import create_app
from tests.conftest import ADMIN_ACTOR, MEMBER_ACTOR

SAMPLE = Path("data/samples/lerobot-pusht").resolve()
OTHER_ACTOR = Actor(
    uuid="test-other-uuid", name="路人", email="other@test.local", role="USER", anonymous=False
)


def _client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(artifact_root=tmp_path / "artifacts"))


def _create_project(client: TestClient) -> str:
    response = client.post("/api/projects", json={"path": str(SAMPLE)})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_governance_routes_reject_unauthenticated_calls(
    tmp_path: Path, as_anonymous
) -> None:
    client = _client(tmp_path)
    read = client.get("/api/projects/any-project/episodes/0/arbitration")
    assert read.status_code == 401
    write = client.post(
        "/api/projects/any-project/review-queue",
        json={"confirmation": {"action": "create_review_queue_item", "target": "x"}},
    )
    assert write.status_code == 401


def test_governance_routes_enforce_project_isolation(
    tmp_path: Path, as_actor
) -> None:
    client = _client(tmp_path)
    as_actor(ADMIN_ACTOR)
    marked = client.post(
        "/api/ownership",
        json={
            "path": str(SAMPLE),
            "owner_email": MEMBER_ACTOR.email,
            "visibility": "private",
        },
    )
    assert marked.status_code == 200, marked.text

    as_actor(MEMBER_ACTOR)
    response = client.post("/api/projects", json={"path": str(SAMPLE)})
    assert response.status_code == 201, response.text
    project_id = response.json()["id"]
    assert (
        client.get(f"/api/projects/{project_id}/episodes/0/arbitration").status_code
        == 200
    )

    as_actor(OTHER_ACTOR)
    denied = client.get(f"/api/projects/{project_id}/episodes/0/arbitration")
    assert denied.status_code == 403
    assert client.get(
        f"/api/projects/{project_id}/review-queue"
    ).status_code == 403

    as_actor(ADMIN_ACTOR)
    assert (
        client.get(f"/api/projects/{project_id}/episodes/0/arbitration").status_code
        == 200
    )
    assert (
        client.get("/api/projects/unknown-project/episodes/0/arbitration").status_code
        == 404
    )


def test_governance_routes_map_invalid_parameters_to_structured_422(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)

    negative = client.get(f"/api/projects/{project_id}/episodes/-1/arbitration")
    assert negative.status_code == 422
    body = negative.json()
    assert body["error"] == "validation_error"
    assert body["field"] == "episode_index"
    assert body["detail"]["message"]

    non_integer = client.get(f"/api/projects/{project_id}/episodes/abc/arbitration")
    assert non_integer.status_code == 422
    assert non_integer.json()["error"] == "validation_error"

    invalid_queue_filter = client.get(
        f"/api/projects/{project_id}/review-queue", params={"status": "bogus"}
    )
    assert invalid_queue_filter.status_code == 422
    assert invalid_queue_filter.json()["field"] == "status"


def test_governance_routes_map_unavailable_store_to_structured_409(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    corrupt = (
        tmp_path
        / "artifacts"
        / "projects"
        / project_id
        / "governance"
        / "arbitration"
        / "episode-0.json"
    )
    corrupt.parent.mkdir(parents=True, exist_ok=True)
    corrupt.write_text("{broken", encoding="utf-8")

    response = client.get(f"/api/projects/{project_id}/episodes/0/arbitration")
    assert response.status_code == 409
    body = response.json()
    assert body["error"] == "unavailable"
    assert "not valid JSON" in body["message"]
    assert body["detail"]["error"] == "unavailable"
    # Corrupt state is reported, not silently replaced.
    assert corrupt.read_text(encoding="utf-8") == "{broken"


def test_governance_routes_reject_invalid_write_confirmation_without_writing(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    response = client.post(
        f"/api/projects/{project_id}/review-sampling/config/versions",
        json={"version": "s1", "ratio": 0.2, "minimum_sample": 2, "month_boundary_day": 1},
    )
    assert response.status_code == 422
    assert response.json()["field"] == "confirmation"
    state = client.get(f"/api/projects/{project_id}/review-sampling/config").json()
    assert state["status"] == "not_recorded"
    store_file = (
        tmp_path
        / "artifacts"
        / "projects"
        / project_id
        / "sampling-configs"
        / "config.json"
    )
    assert not store_file.exists()
