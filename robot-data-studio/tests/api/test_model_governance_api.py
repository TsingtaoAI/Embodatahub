from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from robot_data_studio.quality.golden_corpus import GoldenCorpusStore

from apps.api.main import create_app

SAMPLE = Path("data/samples/lerobot-pusht").resolve()
ACTOR_NAME = "测试管理员"


def _client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(artifact_root=tmp_path / "artifacts"))


def _create_project(client: TestClient) -> str:
    response = client.post("/api/projects", json={"path": str(SAMPLE)})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _project_dir(tmp_path: Path, project_id: str) -> Path:
    return tmp_path / "artifacts" / "projects" / project_id


def _model_binding(**overrides: Any) -> dict[str, Any]:
    binding = {
        "kind": "model",
        "model": "vlm-a",
        "model_version": "m1",
        "prompt_version": "p1",
        "taxonomy_version": "t1",
        "batch_version": "b1",
    }
    binding.update(overrides)
    return binding


def _run(
    run_id: str,
    *,
    package_id: str | None = None,
    binding: dict[str, Any] | None = None,
    episodes: list[str] | None = None,
    items: dict[str, Any] | None = None,
    cost: float = 1.0,
    metrics: dict[str, float] | None = None,
) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "package_id": package_id or f"pkg-{run_id}",
        "binding": binding or _model_binding(),
        "producer_versions": {"operator": {"manifest_version": "1.0.0"}},
        "episode_ids": episodes or ["ep-1", "ep-2"],
        "cost": cost,
        "items": items
        or {
            "sub-1": {
                "status": "success",
                "evidence": {"artifact_ref": f"ev-{run_id}"},
            }
        },
        "metrics": metrics or {"subgoal_agreement": 0.9},
    }


def _seed_runs(tmp_path: Path, project_id: str, runs: list[dict[str, Any]]) -> None:
    path = _project_dir(tmp_path, project_id) / "governance" / "model-governance" / "runs.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "runs": {run["run_id"]: run for run in runs},
            }
        ),
        encoding="utf-8",
    )


def _confirmation(action: str, target: str, **extra: Any) -> dict[str, Any]:
    return {
        "action": action,
        "target": target,
        "acknowledged": True,
        **extra,
    }


def _write(
    client: TestClient,
    url: str,
    *,
    action: str,
    target: str,
    reason: str = "operator approved",
    extra: dict[str, Any] | None = None,
) -> Any:
    return client.post(
        url,
        json={
            "reason": reason,
            "confirmation": _confirmation(action, target),
            **(extra or {}),
        },
    )


def _freeze_golden(project_dir: Path, *, corpus_id: str = "golden", version: str = "v1") -> None:
    store = GoldenCorpusStore(project_dir)
    store.create_version(
        corpus_id,
        version,
        purpose="quality_labels",
        episodes=[{"episode_id": "ep-1", "outcome": {"status": "success"}}],
        annotators=["annotator-a"],
        annotated_at="2026-12-18T10:00:00Z",
        source="human_annotation",
        minimum_sample_size=1,
    )
    store.freeze(corpus_id, version, frozen_at="2026-12-18T12:00:00Z")


def _bind_golden(project_dir: Path, corpus_id: str = "golden", version: str = "v1") -> None:
    path = project_dir / "governance" / "bindings.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "golden": {"corpus_id": corpus_id, "version": version},
            }
        ),
        encoding="utf-8",
    )


