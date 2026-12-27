from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from robot_data_studio.labeling.models import ProducerDeclaration
from robot_data_studio.projects.labeling_vlm import (
    LabelTimelineSemanticResult,
    LabelTimelineVlmAdapter,
)
from robot_data_studio.labeling.store import TimelinePackageStore

from apps.api.main import create_app

SAMPLE = Path("data/samples/lerobot-pusht").resolve()
ARTIFACT_ROOT = "artifacts"


def _producer() -> dict[str, Any]:
    return {
        "name": "deterministic-test",
        "kind": "deterministic",
        "inputs": ["observation.state"],
        "output": "annotation",
        "confidence_semantics": "anchor strength",
        "provenance": {
            "source": "tests",
            "model": None,
            "model_version": None,
            "prompt_version": None,
            "taxonomy_version": "label-timeline-v1",
        },
    }


def _evidence(
    start_frame: int = 0,
    end_frame: int = 2,
    *,
    resolved: bool = True,
    unresolved_references: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "frame": start_frame,
        "start_frame": start_frame,
        "end_frame": end_frame,
        "start_seconds": round(start_frame * 0.1, 4),
        "end_seconds": round(end_frame * 0.1, 4),
        "artifact_ref": "artifacts/label-timeline/thumb.png",
        "resolved": resolved,
        "unresolved_references": list(unresolved_references or []),
    }


def _annotation(
    start_frame: int = 0, end_frame: int = 2, **extra: Any
) -> dict[str, Any]:
    return {
        "confidence": 0.9,
        "limitation": "constructed fixture",
        "producer": _producer(),
        "evidence": _evidence(start_frame, end_frame),
        "start_frame": start_frame,
        "end_frame": end_frame,
        "start_seconds": round(start_frame * 0.1, 4),
        "end_seconds": round(end_frame * 0.1, 4),
        **extra,
    }


def _base_timeline(project_id: str, episode_index: int = 0) -> dict[str, Any]:
    return {
        "view": "v1",
        "episode_id": f"{project_id}/ep-{episode_index}",
        "label_version": "0" * 64,
        "artifact_ref": "artifacts/label-timeline/pending.json",
        "producer_identity": "deterministic-test",
        "canonical_inputs": [f"dataset://{project_id}/ep-{episode_index}/frames"],
        "stages": [_annotation(0, 2, name="approach")],
        "subgoals": [
            _annotation(0, 2, name="reach", status="achieved"),
            _annotation(2, 4, name="grasp", status="partial"),
            _annotation(4, 6, name="place", status="failed"),
        ],
        "mistakes": [],
        "outcome": {
            **_annotation(0, 6),
            "status": "success",
            "progress": 1.0,
        },
        "execution_score": {
            "value": 0.95,
            "producer_name": "episode-score",
            "limitation": "",
        },
        "linked_event_ids": [],
        "instruction_verifications": [],
    }


def _transition(
    *,
    status: str = "confirmed",
    from_state: str | None = "on_table",
    to_state: str | None = "grasped",
    start_frame: int = 2,
    end_frame: int = 3,
) -> dict[str, Any]:
    evidence = _evidence(start_frame, end_frame)
    return {
        "confidence": 0.9 if status == "confirmed" else None,
        "limitation": "" if status == "confirmed" else "no deterministic evidence",
        "producer": _producer(),
        "evidence": evidence,
        "status": status,
        "from_state": from_state,
        "to_state": to_state,
        "start_frame": start_frame,
        "end_frame": end_frame,
        "start_seconds": round(start_frame * 0.1, 4),
        "end_seconds": round(end_frame * 0.1, 4),
    }


def _target_frame(
    *,
    object_id: str,
    kind: str,
    status: str,
    frame: int | None,
    limitation: str = "",
) -> dict[str, Any]:
    evidence = (
        _evidence(frame or 0, frame or 0)
        if status == "recorded"
        else _evidence(
            0,
            0,
            resolved=False,
            unresolved_references=["final result frame was not captured"],
        )
    )
    return {
        "confidence": 0.9 if status == "recorded" else None,
        "limitation": limitation,
        "producer": _producer(),
        "evidence": evidence,
        "object_id": object_id,
        "kind": kind,
        "status": status,
        "frame": frame,
    }


def _client(tmp_path: Path) -> tuple[TestClient, Path]:
    root = tmp_path / ARTIFACT_ROOT
    return TestClient(create_app(artifact_root=root)), root


