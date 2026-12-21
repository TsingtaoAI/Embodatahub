from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from robot_data_studio.quality.golden_acceptance import (
    GOLDEN_ACCEPTANCE_METRICS,
    evaluate_golden_acceptance,
)
from robot_data_studio.quality.golden_corpus import GoldenCorpusStore

from apps.api.main import create_app

SAMPLE = Path("data/samples/lerobot-pusht").resolve()


def _client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(artifact_root=tmp_path / "artifacts"))


def _create_project(client: TestClient) -> str:
    response = client.post("/api/projects", json={"path": str(SAMPLE)})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _project_dir(tmp_path: Path, project_id: str) -> Path:
    return tmp_path / "artifacts" / "projects" / project_id


def _episode(index: int) -> dict[str, Any]:
    return {
        "episode_id": f"ep-{index}",
        "stages": [
            {
                "start_frame": 0,
                "end_frame": 10,
                "start_seconds": 0.0,
                "end_seconds": 1.0,
            }
        ],
        "subgoals": [{"name": "reach", "status": "achieved"}],
        "outcome": {"status": "success"},
        "instruction_verdict": "mismatch" if index == 0 else "match",
        "mistakes": [{"type": "slip"}],
        "human_rank": float(index + 1),
    }


def _prediction(index: int) -> dict[str, Any]:
    return {
        "episode_id": f"ep-{index}",
        "stages": [
            {
                "start_frame": 0,
                "end_frame": 10,
                "start_seconds": 0.0,
                "end_seconds": 1.0,
            }
        ],
        "subgoals": [{"name": "reach", "status": "achieved"}],
        "outcome": {"status": "success"},
        "instruction_verdict": "mismatch" if index == 0 else "match",
        "mistakes": [{"type": "slip"}],
        "score": float(index + 1),
    }


def _create_corpus(
    project_dir: Path,
    *,
    version: str = "v1",
    frozen: bool = True,
) -> Any:
    store = GoldenCorpusStore(project_dir)
    store.create_version(
        "golden",
        version,
        purpose="quality_labels",
        episodes=[_episode(0), _episode(1)],
        annotators=["annotator-a"],
        annotated_at="2026-12-18T10:00:00Z",
        source="human_annotation",
        minimum_sample_size=1,
    )
    if frozen:
        return store.freeze("golden", version, frozen_at="2026-12-18T12:00:00Z")
    return store.get_version("golden", version)


def _write_report(project_dir: Path, corpus: Any, name: str = "golden-report.json") -> dict[str, Any]:
    report = evaluate_golden_acceptance(
        corpus, {"ep-0": _prediction(0), "ep-1": _prediction(1)}
    ).as_dict()
    path = project_dir / "governance" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report), encoding="utf-8")
    return report


def _write_bindings(project_dir: Path, golden: Any) -> None:
    path = project_dir / "governance" / "bindings.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"schema_version": 1, "golden": golden}), encoding="utf-8"
    )


def test_frozen_golden_with_bound_verified_report(tmp_path: Path) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    project_dir = _project_dir(tmp_path, project_id)
    corpus = _create_corpus(project_dir)
    _write_report(project_dir, corpus)
    _write_bindings(
        project_dir,
        {
            "corpus_id": "golden",
            "version": "v1",
            "report_ref": "governance/golden-report.json",
            "dictionary_version": "rds-fields@1.0.0",
        },
    )

    response = client.get(f"/api/projects/{project_id}/golden")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "recorded"
    assert body["verification"] == "verified"
    assert body["corpus_id"] == "golden"
    assert body["version"] == "v1"
    assert body["frozen"] is True
    assert body["sample_size"] == 2
    assert body["dictionary_version"] == "rds-fields@1.0.0"
    assert body["report_status"] == "recorded"
    assert body["report_available"] is True
    assert body["selection"]["source"] == "binding"
    assert body["specified_history"] is False
    assert [item["metric"] for item in body["metrics"]] == list(
        GOLDEN_ACCEPTANCE_METRICS
    )
    assert all(item["value"] is not None for item in body["metrics"])
    assert all(item["status"] == "pass" for item in body["metrics"])
    assert body["fixture_validation"]["scope"] == "fixture_validation"
    assert body["fixture_validation"]["status"] == "not_recorded"
    assert body["fidelity"]["status"] in {
        "recorded",
        "not_recorded",
        "unrecorded",
        "unavailable",
    }


