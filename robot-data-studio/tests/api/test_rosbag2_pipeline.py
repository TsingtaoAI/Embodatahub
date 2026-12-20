from pathlib import Path

from fastapi.testclient import TestClient

from apps.api.main import create_app
from tests.formats.test_rosbag2_reader import (
    IMU_TOPIC,
    IMU_TYPE,
    JOINT_STATE_TOPIC,
    JOINT_STATE_TYPE,
    imu_series,
    joint_series,
    write_bag,
)


def test_rosbag2_project_frames_and_deterministic_quality_pipeline(tmp_path: Path) -> None:
    bag = write_bag(
        tmp_path / "robot_run.db3",
        topics=[(JOINT_STATE_TOPIC, JOINT_STATE_TYPE)],
        series={JOINT_STATE_TOPIC: joint_series(60, period_ns=50_000_000)},
    )
    client = TestClient(create_app(artifact_root=tmp_path / "artifacts"))

    created = client.post("/api/projects", json={"path": str(bag)})
    assert created.status_code == 201
    project = created.json()
    assert project["dataset"]["format"] == "rosbag2_sqlite"
    assert project["dataset"]["total_episodes"] == 1
    assert project["dataset"]["total_frames"] == 60

    episodes = client.get(f"/api/projects/{project['id']}/episodes")
    assert episodes.status_code == 200
    assert len(episodes.json()) == 1

    frames = client.get(f"/api/projects/{project['id']}/episodes/0/frames")
    assert frames.status_code == 200
    assert len(frames.json()) == 60
    assert frames.json()[0]["observation_state"] == [0.0, 0.0]
    assert frames.json()[10]["observation_state"] == [10.0, 20.0]

    filters = client.post(f"/api/projects/{project['id']}/filters/runs")
    assert filters.status_code == 201
    filter_body = filters.json()
    assert filter_body["status"] == "succeeded"
    stage_status = filter_body["summary"]["episodes"][0]["stage_status"]
    assert stage_status["visual_quality"]["status"] == "skipped"
    assert stage_status["visual_quality"]["skipped_reason"] == "video_missing"
    assert stage_status["state_action_alignment"]["status"] == "passed"

    cleaning = client.post(
        f"/api/projects/{project['id']}/cleaning/runs",
        json={
            "pass_threshold": 0.85,
            "review_threshold": 0.65,
            "enabled_filter_stages": [
                "visual_quality",
                "state_action_alignment",
                "metadata_completeness",
            ],
        },
    )
    assert cleaning.status_code == 201
    body = cleaning.json()
    assert body["status"] == "succeeded"
    assert body["summary"]["total"] == 1
    result = body["summary"]["results"][0]
    assert result["episode_index"] == 0
    assert result["source"] == "auto"
    assert result["task_success_score"] is None
    assert "visual_quality" not in result["per_attribute_scores"]


def test_imu_only_rosbag2_project_runs_quality_and_cleaning_without_command_action(
    tmp_path: Path,
) -> None:
    bag = write_bag(
        tmp_path / "imu_observation.db3",
        topics=[(IMU_TOPIC, IMU_TYPE)],
        series={IMU_TOPIC: imu_series(60, period_ns=50_000_000)},
    )
    client = TestClient(create_app(artifact_root=tmp_path / "artifacts"))

    created = client.post("/api/projects", json={"path": str(bag)})
    assert created.status_code == 201
    project = created.json()
    assert project["dataset"]["format"] == "rosbag2_sqlite"
    assert project["dataset"]["scalar_keys"] == []
    assert project["dataset"]["features"]["rosbag2.signal_semantics"]["resolved_mode"] == (
        "observation_only"
    )

    frames = client.get(f"/api/projects/{project['id']}/episodes/0/frames")
    assert frames.status_code == 200
    payload = frames.json()
    assert len(payload) == 60
    assert payload[10]["observation_state"] == []
    assert payload[10]["action"] == []
    assert payload[10]["sensor_observations"][IMU_TOPIC][4:7] == [10.0, 20.0, 0.0]

    filters = client.post(f"/api/projects/{project['id']}/filters/runs")
    assert filters.status_code == 201
    filter_body = filters.json()
    assert filter_body["status"] == "succeeded"
    stage_status = filter_body["summary"]["episodes"][0]["stage_status"]
    assert stage_status["visual_quality"]["status"] == "skipped"
    assert stage_status["visual_quality"]["skipped_reason"] == "video_missing"
    assert stage_status["state_action_alignment"]["status"] == "skipped"
    assert stage_status["state_action_alignment"]["skipped_reason"] == (
        "no_state_action_signals"
    )

    cleaning = client.post(
        f"/api/projects/{project['id']}/cleaning/runs",
        json={
            "pass_threshold": 0.85,
            "review_threshold": 0.65,
            "enabled_filter_stages": [
                "visual_quality",
                "state_action_alignment",
                "metadata_completeness",
            ],
        },
    )
    assert cleaning.status_code == 201
    body = cleaning.json()
    assert body["status"] == "succeeded"
    assert body["summary"]["total"] == 1
    assert body["summary"]["results"][0]["episode_index"] == 0
