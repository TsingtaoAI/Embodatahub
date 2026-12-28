import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import h5py
import pytest
from fastapi.testclient import TestClient
from robot_data_studio.identity import Actor
from robot_data_studio.projects.service import ProjectService
from robot_data_studio.quality.filter_service import DatasetFilterService
from robot_data_studio.quality.models import DEFAULT_VLM_PROMPT

from apps.api.main import create_app
from tests.lerobot.test_reader import write_agibot_v2_episode_fixture

SAMPLE = Path("data/samples/lerobot-pusht").resolve()
ALOHA_SAMPLE = Path("data/samples/aloha_static_coffee").resolve()
_RECORDED_SIGNALS = '{"observation.state": "recorded", "action": "recorded"}'


def _declare_real_provenance(artifact_root: Path, *datasets: Path) -> None:
    """声明样本集为 real + recorded: passed/导出经门禁要求有真实来源证据。"""
    service = ProjectService(artifact_root)
    for dataset in datasets:
        service.bind_upload_provenance(
            str(dataset), "real", signals_json=_RECORDED_SIGNALS
        )


def _artifact_name(url: str) -> str:
    """产物 URL 带限时签名 query, 文件名只看路径部分。"""
    return url.split("?", 1)[0].rsplit("/", 1)[-1]


def test_import_dataset_and_list_episodes(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))

    response = client.post("/api/projects", json={"path": str(SAMPLE)})

    assert response.status_code == 201
    project = response.json()
    assert project["dataset"]["total_episodes"] == 206
    episodes = client.get(f"/api/projects/{project['id']}/episodes?limit=2")
    assert episodes.status_code == 200
    assert [item["episode_index"] for item in episodes.json()] == [0, 1]


def test_dataset_uuid_context_recovers_after_service_restart(tmp_path: Path) -> None:
    artifact_root = tmp_path / "artifacts"
    dataset_uuid = "6f1ea8b4-0324-4bee-9b1e-17563e55f132"
    created = ProjectService(artifact_root).create(
        str(SAMPLE),
        dataset_uuid=dataset_uuid,
        task_uuid="c2d1a19f-169a-4dd7-8bc4-938b1dc732fe",
        source_type="server_path",
        source_ref={"path": str(SAMPLE)},
        archive_mission_uuid="0e2031ed-b101-4e4a-8eac-d27069713346",
    )

    recovered = ProjectService(artifact_root)

    assert recovered.project(dataset_uuid).id == dataset_uuid
    assert recovered.reader(dataset_uuid).root.resolve() == SAMPLE
    meta = recovered._project_meta_store(dataset_uuid).load()
    assert meta.dataset_uuid == dataset_uuid
    assert meta.task_uuid == "c2d1a19f-169a-4dd7-8bc4-938b1dc732fe"
    assert meta.source_type == "server_path"
    assert recovered.archive_mission_uuid(dataset_uuid) == "0e2031ed-b101-4e4a-8eac-d27069713346"
    assert created.dataset.path == recovered.project(dataset_uuid).dataset.path


def test_dataset_uuid_context_can_be_loaded_by_multiple_workers(tmp_path: Path) -> None:
    artifact_root = tmp_path / "artifacts"
    dataset_uuid = "9d9df634-29e4-4a90-a2ae-26a7a70c0f41"
    ProjectService(artifact_root).create(str(SAMPLE), dataset_uuid=dataset_uuid)
    workers = [ProjectService(artifact_root) for _ in range(3)]

    with ThreadPoolExecutor(max_workers=3) as pool:
        projects = list(pool.map(lambda worker: worker.project(dataset_uuid), workers))

    assert [project.id for project in projects] == [dataset_uuid] * 3
    assert all(project.dataset.total_episodes == projects[0].dataset.total_episodes for project in projects)


def test_import_agibot_v2_dataset_exposes_subtasks(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path / "artifacts"))
    sample = write_agibot_v2_episode_fixture(tmp_path / "agibot-one-episode")

    response = client.post("/api/projects", json={"path": str(sample), "format_hint": "lerobot_v2_1"})

    assert response.status_code == 201
    project = response.json()
    assert project["dataset"]["version"] == "v2.1"
    episodes = client.get(f"/api/projects/{project['id']}/episodes?limit=1")
    assert episodes.status_code == 200
    episode = episodes.json()[0]
    assert episode["tasks"] == ["Clear the desktop"]
    assert episode["subtasks"][0]["prompt"] == "Put the pen into the pen holder."
    assert episode["subtasks"][0]["start_seconds"] == 0.0
    assert episode["subtasks"][1]["skill"] == "Rotation"


def test_import_dataset_accepts_optional_metadata_fields(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))

    response = client.post(
        "/api/projects",
        json={
            "path": str(SAMPLE),
            "scene": " kitchen ",
            "task_version": "task-v1",
            "generator_version": "generator-1.2.3",
        },
    )

    assert response.status_code == 201
    project = response.json()
    assert project["scene"] == "kitchen"
    assert project["task_version"] == "task-v1"
    assert project["generator_version"] == "generator-1.2.3"


