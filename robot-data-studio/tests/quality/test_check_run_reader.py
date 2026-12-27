from __future__ import annotations

import json
from pathlib import Path

import pytest

from robot_data_studio.audit import events
from robot_data_studio.quality.check_run_reader import (
    load_check_run_artifact,
    read_check_run_document,
)


def _event_document(episode_id: str = "3") -> dict[str, object]:
    event = events.new_event(
        event_id="event-1",
        dataset_id="project-1",
        scope="episode",
        code="action_jump",
        summary="Unexpected action jump",
        detail_target=events.DetailTarget(
            project_id="project-1",
            run_id="run-1",
            stage_id="sudden_change",
            episode_id=episode_id,
        ),
        evidence=(events.MeasurementEvidence(name="delta", value=1.0),),
        confidence=0.8,
        limitation="sampled frames only",
        producer=events.EventProducer(kind="deterministic", name="checks", version="1"),
        created_at="2026-12-27T00:00:00Z",
        episode_id=episode_id,
    )
    return events.event_to_document(event)


def _document(event: dict[str, object] | None = None) -> dict[str, object]:
    return {
        "run_id": "run-1",
        "checks": [
            {
                "check_id": "signal_integrity",
                "status": "finding",
                "scope": "dataset",
                "reason": "one episode has a finding",
                "limitations": ["sampled frames only"],
                "event_ids": ["event-1"],
            }
        ],
        "events": [event or _event_document()],
    }


def test_reads_check_status_event_and_historical_episode_identity() -> None:
    for episode_id in ("3", "ep-3", "project-1/ep-3"):
        result = read_check_run_document(_document(_event_document(episode_id)), project_id="project-1")

        assert result.status == "available"
        assert result.artifact is not None
        assert result.artifact.report.checks[0].status == "finding"
        assert result.artifact.report.checks[0].limitations == ["sampled frames only"]
        assert result.artifact.events_by_episode[3][0]["event_id"] == "event-1"


def test_missing_artifact_is_unavailable(tmp_path: Path) -> None:
    result = load_check_run_artifact(tmp_path / "checks.json", project_id="project-1")

    assert result.status == "unavailable"
    assert result.reason == "checks.json is missing"


@pytest.mark.parametrize("content", ["{", "[]", "null"])
def test_corrupt_or_wrong_shape_artifact_is_unavailable(tmp_path: Path, content: str) -> None:
    path = tmp_path / "checks.json"
    path.write_text(content, encoding="utf-8")

    result = load_check_run_artifact(path, project_id="project-1")

    assert result.status == "unavailable"
    assert result.reason


def test_non_v1_event_is_unavailable() -> None:
    document = _event_document()
    document["schema_version"] = "2.0"

    result = read_check_run_document(_document(document), project_id="project-1")

    assert result.status == "unavailable"
    assert "schema_version" in (result.reason or "")


@pytest.mark.parametrize(
    ("episode_index", "episode_id"),
    [(4, "ep-3"), (3, "other-project/ep-3")],
)
def test_conflicting_or_foreign_episode_identity_is_unavailable(
    episode_index: int,
    episode_id: str,
) -> None:
    document = _event_document(episode_id)
    document["episode_index"] = episode_index

    result = read_check_run_document(_document(document), project_id="project-1")

    assert result.status == "unavailable"
    assert result.reason


def test_reads_integer_episode_index_as_authoritative_when_identity_agrees() -> None:
    document = _event_document("ep-3")
    document["episode_index"] = 3

    result = read_check_run_document(_document(document), project_id="project-1")

    assert result.status == "available"
    assert result.artifact is not None
    assert 3 in result.artifact.events_by_episode


def test_read_does_not_rewrite_artifact(tmp_path: Path) -> None:
    path = tmp_path / "checks.json"
    original = json.dumps(_document(), indent=2)
    path.write_text(original, encoding="utf-8")

    result = load_check_run_artifact(path, project_id="project-1")

    assert result.status == "available"
    assert path.read_text(encoding="utf-8") == original