def test_historical_version_selection_marks_history_and_does_not_fake_report(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    project_dir = _project_dir(tmp_path, project_id)
    _create_corpus(project_dir, version="v0")
    corpus_v1 = _create_corpus(project_dir, version="v1")
    _write_report(project_dir, corpus_v1)
    _write_bindings(
        project_dir,
        {
            "corpus_id": "golden",
            "version": "v1",
            "report_ref": "governance/golden-report.json",
        },
    )

    response = client.get(
        f"/api/projects/{project_id}/golden",
        params={"corpus_id": "golden", "version": "v0"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["corpus_id"] == "golden"
    assert body["version"] == "v0"
    assert body["frozen"] is True
    assert body["specified_history"] is True
    assert body["selection"]["source"] == "explicit"
    assert body["selection"]["historical"] is True
    # The recorded report belongs to v1, so v0 stays explicitly unverified.
    assert body["status"] == "unverified"
    assert body["verification"] == "unverified"
    assert body["report_available"] is False
    assert "different golden corpus version" in body["reason"]
    assert all(item["value"] is None for item in body["metrics"])


def test_unfrozen_version_rejects_formal_metrics(tmp_path: Path) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    project_dir = _project_dir(tmp_path, project_id)
    _create_corpus(project_dir, version="v1")
    _create_corpus(project_dir, version="v2", frozen=False)
    _write_bindings(
        project_dir, {"corpus_id": "golden", "version": "v2"}
    )

    response = client.get(f"/api/projects/{project_id}/golden")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "unavailable"
    assert body["verification"] == "unverified"
    assert body["frozen"] is False
    assert body["version"] == "v2"
    assert body["report_available"] is False
    assert "not frozen" in body["reason"]
    assert all(item["value"] is None for item in body["metrics"])
    assert all(item["status"] == "unavailable" for item in body["metrics"])


def test_no_binding_does_not_fall_back_to_latest_corpus(tmp_path: Path) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    project_dir = _project_dir(tmp_path, project_id)
    _create_corpus(project_dir, version="v1")

    response = client.get(f"/api/projects/{project_id}/golden")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "unavailable"
    assert body["verification"] == "unverified"
    assert body["corpus_id"] is None
    assert "no golden corpus binding" in body["reason"]
    assert all(item["value"] is None for item in body["metrics"])


def test_multiple_candidates_require_explicit_selector(tmp_path: Path) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    project_dir = _project_dir(tmp_path, project_id)
    corpus = _create_corpus(project_dir, version="v1")
    _write_report(project_dir, corpus)
    _write_bindings(
        project_dir,
        {
            "candidates": [
                {
                    "corpus_id": "golden",
                    "version": "v1",
                    "report_ref": "governance/golden-report.json",
                },
                {"corpus_id": "golden", "version": "v0"},
            ],
            "report_ref": "governance/golden-report.json",
        },
    )

    ambiguous = client.get(f"/api/projects/{project_id}/golden")
    assert ambiguous.status_code == 200, ambiguous.text
    body = ambiguous.json()
    assert body["status"] == "unavailable"
    assert "multiple golden corpus candidates" in body["reason"]
    assert len(body["candidates"]) == 2

    selected = client.get(
        f"/api/projects/{project_id}/golden",
        params={"corpus_id": "golden", "version": "v1"},
    )
    assert selected.status_code == 200, selected.text
    selected_body = selected.json()
    assert selected_body["status"] == "recorded"
    assert selected_body["version"] == "v1"
    assert selected_body["report_available"] is True


def test_missing_report_and_fixture_validation_stay_separated(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    project_dir = _project_dir(tmp_path, project_id)
    corpus = _create_corpus(project_dir, version="v1")
    assert corpus.frozen is True
    _write_bindings(
        project_dir,
        {
            "corpus_id": "golden",
            "version": "v1",
            "fixture_report_ref": "governance/fixture-report.json",
        },
    )
    fixture_path = project_dir / "governance" / "fixture-report.json"
    fixture_path.parent.mkdir(parents=True, exist_ok=True)
    fixture_path.write_text(
        json.dumps(
            {
                "scope": "fixture_validation",
                "conclusion": "functional_only",
                "metrics": [],
            }
        ),
        encoding="utf-8",
    )

    response = client.get(f"/api/projects/{project_id}/golden")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "unverified"
    assert body["verification"] == "unverified"
    assert body["frozen"] is True
    assert body["report_available"] is False
    assert body["reason"]
    assert all(item["value"] is None for item in body["metrics"])
    fixture = body["fixture_validation"]
    assert fixture["scope"] == "fixture_validation"
    assert fixture["status"] == "functional_only"
    assert fixture["production_accuracy_claim"] is False
    assert fixture["formal_golden_metric"] is False
    assert fixture["conclusion"] == "functional_only"


def test_fixture_only_project_has_no_formal_golden_metrics(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    project_dir = _project_dir(tmp_path, project_id)
    _write_bindings(
        project_dir,
        {"fixture_validation": {"conclusion": "functional_only"}},
    )
    fixture_path = project_dir / "governance" / "fixture-report.json"
    fixture_path.parent.mkdir(parents=True, exist_ok=True)
    fixture_path.write_text(
        json.dumps(
            {"scope": "fixture_validation", "conclusion": "functional_only"}
        ),
        encoding="utf-8",
    )

    response = client.get(f"/api/projects/{project_id}/golden")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "unavailable"
    assert body["verification"] == "unverified"
    assert body["report_available"] is False
    assert all(item["value"] is None for item in body["metrics"])
    assert body["fixture_validation"]["scope"] == "fixture_validation"
    assert body["fixture_validation"]["production_accuracy_claim"] is False