def _create_project(client: TestClient) -> str:
    response = client.post("/api/projects", json={"path": str(SAMPLE)})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _project_dir(root: Path, project_id: str) -> Path:
    return root / "projects" / project_id


def _publish_timeline(
    root: Path,
    project_id: str,
    timeline: dict[str, Any],
    *,
    episode_index: int = 0,
) -> None:
    store = TimelinePackageStore(root)
    store.publish(
        timeline,
        producer_identity="deterministic-test",
        producer_versions={
            "kind": "deterministic",
            "version": "deterministic-test/v1",
            "taxonomy_version": "label-timeline-v1",
        },
        canonical_inputs=(f"dataset://{project_id}/ep-{episode_index}/frames",),
        set_current=True,
    )


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def test_label_timeline_exposes_dense_states_target_frames_and_missing_result(
    tmp_path: Path,
) -> None:
    client, root = _client(tmp_path)
    project_id = _create_project(client)
    timeline = _base_timeline(project_id)
    timeline["object_states"] = [
        {
            "object_id": "cup-1",
            "category": "grasp_target",
            "transitions": [_transition()],
        },
        {
            "object_id": "bottle-1",
            "category": "operated_object",
            "transitions": [
                _transition(
                    status="indeterminate",
                    from_state="grasped",
                    to_state=None,
                    start_frame=4,
                    end_frame=5,
                )
            ],
        },
        {
            "object_id": "mat-1",
            "category": "placement_location",
            "transitions": [
                _transition(
                    from_state="empty",
                    to_state="occupied",
                    start_frame=5,
                    end_frame=6,
                )
            ],
        },
    ]
    timeline["target_frames"] = [
        _target_frame(
            object_id="cup-1",
            kind="first_target",
            status="recorded",
            frame=2,
            limitation="first target frame",
        ),
        _target_frame(
            object_id="cup-1",
            kind="final_result",
            status="unavailable",
            frame=None,
            limitation="final result frame was not captured",
        ),
    ]
    _publish_timeline(root, project_id, timeline)

    response = client.get(f"/api/projects/{project_id}/episodes/0/label-timeline")
    assert response.status_code == 200, response.text
    body = response.json()
    # Original v1 fields remain readable.
    assert body["view"] == "v1"
    assert len(body["subgoals"]) == 3
    assert body["object_states"][0]["object_id"] == "cup-1"

    dense = body["dense_fields"]
    assert dense["status"] == "recorded"
    assert dense["object_states"]["status"] == "recorded"
    assert dense["target_frames"]["status"] == "recorded"
    assert dense["multimodal_evidence"]["status"] == "not_recorded"
    assert dense["statuses"] == {
        "object_states": "recorded",
        "target_frames": "recorded",
        "multimodal_evidence": "not_recorded",
    }

    objects = {item["object_id"]: item for item in dense["objects"]}
    assert set(objects) == {"cup-1", "bottle-1", "mat-1"}
    assert objects["cup-1"]["category"] == "grasp_target"
    confirmed = objects["cup-1"]["transitions"][0]
    assert confirmed["status"] == "confirmed"
    assert confirmed["from_state"] == "on_table"
    assert confirmed["to_state"] == "grasped"
    assert confirmed["confidence"] == 0.9
    assert confirmed["producer"]["kind"] == "deterministic"
    assert confirmed["evidence"]["resolved"] is True
    assert objects["cup-1"]["first_target_frame"]["status"] == "recorded"
    assert objects["cup-1"]["first_target_frame"]["frame"] == 2
    unavailable = objects["cup-1"]["final_result_frame"]
    assert unavailable["status"] == "unavailable"
    assert unavailable["frame"] is None
    assert unavailable["reason"]

    indeterminate = objects["bottle-1"]["transitions"][0]
    assert indeterminate["status"] == "indeterminate"
    assert indeterminate["to_state"] is None
    assert indeterminate["limitation"]

    # Objects with state transitions but no target frame record get an explicit
    # unavailable reference instead of a fabricated frame.
    for object_id in ("bottle-1", "mat-1"):
        final_frame = objects[object_id]["final_result_frame"]
        assert final_frame["status"] == "unavailable"
        assert final_frame["frame"] is None
        assert "final result frame" in final_frame["reason"]
        first_frame = objects[object_id]["first_target_frame"]
        assert first_frame["status"] == "unavailable"
        assert first_frame["frame"] is None
    assert dense["object_states"]["categories"]["grasp_target"] == ["cup-1"]
    assert dense["object_states"]["categories"]["placement_location"] == ["mat-1"]
    assert dense["object_states"]["categories"]["operated_object"] == ["bottle-1"]


