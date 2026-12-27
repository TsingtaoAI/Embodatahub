from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from robot_data_studio.labeling import (
    EpisodeWindow,
    WindowAnnotations,
    WindowPlanError,
    WindowProcessingError,
    WindowProcessingLedger,
    WindowRequestError,
    WindowStitchingError,
    execute_window_plan,
    split_episode_windows,
    stitch_window_annotations,
    validate_document,
)
from robot_data_studio.labeling.models import ProducerDeclaration

FPS = 10.0
FRAME_COUNT = 6000  # 10 minutes at 10 fps


def _producer() -> dict[str, Any]:
    return ProducerDeclaration(
        name="deterministic-stage",
        kind="deterministic",
        inputs=("observation.state", "frame"),
        output="annotation",
        confidence_semantics="anchor strength",
        source="tests",
    ).as_dict()


def _evidence(
    start_frame: int,
    end_frame: int,
    *,
    artifact_ref: str,
) -> dict[str, Any]:
    return {
        "frame": start_frame,
        "start_frame": start_frame,
        "end_frame": end_frame,
        "start_seconds": round(start_frame / FPS, 9),
        "end_seconds": round(end_frame / FPS, 9),
        "artifact_ref": artifact_ref,
        "resolved": True,
        "unresolved_references": [],
    }


def _annotation(
    *,
    start_frame: int,
    end_frame: int,
    artifact_ref: str,
    **fields: Any,
) -> dict[str, Any]:
    return {
        "confidence": 0.9,
        "limitation": "constructed long-episode fixture",
        "producer": _producer(),
        "evidence": _evidence(start_frame, end_frame, artifact_ref=artifact_ref),
        "start_frame": start_frame,
        "end_frame": end_frame,
        "start_seconds": round(start_frame / FPS, 9),
        "end_seconds": round(end_frame / FPS, 9),
        **fields,
    }


def _long_windows() -> tuple[EpisodeWindow, ...]:
    return split_episode_windows(
        "ep-long",
        frame_count=FRAME_COUNT,
        fps=FPS,
        window_seconds=120.0,
    )


def _base_timeline() -> dict[str, Any]:
    annotation = {
        "confidence": 0.9,
        "limitation": "constructed long-episode fixture",
        "producer": _producer(),
        "evidence": _evidence(0, 10, artifact_ref="artifacts/ep-long/thumb.png"),
    }
    return {
        "view": "v1",
        "episode_id": "ep-long",
        "label_version": "a" * 64,
        "artifact_ref": "artifacts/label-timeline/label.json",
        "producer_identity": "deterministic-v1",
        "canonical_inputs": ["dataset://proj/ep-long"],
        "stages": [],
        "subgoals": [],
        "mistakes": [],
        "outcome": {**annotation, "status": "success", "progress": 1.0},
        "execution_score": {
            "value": None,
            "producer_name": None,
            "limitation": "no score producer was recorded",
        },
        "linked_event_ids": [],
        "instruction_verifications": [],
    }


def test_ten_minute_episode_splits_into_contiguous_windows() -> None:
    windows = _long_windows()

    assert len(windows) == 5
    assert [window.start_frame for window in windows] == [0, 1200, 2400, 3600, 4800]
    assert [window.end_frame for window in windows] == [1199, 2399, 3599, 4799, 5999]
    assert windows[0].start_seconds == 0.0
    assert windows[0].end_seconds == 119.9
    assert windows[1].start_seconds == 120.0
    assert windows[-1].end_seconds == 599.9
    assert len({window.window_id for window in windows}) == 5
    assert all(
        windows[index].start_frame == windows[index - 1].end_frame + 1
        for index in range(1, len(windows))
    )

    with pytest.raises(WindowPlanError):
        split_episode_windows("ep", frame_count=0, fps=10.0, window_seconds=120.0)
    with pytest.raises(WindowPlanError):
        split_episode_windows("ep", frame_count=10, fps=0.0, window_seconds=120.0)
    with pytest.raises(WindowPlanError):
        split_episode_windows(
            "ep", frame_count=10, fps=10.0, window_seconds=float("nan")
        )
    with pytest.raises(WindowPlanError):
        split_episode_windows(" ", frame_count=10, fps=10.0, window_seconds=120.0)


