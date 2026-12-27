from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from robot_data_studio.quality.motioncore_signals import MotionCoreSignalStore

CONTRACT_ROOT = Path(__file__).resolve().parents[3] / "contracts/motioncore/v1"


def _lineage() -> dict[str, str]:
    return {
        "provenance_ref": "artifacts/motioncore/task-1.json",
        "provenance_hash": "a" * 64,
        "remote_task_id": "task-1",
        "artifact_id": "artifact-1",
        "mode": "production",
    }


def test_registered_signals_import_and_query_with_lineage(tmp_path: Path) -> None:
    store = MotionCoreSignalStore(tmp_path)
    store.register("mc.speed", value_type="scalar", derivation="estimated")
    store.register("mc.action", value_type="vector", derivation="distilled")

    record = store.import_episode(
        2,
        frame_count=2,
        signals=[
            {"name": "mc.speed", "values": [0.1, 0.2]},
            {"name": "mc.action", "values": [[1.0, 2.0], [3.0, 4.0]]},
        ],
        lineage=_lineage(),
    )

    assert record["signals"]["mc.speed"] == [0.1, 0.2]
    assert record["lineage"] == _lineage()
    assert record["mode"] == "production"
    assert store.episode(2) == record
    assert [item["name"] for item in store.list_registered()] == ["mc.action", "mc.speed"]


@pytest.mark.parametrize(
    "signals",
    [
        [{"name": "mc.speed", "values": [1.0, 2.0]}, {"name": "mc.unknown", "values": [3.0, 4.0]}],
        [{"name": "mc.speed", "values": [1.0]}, {"name": "mc.action", "values": [[1.0], "bad"]}],
    ],
)
def test_invalid_batch_is_rejected_without_partial_storage(
    tmp_path: Path, signals: list[dict]
) -> None:
    store = MotionCoreSignalStore(tmp_path)
    store.register("mc.speed", value_type="scalar", derivation="recorded")
    store.register("mc.action", value_type="vector", derivation="estimated")

    with pytest.raises(ValueError):
        store.import_episode(0, frame_count=2, signals=signals, lineage=_lineage())

    assert not (tmp_path / "motioncore-signals/episodes/episode-0.json").exists()
    assert store.episode(0)["signals"] == {}


def test_signal_registration_and_import_contract_schemas() -> None:
    registration = json.loads(
        (CONTRACT_ROOT / "derived-signal.schema.json").read_text(encoding="utf-8")
    )
    Draft202012Validator(registration).validate(
        {"name": "mc.speed", "value_type": "scalar", "derivation": "estimated"}
    )
    payload_schema = json.loads(
        (CONTRACT_ROOT / "signal-import.schema.json").read_text(encoding="utf-8")
    )
    Draft202012Validator(payload_schema).validate(
        {
            "episode_index": 0,
            "signals": [{"name": "mc.speed", "values": [1.0, 2.0]}],
            "lineage": _lineage(),
        }
    )
