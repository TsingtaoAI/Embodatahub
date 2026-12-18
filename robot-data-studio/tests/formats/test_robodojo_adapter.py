from __future__ import annotations

from pathlib import Path

from robot_data_studio.formats import FormatRegistry, RoboDojoDemoDatasetAdapter

from tests.formats.adapter_contract_suite import run_adapter_contract_suite

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "robodojo_demo"


def test_robodojo_demo_adapter_passes_shared_contract_suite(tmp_path: Path) -> None:
    result = run_adapter_contract_suite(
        RoboDojoDemoDatasetAdapter,
        FIXTURE,
        tmp_path=tmp_path,
        expected_episode_count=2,
    )

    assert result.contract.identity.format_id == "robodojo_demo"
    assert result.contract.identity.format_version == "1.0"
    metadata = result.metadata
    assert metadata.format == "robodojo_demo"
    assert metadata.version == "1.0"
    assert metadata.robot_type == "franka_panda"
    assert metadata.fps == 30.0
    assert metadata.total_episodes == 2
    assert metadata.total_frames == 7
    assert metadata.video_keys == []
    assert metadata.scalar_keys == ["observation.state", "action"]
    assert metadata.features["observation.state"] == {"dtype": "float32", "shape": [3]}
    assert metadata.features["action"] == {"dtype": "float32", "shape": [3]}
    assert metadata.path == str(FIXTURE.resolve())

    assert [episode.episode_index for episode in result.episodes] == [0, 1]
    first = result.episodes[0]
    assert first.tasks == ["pick up the red cube and place it in the bin"]
    assert first.length == 4
    assert first.duration_seconds == round(4 / 30.0, 6)
    assert first.data_file == "tasks/pick_place/episode_000000.json"
    assert first.video_files == {}
    assert [subtask.prompt for subtask in first.subtasks] == [
        "reach for the red cube",
        "place the cube in the bin",
    ]
    assert first.subtasks[0].start_frame == 0
    assert first.subtasks[0].end_frame == 1
    assert first.subtasks[0].start_seconds == 0.0
    assert first.subtasks[0].skill == "reach"
    assert first.subtasks[0].track == "left"
    assert first.subtasks[0].is_mistake is False

    second = result.episodes[1]
    assert second.tasks == ["stack the blue block on the green block"]
    assert second.length == 3
    assert second.subtasks == []

    frames = result.frames[0]
    assert len(frames) == 4
    assert frames[0].timestamp == 0.0
    assert frames[0].observation_state == [0.1, 0.2, 0.3]
    assert frames[0].action == [0.0, 0.1, 0.2]
    assert frames[-1].timestamp == 0.1
    assert len(result.frames[1]) == 3


def test_robodojo_demo_adapter_opens_through_default_registry() -> None:
    registry = FormatRegistry.default()
    adapter = registry.open_dataset(FIXTURE)
    assert isinstance(adapter, RoboDojoDemoDatasetAdapter)
    adapter_by_hint = registry.open_dataset(FIXTURE, format_hint="robodojo_demo@1.0")
    assert isinstance(adapter_by_hint, RoboDojoDemoDatasetAdapter)
    assert adapter.metadata() == adapter_by_hint.metadata()
    assert registry.probe_dataset(FIXTURE) == "robodojo_demo"