def test_window_executor_requests_each_window_and_stitches_absolute_coordinates() -> None:
    windows = split_episode_windows("ep-run", frame_count=20, fps=10.0, window_seconds=1.0)
    requested: list[str] = []

    def request(window: EpisodeWindow) -> dict[str, Any]:
        requested.append(window.window_id)
        return {
            "window_id": window.window_id,
            "stages": [
                _annotation(
                    start_frame=0,
                    end_frame=window.frame_count - 1,
                    artifact_ref=f"artifacts/{window.index}.png",
                    name=f"stage-{window.index}",
                )
            ],
        }

    execution = execute_window_plan(windows, request)

    assert requested == [window.window_id for window in windows]
    assert execution["status"] == "completed"
    assert [entry["coverage"]["frame_count"] for entry in execution["windows"]] == [
        window.frame_count for window in windows
    ]
    assert execution["stitched"]["stages"][-1]["start_frame"] == windows[-1].start_frame


def test_window_executor_records_failures_without_stitching_partial_output() -> None:
    windows = split_episode_windows("ep-failure", frame_count=30, fps=10.0, window_seconds=1.0)

    def request(window: EpisodeWindow) -> dict[str, Any]:
        if window.index == 1:
            raise WindowRequestError("window request timed out")
        return {"window_id": window.window_id}

    execution = execute_window_plan(windows, request)

    assert execution["status"] == "failed"
    assert execution["stitched"] is None
    assert execution["windows"][1]["failure_reason"] == "window request timed out"
    assert execution["windows"][0]["status"] == "completed"
    assert execution["windows"][2]["status"] == "completed"


def test_window_executor_reports_unavailable_client_for_every_window() -> None:
    windows = split_episode_windows(
        "ep-unavailable", frame_count=20, fps=10.0, window_seconds=1.0
    )

    execution = execute_window_plan(
        windows, None, unavailable_reason="VLM provider is not configured"
    )

    assert execution["status"] == "unavailable"
    assert execution["stitched"] is None
    assert all(item["status"] == "unavailable" for item in execution["windows"])
    assert all(
        item["failure_reason"] == "VLM provider is not configured"
        for item in execution["windows"]
    )


