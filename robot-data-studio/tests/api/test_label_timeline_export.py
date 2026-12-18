from __future__ import annotations

import csv
import io
import json
from copy import deepcopy
from pathlib import Path

from fastapi.testclient import TestClient
from robot_data_studio.labeling.store import TimelinePackageStore

from apps.api.main import create_app

SAMPLE = Path("data/samples/lerobot-pusht").resolve()


def _create_project(client: TestClient) -> str:
    response = client.post("/api/projects", json={"path": str(SAMPLE)})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _expected_annotation_count(timeline: dict[str, object]) -> int:
    stages = timeline["stages"]
    subgoals = timeline["subgoals"]
    mistakes = timeline["mistakes"]
    instructions = timeline["instruction_verifications"]
    assert isinstance(stages, list)
    assert isinstance(subgoals, list)
    assert isinstance(mistakes, list)
    assert isinstance(instructions, list)
    recoveries = sum(
        1
        for item in mistakes
        if isinstance(item, dict) and isinstance(item.get("recovery"), dict)
    )
    return len(stages) + len(subgoals) + len(mistakes) + recoveries + len(instructions) + 1


def _publish_copy(
    store: TimelinePackageStore,
    timeline: dict[str, object],
    artifact: dict[str, object],
) -> str:
    producer_versions = artifact["producer_versions"]
    assert isinstance(producer_versions, dict)
    canonical_inputs = timeline["canonical_inputs"]
    assert isinstance(canonical_inputs, list)
    published = store.publish(
        timeline,
        producer_identity=str(artifact["producer_identity"]),
        producer_versions=producer_versions,
        canonical_inputs=tuple(str(item) for item in canonical_inputs),
    )
    return published.reference


