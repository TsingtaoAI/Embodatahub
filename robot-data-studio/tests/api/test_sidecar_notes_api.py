from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from apps.api.main import create_app
from tests.lerobot.test_reader import write_agibot_v2_episode_fixture


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _create_project(client: TestClient, dataset: Path) -> str:
    response = client.post(
        "/api/projects",
        json={"path": str(dataset), "format_hint": "lerobot_v2_1"},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_project_and_episode_sidecar_notes_are_read_only(tmp_path: Path) -> None:
    dataset = write_agibot_v2_episode_fixture(tmp_path / "dataset")
    _write(dataset / "notes.json", '{"text": "dataset json", "operator": "alice"}')
    _write(dataset / "notes.md", "dataset markdown")
    _write(
        dataset / "notes" / "episode_000000.csv",
        "text,start_seconds,camera\nreview,1.5,front\n",
    )
    _write(dataset / "notes" / "episode_000000.json", "{broken")
    artifact_root = tmp_path / "artifacts"
    client = TestClient(create_app(artifact_root=artifact_root))
    project_id = _create_project(client, dataset)
    before_sources = {
        path: path.read_bytes() for path in dataset.rglob("*") if path.is_file()
    }
    before_artifacts = sorted(
        path.relative_to(artifact_root) for path in artifact_root.rglob("*")
    )

    project_response = client.get(f"/api/projects/{project_id}/sidecar-notes")
    episode_response = client.get(
        f"/api/projects/{project_id}/episodes/0/sidecar-notes"
    )

    assert project_response.status_code == 200
    project_body = project_response.json()
    assert [note["source_path"] for note in project_body["notes"]] == [
        "notes.json",
        "notes.md",
    ]
    assert all(note["scope"] == "dataset" for note in project_body["notes"])
    assert all(note["episode_index"] is None for note in project_body["notes"])
    assert project_body["notes"][0]["extra_fields"] == {"operator": "alice"}
    assert project_body["issues"] == []

    assert episode_response.status_code == 200
    episode_body = episode_response.json()
    assert len(episode_body["notes"]) == 1
    note = episode_body["notes"][0]
    assert note["source_path"] == "notes/episode_000000.csv"
    assert note["scope"] == "episode"
    assert note["episode_index"] == 0
    assert note["text"] == "review"
    assert note["start_seconds"] == "1.5"
    assert note["camera"] == "front"
    assert len(episode_body["issues"]) == 1
    issue = episode_body["issues"][0]
    assert issue["source_path"] == "notes/episode_000000.json"
    assert issue["line"] == 1
    assert "invalid JSON" in issue["reason"]
    assert all(
        item["source_path"] != "notes.json" for item in episode_body["notes"]
    )

    assert client.get(f"/api/projects/{project_id}/episodes/0/label-timeline").status_code == 404
    assert {
        path: path.read_bytes() for path in dataset.rglob("*") if path.is_file()
    } == before_sources
    assert sorted(
        path.relative_to(artifact_root) for path in artifact_root.rglob("*")
    ) == before_artifacts


def test_sidecar_notes_explicit_empty_state_and_not_found(tmp_path: Path) -> None:
    dataset = write_agibot_v2_episode_fixture(tmp_path / "dataset")
    client = TestClient(create_app(artifact_root=tmp_path / "artifacts"))
    project_id = _create_project(client, dataset)

    assert client.get(f"/api/projects/{project_id}/sidecar-notes").json() == {
        "notes": [],
        "issues": [],
    }
    assert client.get(
        f"/api/projects/{project_id}/episodes/0/sidecar-notes"
    ).json() == {"notes": [], "issues": []}
    assert client.get("/api/projects/missing/sidecar-notes").status_code == 404
    assert client.get("/api/projects/missing/episodes/0/sidecar-notes").status_code == 404
    assert client.get(
        f"/api/projects/{project_id}/episodes/99/sidecar-notes"
    ).status_code == 404


def test_export_api_includes_sidecar_companions_and_keeps_csv_bytes(
    tmp_path: Path,
) -> None:
    dataset = write_agibot_v2_episode_fixture(tmp_path / "dataset")
    _write(dataset / "notes.md", "dataset note")
    _write(dataset / "notes" / "episode_000000.csv", "text\nepisode note\n")
    client = TestClient(create_app(artifact_root=tmp_path / "artifacts"))
    project_id = _create_project(client, dataset)
    base = f"/api/projects/{project_id}/episodes/0"
    produced = client.post(f"{base}/label-timeline")
    assert produced.status_code == 201, produced.text
    reference = produced.json()["reference"]

    json_export = client.get(f"{base}/label-timeline/export")
    assert json_export.status_code == 200, json_export.text
    package = json_export.json()
    assert package["manifest"]["reference"] == reference
    assert package["sidecar_notes"]["schema_version"] == "dataset-sidecar-notes/v1"
    assert [note["text"] for note in package["sidecar_notes"]["notes"]] == [
        "dataset note",
        "episode note",
    ]

    jsonl_export = client.get(
        f"{base}/label-timeline/export", params={"format": "jsonl"}
    )
    assert jsonl_export.status_code == 200, jsonl_export.text
    records = [
        json.loads(line) for line in jsonl_export.content.decode("utf-8").splitlines()
    ]
    assert [record["record_type"] for record in records[-2:]] == [
        "sidecar_note",
        "sidecar_note",
    ]

    csv_with_notes = client.get(
        f"{base}/label-timeline/export", params={"format": "lerobot"}
    )
    assert csv_with_notes.status_code == 200, csv_with_notes.text
    (dataset / "notes.md").unlink()
    (dataset / "notes" / "episode_000000.csv").unlink()
    csv_without_notes = client.get(
        f"{base}/label-timeline/export", params={"format": "lerobot"}
    )
    assert csv_without_notes.status_code == 200, csv_without_notes.text
    assert csv_with_notes.content == csv_without_notes.content