def _record_gate_verdict(
    tmp_path: Path,
    project_id: str,
    candidate_version: str,
    *,
    status: str = "passed",
    corpus_status: str = "available",
    candidate_run_id: str | None = None,
) -> None:
    path = (
        _project_dir(tmp_path, project_id)
        / "governance"
        / "model-governance"
        / "gates.json"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    document = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {
        "schema_version": 1,
        "gates": [],
        "audits": [],
    }
    document["gates"].append(
        {
            "gate_id": f"gate-{candidate_version}",
            "candidate_version": candidate_version,
            "candidate_run_id": candidate_run_id,
            "status": status,
            "corpus_status": corpus_status,
            "reason": "candidate metric regressed" if status != "passed" else None,
        }
    )
    path.write_text(json.dumps(document), encoding="utf-8")


# ── 3.1 runs and comparisons ────────────────────────────────────────────
def test_runs_expose_deterministic_not_applicable_and_lifecycle(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    _seed_runs(
        tmp_path,
        project_id,
        [
            _run(
                "det-1",
                binding={
                    "kind": "deterministic",
                    "taxonomy_version": "t1",
                    "batch_version": "b1",
                },
            )
        ],
    )

    response = client.get(f"/api/projects/{project_id}/model-governance/runs")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "recorded"
    assert body["count"] == 1
    run = body["runs"][0]
    assert run["binding"]["model"] == "not_applicable"
    assert run["binding"]["model_version"] == "not_applicable"
    assert run["binding"]["prompt_version"] == "not_applicable"
    assert run["binding"]["taxonomy_version"] == "t1"
    assert run["binding"]["batch_version"] == "b1"
    assert run["lifecycle_status"] == "not_applicable"
    assert run["version_fingerprint"]
    assert run["gate_status"] == "not_recorded"


def test_same_batch_comparison_and_cross_batch_conflict(tmp_path: Path) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    _seed_runs(
        tmp_path,
        project_id,
        [
            _run(
                "run-a",
                binding=_model_binding(model="vlm-a"),
                cost=1.5,
                items={
                    "sub-1": {
                        "status": "success",
                        "evidence": {"artifact_ref": "a"},
                    }
                },
            ),
            _run(
                "run-b",
                binding=_model_binding(model="vlm-b"),
                cost=2.25,
                items={
                    "sub-1": {
                        "status": "failed",
                        "evidence": {"artifact_ref": "b"},
                    }
                },
            ),
            _run(
                "run-c",
                binding=_model_binding(model="vlm-c"),
                episodes=["ep-1", "ep-2", "ep-3"],
            ),
        ],
    )

    url = f"/api/projects/{project_id}/model-governance/comparisons"
    compared = client.get(url, params={"run_ids": "run-a,run-b"})
    assert compared.status_code == 200, compared.text
    body = compared.json()
    assert body["status"] == "recorded"
    assert body["run_ids"] == ["run-a", "run-b"]
    assert body["episode_ids"] == ["ep-1", "ep-2"]
    assert body["compared_items"] == 1
    assert body["agreeing_items"] == 0
    differences = {(item["item_id"], item["field"]): item for item in body["differences"]}
    status_diff = differences[("sub-1", "status")]
    assert status_diff["before"] == "success"
    assert status_diff["after"] == "failed"
    assert status_diff["before_evidence"] == {"artifact_ref": "a"}
    assert status_diff["after_evidence"] == {"artifact_ref": "b"}
    assert differences[("sub-1", "evidence")]["before"] == {"artifact_ref": "a"}
    assert differences[("sub-1", "evidence")]["after"] == {"artifact_ref": "b"}
    assert body["costs"] == {"vlm-a@m1": 1.5, "vlm-b@m1": 2.25}
    assert set(body["bindings"]) == {"vlm-a@m1", "vlm-b@m1"}

    mismatch = client.get(url, params={"run_ids": "run-a,run-c"})
    assert mismatch.status_code == 409, mismatch.text
    assert "different episode sets" in mismatch.json()["message"]

    missing = client.get(url, params={"run_ids": "run-a,missing"})
    assert missing.status_code == 404, missing.text
    assert missing.json()["missing"] == ["missing"]

    invalid = client.get(url, params={"run_ids": "run-a"})
    assert invalid.status_code == 422, invalid.text


# ── 3.2 diff ────────────────────────────────────────────────────────────
def test_diff_reports_added_removed_changed_unchanged(tmp_path: Path) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    _seed_runs(
        tmp_path,
        project_id,
        [
            _run(
                "run-a",
                binding=_model_binding(model="vlm-a"),
                items={
                    "sub-1": {"status": "success", "evidence": {"ref": "old"}},
                    "sub-2": {"status": "failed", "evidence": {"ref": "same"}},
                    "sub-3": {"status": "success"},
                },
            ),
            _run(
                "run-b",
                binding=_model_binding(model="vlm-b"),
                items={
                    "sub-1": {"status": "failed", "evidence": {"ref": "new"}},
                    "sub-2": {"status": "failed", "evidence": {"ref": "same"}},
                    "sub-4": {"status": "success"},
                },
            ),
        ],
    )

    response = client.get(
        f"/api/projects/{project_id}/model-governance/diff",
        params={"from_run": "run-a", "to_run": "run-b"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "recorded"
    assert body["added"] == ["sub-4"]
    assert body["removed"] == ["sub-3"]
    assert body["unchanged"] == ["sub-2"]
    changed = body["changed"]
    assert [(item["item_id"], item["field"]) for item in changed] == [
        ("sub-1", "evidence"),
        ("sub-1", "status"),
    ]
    status_change = next(
        item for item in changed if item["field"] == "status"
    )
    assert status_change["before"] == "success"
    assert status_change["after"] == "failed"
    assert status_change["before_evidence"] == {"ref": "old"}
    assert status_change["after_evidence"] == {"ref": "new"}
    assert status_change["before_binding"]["model"] == "vlm-a"
    assert status_change["after_binding"]["model"] == "vlm-b"
    assert body["version_sources"]["from"]["run_id"] == "run-a"
    assert body["version_sources"]["to"]["run_id"] == "run-b"

    missing = client.get(
        f"/api/projects/{project_id}/model-governance/diff",
        params={"from_run": "run-a", "to_run": "nope"},
    )
    assert missing.status_code == 404, missing.text


# ── 3.3 lifecycle and rerun ─────────────────────────────────────────────
def test_register_deprecate_and_rollback_lifecycle_with_audit(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    models_url = f"/api/projects/{project_id}/model-governance/models"
    models_target = f"{project_id}/model-governance/models"

    empty = client.get(models_url)
    assert empty.status_code == 200
    assert empty.json()["status"] == "not_recorded"

    _record_gate_verdict(tmp_path, project_id, "m1")
    registered = _write(
        client,
        models_url,
        action="register_model_version",
        target=models_target,
        reason="register first model",
        extra={"model": "vlm-a", "version": "m1"},
    )
    assert registered.status_code == 201, registered.text
    body = registered.json()
    assert body["status"] == "recorded"
    assert body["model"] == "vlm-a"
    assert body["version"] == "m1"
    assert body["audit"]["actor"] == ACTOR_NAME
    assert body["audit"]["at"].endswith("Z")
    assert body["audit"]["confirmation_action"] == "register_model_version"
    assert body["models"]["vlm-a"]["versions"] == ["m1"]
    assert body["lifecycle"]["audits"][0]["action"] == "register_model_version"

    for version in ("m2", "m3"):
        _record_gate_verdict(tmp_path, project_id, version)
        response = _write(
            client,
            models_url,
            action="register_model_version",
            target=models_target,
            extra={"model": "vlm-a", "version": version},
        )
        assert response.status_code == 201, response.text

    deprecate_target = (
        f"{project_id}/model-governance/models/vlm-a/versions/m3"
    )
    deprecated = _write(
        client,
        f"{models_url}/vlm-a/versions/m3/deprecate",
        action="deprecate_model_version",
        target=deprecate_target,
        reason="retire m3",
    )
    assert deprecated.status_code == 200, deprecated.text
    dep_body = deprecated.json()
    assert dep_body["status"] == "deprecated"
    assert dep_body["models"]["vlm-a"]["deprecated_versions"] == ["m3"]
    assert dep_body["models"]["vlm-a"]["versions"] == ["m1", "m2"]
    assert dep_body["audit"]["actor"] == ACTOR_NAME
    assert dep_body["audit"]["before"]["active_version"] == "m3"
    assert dep_body["audit"]["after"]["active_version"] == "m2"

    rollback_target = f"{project_id}/model-governance/models/vlm-a"
    _record_gate_verdict(tmp_path, project_id, "m1")
    rolled = _write(
        client,
        f"{models_url}/vlm-a/rollback",
        action="rollback_model_version",
        target=rollback_target,
        reason="return to m1",
        extra={"version": "m1"},
    )
    assert rolled.status_code == 200, rolled.text
    roll_body = rolled.json()
    assert roll_body["activated_version"] == "m1"
    assert roll_body["active_version"] == "m1"
    assert roll_body["audit"]["details"]["activated_version"] == "m1"

    to_deprecated = _write(
        client,
        f"{models_url}/vlm-a/rollback",
        action="rollback_model_version",
        target=rollback_target,
        reason="cannot use retired m3",
        extra={"version": "m3"},
    )
    assert to_deprecated.status_code == 409, to_deprecated.text

    missing_confirmation = client.post(
        models_url,
        json={"reason": "no confirmation", "model": "vlm-a", "version": "m4"},
    )
    assert missing_confirmation.status_code == 422, missing_confirmation.text

    listed = client.get(models_url)
    assert listed.status_code == 200
    assert listed.json()["status"] == "recorded"
    assert listed.json()["models"]["vlm-a"]["active_version"] == "m1"
    assert len(listed.json()["audits"]) == 5
    assert [entry["action"] for entry in listed.json()["audits"]] == [
        "register_model_version",
        "register_model_version",
        "register_model_version",
        "deprecate_model_version",
        "rollback_model_version",
    ]


def test_rerun_reuses_recorded_versions_and_rejects_deprecated(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    _seed_runs(
        tmp_path,
        project_id,
        [
            _run(
                "run-src",
                package_id="pkg-src",
                binding=_model_binding(model_version="m1"),
            )
        ],
    )
    _record_gate_verdict(
        tmp_path,
        project_id,
        "m1",
        candidate_run_id="run-src",
    )
    rerun_url = f"/api/projects/{project_id}/model-governance/reruns"
    rerun_target = f"{project_id}/model-governance/reruns"

    rerun = _write(
        client,
        rerun_url,
        action="rerun_model_version",
        target=rerun_target,
        reason="reproduce recorded versions",
        extra={"source_run_id": "run-src", "new_package_id": "pkg-news"},
    )
    assert rerun.status_code == 201, rerun.text
    body = rerun.json()
    assert body["status"] == "recorded"
    assert body["source_run_id"] == "run-src"
    assert body["package_id"] == "pkg-news"
    assert body["run_id"] != "run-src"
    assert body["binding"]["model"] == "vlm-a"
    assert body["binding"]["model_version"] == "m1"
    assert body["binding"]["prompt_version"] == "p1"
    assert body["plan"]["available"] is True
    assert body["audit"]["actor"] == ACTOR_NAME
    assert body["audits"][-1]["action"] == "rerun_model_version"

    models_url = f"/api/projects/{project_id}/model-governance/models"
    models_target = f"{project_id}/model-governance/models"
    _record_gate_verdict(tmp_path, project_id, "m1")
    assert (
        _write(
            client,
            models_url,
            action="register_model_version",
            target=models_target,
            extra={"model": "vlm-a", "version": "m1"},
        ).status_code
        == 201
    )
    deprecate_target = (
        f"{project_id}/model-governance/models/vlm-a/versions/m1"
    )
    assert (
        _write(
            client,
            f"{models_url}/vlm-a/versions/m1/deprecate",
            action="deprecate_model_version",
            target=deprecate_target,
        ).status_code
        == 200
    )

    rejected = _write(
        client,
        rerun_url,
        action="rerun_model_version",
        target=rerun_target,
        extra={"source_run_id": "run-src"},
    )
    assert rejected.status_code == 409, rejected.text
    assert any("vlm-a@m1" in item for item in rejected.json()["missing"])

    runs = client.get(f"/api/projects/{project_id}/model-governance/runs")
    assert runs.status_code == 200
    assert runs.json()["count"] == 2
    assert any(item["run_id"] == "run-src" for item in runs.json()["runs"])


# ── 3.4 regression gate ────────────────────────────────────────────────
def test_regression_gate_passes_blocks_and_reports_missing_golden(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    project_dir = _project_dir(tmp_path, project_id)
    gate_url = f"/api/projects/{project_id}/model-governance/gate"
    gate_target = f"{project_id}/model-governance/gate"

    no_golden = _write(
        client,
        gate_url,
        action="evaluate_regression_gate",
        target=gate_target,
        extra={
            "baseline_metrics": {"subgoal_agreement": 0.9},
            "candidate_metrics": {"subgoal_agreement": 0.9},
            "thresholds": {"subgoal_agreement": 0.1},
            "baseline_version": "m1",
            "candidate_version": "m2",
        },
    )
    assert no_golden.status_code == 200, no_golden.text
    unavailable = no_golden.json()
    assert unavailable["status"] == "unavailable"
    assert unavailable["gate_status"] == "unavailable"
    assert unavailable["golden_corpus"]["status"] == "unavailable"
    assert "release_permits" not in unavailable

    _freeze_golden(project_dir)
    _bind_golden(project_dir)

    passed = _write(
        client,
        gate_url,
        action="evaluate_regression_gate",
        target=gate_target,
        extra={
            "baseline_metrics": {"subgoal_agreement": 0.9},
            "candidate_metrics": {"subgoal_agreement": 0.85},
            "thresholds": {"subgoal_agreement": 0.1},
        },
    )
    assert passed.status_code == 200, passed.text
    passed_body = passed.json()
    assert passed_body["status"] == "passed"
    assert passed_body["gate_status"] == "passed"
    assert passed_body["degraded_metrics"] == []
    assert passed_body["golden_corpus"]["status"] == "available"
    assert passed_body["audit"]["actor"] == ACTOR_NAME
    assert passed_body["audit"]["confirmation_action"] == "evaluate_regression_gate"

    blocked = _write(
        client,
        gate_url,
        action="evaluate_regression_gate",
        target=gate_target,
        extra={
            "baseline_metrics": {"subgoal_agreement": 0.9},
            "candidate_metrics": {"subgoal_agreement": 0.5},
            "thresholds": {"subgoal_agreement": 0.1},
        },
    )
    assert blocked.status_code == 200, blocked.text
    blocked_body = blocked.json()
    assert blocked_body["status"] == "blocked"
    assert blocked_body["degraded_metrics"] == ["subgoal_agreement"]

    missing_confirmation = client.post(
        gate_url,
        json={
            "reason": "no confirmation",
            "baseline_metrics": {"subgoal_agreement": 0.9},
            "candidate_metrics": {"subgoal_agreement": 0.9},
        },
    )
    assert missing_confirmation.status_code == 422


def test_model_and_prompt_activation_require_passing_frozen_gate(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    project_dir = _project_dir(tmp_path, project_id)
    _freeze_golden(project_dir)
    _bind_golden(project_dir)
    gate_url = f"/api/projects/{project_id}/model-governance/gate"
    gate_target = f"{project_id}/model-governance/gate"

    passed = _write(
        client,
        gate_url,
        action="evaluate_regression_gate",
        target=gate_target,
        extra={
            "baseline_metrics": {"subgoal_agreement": 0.9},
            "candidate_metrics": {"subgoal_agreement": 0.9},
            "thresholds": {"subgoal_agreement": 0.1},
            "baseline_version": "m0",
            "candidate_version": "m1",
        },
    )
    assert passed.json()["status"] == "passed"
    models_url = f"/api/projects/{project_id}/model-governance/models"
    registered = _write(
        client,
        models_url,
        action="register_model_version",
        target=f"{project_id}/model-governance/models",
        extra={"model": "vlm-a", "version": "m1"},
    )
    assert registered.status_code == 201, registered.text

    prompts_url = f"/api/projects/{project_id}/prompt-templates"
    prompt_gate = _write(
        client,
        gate_url,
        action="evaluate_regression_gate",
        target=gate_target,
        extra={
            "baseline_metrics": {"subgoal_agreement": 0.9},
            "candidate_metrics": {"subgoal_agreement": 0.9},
            "thresholds": {"subgoal_agreement": 0.1},
            "baseline_version": "prompt-0.9.0",
            "candidate_version": "1.0.0",
        },
    )
    assert prompt_gate.json()["status"] == "passed"
    prompt = client.post(
        prompts_url,
        json={"template_id": "label-vlm", "version": "1.0.0", "content": "prompt v1"},
    )
    assert prompt.status_code == 201, prompt.text
    activated = client.post(f"{prompts_url}/label-vlm/versions/1.0.0/activate")
    assert activated.status_code == 200, activated.text
    assert activated.json()["status"] == "active"

    failed_gate = _write(
        client,
        gate_url,
        action="evaluate_regression_gate",
        target=gate_target,
        extra={
            "baseline_metrics": {"subgoal_agreement": 0.9},
            "candidate_metrics": {"subgoal_agreement": 0.5},
            "thresholds": {"subgoal_agreement": 0.1},
            "baseline_version": "m1",
            "candidate_version": "1.1.0",
        },
    )
    assert failed_gate.json()["status"] == "blocked"
    prompt = client.post(
        prompts_url,
        json={"template_id": "label-vlm", "version": "1.1.0", "content": "prompt v2"},
    )
    assert prompt.status_code == 201, prompt.text
    blocked = client.post(f"{prompts_url}/label-vlm/versions/1.1.0/activate")
    assert blocked.status_code == 409, blocked.text
    assert client.get(f"{prompts_url}/label-vlm/versions/1.1.0").json()["status"] == "registered"

    missing = client.post(f"{prompts_url}/label-vlm/versions/1.2.0/activate")
    assert missing.status_code == 409, missing.text


# ── 6.1 gate configuration versions ────────────────────────────────────
def test_gate_config_versions_validation_rollback_and_history(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    project_id = _create_project(client)
    project_dir = _project_dir(tmp_path, project_id)
    config_url = f"/api/projects/{project_id}/model-governance/gate-config"
    config_target = f"{project_id}/model-governance/gate-config"

    initial = client.get(config_url)
    assert initial.status_code == 200
    assert initial.json()["status"] == "not_recorded"
    assert initial.json()["current"] is None

    created = _write(
        client,
        f"{config_url}/versions",
        action="gate_config_update",
        target=config_target,
        reason="initial thresholds",
        extra={
            "version": "v1",
            "thresholds": {"subgoal_agreement": 0.1},
            "review_types": ["subgoal_review"],
        },
    )
    assert created.status_code == 201, created.text
    created_body = created.json()
    assert created_body["status"] == "recorded"
    assert created_body["version"] == "v1"
    assert created_body["thresholds"] == {"subgoal_agreement": 0.1}
    assert created_body["review_types"] == ["subgoal_review"]
    assert created_body["audit"]["actor"] == ACTOR_NAME
    assert created_body["before"] is None
    assert created_body["after"]["version"] == "v1"
    assert [item["version"] for item in created_body["history"]] == ["v1"]
    assert [item["action"] for item in created_body["audits"]] == ["create"]

    invalid_threshold = _write(
        client,
        f"{config_url}/versions",
        action="gate_config_update",
        target=config_target,
        extra={
            "version": "v-bad",
            "thresholds": {"subgoal_agreement": 1.5},
            "review_types": ["subgoal_review"],
        },
    )
    assert invalid_threshold.status_code == 422, invalid_threshold.text
    assert invalid_threshold.json()["field"] == "thresholds.subgoal_agreement"

    invalid_type = _write(
        client,
        f"{config_url}/versions",
        action="gate_config_update",
        target=config_target,
        extra={
            "version": "v-bad",
            "thresholds": {"subgoal_agreement": 0.2},
            "review_types": ["Bad Type"],
        },
    )
    assert invalid_type.status_code == 400, invalid_type.text
    assert client.get(config_url).json()["current"]["version"] == "v1"

    duplicate = _write(
        client,
        f"{config_url}/versions",
        action="gate_config_update",
        target=config_target,
        extra={
            "version": "v1",
            "thresholds": {"subgoal_agreement": 0.3},
            "review_types": ["subgoal_review"],
        },
    )
    assert duplicate.status_code == 409, duplicate.text

    updated = _write(
        client,
        f"{config_url}/versions",
        action="gate_config_update",
        target=config_target,
        reason="loosen threshold",
        extra={
            "version": "v2",
            "thresholds": {"subgoal_agreement": 0.25},
            "review_types": ["subgoal_review", "contact_review"],
        },
    )
    assert updated.status_code == 201, updated.text
    assert updated.json()["before"]["version"] == "v1"
    assert updated.json()["after"]["version"] == "v2"
    assert [item["version"] for item in updated.json()["history"]] == ["v1", "v2"]

    # Seed a run and evaluate a gate under v2; its result records config version v2.
    _seed_runs(
        tmp_path,
        project_id,
        [_run("run-gate", binding=_model_binding(model_version="m2"))],
    )
    _freeze_golden(project_dir)
    _bind_golden(project_dir)
    gate = _write(
        client,
        f"/api/projects/{project_id}/model-governance/gate",
        action="evaluate_regression_gate",
        target=f"{project_id}/model-governance/gate",
        extra={
            "baseline_metrics": {"subgoal_agreement": 0.9},
            "candidate_metrics": {"subgoal_agreement": 0.85},
            "candidate_run_id": "run-gate",
        },
    )
    assert gate.status_code == 200, gate.text
    assert gate.json()["config_version"] == "v2"
    gate_id = gate.json()["gate_id"]

    rolled = _write(
        client,
        f"{config_url}/rollback",
        action="gate_config_rollback",
        target=config_target,
        reason="restore v1 thresholds",
        extra={"version": "v1"},
    )
    assert rolled.status_code == 200, rolled.text
    roll_body = rolled.json()
    assert roll_body["version"] == "v1"
    assert roll_body["thresholds"] == {"subgoal_agreement": 0.1}
    assert [item["version"] for item in roll_body["history"]] == ["v1", "v2"]
    assert roll_body["audit"]["action"] == "gate_config_rollback"
    assert roll_body["before"]["version"] == "v2"
    assert roll_body["after"]["version"] == "v1"

    refreshed = client.get(config_url)
    assert refreshed.status_code == 200
    assert refreshed.json()["version"] == "v1"
    assert [item["action"] for item in refreshed.json()["audits"]] == [
        "create",
        "update",
        "rollback",
    ]

    # Historical gate records keep the configuration version used at evaluation.
    gates_path = project_dir / "governance" / "model-governance" / "gates.json"
    stored = json.loads(gates_path.read_text(encoding="utf-8"))
    historical = next(item for item in stored["gates"] if item["gate_id"] == gate_id)
    assert historical["config_version"] == "v2"

    # Rollback of an unknown version is a conflict and leaves current config intact.
    unknown = _write(
        client,
        f"{config_url}/rollback",
        action="gate_config_rollback",
        target=config_target,
        extra={"version": "v9"},
    )
    assert unknown.status_code == 409, unknown.text
    assert client.get(config_url).json()["version"] == "v1"

    # Project-scoped config store is isolated per project.
    other_project = _create_project(client)
    other_config = client.get(
        f"/api/projects/{other_project}/model-governance/gate-config"
    )
    assert other_config.status_code == 200
    assert other_config.json()["status"] == "not_recorded"
