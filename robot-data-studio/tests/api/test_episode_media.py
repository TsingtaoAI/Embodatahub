from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from robot_data_studio import episode_media
from robot_data_studio.fs_browse import roots_from_env
from robot_data_studio.projects.service import ProjectService

from apps.api.main import create_app

SAMPLE = Path(__file__).resolve().parents[2] / "data" / "samples" / "lerobot-pusht"
CAMERA = "observation.image"
VIDEO_BYTES = b"0123456789abcdef"
SECRET = b"test-episode-media-secret"


def _dataset(tmp_path: Path) -> Path:
    samples = tmp_path / "samples"
    samples.mkdir(parents=True, exist_ok=True)
    dataset = samples / "lerobot-pusht"
    shutil.copytree(SAMPLE, dataset)
    for video in dataset.rglob("*.mp4"):
        video.write_bytes(VIDEO_BYTES)
    return dataset


def _app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("RDS_SAMPLES_DIR", str(tmp_path / "samples"))
    monkeypatch.setenv("RDS_SIGN_SECRET", SECRET.decode())
    return TestClient(create_app(artifact_root=tmp_path / "artifacts"))


def _project(client: TestClient, dataset: Path) -> str:
    response = client.post("/api/projects", json={"path": str(dataset)})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _video_url(client: TestClient, project_id: str, episode: int = 0) -> tuple[str, dict[str, str]]:
    response = client.get(
        f"/api/projects/{project_id}/episodes/{episode}/video-url",
        params={"camera": CAMERA},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["camera"] == CAMERA
    assert "not guaranteed" in body["boundary"]
    assert body["expires_at"] > int(time.time())
    query = parse_qs(urlsplit(body["url"]).query)
    return body["url"], {key: values[0] for key, values in query.items()}


def _rewrite_video_path(dataset: Path, value: str) -> None:
    path = dataset / "meta" / "info.json"
    info = json.loads(path.read_text(encoding="utf-8"))
    info["video_path"] = value
    path.write_text(json.dumps(info), encoding="utf-8")


def test_issues_scoped_url_and_streams_full_and_partial_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dataset = _dataset(tmp_path)
    client = _app(tmp_path, monkeypatch)
    project_id = _project(client, dataset)
    url, _ = _video_url(client, project_id)

    full = client.get(url)
    assert full.status_code == 200, full.text
    assert full.content == VIDEO_BYTES
    assert full.headers["accept-ranges"] == "bytes"
    assert full.headers["content-length"] == str(len(VIDEO_BYTES))

    ranged = client.get(url, headers={"Range": "bytes=2-5"})
    assert ranged.status_code == 206, ranged.text
    assert ranged.content == b"2345"
    assert ranged.headers["content-range"] == f"bytes 2-5/{len(VIDEO_BYTES)}"
    assert ranged.headers["content-length"] == "4"

    suffix = client.get(url, headers={"Range": "bytes=-4"})
    assert suffix.status_code == 206
    assert suffix.content == b"cdef"


def test_rejects_expired_tampered_and_context_mismatched_urls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dataset = _dataset(tmp_path)
    client = _app(tmp_path, monkeypatch)
    project_id = _project(client, dataset)
    url, params = _video_url(client, project_id)

    expired, _ = episode_media.build_media_url(
        SECRET, project_id, 0, CAMERA, expires=int(time.time()) - 10
    )
    assert client.get(expired).status_code == 403

    tampered = url.replace(params["sig"], "0" * len(params["sig"]))
    assert client.get(tampered).status_code == 403

    wrong_episode = url.replace("episode_index=0", "episode_index=1")
    assert client.get(wrong_episode).status_code == 403

    second_project = _project(client, dataset)
    wrong_project = url.replace(f"project_id={project_id}", f"project_id={second_project}")
    assert client.get(wrong_project).status_code == 403


def test_rejects_undeclared_empty_escaped_symlink_and_missing_video(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dataset = _dataset(tmp_path)
    client = _app(tmp_path, monkeypatch)
    project_id = _project(client, dataset)
    base = f"/api/projects/{project_id}/episodes/0/video-url"

    undeclared = client.get(base, params={"camera": "observation.images.other"})
    assert undeclared.status_code == 404

    class EmptyReader:
        root = dataset

        def episode(self, episode_index: int) -> object:
            return type("Episode", (), {"video_files": {}})()

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(ProjectService, "reader", lambda self, project_id: EmptyReader())
        empty = client.get(base, params={"camera": CAMERA})
    assert empty.status_code == 404

    outside = tmp_path / "outside.mp4"
    outside.write_bytes(b"outside-bytes")

    _rewrite_video_path(dataset, "../outside.mp4")
    escaped_client = _app(tmp_path, monkeypatch)
    escaped_project = _project(escaped_client, dataset)
    escaped = escaped_client.get(
        f"/api/projects/{escaped_project}/episodes/0/video-url", params={"camera": CAMERA}
    )
    assert escaped.status_code == 403

    _rewrite_video_path(dataset, "videos/escape.mp4")
    (dataset / "videos" / "escape.mp4").symlink_to(outside)
    symlink_client = _app(tmp_path, monkeypatch)
    symlink_project = _project(symlink_client, dataset)
    symlink = symlink_client.get(
        f"/api/projects/{symlink_project}/episodes/0/video-url", params={"camera": CAMERA}
    )
    assert symlink.status_code == 403

    _rewrite_video_path(dataset, "videos/missing.mp4")
    missing_client = _app(tmp_path, monkeypatch)
    missing_project = _project(missing_client, dataset)
    missing = missing_client.get(
        f"/api/projects/{missing_project}/episodes/0/video-url", params={"camera": CAMERA}
    )
    assert missing.status_code == 404


def test_malformed_and_unsatisfiable_ranges_fail_explicitly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dataset = _dataset(tmp_path)
    client = _app(tmp_path, monkeypatch)
    project_id = _project(client, dataset)
    url, _ = _video_url(client, project_id)

    for header in ("bytes=abc-def", "bytes=100-200", "items=0-1", "bytes=0-1,3-4"):
        response = client.get(url, headers={"Range": header})
        assert response.status_code == 416, header
        assert response.headers["content-range"] == f"bytes */{len(VIDEO_BYTES)}"
        assert response.content == b"" or response.json()["detail"]


def test_repeated_seeks_are_read_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dataset = _dataset(tmp_path)
    client = _app(tmp_path, monkeypatch)
    project_id = _project(client, dataset)
    url, _ = _video_url(client, project_id)
    video = next(dataset.rglob("*.mp4"))
    before_bytes = video.read_bytes()
    artifacts = tmp_path / "artifacts"
    before_files = sorted(path.name for path in artifacts.rglob("*") if path.is_file())

    for start in (0, 3, 8):
        response = client.get(url, headers={"Range": f"bytes={start}-{start + 1}"})
        assert response.status_code == 206

    assert video.read_bytes() == before_bytes
    assert sorted(path.name for path in artifacts.rglob("*") if path.is_file()) == before_files


def test_resolve_video_rejects_outside_dataset_root_without_substituting() -> None:
    root = Path("/tmp/rds-media-dataset")
    fs_roots = roots_from_env(root)

    class Reader:
        def __init__(self, relative: str) -> None:
            self.root = root
            self.relative = relative

        def episode(self, episode_index: int) -> object:
            return type("Episode", (), {"video_files": {CAMERA: self.relative}})()

    with pytest.raises(PermissionError):
        episode_media.resolve_video(Reader("../outside.mp4"), 0, CAMERA, fs_roots)