def test_legacy_timeline_without_dense_fields_returns_not_recorded(
    tmp_path: Path,
) -> None:
    client, root = _client(tmp_path)
    project_id = _create_project(client)
    _publish_timeline(root, project_id, _base_timeline(project_id))

    response = client.get(f"/api/projects/{project_id}/episodes/0/label-timeline")
    assert response.status_code == 200, response.text
    body = response.json()
    assert "object_states" not in body
    assert "target_frames" not in body
    dense = body["dense_fields"]
    assert dense["status"] == "not_recorded"
    assert dense["statuses"] == {
        "object_states": "not_recorded",
        "target_frames": "not_recorded",
        "multimodal_evidence": "not_recorded",
    }
    for name in ("object_states", "target_frames", "multimodal_evidence"):
        assert dense[name]["status"] == "not_recorded"
        assert dense[name]["items"] == []
    assert dense["objects"] == []


def test_label_windows_plans_windows_and_reports_ledger_states(
    tmp_path: Path,
) -> None:
    client, root = _client(tmp_path)
    project_id = _create_project(client)
    project_dir = _project_dir(root, project_id)
    base = f"/api/projects/{project_id}/episodes/0"

    first = client.get(
        f"{base}/label-windows",
        params={"window_seconds": 1.0, "overlap_seconds": 0.2},
    )
    assert first.status_code == 200, first.text
    plan = first.json()
    assert plan["status"] == "recorded"
    assert plan["window_seconds"] == 1.0
    assert plan["overlap_seconds"] == 0.2
    assert plan["frame_count"] > 0
    assert plan["fps"] > 0
    assert len(plan["windows"]) == plan["planned_windows"]
    assert len(plan["windows"]) >= 2
    assert plan["ledger"]["status"] == "not_recorded"
    assert plan["cost_records"]["status"] == "not_recorded"
    for window in plan["windows"]:
        assert window["processing"]["status"] == "not_recorded"
        assert window["processing"]["attempt"] is None
        assert window["processing"]["cost"] is None
        assert window["overlap"]["previous"] is not None or window["index"] == 0
        assert window["overlap"]["next"] is not None or window["index"] == (
            plan["planned_windows"] - 1
        )
    assert plan["stitching"]["status"] == "available"
    assert plan["stitching"]["contiguous"] is True
    assert plan["stitching"]["window_count"] == plan["planned_windows"]

    episode_id = plan["episode_id"]
    first_id = plan["windows"][0]["window_id"]
    second_id = plan["windows"][1]["window_id"]
    _write_json(
        project_dir
        / "governance"
        / "dense-annotation"
        / "window-ledger.json",
        {
            "schema_version": 1,
            "records": [
                {
                    "episode_id": episode_id,
                    "window_id": first_id,
                    "attempt": 1,
                    "status": "completed",
                    "cost": 1.25,
                    "reason": None,
                    "annotation": {"window_id": first_id},
                },
                {
                    "episode_id": episode_id,
                    "window_id": second_id,
                    "attempt": 2,
                    "status": "failed",
                    "cost": None,
                    "reason": "VLM request timed out",
                    "annotation": None,
                },
            ],
        },
    )
    second = client.get(
        f"{base}/label-windows",
        params={"window_seconds": 1.0, "overlap_seconds": 0.2},
    )
    assert second.status_code == 200, second.text
    body = second.json()
    assert body["ledger"]["status"] == "recorded"
    assert body["windows"][0]["processing"]["status"] == "completed"
    assert body["windows"][0]["processing"]["attempt"] == 1
    assert body["windows"][0]["processing"]["cost"] == 1.25
    assert body["windows"][0]["processing"]["cost_status"] == "recorded"
    assert body["windows"][0]["processing"]["annotation_recorded"] is True
    assert body["windows"][1]["processing"]["status"] == "failed"
    assert body["windows"][1]["processing"]["attempt"] == 2
    assert body["windows"][1]["processing"]["cost"] is None
    assert body["windows"][1]["processing"]["failure_reason"] == (
        "VLM request timed out"
    )
    assert body["windows"][2]["processing"]["status"] == "pending"
    assert body["windows"][2]["processing"]["attempt"] == 0
    assert body["cost_records"]["status"] == "recorded"
    assert body["cost_records"]["total"] == 1.25
    assert body["cost_records"]["records"][0]["window_id"] == first_id


