from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from robot_data_studio.formats import (
    CorruptDatasetError,
    FormatRegistry,
    MissingSidecarError,
    UnsupportedAdapterVersionError,
    UnsupportedDatasetFormat,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures"
ROBODOJO_FIXTURE = FIXTURES / "robodojo_demo"
DROID_FIXTURE = FIXTURES / "droid_demo"


def _copy_fixture(source: Path, destination: Path) -> Path:
    shutil.copytree(source, destination)
    return destination


def test_unknown_format_hint_lists_checked_candidates(tmp_path: Path) -> None:
    registry = FormatRegistry.default()
    with pytest.raises(UnsupportedDatasetFormat) as exc_info:
        registry.open_dataset(tmp_path, format_hint="totally_unknown")
    message = str(exc_info.value)
    assert "totally_unknown" in message
    assert "robodojo_demo@1.0" in message
    assert "droid_demo@1.0" in message
    assert "act_hdf5" in message


def test_unknown_directory_fails_closed_without_heuristic_parsing(tmp_path: Path) -> None:
    root = tmp_path / "mystery_dataset"
    episode = root / "tasks" / "pick_place" / "episode_000000.json"
    episode.parent.mkdir(parents=True)
    episode.write_text(
        json.dumps(
            {
                "episode_index": 0,
                "instruction": "looks like RoboDojo but has no manifest",
                "frames": [
                    {
                        "timestamp": 0.0,
                        "observation_state": [0.0],
                        "action": [0.0],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    registry = FormatRegistry.default()
    assert registry.probe_dataset(root) is None
    with pytest.raises(UnsupportedDatasetFormat) as exc_info:
        registry.open_dataset(root)
    message = str(exc_info.value)
    assert "Checked candidates:" in message
    assert "robodojo_demo@1.0" in message
    assert "droid_demo@1.0" in message

    with pytest.raises(MissingSidecarError) as missing_info:
        registry.open_dataset(root, format_hint="robodojo_demo")
    assert "robodojo.manifest.json" in str(missing_info.value)

    from robot_data_studio.projects.service import ProjectService

    service = ProjectService(tmp_path / "artifacts")
    with pytest.raises(UnsupportedDatasetFormat):
        service.create(str(root))


def test_missing_sidecar_is_reported_with_file_path(tmp_path: Path) -> None:
    root = _copy_fixture(ROBODOJO_FIXTURE, tmp_path / "robodojo_missing_sidecar")
    (root / "robodojo.manifest.json").unlink()
    registry = FormatRegistry.default()
    with pytest.raises(MissingSidecarError) as exc_info:
        registry.open_dataset(root, format_hint="robodojo_demo")
    message = str(exc_info.value)
    assert "robodojo.manifest.json" in message
    assert "robodojo_manifest" in message
    with pytest.raises(UnsupportedDatasetFormat):
        registry.open_dataset(root)


def test_corrupt_manifest_fails_closed_during_auto_detection(tmp_path: Path) -> None:
    root = _copy_fixture(DROID_FIXTURE, tmp_path / "droid_corrupt_manifest")
    manifest = root / "droid.manifest.json"
    manifest.write_text("{not valid json", encoding="utf-8")
    registry = FormatRegistry.default()
    with pytest.raises(CorruptDatasetError) as exc_info:
        registry.open_dataset(root)
    message = str(exc_info.value)
    assert "droid.manifest.json" in message
    assert "invalid JSON" in message
    assert "droid_demo" in message


def test_corrupt_episode_file_and_missing_field_are_reported(tmp_path: Path) -> None:
    root = _copy_fixture(ROBODOJO_FIXTURE, tmp_path / "robodojo_corrupt_episode")
    episode_path = root / "tasks" / "pick_place" / "episode_000000.json"
    payload = json.loads(episode_path.read_text(encoding="utf-8"))
    payload.pop("instruction")
    episode_path.write_text(json.dumps(payload), encoding="utf-8")
    registry = FormatRegistry.default()
    with pytest.raises(CorruptDatasetError) as exc_info:
        registry.open_dataset(root)
    message = str(exc_info.value)
    assert "episode_000000.json" in message
    assert "instruction" in message

    episode_path.write_text("{broken", encoding="utf-8")
    with pytest.raises(CorruptDatasetError) as exc_info:
        registry.open_dataset(root)
    message = str(exc_info.value)
    assert "episode_000000.json" in message
    assert "invalid JSON" in message


def test_incompatible_format_version_fails_closed(tmp_path: Path) -> None:
    root = _copy_fixture(ROBODOJO_FIXTURE, tmp_path / "robodojo_future_version")
    manifest_path = root / "robodojo.manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["format_version"] = "2.0"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    registry = FormatRegistry.default()
    with pytest.raises(UnsupportedAdapterVersionError) as exc_info:
        registry.open_dataset(root)
    message = str(exc_info.value)
    assert "robodojo_demo" in message
    assert "2.0" in message
    assert "1.0" in message
    assert "format_version" in message


def test_explicit_hint_does_not_substitute_another_adapter(tmp_path: Path) -> None:
    registry = FormatRegistry.default()
    with pytest.raises(MissingSidecarError) as exc_info:
        registry.open_dataset(ROBODOJO_FIXTURE, format_hint="droid_demo")
    assert "droid.manifest.json" in str(exc_info.value)

    mismatched = _copy_fixture(
        ROBODOJO_FIXTURE, tmp_path / "robodojo_with_foreign_manifest"
    )
    droid_manifest = json.loads(
        (DROID_FIXTURE / "droid.manifest.json").read_text(encoding="utf-8")
    )
    (mismatched / "robodojo.manifest.json").write_text(
        json.dumps(droid_manifest), encoding="utf-8"
    )
    with pytest.raises(CorruptDatasetError) as exc_info:
        registry.open_dataset(mismatched, format_hint="robodojo_demo")
    assert "format" in str(exc_info.value)
    assert "droid_demo" in str(exc_info.value)


def test_multiple_matching_adapters_are_rejected_as_ambiguous(tmp_path: Path) -> None:
    root = tmp_path / "combined"
    shutil.copytree(ROBODOJO_FIXTURE, root)
    shutil.copytree(DROID_FIXTURE, root, dirs_exist_ok=True)
    registry = FormatRegistry.default()
    with pytest.raises(UnsupportedDatasetFormat) as exc_info:
        registry.open_dataset(root)
    message = str(exc_info.value)
    assert "Ambiguous" in message
    assert "robodojo_demo@1.0" in message
    assert "droid_demo@1.0" in message
