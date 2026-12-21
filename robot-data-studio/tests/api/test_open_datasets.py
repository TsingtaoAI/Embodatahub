from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from apps.api.main import create_app
from robot_data_studio import hf_download
from robot_data_studio.lerobot.models import DatasetMetadata
from robot_data_studio.open_datasets import OpenDatasetService
from robot_data_studio.projects.models import Project
from robot_data_studio.projects.service import ProjectService


def _client(tmp_path: Path) -> TestClient:
    return TestClient(
        create_app(
            artifact_root=tmp_path / "artifacts",
            samples_dir=tmp_path / "samples",
        )
    )


def _wait(client: TestClient, job_id: str) -> dict:
    for _ in range(200):
        job = client.get(f"/api/open-datasets/jobs/{job_id}").json()
        if job["status"] in ("succeeded", "failed"):
            return job
        time.sleep(0.01)
    raise AssertionError("download job did not finish in time")


def _stub_downloader(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_fetch_tree(repo_id, revision="main", endpoint=hf_download.DEFAULT_ENDPOINT):
        return [
            hf_download.RepoFile("meta/info.json", 2),
            hf_download.RepoFile("data/chunk-000/file-000.parquet", 3),
        ]

    def fake_download_file(repo_id, repo_file, destination, revision, force, endpoint=hf_download.DEFAULT_ENDPOINT):
        output = Path(destination) / (repo_file.local_path or repo_file.path)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"ok")

    monkeypatch.setattr(hf_download, "fetch_tree", fake_fetch_tree)
    monkeypatch.setattr(hf_download, "download_file", fake_download_file)


def test_catalog_lists_curated_repos(tmp_path: Path) -> None:
    response = _client(tmp_path).get("/api/open-datasets/catalog")

    assert response.status_code == 200
    repos = {item["repo_id"] for item in response.json()}
    assert {
        "lerobot/pusht",
        "lerobot/aloha_sim_insertion_scripted",
        "lerobot/pusht_image",
        "lerobot/pusht_keypoints",
        "lerobot/aloha_static_coffee",
        "lerobot/aloha_table_wipe",
    } <= repos


def test_rejects_bad_repo_id(tmp_path: Path) -> None:
    response = _client(tmp_path).post(
        "/api/open-datasets/jobs",
        json={"repo_id": "../etc/passwd"},
    )

    assert response.status_code == 400
    assert "owner/name" in response.json()["detail"]


def test_rejects_unknown_mirror(tmp_path: Path) -> None:
    response = _client(tmp_path).post(
        "/api/open-datasets/jobs",
        json={"repo_id": "lerobot/pusht", "mirror": "http://evil.test"},
    )

    assert response.status_code == 400
    assert "镜像" in response.json()["detail"]


def test_download_job_then_import(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_downloader(monkeypatch)
    created: dict[str, str | None] = {}

    def fake_create(self, path, format_hint=None, project_uuid=None):
        created["path"] = path
        created["project_uuid"] = project_uuid
        return Project(
            id="test-project",
            dataset=DatasetMetadata(
                path=path,
                format="lerobot_v2_1",
                version="v2.1",
                robot_type="pusht",
                total_episodes=1,
                total_frames=10,
                fps=10,
                video_keys=[],
                scalar_keys=[],
                features={},
            ),
        )

    monkeypatch.setattr(ProjectService, "create", fake_create)
    client = _client(tmp_path)

    started = client.post("/api/open-datasets/jobs", json={"repo_id": "lerobot/pusht"})
    assert started.status_code == 202
    job = _wait(client, started.json()["id"])

    assert job["status"] == "succeeded", job
    dataset_dir = tmp_path / "samples" / "open-datasets" / "lerobot__pusht"
    assert (dataset_dir / "meta" / "info.json").is_file()
    assert (dataset_dir / "data" / "chunk-000" / "file-000.parquet").is_file()

    imported = client.post(f"/api/open-datasets/jobs/{job['id']}/import")
    assert imported.status_code == 201
    assert imported.json()["id"] == "test-project"
    assert created["path"] == str(dataset_dir.resolve())
    assert client.get(f"/api/open-datasets/jobs/{job['id']}").json()["project_id"] == "test-project"


def test_import_requires_finished_job(tmp_path: Path) -> None:
    client = _client(tmp_path)
    response = client.post("/api/open-datasets/jobs/does-not-exist/import")

    assert response.status_code == 404


def test_job_fails_when_over_size_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_downloader(monkeypatch)
    service = OpenDatasetService(tmp_path / "samples", tmp_path / "artifacts", max_bytes=1)

    job = service.start("lerobot/pusht")
    for _ in range(200):
        state = service.job(job["id"])
        if state["status"] in ("succeeded", "failed"):
            break
        time.sleep(0.01)

    assert state["status"] == "failed"
    assert "上限" in state["error"]


def test_stale_running_jobs_are_marked_interrupted(tmp_path: Path) -> None:
    jobs_path = tmp_path / "artifacts" / "open-datasets" / "jobs.json"
    jobs_path.parent.mkdir(parents=True)
    jobs_path.write_text(
        json.dumps(
            {
                "jobs": [
                    {
                        "id": "stale",
                        "repo_id": "lerobot/pusht",
                        "revision": "main",
                        "mirror": "hf-mirror",
                        "data_only": False,
                        "status": "running",
                        "created_at": "2026-01-01T00:00:00+00:00",
                        "updated_at": "2026-01-01T00:00:00+00:00",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    service = OpenDatasetService(tmp_path / "samples", tmp_path / "artifacts")

    assert service.job("stale")["status"] == "interrupted"