def test_label_windows_validates_parameters_and_reports_unavailable_ledger(
    tmp_path: Path,
) -> None:
    client, root = _client(tmp_path)
    project_id = _create_project(client)
    project_dir = _project_dir(root, project_id)
    base = f"/api/projects/{project_id}/episodes/0"

    for params in (
        {"window_seconds": 0},
        {"window_seconds": -1},
        {"overlap_seconds": -1},
        {"window_seconds": 1.0, "overlap_seconds": 1.0},
    ):
        response = client.get(f"{base}/label-windows", params=params)
        assert response.status_code == 422, response.text
        body = response.json()
        assert body["detail"]["error"] == "validation_error"

    ledger_path = (
        project_dir / "governance" / "dense-annotation" / "window-ledger.json"
    )
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    ledger_path.write_text("{not valid json", encoding="utf-8")
    response = client.get(f"{base}/label-windows", params={"window_seconds": 1.0})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "recorded"
    assert body["ledger"]["status"] == "unavailable"
    assert body["ledger"]["reason"]
    assert body["windows"][0]["processing"]["status"] == "unavailable"
    assert body["cost_records"]["status"] == "unavailable"


def test_execute_label_windows_calls_vlm_for_each_window_and_records_coverage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, root = _client(tmp_path)
    project_id = _create_project(client)
    base = f"/api/projects/{project_id}/episodes/0"
    producer = ProducerDeclaration(
        name="label-timeline-vlm",
        kind="model",
        inputs=("frame",),
        output="window annotation",
        confidence_semantics="model confidence",
        source="test",
        model="test-model",
        model_version="v1",
        prompt_version="p1",
    )
    calls: list[dict[str, Any] | None] = []
    monkeypatch.setattr(LabelTimelineVlmAdapter, "availability_reason", lambda self: None)

    def analyze(adapter: LabelTimelineVlmAdapter) -> LabelTimelineSemanticResult:
        calls.append(adapter._window_context)
        return LabelTimelineSemanticResult(available=True, producer=producer)

    monkeypatch.setattr(LabelTimelineVlmAdapter, "analyze", analyze)

    response = client.post(
        f"{base}/label-windows",
        params={"window_seconds": 1.0, "overlap_seconds": 0.2},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["execution"]["status"] == "completed", body["execution"].get(
        "failure_reason",
        [
            (item["window_id"], item["status"], item["failure_reason"])
            for item in body["execution"]["windows"]
            if item["status"] != "completed"
        ],
    )
    assert len(calls) == body["planned_windows"]
    assert [item["status"] for item in body["execution"]["windows"]] == [
        "completed"
    ] * body["planned_windows"]
    assert body["windows"][0]["processing"]["coverage"]["start_frame"] == 0
    assert body["windows"][0]["processing"]["annotation_counts"]["stages"] > 0
    assert body["execution"]["stitched"]["window_ids"] == [
        item["window_id"] for item in body["windows"]
    ]
    assert (
        _project_dir(root, project_id)
        / "governance"
        / "dense-annotation"
        / "window-ledger.json"
    ).is_file()


def test_execute_label_windows_reports_unavailable_without_model_requests(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _ = _client(tmp_path)
    project_id = _create_project(client)
    base = f"/api/projects/{project_id}/episodes/0"
    calls = 0
    monkeypatch.setattr(
        LabelTimelineVlmAdapter,
        "availability_reason",
        lambda self: "VLM provider is not configured",
    )

    def analyze(adapter: LabelTimelineVlmAdapter) -> LabelTimelineSemanticResult:
        nonlocal calls
        calls += 1
        raise AssertionError("unavailable provider must not receive a request")

    monkeypatch.setattr(LabelTimelineVlmAdapter, "analyze", analyze)

    response = client.post(
        f"{base}/label-windows",
        params={"window_seconds": 1.0},
    )

    assert response.status_code == 200, response.text
    execution = response.json()["execution"]
    assert execution["status"] == "unavailable"
    assert calls == 0
    assert all(item["status"] == "unavailable" for item in execution["windows"])


def test_subgoal_report_evaluates_results_and_marks_missing_subgoals(
    tmp_path: Path,
) -> None:
    client, root = _client(tmp_path)
    project_id = _create_project(client)
    project_dir = _project_dir(root, project_id)
    _publish_timeline(root, project_id, _base_timeline(project_id))
    _write_json(
        project_dir
        / "governance"
        / "dense-annotation"
        / "subgoal-results.json",
        {
            "schema_version": 1,
            "results": [
                {
                    "name": "reach",
                    "execution_quality": 0.9,
                    "completion": 1.0,
                    "audit_event_ids": ["audit-reach-quality"],
                }
            ],
        },
    )
    response = client.get(
        f"/api/projects/{project_id}/episodes/0/subgoal-report"
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "recorded"
    assert body["total_subgoals"] == 3
    assert body["evaluated_subgoals"] == 1
    assert body["unevaluated_subgoals"] == ["grasp", "place"]
    assert body["aggregate_execution_quality"] == 0.9
    assert body["aggregate_completion"] == 1.0
    assert body["results_status"] == "recorded"
    entries = {entry["name"]: entry for entry in body["subgoals"]}
    reach = entries["reach"]
    assert reach["evaluated"] is True
    assert reach["execution_quality_status"] == "available"
    assert reach["execution_quality"] == 0.9
    assert reach["completion"] == 1.0
    assert reach["evidence"]["resolved"] is True
    assert "audit-reach-quality" in reach["audit_event_ids"]
    grasp = entries["grasp"]
    assert grasp["evaluated"] is False
    assert grasp["execution_quality_status"] == "not_evaluated"
    assert grasp["execution_quality"] is None
    assert grasp["completion"] is None
    assert grasp["reason"] == "no subgoal result was provided"
    place = entries["place"]
    assert place["evaluated"] is False
    assert place["reason"] == "no subgoal result was provided"


def test_subgoal_report_without_results_keeps_every_subgoal_unevaluated(
    tmp_path: Path,
) -> None:
    client, root = _client(tmp_path)
    project_id = _create_project(client)
    timeline = _base_timeline(project_id)
    timeline["outcome"]["status"] = "success"
    timeline["outcome"]["progress"] = 1.0
    _publish_timeline(root, project_id, timeline)

    response = client.get(
        f"/api/projects/{project_id}/episodes/0/subgoal-report"
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "recorded"
    assert body["results_status"] == "not_recorded"
    assert body["aggregate_coverage"] == 1.0
    assert body["aggregate_validation_rate"] == 1.0
    assert body["aggregate_confidence"] == 0.9
    assert body["evaluated_subgoals"] == 0
    assert body["unevaluated_subgoals"] == ["reach", "grasp", "place"]
    assert body["aggregate_execution_quality"] is None
    assert body["aggregate_completion"] is None
    assert all(entry["evaluated"] is False for entry in body["subgoals"])
    assert all(
        entry["completion"] is None
        and entry["execution_quality"] is None
        for entry in body["subgoals"]
    )


def test_subgoal_report_is_unavailable_without_timeline_or_with_corrupt_results(
    tmp_path: Path,
) -> None:
    client, root = _client(tmp_path)
    project_id = _create_project(client)
    base = f"/api/projects/{project_id}/episodes/0"

    missing = client.get(f"{base}/subgoal-report")
    assert missing.status_code == 200, missing.text
    body = missing.json()
    assert body["status"] == "unavailable"
    assert "timeline" in body["reason"]
    assert body["subgoals"] == []
    assert body["aggregate_execution_quality"] is None

    empty_timeline = _base_timeline(project_id)
    empty_timeline["subgoals"] = []
    _publish_timeline(root, project_id, empty_timeline)
    empty = client.get(f"{base}/subgoal-report")
    assert empty.status_code == 200, empty.text
    assert empty.json()["status"] == "unavailable"
    assert "no stored dense subgoal output" in empty.json()["reason"]

    _publish_timeline(root, project_id, _base_timeline(project_id))
    project_dir = _project_dir(root, project_id)
    results_path = (
        project_dir
        / "governance"
        / "dense-annotation"
        / "subgoal-results.json"
    )
    results_path.parent.mkdir(parents=True, exist_ok=True)
    results_path.write_text("{broken", encoding="utf-8")
    corrupt = client.get(f"{base}/subgoal-report")
    assert corrupt.status_code == 200, corrupt.text
    corrupt_body = corrupt.json()
    assert corrupt_body["status"] == "unavailable"
    assert "subgoal results are unavailable" in corrupt_body["reason"]
    assert corrupt_body["subgoals"] == []

    results_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "results": [
                    {"name": "unknown-subgoal", "execution_quality": 0.5}
                ],
            }
        ),
        encoding="utf-8",
    )
    undeclared = client.get(f"{base}/subgoal-report")
    assert undeclared.status_code == 200, undeclared.text
    undeclared_body = undeclared.json()
    assert undeclared_body["status"] == "unavailable"
    assert "undeclared" in undeclared_body["reason"]