def test_stitching_preserves_identity_and_evidence_without_duplicates() -> None:
    windows = _long_windows()
    annotation_producer = _producer()
    results = [
        WindowAnnotations(
            window_id=windows[0].window_id,
            stages=(
                _annotation(
                    start_frame=0,
                    end_frame=599,
                    artifact_ref="artifacts/ep-long/w0-stage.png",
                    name="approach",
                    annotation_id="stage-approach",
                ),
            ),
        ),
        WindowAnnotations(
            window_id=windows[1].window_id,
            stages=(
                _annotation(
                    start_frame=0,
                    end_frame=999,
                    artifact_ref="artifacts/ep-long/w1-grasp.png",
                    name="grasp",
                    annotation_id="stage-grasp",
                ),
            ),
            subgoals=(
                _annotation(
                    start_frame=1000,
                    end_frame=1199,
                    artifact_ref="artifacts/ep-long/w1-subgoal.png",
                    name="transport",
                    status="achieved",
                    annotation_id="subgoal-transport",
                ),
            ),
        ),
        WindowAnnotations(
            window_id=windows[2].window_id,
            subgoals=(
                _annotation(
                    start_frame=0,
                    end_frame=199,
                    artifact_ref="artifacts/ep-long/w2-subgoal.png",
                    name="transport",
                    status="achieved",
                    annotation_id="subgoal-transport",
                ),
            ),
        ),
        WindowAnnotations(
            window_id=windows[3].window_id,
            mistakes=(
                _annotation(
                    start_frame=1100,
                    end_frame=1199,
                    artifact_ref="artifacts/ep-long/w3-slip.png",
                    type="slip",
                    recovery=None,
                ),
            ),
        ),
        WindowAnnotations(
            window_id=windows[4].window_id,
            stages=(
                _annotation(
                    start_frame=100,
                    end_frame=300,
                    artifact_ref="artifacts/ep-long/w4-place.png",
                    name="place",
                    annotation_id="stage-place",
                ),
            ),
            mistakes=(
                _annotation(
                    start_frame=0,
                    end_frame=50,
                    artifact_ref="artifacts/ep-long/w4-slip.png",
                    type="slip",
                    recovery=None,
                ),
            ),
        ),
    ]

    stitched = stitch_window_annotations("ep-long", windows, results)

    assert stitched["episode_id"] == "ep-long"
    assert stitched["window_ids"] == [window.window_id for window in windows]

    assert len(stitched["subgoals"]) == 1
    subgoal = stitched["subgoals"][0]
    assert subgoal["name"] == "transport"
    assert subgoal["start_frame"] == 2200
    assert subgoal["end_frame"] == 2599
    assert subgoal["start_seconds"] == 220.0
    assert subgoal["end_seconds"] == 259.9
    assert {ref["artifact_ref"] for ref in subgoal["evidence_refs"]} == {
        "artifacts/ep-long/w1-subgoal.png",
        "artifacts/ep-long/w2-subgoal.png",
    }
    assert {
        (ref["start_frame"], ref["end_frame"]) for ref in subgoal["evidence_refs"]
    } == {(2200, 2399), (2400, 2599)}
    assert subgoal["evidence"]["start_frame"] == 2200
    assert subgoal["evidence"]["end_frame"] == 2599
    assert subgoal["evidence"]["start_seconds"] == 220.0
    assert subgoal["evidence"]["end_seconds"] == 259.9
    assert subgoal["evidence"]["resolved"] is True
    assert subgoal["evidence"]["artifact_ref"] is None

    assert len(stitched["mistakes"]) == 1
    mistake = stitched["mistakes"][0]
    assert mistake["type"] == "slip"
    assert mistake["start_frame"] == 4700
    assert mistake["end_frame"] == 4850
    assert len(mistake["evidence_refs"]) == 2

    assert len(stitched["stages"]) == 3
    assert {stage["name"] for stage in stitched["stages"]} == {
        "approach",
        "grasp",
        "place",
    }
    place = next(stage for stage in stitched["stages"] if stage["name"] == "place")
    assert place["start_frame"] == 4900
    assert place["end_frame"] == 5100

    document = {
        **_base_timeline(),
        "stages": stitched["stages"],
        "subgoals": stitched["subgoals"],
        "mistakes": stitched["mistakes"],
    }
    result = validate_document(document, frame_count=FRAME_COUNT)
    assert result.valid, result.errors
    assert annotation_producer["kind"] == "deterministic"


def test_stitching_rejects_duplicates_out_of_bounds_and_conflicts() -> None:
    windows = _long_windows()
    base_results = [
        WindowAnnotations(window_id=window.window_id) for window in windows
    ]

    duplicate_window_results = [
        WindowAnnotations(window_id=windows[0].window_id),
        *base_results,
    ]
    with pytest.raises(WindowStitchingError, match="duplicate annotation result"):
        stitch_window_annotations("ep-long", windows, duplicate_window_results)

    with pytest.raises(WindowStitchingError, match="missing annotation results"):
        stitch_window_annotations("ep-long", windows, base_results[:-1])

    with pytest.raises(WindowStitchingError, match="unknown window"):
        stitch_window_annotations(
            "ep-long",
            windows,
            [{"window_id": "ep-long:window:99"}, *base_results[1:]],
        )

    duplicate_identity = [
        WindowAnnotations(
            window_id=windows[0].window_id,
            stages=(
                _annotation(
                    start_frame=0,
                    end_frame=10,
                    artifact_ref="artifacts/a.png",
                    name="approach",
                ),
                _annotation(
                    start_frame=20,
                    end_frame=30,
                    artifact_ref="artifacts/b.png",
                    name="approach",
                ),
            ),
        ),
        *base_results[1:],
    ]
    with pytest.raises(WindowStitchingError, match="duplicate annotation identity"):
        stitch_window_annotations("ep-long", windows, duplicate_identity)

    out_of_bounds = [
        WindowAnnotations(
            window_id=windows[0].window_id,
            stages=(
                _annotation(
                    start_frame=1199,
                    end_frame=1200,
                    artifact_ref="artifacts/a.png",
                    name="approach",
                ),
            ),
        ),
        *base_results[1:],
    ]
    with pytest.raises(WindowStitchingError, match="outside window frames"):
        stitch_window_annotations("ep-long", windows, out_of_bounds)

    conflicting = [
        WindowAnnotations(
            window_id=windows[1].window_id,
            subgoals=(
                _annotation(
                    start_frame=0,
                    end_frame=1199,
                    artifact_ref="artifacts/a.png",
                    name="transport",
                    status="partial",
                    annotation_id="subgoal-transport",
                ),
            ),
        ),
        WindowAnnotations(
            window_id=windows[2].window_id,
            subgoals=(
                _annotation(
                    start_frame=0,
                    end_frame=100,
                    artifact_ref="artifacts/b.png",
                    name="transport",
                    status="achieved",
                    annotation_id="subgoal-transport",
                ),
            ),
        ),
        *(WindowAnnotations(window_id=window.window_id) for window in windows if window.index not in {1, 2}),
    ]
    with pytest.raises(WindowStitchingError, match="conflicting field 'status'"):
        stitch_window_annotations("ep-long", windows, conflicting)


