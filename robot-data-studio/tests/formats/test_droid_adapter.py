from __future__ import annotations

from pathlib import Path

from robot_data_studio.formats import DroidDemoDatasetAdapter, FormatRegistry

from tests.formats.adapter_contract_suite import run_adapter_contract_suite

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "droid_demo"


def test_droid_demo_adapter_passes_shared_contract_suite(tmp_path: Path) -> None:
    result = run_adapter_contract_suite(
        DroidDemoDatasetAdapter,
        FIXTURE,
        tmp_path=tmp_path,
        expected_episode_count=2,
    )

    assert result.contract.identity.format_id == "droid_demo"
    assert result.contract.identity.format_version == "1.0"
    metadata = result.metadata
    assert metadata.format == "droid_demo"
    assert metadata.version == "1.0"
    assert metadata.robot_type == "franka_panda_droid"
    assert metadata.fps == 15.0
    assert metadata.total_episodes == 2
    assert metadata.total_frames == 7
    assert metadata.video_keys == []
    assert metadata.scalar_keys == ["observation.state", "action"]
    assert metadata.features["observation.state"] == {"dtype": "float64", "shape": [7]}
    assert metadata.features["action"] == {"dtype": "float64", "shape": [7]}
    assert metadata.path == str(FIXTURE.resolve())

    assert [episode.episode_index for episode in result.episodes] == [0, 1]
    first = result.episodes[0]
    assert first.tasks == ["open the top drawer"]
    assert first.length == 3
    assert first.duration_seconds == round(3 / 15.0, 6)
    assert first.data_file == "recordings/droid_000001/trajectory.json"
    assert first.subtasks == []
    assert first.video_files == {}

    second = result.episodes[1]
    assert second.tasks == ["close the top drawer"]
    assert second.length == 4
    assert second.duration_seconds == round(4 / 15.0, 6)
    assert second.data_file == "recordings/droid_000002/trajectory.json"

    frames = result.frames[1]
    assert len(frames) == 4
    assert frames[0].timestamp == 0.0
    assert frames[0].observation_state == [0.2, 0.1, 0.4, 0.3, 0.6, 0.5, 0.8]
    assert frames[0].action == [0.05, 0.15, 0.25, 0.35, 0.45, 0.55, 0.65]
    assert frames[-1].timestamp == 0.2
    assert len(result.frames[0]) == 3


def test_droid_demo_adapter_opens_through_default_registry() -> None:
    registry = FormatRegistry.default()
    adapter = registry.open_dataset(FIXTURE)
    assert isinstance(adapter, DroidDemoDatasetAdapter)
    adapter_by_hint = registry.open_dataset(FIXTURE, format_hint="droid_demo@1.0")
    assert isinstance(adapter_by_hint, DroidDemoDatasetAdapter)
    assert adapter.metadata() == adapter_by_hint.metadata()
    assert registry.probe_dataset(FIXTURE) == "droid_demo"