def test_export_json_jsonl_lerobot_and_replay_reference(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project_id = _create_project(client)
    base = f"/api/projects/{project_id}/episodes/0"

    produced = client.post(f"{base}/label-timeline")
    assert produced.status_code == 201, produced.text
    body = produced.json()
    reference = body["reference"]
    label_version = body["label_version"]
    episode_id = f"{project_id}/ep-0"
    package_path = tmp_path / reference
    before_package = package_path.read_bytes()
    before_legacy = client.get(f"{base}/subtasks/legacy").json()
    read_timeline = client.get(f"{base}/label-timeline").json()
    expected_count = _expected_annotation_count(read_timeline)

    default_export = client.get(f"{base}/label-timeline/export")
    assert default_export.status_code == 200, default_export.text
    assert default_export.headers["content-type"].startswith("application/json")
    assert default_export.headers["content-disposition"] == (
        f'attachment; filename="label-timeline-ep-0-{label_version[:12]}.json"'
    )
    package = default_export.json()
    assert set(package) == {"manifest", "timeline", "sidecar_notes"}
    assert package["sidecar_notes"] == {
        "schema_version": "dataset-sidecar-notes/v1",
        "notes": [],
        "issues": [],
    }
    manifest = package["manifest"]
    assert manifest["format"] == "json"
    assert manifest["episode_id"] == episode_id
    assert manifest["label_version"] == label_version
    assert manifest["reference"] == reference
    assert manifest["producer_versions"]["kind"] == "deterministic"
    assert manifest["canonical_inputs"] == read_timeline["canonical_inputs"]
    assert manifest["linked_event_ids"] == read_timeline["linked_event_ids"]
    assert manifest["execution_score"] == read_timeline["execution_score"]
    assert manifest["evidence_paths"] == body["evidence_paths"]
    assert manifest["annotation_count"] == expected_count
    assert package["timeline"] == read_timeline
    assert "generated_at" not in manifest
    assert client.get(f"{base}/label-timeline/export").content == default_export.content

    jsonl_export = client.get(f"{base}/label-timeline/export", params={"format": "jsonl"})
    assert jsonl_export.status_code == 200, jsonl_export.text
    assert jsonl_export.headers["content-type"].startswith("application/x-ndjson")
    assert jsonl_export.headers["content-disposition"] == (
        f'attachment; filename="label-timeline-ep-0-{label_version[:12]}.jsonl"'
    )
    jsonl_records = [
        json.loads(line) for line in jsonl_export.content.decode("utf-8").splitlines()
    ]
    assert jsonl_records[0]["record_type"] == "manifest"
    assert jsonl_records[0]["format"] == "jsonl"
    assert jsonl_records[0]["annotation_count"] == expected_count
    assert jsonl_records[0]["execution_score"] == read_timeline["execution_score"]
    assert len(jsonl_records) == expected_count + 1
    assert all(record["record_type"] == "annotation" for record in jsonl_records[1:])
    assert {record["kind"] for record in jsonl_records[1:]} >= {"stage", "outcome"}
    assert all(record["event_id"] for record in jsonl_records[1:])

    lerobot_export = client.get(
        f"{base}/label-timeline/export", params={"format": "lerobot"}
    )
    assert lerobot_export.status_code == 200, lerobot_export.text
    assert lerobot_export.headers["content-type"].startswith("text/csv")
    assert lerobot_export.headers["content-disposition"] == (
        f'attachment; filename="label-timeline-ep-0-{label_version[:12]}.csv"'
    )
    csv_rows = list(
        csv.DictReader(io.StringIO(lerobot_export.content.decode("utf-8")))
    )
    assert len(csv_rows) == expected_count
    assert csv_rows[0]["format"] == "lerobot"
    assert csv_rows[0]["episode_id"] == episode_id
    assert csv_rows[0]["label_version"] == label_version
    assert csv_rows[0]["timeline_reference"] == reference
    assert csv_rows[0]["annotation_count"] == str(expected_count)
    assert json.loads(csv_rows[0]["execution_score_json"]) == read_timeline[
        "execution_score"
    ]
    assert csv_rows[0]["field_limitations"] is not None
    assert b"\r\n" not in lerobot_export.content

    replay = client.post(
        f"{base}/label-timeline/replay",
        json={"taxonomy_version": "label-timeline-v1-export-test"},
    )
    assert replay.status_code == 200, replay.text
    replay_body = replay.json()
    assert replay_body["replay"]["available"] is True
    replay_reference = replay_body["reference"]
    assert replay_reference != reference
    assert replay_body["current_ref"] == reference

    replay_export = client.get(
        f"{base}/label-timeline/export", params={"reference": replay_reference}
    )
    assert replay_export.status_code == 200, replay_export.text
    replay_package = replay_export.json()
    assert replay_package["manifest"]["reference"] == replay_reference
    assert replay_package["manifest"]["producer_versions"]["taxonomy_version"] == (
        "label-timeline-v1-export-test"
    )
    current_export = client.get(f"{base}/label-timeline/export")
    assert current_export.status_code == 200
    assert current_export.json()["manifest"]["reference"] == reference
    assert package_path.read_bytes() == before_package
    assert client.get(f"{base}/subtasks/legacy").json() == before_legacy


def test_export_without_timeline_or_with_unknown_reference_is_404(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project_id = _create_project(client)
    base = f"/api/projects/{project_id}/episodes/0"
    response = client.get(f"{base}/label-timeline/export")
    assert response.status_code == 404
    unknown = "artifacts/label-timeline/label-" + "e" * 64 + ".json"
    response = client.get(f"{base}/label-timeline/export", params={"reference": unknown})
    assert response.status_code == 404


def test_export_rejects_unsupported_and_case_sensitive_format(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project_id = _create_project(client)
    base = f"/api/projects/{project_id}/episodes/0"
    for value in ("xml", "JSON", "Jsonl"):
        response = client.get(f"{base}/label-timeline/export", params={"format": value})
        assert response.status_code == 400, response.text
        assert "unsupported export format" in response.json()["detail"]


def test_export_failure_responses_for_foreign_tampered_invalid_and_missing_evidence(
    tmp_path: Path,
) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))
    project_id = _create_project(client)
    base = f"/api/projects/{project_id}/episodes/0"
    produced = client.post(f"{base}/label-timeline")
    assert produced.status_code == 201, produced.text
    body = produced.json()
    timeline = client.get(f"{base}/label-timeline").json()
    artifact = body["artifact"]
    store = TimelinePackageStore(tmp_path)

    foreign_timeline = deepcopy(timeline)
    foreign_timeline["episode_id"] = f"{project_id}/ep-1"
    foreign_reference = _publish_copy(store, foreign_timeline, artifact)
    response = client.get(
        f"{base}/label-timeline/export", params={"reference": foreign_reference}
    )
    assert response.status_code == 404
    assert "not recorded" in response.json()["detail"]

    target = tmp_path / body["reference"]
    target.write_text("{}", encoding="utf-8")
    response = client.get(f"{base}/label-timeline/export")
    assert response.status_code == 400
    assert "inconsistent version" in response.json()["detail"] or (
        "digest check" in response.json()["detail"]
    )

    invalid_timeline = deepcopy(timeline)
    invalid_timeline["outcome"]["progress"] = 2.0
    _publish_copy(store, invalid_timeline, artifact)
    response = client.get(f"{base}/label-timeline/export")
    assert response.status_code == 400
    assert "validation failed" in response.json()["detail"]

    missing_timeline = deepcopy(timeline)
    missing_timeline["stages"][0]["evidence"]["artifact_ref"] = (
        "artifacts/label-timeline/evidence/missing.jpg"
    )
    _publish_copy(store, missing_timeline, artifact)
    response = client.get(f"{base}/label-timeline/export")
    assert response.status_code == 400
    assert "does not resolve" in response.json()["detail"]