def test_partial_window_retry_creates_no_duplicate_cost(tmp_path: Path) -> None:
    windows = _long_windows()
    ledger_path = tmp_path / "window-ledger.json"
    ledger = WindowProcessingLedger(ledger_path)
    result = [
        WindowAnnotations(
            window_id=window.window_id,
            stages=(
                _annotation(
                    start_frame=0,
                    end_frame=10,
                    artifact_ref=f"artifacts/ep-long/w{window.index}.png",
                    name=f"stage-{window.index}",
                ),
            ),
        )
        for window in windows
    ]

    for window, annotation in zip(windows, result, strict=True):
        if window.index == 3:
            failed = ledger.record_failed(window, reason="annotator timeout")
            assert failed.status == "failed"
            assert failed.attempt == 1
            assert failed.cost is None
        else:
            ledger.record_completed(window, cost=0.25, annotation=annotation)

    assert ledger.pending_windows(windows) == (windows[3],)
    before = {record.window_id: record for record in ledger.cost_records("ep-long")}
    assert len(before) == 4
    assert ledger.total_cost("ep-long") == pytest.approx(1.0)

    retry_windows = ledger.pending_windows(windows)
    assert [window.window_id for window in retry_windows] == [windows[3].window_id]
    retried = ledger.record_completed(
        retry_windows[0],
        cost=0.25,
        annotation=result[3],
    )
    assert retried.attempt == 2
    assert retried.status == "completed"
    assert ledger.pending_windows(windows) == ()

    cost_records = ledger.cost_records("ep-long")
    assert len(cost_records) == 5
    assert ledger.total_cost("ep-long") == pytest.approx(1.25)
    after = {record.window_id: record for record in cost_records}
    for window_id, record in before.items():
        assert after[window_id] == record

    original = ledger.record("ep-long", windows[0].window_id)
    assert original is not None
    replay = ledger.record_completed(
        windows[0],
        cost=0.25,
        annotation=original.annotation,
    )
    assert replay == original
    assert len(ledger.cost_records("ep-long")) == 5
    assert ledger.total_cost("ep-long") == pytest.approx(1.25)

    with pytest.raises(WindowProcessingError, match="cost is immutable"):
        ledger.record_completed(
            windows[0],
            cost=0.5,
            annotation=original.annotation,
        )
    with pytest.raises(WindowProcessingError, match="cannot be marked failed"):
        ledger.record_failed(windows[0], reason="late failure")

    reloaded = WindowProcessingLedger(ledger_path)
    assert len(reloaded.cost_records("ep-long")) == 5
    assert reloaded.total_cost("ep-long") == pytest.approx(1.25)
    retried_record = reloaded.record("ep-long", windows[3].window_id)
    assert retried_record is not None
    assert retried_record.attempt == 2
    assert len(reloaded.completed_annotations("ep-long")) == 5