def test_import_dataset_requires_non_empty_path(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))

    response = client.post("/api/projects", json={"path": ""})

    assert response.status_code == 400
    assert response.json()["detail"] == "Dataset path is required"


def test_import_dataset_accepts_shell_quoted_path(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))

    response = client.post("/api/projects", json={"path": f"'{SAMPLE}'"})

    assert response.status_code == 201
    assert response.json()["dataset"]["path"] == str(SAMPLE)


def test_get_episode_frames(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project = client.post("/api/projects", json={"path": str(SAMPLE)}).json()

    response = client.get(f"/api/projects/{project['id']}/episodes/0/frames")

    assert response.status_code == 200
    assert len(response.json()) == 161
    assert response.json()[0]["action"] == [233.0, 71.0]


def test_get_report_signals_returns_dynamic_gripper_and_duration_data(
    tmp_path: Path,
) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project = client.post(
        "/api/projects",
        json={"path": str(ALOHA_SAMPLE)},
    ).json()

    response = client.get(
        f"/api/projects/{project['id']}/report-signals",
        params={"episode_index": 0},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["episode_index"] == 0
    assert [row["episode_index"] for row in payload["episode_durations"]] == list(
        range(project["dataset"]["total_episodes"])
    )
    assert payload["mean_episode_duration_seconds"] > 0
    assert [series["label"] for series in payload["gripper_series"]] == [
        "left_gripper",
        "right_gripper",
    ]
    assert payload["gripper_series"][0]["points"][0].keys() == {
        "timestamp",
        "value",
    }
    missing = client.get(
        f"/api/projects/{project['id']}/report-signals",
        params={"episode_index": 9999},
    )
    assert missing.status_code == 404


def test_get_visual_quality_evidence_frame_validates_and_decodes_source_video(
    tmp_path: Path,
    monkeypatch,
) -> None:
    sample = write_agibot_v2_episode_fixture(tmp_path / "agibot-evidence")
    video = (
        sample
        / "videos"
        / "chunk-000"
        / "observation.images.top_head"
        / "episode_000000.mp4"
    )
    video.parent.mkdir(parents=True)
    video.write_bytes(b"video")
    captured = []

    def fake_extract(path: Path, timestamp: float, width: int) -> bytes:
        captured.append((path, timestamp, width))
        return b"jpeg"

    monkeypatch.setattr(
        "robot_data_studio.projects.service.extract_video_frame_jpeg",
        fake_extract,
        raising=False,
    )
    client = TestClient(create_app(artifact_root=tmp_path / "artifacts"))
    project = client.post(
        "/api/projects",
        json={"path": str(sample), "format_hint": "lerobot_v2_1"},
    ).json()
    url = f"/api/projects/{project['id']}/episodes/0/visual-quality/frame"

    response = client.get(
        url,
        params={
            "camera": "observation.images.top_head",
            "frame": 2,
            "width": 640,
        },
    )

    assert response.status_code == 200
    assert response.content == b"jpeg"
    assert response.headers["content-type"] == "image/jpeg"
    assert captured == [(video, 2 / 30, 640)]
    assert client.get(url, params={"camera": "unknown", "frame": 0}).status_code == 404
    assert (
        client.get(
            url,
            params={"camera": "observation.images.top_head", "frame": 4},
        ).status_code
        == 400
    )
    assert (
        client.get(
            url,
            params={
                "camera": "observation.images.top_head",
                "frame": 0,
                "width": 1601,
            },
        ).status_code
        == 422
    )


def test_generate_rerun_recording(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project = client.post("/api/projects", json={"path": str(SAMPLE)}).json()

    response = client.post(f"/api/projects/{project['id']}/episodes/0/recording")

    assert response.status_code == 201
    body = response.json()
    assert _artifact_name(body["recording_url"]).endswith(".rrd")
    assert (tmp_path / _artifact_name(body["recording_url"])).stat().st_size > 0


def test_warm_recording_validates_episode_without_building_artifact(tmp_path: Path) -> None:
    client = TestClient(create_app(tmp_path))
    project = client.post(
        "/api/projects",
        json={"path": str(SAMPLE)},
    ).json()

    response = client.post(
        f"/api/projects/{project['id']}/episodes/0/recording/warm",
    )

    assert response.status_code == 200
    assert response.json() == {"status": "warmed"}
    assert list(tmp_path.glob("*.rrd")) == []


def test_aloha_static_coffee_exposes_all_video_views_and_generates_recording(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project = client.post("/api/projects", json={"path": str(ALOHA_SAMPLE)}).json()

    episodes = client.get(f"/api/projects/{project['id']}/episodes?limit=1")

    assert episodes.status_code == 200
    video_files = episodes.json()[0]["video_files"]
    assert set(video_files) == {
        "observation.images.cam_high",
        "observation.images.cam_left_wrist",
        "observation.images.cam_low",
        "observation.images.cam_right_wrist",
    }

    response = client.post(f"/api/projects/{project['id']}/episodes/0/recording")

    assert response.status_code == 201
    artifact = tmp_path / _artifact_name(response.json()["recording_url"])
    assert artifact.stat().st_size > 0


def test_export_episode_to_act_hdf5(tmp_path: Path) -> None:
    _declare_real_provenance(tmp_path, SAMPLE)
    client = TestClient(create_app(artifact_root=tmp_path))
    project = client.post("/api/projects", json={"path": str(SAMPLE)}).json()

    response = client.post(
        f"/api/projects/{project['id']}/exports",
        json={"episode_indexes": [0], "format": "act_hdf5"},
    )

    assert response.status_code == 201
    output_path = Path(response.json()["output_path"])
    assert output_path.exists()
    with h5py.File(output_path, "r") as file:
        assert file["action"].shape == (161, 2)
        assert file["observations/qpos"].shape == (161, 2)
        # 声明过 real 来源后, 导出必须明确写 sim=False, 而不是留空让人猜。
        assert bool(file.attrs["sim"]) is False


def test_export_episode_to_user_selected_output_directory(tmp_path: Path) -> None:
    _declare_real_provenance(tmp_path / "artifacts", SAMPLE)
    client = TestClient(create_app(artifact_root=tmp_path / "artifacts"))
    project = client.post("/api/projects", json={"path": str(SAMPLE)}).json()
    output_dir = tmp_path / "user-exports"

    response = client.post(
        f"/api/projects/{project['id']}/exports",
        json={
            "episode_indexes": [0],
            "format": "act_hdf5",
            "options": {"output_dir": str(output_dir)},
        },
    )

    assert response.status_code == 201
    output_path = Path(response.json()["output_path"])
    assert output_path.exists()
    assert output_path.parent == output_dir
    assert Path(response.json()["report_path"]).parent == output_dir


def test_export_episode_normalizes_quoted_output_directory(tmp_path: Path) -> None:
    _declare_real_provenance(tmp_path / "artifacts", SAMPLE)
    client = TestClient(create_app(artifact_root=tmp_path / "artifacts"))
    project = client.post("/api/projects", json={"path": str(SAMPLE)}).json()
    output_dir = tmp_path / "quoted exports"

    response = client.post(
        f"/api/projects/{project['id']}/exports",
        json={
            "episode_indexes": [0],
            "format": "act_hdf5",
            "options": {"output_dir": f" '{output_dir}' "},
        },
    )

    assert response.status_code == 201
    output_path = Path(response.json()["output_path"])
    assert output_path.exists()
    assert output_path.parent == output_dir


def test_run_cleaning_pipeline_and_fetch_summary(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project = client.post("/api/projects", json={"path": str(SAMPLE)}).json()

    response = client.post(
        f"/api/projects/{project['id']}/cleaning/runs",
        json={"pass_threshold": 0.85, "review_threshold": 0.65},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "succeeded"
    assert body["run_id"]
    summary = body["summary"]
    assert summary["total"] == 206
    assert summary["passed_count"] + summary["review_count"] + summary["excluded_count"] == 206
    assert summary["unscored_count"] == 0
    assert summary["config"] == {
        "cost": {
            "budget": None,
            "input_price_per_million": 0.0,
            "output_price_per_million": 0.0,
        },
        "pass_threshold": 0.85,
        "review_threshold": 0.65,
        "overwrite_manual": False,
        "enabled_filter_stages": [
            "visual_quality",
            "sudden_change",
            "state_action_alignment",
            "extreme_value",
            "kinematic_consistency",
            "orientation_alignment",
            "metadata_completeness",
            "multimodal_alignment",
        ],
        "quality_weights": {
            "visual_quality": 1.5,
            "sudden_change": 1.5,
            "state_action_alignment": 1.5,
            "extreme_value": 2.0,
            "kinematic_consistency": 2.0,
            "orientation_alignment": 1.0,
            "task_success": 2.0,
        },
        "execution_weights": {
            "cleanliness": 1.0,
            "steadiness": 1.0,
            "efficiency": 1.0,
        },
        "vlm": {
            "enabled": False,
            "provider": "OpenAI",
            "model": "gpt-4o-mini",
            "model_version": None,
            "api_base_url": None,
            "api_key_configured": False,
            "prompt": DEFAULT_VLM_PROMPT,
            "sample_frames": 4,
        },
    }
    first_result = summary["results"][0]
    assert first_result["episode_index"] == 0
    assert 0 <= first_result["score"] <= 1
    assert first_result["data_quality_score"] == first_result["score"]
    assert first_result["task_success_score"] is None
    assert first_result["source"] == "auto"
    assert "sudden_change" in first_result["per_attribute_scores"]

    stored = client.get(f"/api/projects/{project['id']}/cleaning")

    assert stored.status_code == 200
    assert stored.json()["total"] == 206


def test_cleaning_config_versions_are_registered_and_resolved(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project = client.post("/api/projects", json={"path": str(SAMPLE)}).json()
    base = f"/api/projects/{project['id']}/cleaning/configs"
    payload = {"pass_threshold": 0.9, "review_threshold": 0.7}

    missing = client.get(f"{base}/config-v1")
    assert missing.status_code == 404

    registered = client.put(f"{base}/config-v1", json=payload)
    assert registered.status_code == 200, registered.text
    assert registered.json()["pass_threshold"] == 0.9
    assert registered.json()["review_threshold"] == 0.7

    stored = client.get(f"{base}/config-v1")
    assert stored.status_code == 200
    assert stored.json()["pass_threshold"] == 0.9

    same = client.put(f"{base}/config-v1", json=payload)
    assert same.status_code == 200

    conflict = client.put(
        f"{base}/config-v1", json={**payload, "pass_threshold": 0.95}
    )
    assert conflict.status_code == 409

    invalid_version = client.put(f"{base}/bad!version", json=payload)
    assert invalid_version.status_code == 400


def test_run_cleaning_accepts_enabled_filters_and_quality_weights(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project = client.post("/api/projects", json={"path": str(SAMPLE)}).json()

    response = client.post(
        f"/api/projects/{project['id']}/cleaning/runs",
        json={
            "pass_threshold": 0.8,
            "review_threshold": 0.6,
            "enabled_filter_stages": ["sudden_change", "state_action_alignment"],
            "quality_weights": {
                "sudden_change": 1.0,
                "state_action_alignment": 2.5,
                "task_success": 2.0,
            },
        },
    )

    assert response.status_code == 201
    config = response.json()["summary"]["config"]
    assert config["enabled_filter_stages"] == ["sudden_change", "state_action_alignment"]
    assert config["quality_weights"]["state_action_alignment"] == 2.5
    assert config["quality_weights"]["task_success"] == 2.0


def test_run_cleaning_accepts_execution_factor_weights_and_rejects_invalid(
    tmp_path: Path,
) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project = client.post("/api/projects", json={"path": str(SAMPLE)}).json()
    endpoint = f"/api/projects/{project['id']}/cleaning/runs"

    accepted = client.post(
        endpoint,
        json={
            "execution_weights": {
                "cleanliness": 2.0,
                "steadiness": 1.25,
                "efficiency": 0.5,
            }
        },
    )

    assert accepted.status_code == 201
    config = accepted.json()["summary"]["config"]
    assert config["execution_weights"] == {
        "cleanliness": 2.0,
        "steadiness": 1.25,
        "efficiency": 0.5,
    }
    result = accepted.json()["summary"]["results"][0]
    assert set(result["execution_factors"]) == {
        "cleanliness",
        "steadiness",
        "efficiency",
    }
    assert accepted.json()["summary"]["scorer_version"] == "quality-rules-v3"

    for invalid in (
        {"cleanliness": 1.0, "steadiness": 1.0},
        {"cleanliness": 1.0, "steadiness": 1.0, "efficiency": 3.5},
        {"cleanliness": 1.0, "steadiness": 1.0, "efficiency": -1.0},
    ):
        rejected = client.post(endpoint, json={"execution_weights": invalid})
        assert rejected.status_code == 422


def test_run_cleaning_can_score_only_selected_episodes(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project = client.post("/api/projects", json={"path": str(SAMPLE)}).json()

    response = client.post(
        f"/api/projects/{project['id']}/cleaning/runs",
        json={"pass_threshold": 0.85, "review_threshold": 0.65, "episode_indexes": [0]},
    )

    assert response.status_code == 201
    results = response.json()["summary"]["results"]
    scored = [result for result in results if result["status"] != "unscored"]

    assert [result["episode_index"] for result in scored] == [0]
    assert len(results) == 206


def test_selected_cleaning_rerun_preserves_existing_dataset_scores(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project = client.post("/api/projects", json={"path": str(SAMPLE)}).json()
    initial = client.post(
        f"/api/projects/{project['id']}/cleaning/runs",
        json={"pass_threshold": 0.85, "review_threshold": 0.65},
    ).json()["summary"]

    selected = client.post(
        f"/api/projects/{project['id']}/cleaning/runs",
        json={"pass_threshold": 0.95, "review_threshold": 0.9, "episode_indexes": [0]},
    )

    assert selected.status_code == 201
    summary = selected.json()["summary"]
    assert summary["total"] == 206
    assert summary["unscored_count"] == 0
    assert summary["results"][1] == initial["results"][1]
    assert summary["results"][205] == initial["results"][205]


def test_manual_episode_decision_is_persisted_and_preserved_by_rerun(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project = client.post("/api/projects", json={"path": str(SAMPLE)}).json()
    client.post(
        f"/api/projects/{project['id']}/cleaning/runs",
        json={"pass_threshold": 0.85, "review_threshold": 0.65},
    )

    decision = client.patch(
        f"/api/projects/{project['id']}/episodes/0/decision",
        json={"status": "excluded", "note": "bad wrist camera"},
    )

    assert decision.status_code == 200
    result = decision.json()
    assert result["episode_index"] == 0
    assert result["status"] == "excluded"
    assert result["source"] == "manual"
    assert result["review_note"] == "bad wrist camera"

    client.post(
        f"/api/projects/{project['id']}/cleaning/runs",
        json={"pass_threshold": 0.1, "review_threshold": 0.05},
    )
    preserved = client.get(f"/api/projects/{project['id']}/cleaning").json()["results"][0]

    assert preserved["status"] == "excluded"
    assert preserved["source"] == "manual"
    assert preserved["review_note"] == "bad wrist camera"


def test_cleaning_rerun_can_overwrite_manual_decisions(tmp_path: Path) -> None:
    _declare_real_provenance(tmp_path, SAMPLE)
    client = TestClient(create_app(artifact_root=tmp_path))
    project = client.post("/api/projects", json={"path": str(SAMPLE)}).json()
    client.post(
        f"/api/projects/{project['id']}/cleaning/runs",
        json={"pass_threshold": 0.85, "review_threshold": 0.65},
    )
    client.patch(
        f"/api/projects/{project['id']}/episodes/0/decision",
        json={"status": "excluded", "note": "bad wrist camera"},
    )

    response = client.post(
        f"/api/projects/{project['id']}/cleaning/runs",
        json={
            "pass_threshold": 0.1,
            "review_threshold": 0.05,
            "overwrite_manual": True,
            "enabled_filter_stages": [
                "sudden_change",
                "state_action_alignment",
                "extreme_value",
                "kinematic_consistency",
                "orientation_alignment",
            ],
        },
    )

    assert response.status_code == 201
    first_result = response.json()["summary"]["results"][0]
    assert first_result["source"] == "auto"
    assert first_result["status"] == "passed"
    assert first_result["review_note"] is None
    assert first_result["review"] is None


def test_project_vlm_settings_are_persisted_without_returning_api_key(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project = client.post("/api/projects", json={"path": str(SAMPLE)}).json()

    response = client.patch(
        f"/api/projects/{project['id']}/vlm-settings",
        json={
            "enabled": True,
            "provider": "OpenAI",
            "model": "gpt-4o-mini",
            "model_version": "v1",
            "api_base_url": "http://localhost:11434/v1",
            "api_key": "secret-key",
            "prompt": "Return JSON. Task: {task}",
            "sample_frames": 6,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body == {
        "enabled": True,
        "provider": "OpenAI",
        "model": "gpt-4o-mini",
        "model_version": "v1",
        "api_base_url": "http://localhost:11434/v1",
        "api_key_configured": True,
        "prompt": "Return JSON. Task: {task}",
        "sample_frames": 6,
    }
    assert "api_key" not in body

    stored = client.get(f"/api/projects/{project['id']}/vlm-settings")

    assert stored.status_code == 200
    assert stored.json() == body


def test_project_cost_settings_roundtrip_and_validation(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project = client.post("/api/projects", json={"path": str(SAMPLE)}).json()

    initial = client.get(f"/api/projects/{project['id']}/cost-settings")
    assert initial.status_code == 200
    assert initial.json() == {
        "input_price_per_million": 0.0,
        "output_price_per_million": 0.0,
        "budget": None,
    }

    response = client.patch(
        f"/api/projects/{project['id']}/cost-settings",
        json={
            "input_price_per_million": 1.5,
            "output_price_per_million": 3.0,
            "budget": 20.0,
        },
    )
    assert response.status_code == 200
    assert response.json() == {
        "input_price_per_million": 1.5,
        "output_price_per_million": 3.0,
        "budget": 20.0,
    }
    assert client.get(f"/api/projects/{project['id']}/cost-settings").json() == response.json()

    invalid = client.patch(
        f"/api/projects/{project['id']}/cost-settings",
        json={"input_price_per_million": -1, "output_price_per_million": 0, "budget": None},
    )
    assert invalid.status_code in (400, 422)
    assert client.get(f"/api/projects/{project['id']}/cost-settings").json() == response.json()


def test_cost_table_exports_json_and_csv(tmp_path: Path) -> None:
    from urllib.parse import parse_qs, urlparse

    client = TestClient(create_app(artifact_root=tmp_path))
    project = client.post("/api/projects", json={"path": str(SAMPLE)}).json()

    for fmt in ("json", "csv"):
        response = client.get(
            f"/api/projects/{project['id']}/cost-table", params={"format": fmt}
        )
        assert response.status_code == 200
        body = response.json()
        assert body["format"] == fmt
        filename = f"cost-table-{project['id']}.{fmt}"
        assert (tmp_path / filename).is_file()
        parsed = urlparse(body["url"])
        assert parsed.path == f"/api/artifacts/{filename}"
        assert parse_qs(parsed.query)["sig"]

    json_body = json.loads((tmp_path / f"cost-table-{project['id']}.json").read_text())
    assert json_body["project_id"] == project["id"]
    assert "rows" in json_body and "total_cost" in json_body
    csv_text = (tmp_path / f"cost-table-{project['id']}.csv").read_text()
    assert "episode_index" in csv_text and "total_cost" in csv_text

    invalid = client.get(
        f"/api/projects/{project['id']}/cost-table", params={"format": "xml"}
    )
    assert invalid.status_code == 400


def test_budget_pause_blocks_cleaning_and_explicit_continue_resumes(
    tmp_path: Path, monkeypatch
) -> None:
    from robot_data_studio.quality import (
        BudgetPausedError,
        CleaningConfig,
        CostSettings,
        VlmSettings,
    )

    service = ProjectService(tmp_path)
    project = service.create(str(SAMPLE), format_hint="lerobot_v2_1")
    monkeypatch.setattr(
        service,
        "vlm_settings",
        lambda _project_id: VlmSettings(
            enabled=True, provider="Local", model_version="v1", sample_frames=4
        ),
    )
    monkeypatch.setattr(
        service,
        "cost_settings",
        lambda _project_id: CostSettings(
            input_price_per_million=10_000.0,
            output_price_per_million=10_000.0,
            budget=0.001,
        ),
    )
    config = CleaningConfig()

    with pytest.raises(BudgetPausedError):
        service.run_cleaning(project.id, config)
    assert service._cleaning_store(project.id).load() is None

    from robot_data_studio.quality.cost import estimate_batch_cost

    total, _ = estimate_batch_cost(
        episodes=service.reader(project.id).list_episodes(),
        settings=CostSettings(input_price_per_million=10_000.0, output_price_per_million=10_000.0),
        vlm=VlmSettings(enabled=True, sample_frames=4),
    )
    actor = Actor(uuid="budget-actor", name="预算操作人", anonymous=False)
    service.continue_budget(project.id, total, actor)
    cleaned = service.run_cleaning(project.id, config)
    assert cleaned.summary.total > 0
    assert service._cleaning_store(project.id).load() is not None
    assert service._budget_continuations.get(project.id) is None


def test_budget_pause_also_blocks_filters_and_pipeline(tmp_path: Path, monkeypatch) -> None:
    from robot_data_studio.quality import (
        BudgetPausedError,
        CleaningConfig,
        CostSettings,
        VlmSettings,
    )

    service = ProjectService(tmp_path)
    project = service.create(str(SAMPLE), format_hint="lerobot_v2_1")
    monkeypatch.setattr(
        service,
        "vlm_settings",
        lambda _project_id: VlmSettings(enabled=True, provider="Local", model_version="v1"),
    )
    monkeypatch.setattr(
        service,
        "cost_settings",
        lambda _project_id: CostSettings(
            input_price_per_million=10_000.0,
            output_price_per_million=10_000.0,
            budget=0.001,
        ),
    )
    with pytest.raises(BudgetPausedError):
        service.run_filters(project.id)
    with pytest.raises(BudgetPausedError):
        service.run_pipeline(project.id, CleaningConfig())


def test_saved_vlm_api_key_is_used_when_cleaning_runs_without_key(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project = client.post("/api/projects", json={"path": str(SAMPLE)}).json()

    client.patch(
        f"/api/projects/{project['id']}/vlm-settings",
        json={
            "enabled": True,
            "provider": "OpenAI",
            "model": "gpt-4o-mini",
            "api_base_url": "http://localhost:11434/v1",
            "api_key": "secret-key",
            "prompt": "Return JSON. Task: {task}",
            "sample_frames": 6,
        },
    )

    response = client.post(
        f"/api/projects/{project['id']}/cleaning/runs",
        json={
            "pass_threshold": 0.8,
            "review_threshold": 0.6,
            "vlm": {
                "enabled": True,
                "provider": "OpenAI",
                "model": "gpt-4o-mini",
                "api_base_url": "http://localhost:11434/v1",
                "prompt": "Return JSON. Task: {task}",
                "sample_frames": 6,
            },
        },
    )

    assert response.status_code == 201
    first_result = response.json()["summary"]["results"][0]
    messages = [finding["message"] for finding in first_result["findings"]]
    assert "Set OPENAI_API_KEY or enter an API key to use OpenAI VLM scoring." not in messages


def _parse_sse_events(text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for frame in text.split("\n\n"):
        if not frame.strip():
            continue
        name = "message"
        data_line = ""
        for line in frame.split("\n"):
            if line.startswith("event:"):
                name = line[len("event:"):].strip()
            elif line.startswith("data:"):
                data_line += line[len("data:"):].strip()
        if data_line:
            events.append((name, json.loads(data_line)))
    return events


def test_pipeline_stream_emits_progress_and_done_events(
    tmp_path: Path,
    monkeypatch,
) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project = client.post("/api/projects", json={"path": str(SAMPLE)}).json()
    summary_calls = 0
    original_summary = DatasetFilterService.summary

    def counted_summary(self, *args, **kwargs):
        nonlocal summary_calls
        summary_calls += 1
        return original_summary(self, *args, **kwargs)

    monkeypatch.setattr(DatasetFilterService, "summary", counted_summary)

    response = client.post(
        f"/api/projects/{project['id']}/pipeline/runs/stream",
        json={"pass_threshold": 0.85, "review_threshold": 0.65},
    )

    assert response.status_code == 200
    events = _parse_sse_events(response.text)
    progress_events = [data for name, data in events if name == "progress"]
    cleaning_progress = [data for data in progress_events if data["phase"] == "cleaning"]
    filters_progress = [data for data in progress_events if data["phase"] == "filters"]

    assert cleaning_progress, "expected cleaning progress events"
    assert filters_progress, "expected filters progress events"
    assert cleaning_progress[0]["completed"] == 1
    assert cleaning_progress[-1]["completed"] == cleaning_progress[-1]["total"] == 206
    assert filters_progress[-1]["completed"] == filters_progress[-1]["total"] == 206 * 2
    completed = [data["completed"] for data in cleaning_progress]
    assert completed == sorted(completed)

    done_events = [data for name, data in events if name == "done"]
    assert len(done_events) == 1
    payload = done_events[0]
    assert payload["cleaning"]["status"] == "succeeded"
    assert payload["cleaning"]["summary"]["total"] == 206
    assert payload["filters"]["status"] == "succeeded"
    assert payload["filters"]["summary"]["total_episodes"] == 206
    assert summary_calls == 1


def test_selected_pipeline_stream_runs_filters_only_for_selected_episode(
    tmp_path: Path,
) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project = client.post("/api/projects", json={"path": str(SAMPLE)}).json()

    response = client.post(
        f"/api/projects/{project['id']}/pipeline/runs/stream",
        json={"pass_threshold": 0.85, "review_threshold": 0.65, "episode_indexes": [0]},
    )

    assert response.status_code == 200
    events = _parse_sse_events(response.text)
    progress_events = [data for name, data in events if name == "progress"]
    filters_progress = [data for data in progress_events if data["phase"] == "filters"]
    cleaning_progress = [data for data in progress_events if data["phase"] == "cleaning"]
    done_events = [data for name, data in events if name == "done"]

    assert filters_progress[-1]["completed"] == filters_progress[-1]["total"] == 2
    assert cleaning_progress[-1]["completed"] == cleaning_progress[-1]["total"] == 1
    payload = done_events[0]
    assert payload["filters"]["summary"]["total_episodes"] == 1
    assert [episode["episode_index"] for episode in payload["filters"]["summary"]["episodes"]] == [0]
    assert payload["cleaning"]["summary"]["total"] == 206


def test_pipeline_stream_returns_404_for_unknown_project(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))

    response = client.post(
        "/api/projects/does-not-exist/pipeline/runs/stream",
        json={"pass_threshold": 0.85, "review_threshold": 0.65},
    )

    assert response.status_code == 404


def test_budget_continuation_is_persisted_recorded_and_consumed_once(
    tmp_path: Path, monkeypatch
) -> None:
    import robot_data_studio.quality.cost as cost_module
    from robot_data_studio.quality import (
        BudgetPausedError,
        CleaningConfig,
        CostSettings,
        VlmSettings,
    )

    service = ProjectService(tmp_path)
    project = service.create(str(SAMPLE), format_hint="lerobot_v2_1")

    def fake_estimate(*, episodes, settings, vlm):
        del episodes, settings, vlm
        return 10.0, []

    monkeypatch.setattr(cost_module, "estimate_batch_cost", fake_estimate)
    monkeypatch.setattr(
        service,
        "cost_settings",
        lambda _project_id: CostSettings(budget=1.0),
    )
    monkeypatch.setattr(
        service,
        "vlm_settings",
        lambda _project_id: VlmSettings(enabled=True, provider="OpenAI"),
    )

    actor = Actor(uuid="continue-actor", name="继续操作人", anonymous=False)
    recorded = service.continue_budget(project.id, 20.0, actor)
    assert recorded["project_id"] == project.id

    store = service._budget_continuation_store(project.id)
    persisted = store.load()
    assert persisted is not None
    assert persisted.project_id == project.id
    assert persisted.actor.uuid == actor.uuid
    assert persisted.estimate == 20.0
    assert persisted.accepted_at is not None
    assert persisted.consumed_at is None

    preview = service.budget_preflight(
        project.id, CleaningConfig(), consume_continuation=False
    )
    assert preview["status"] == "continued"
    assert store.load() is not None

    claimed = service.budget_preflight(project.id, CleaningConfig())
    assert claimed["status"] == "continued"
    assert claimed["actor"]["uuid"] == actor.uuid
    assert store.load() is None
    assert len(list(store.path.parent.glob("*.consumed-*.json"))) == 1

    with pytest.raises(BudgetPausedError):
        service.budget_preflight(project.id, CleaningConfig())
    assert [event["event"] for event in service.budget_events(project.id)] == [
        "continued",
        "paused",
    ]


def test_run_filters_budget_estimate_uses_selected_episodes(
    tmp_path: Path, monkeypatch
) -> None:
    import robot_data_studio.quality.cost as cost_module
    from robot_data_studio.quality import CostSettings, VlmSettings

    service = ProjectService(tmp_path)
    project = service.create(str(SAMPLE), format_hint="lerobot_v2_1")
    captured: list[int] = []

    def fake_estimate(*, episodes, settings, vlm):
        del settings, vlm
        captured.extend(episode.episode_index for episode in episodes)
        return 0.0, []

    monkeypatch.setattr(cost_module, "estimate_batch_cost", fake_estimate)
    monkeypatch.setattr(
        service,
        "cost_settings",
        lambda _project_id: CostSettings(budget=1.0),
    )
    monkeypatch.setattr(
        service,
        "vlm_settings",
        lambda _project_id: VlmSettings(enabled=True, provider="OpenAI"),
    )

    service.run_filters(project.id, episode_indexes=[1, 2])

    assert captured == [1, 2]


def test_attach_labeling_cost_uses_reported_image_count(tmp_path: Path) -> None:
    service = ProjectService(tmp_path)
    project = service.create(str(SAMPLE), format_hint="lerobot_v2_1")
    service._cleaning_store(project.id).save(service.cleaning_summary(project.id))

    service.attach_labeling_cost(
        project.id,
        0,
        {"input_tokens": 120, "output_tokens": 30},
        prompt="label task",
        image_count=7,
        duration_seconds=1.0,
    )

    summary = service._cleaning_store(project.id).load()
    assert summary is not None
    cost = next(result.cost for result in summary.results if result.episode_index == 0)
    assert cost is not None
    assert cost.image_count == 7
    assert cost.cost_source == "measured"


def test_attach_labeling_cost_without_usage_records_estimated(tmp_path: Path) -> None:
    service = ProjectService(tmp_path)
    project = service.create(str(SAMPLE), format_hint="lerobot_v2_1")
    service._cleaning_store(project.id).save(service.cleaning_summary(project.id))

    service.attach_labeling_cost(
        project.id,
        0,
        None,
        prompt="label task",
        image_count=3,
        duration_seconds=1.0,
    )

    summary = service._cleaning_store(project.id).load()
    assert summary is not None
    cost = next(result.cost for result in summary.results if result.episode_index == 0)
    assert cost is not None
    assert cost.image_count == 3
    assert cost.cost_source == "estimated"


def test_attach_labeling_cost_initializes_missing_cleaning_summary(tmp_path: Path) -> None:
    service = ProjectService(tmp_path)
    project = service.create(str(SAMPLE), format_hint="lerobot_v2_1")
    assert service._cleaning_store(project.id).load() is None

    service.attach_labeling_cost(
        project.id,
        0,
        {"input_tokens": 50, "output_tokens": 10},
        prompt="label task",
        image_count=2,
        duration_seconds=1.0,
    )

    summary = service._cleaning_store(project.id).load()
    assert summary is not None
    cost = next(result.cost for result in summary.results if result.episode_index == 0)
    assert cost is not None
    assert cost.cost_source == "measured"


def test_cost_endpoints_reject_non_finite_values(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project = client.post("/api/projects", json={"path": str(SAMPLE)}).json()

    settings_response = client.patch(
        f"/api/projects/{project['id']}/cost-settings",
        content='{"input_price_per_million": Infinity}',
        headers={"content-type": "application/json"},
    )
    settings = client.get(f"/api/projects/{project['id']}/cost-settings")
    continue_response = client.post(
        f"/api/projects/{project['id']}/cost-continue",
        content='{"estimate": NaN}',
        headers={"content-type": "application/json"},
    )

    assert settings_response.status_code == 400
    assert settings.json() == {
        "input_price_per_million": 0.0,
        "output_price_per_million": 0.0,
        "budget": None,
    }
    assert continue_response.status_code == 400


def test_cost_continue_requires_authenticated_actor(tmp_path: Path, monkeypatch) -> None:
    from robot_data_studio import identity
    from robot_data_studio.identity import Unauthenticated

    client = TestClient(create_app(artifact_root=tmp_path))
    project = client.post("/api/projects", json={"path": str(SAMPLE)}).json()

    def reject(cookies: object) -> Actor:
        raise Unauthenticated("缺少 authtoken cookie")

    monkeypatch.setattr(identity, "require_actor", reject)
    response = client.post(
        f"/api/projects/{project['id']}/cost-continue",
        json={"estimate": 10.0},
    )

    assert response.status_code == 401
