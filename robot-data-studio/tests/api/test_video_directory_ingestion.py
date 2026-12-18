from __future__ import annotations

from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

from fastapi.testclient import TestClient
from robot_data_studio.formats import video_directory
from robot_data_studio.formats.video_probe import VideoProbe

from apps.api.main import create_app

VIDEO_BYTES = b"real-video-directory-bytes"
SIGNALS_JSON = '{"observation.images.front": "recorded"}'


def _probe(path: Path) -> VideoProbe:
    del path
    return VideoProbe(duration_seconds=2.0, width=320, height=240, fps=10.0)


def _client(tmp_path: Path) -> tuple[TestClient, Path]:
    samples = tmp_path / "samples"
    samples.mkdir(parents=True, exist_ok=True)
    return TestClient(create_app(artifact_root=tmp_path / "artifacts", samples_dir=samples)), samples


def _zip(entries: dict[str, bytes]) -> bytes:
    payload = BytesIO()
    with ZipFile(payload, "w") as bundle:
        for name, content in entries.items():
            bundle.writestr(name, content)
    return payload.getvalue()


def _assert_declared_video_serves_bytes(
    client: TestClient,
    project_id: str,
    expected: bytes,
) -> None:
    response = client.get(
        f"/api/projects/{project_id}/episodes/0/video-url",
        params={"camera": "observation.images.front"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["camera"] == "observation.images.front"
    query = parse_qs(urlsplit(body["url"]).query)
    assert query["camera"] == ["observation.images.front"]
    streamed = client.get(body["url"])
    assert streamed.status_code == 200, streamed.text
    assert streamed.content == expected


def test_uploaded_video_directory_zip_creates_project_and_serves_declared_camera(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(video_directory, "probe_video", _probe)
    client, samples = _client(tmp_path)
    archive = _zip({"front.mp4": VIDEO_BYTES})

    uploaded = client.post(
        "/api/datasets/upload",
        files={"file": ("clips.zip", archive, "application/zip")},
        data={"origin": "real", "signals_json": SIGNALS_JSON},
    )

    assert uploaded.status_code == 200, uploaded.text
    payload = uploaded.json()
    assert payload["extracted"] is True
    dataset = Path(payload["path"])
    assert dataset == samples / "clips"
    assert (dataset / "front.mp4").read_bytes() == VIDEO_BYTES

    created = client.post("/api/projects", json={"path": str(dataset)})
    assert created.status_code == 201, created.text
    project = created.json()
    assert project["dataset"]["format"] == "video_directory"
    assert project["dataset"]["total_episodes"] == 1
    assert project["dataset"]["total_frames"] == 20
    assert project["dataset"]["video_keys"] == ["observation.images.front"]

    frames = client.get(f"/api/projects/{project['id']}/episodes/0/frames")
    assert frames.status_code == 200
    body = frames.json()
    assert len(body) == 20
    assert body[0]["timestamp"] == 0.0
    assert body[0]["observation_state"] == []
    assert body[0]["action"] == []

    _assert_declared_video_serves_bytes(client, project["id"], VIDEO_BYTES)


def test_uploaded_video_directory_folder_creates_project_and_serves_declared_camera(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(video_directory, "probe_video", _probe)
    client, samples = _client(tmp_path)

    uploaded = client.post(
        "/api/datasets/upload-folder",
        files=[
            ("files", ("clips/front.mp4", VIDEO_BYTES, "video/mp4")),
        ],
        data={"origin": "real", "signals_json": SIGNALS_JSON},
    )

    assert uploaded.status_code == 200, uploaded.text
    payload = uploaded.json()
    dataset = Path(payload["path"])
    assert dataset == samples / "clips"
    assert (dataset / "front.mp4").read_bytes() == VIDEO_BYTES

    created = client.post("/api/projects", json={"path": str(dataset)})
    assert created.status_code == 201, created.text
    project = created.json()
    assert project["dataset"]["format"] == "video_directory"
    assert project["dataset"]["total_episodes"] == 1
    assert project["dataset"]["total_frames"] == 20

    _assert_declared_video_serves_bytes(client, project["id"], VIDEO_BYTES)


def test_archive_absolute_and_traversal_members_are_rejected_before_extraction(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(video_directory, "probe_video", _probe)
    client, samples = _client(tmp_path)
    absolute_member = str(tmp_path / "absolute-escape.txt")

    for archive_name, evil_member in (
        ("absolute.zip", absolute_member),
        ("traversal.zip", "../../traversal-escape.txt"),
    ):
        archive = _zip(
            {
                "inner/keep.txt": b"safe member",
                evil_member: b"escape attempt",
            }
        )
        response = client.post(
            "/api/datasets/upload",
            files={"file": (archive_name, archive, "application/zip")},
            data={"origin": "real", "signals_json": SIGNALS_JSON},
        )

        assert response.status_code == 400, response.text
        assert "越界" in response.json()["detail"]
        stem = Path(archive_name).stem
        assert not (samples / stem).exists()
        assert not (samples / stem / "inner" / "keep.txt").exists()
        assert not (tmp_path / "absolute-escape.txt").exists()
        assert not (tmp_path.parent / "traversal-escape.txt").exists()


def test_signal_free_video_directory_filter_cleaning_and_reports_complete(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import numpy as np
    from robot_data_studio.quality import filter_service as filter_module

    monkeypatch.setattr(video_directory, "probe_video", _probe)
    pattern = (np.indices((120, 160)).sum(axis=0) % 2 * 255).astype(np.uint8)
    checkerboard = np.repeat(pattern[:, :, None], 3, axis=2)
    monkeypatch.setattr(
        filter_module,
        "sample_video_frames",
        lambda *_args, **_kwargs: [checkerboard.copy()],
    )
    client, samples = _client(tmp_path)
    dataset = samples / "clips"
    dataset.mkdir(parents=True)
    (dataset / "front.mp4").write_bytes(VIDEO_BYTES)

    created = client.post("/api/projects", json={"path": str(dataset)})
    assert created.status_code == 201, created.text
    project_id = created.json()["id"]

    filtered = client.post(f"/api/projects/{project_id}/filters/runs")
    assert filtered.status_code == 201, filtered.text
    filter_summary = filtered.json()["summary"]
    assert filter_summary["episodes"][0]["critical_findings"] == []
    statuses = filter_summary["episodes"][0]["stage_status"]
    assert statuses["visual_quality"]["status"] == "passed"
    assert statuses["visual_quality"]["score"] == 1.0
    for stage_id in (
        "sudden_change",
        "state_action_alignment",
        "extreme_value",
        "kinematic_consistency",
        "orientation_alignment",
        "metadata_completeness",
        "multimodal_alignment",
    ):
        assert statuses[stage_id]["status"] == "skipped"
        assert statuses[stage_id]["skipped_reason"] == "no_state_action_signals"

    visual = client.get(
        f"/api/projects/{project_id}/filters/visual_quality/episodes/0"
    )
    assert visual.status_code == 200, visual.text
    visual_body = visual.json()
    assert visual_body["status"] == "passed"
    assert visual_body["visual_quality"]["sampled_frame_count"] == 1
    assert any(
        "Freeze checks require robot motion evidence" in item
        for item in visual_body["visual_quality"]["limitations"]
    )
    sudden = client.get(
        f"/api/projects/{project_id}/filters/sudden_change/episodes/0"
    )
    assert sudden.status_code == 200, sudden.text
    assert sudden.json()["status"] == "skipped"
    assert sudden.json()["skipped_reason"] == "no_state_action_signals"
    assert sudden.json()["series"] == {}

    cleaned = client.post(f"/api/projects/{project_id}/cleaning/runs", json={})
    assert cleaned.status_code == 201, cleaned.text
    assert cleaned.json()["status"] == "succeeded"
    result = cleaned.json()["summary"]["results"][0]
    assert result["per_attribute_scores"] == {"visual_quality": 1.0}
    assert result["data_quality_score"] == 1.0
    assert result["status"] in {"passed", "review"}
    assert result["findings"] == []
    factors = result["execution_factors"]
    assert factors["cleanliness"]["limitation"]
    assert "no_state_action_signals" in factors["cleanliness"]["limitation"]
    assert factors["steadiness"]["value"] is None
    assert "no_state_action_signals" in factors["steadiness"]["limitation"]
    assert "observation.state is unavailable" in factors["efficiency"]["limitation"]

    signals = client.get(
        f"/api/projects/{project_id}/report-signals",
        params={"episode_index": 0},
    )
    assert signals.status_code == 200, signals.text
    signal_body = signals.json()
    assert signal_body["gripper_series"] == []
    assert signal_body["gripper_unavailable_reason"] == "no_named_gripper_dimensions"
    assert signal_body["episode_durations"] == [
        {"episode_index": 0, "duration_seconds": 2.0}
    ]
    benefit = client.get(f"/api/projects/{project_id}/benefit")
    assert benefit.status_code == 200, benefit.text
    assert benefit.json()["total_episodes"] == 1
    assert benefit.json()["rows"] == []
