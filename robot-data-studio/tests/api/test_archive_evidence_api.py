"""API integration tests for archive evidence bundles and verification."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import h5py
import numpy as np
import pytest
from fastapi.testclient import TestClient
from robot_data_studio.archive_client import TemporaryAccess
from robot_data_studio.projects import service as service_module
from robot_data_studio.projects.archive_evidence import canonical_bytes
from robot_data_studio.projects.provenance_boundary import persist_provenance_binding
from robot_data_studio.projects.service import ProjectService
from robot_data_studio.quality.models import (
    SCORER_VERSION,
    CleaningConfig,
    CleaningSummary,
    EpisodeQualityResult,
)
from robot_data_studio.quality.motioncore_signals import MotionCoreSignalStore

from apps.api.main import create_app

RECORDED = '{"observation.state": "recorded", "action": "recorded"}'
UPDATED_AT = datetime(2026, 12, 17, 0, 0, 0, tzinfo=UTC)


class ArchiveTransport:
    """Record archive client calls without contacting the main site."""

    def __init__(self) -> None:
        self._counter = 0
        self.issued: list[tuple[str, str]] = []
        self.puts: list[tuple[str, str]] = []
        self.confirms: list[dict[str, Any]] = []
        self.deleted: list[list[str]] = []
        self.cancelled: list[list[str]] = []

    def install(self, monkeypatch: pytest.MonkeyPatch) -> ArchiveTransport:
        def fake_request_temporary_access(
            filenames: list[str],
            mission_uuid: str,
            token: str,
            *,
            source: str = "RDS",
        ) -> dict[str, TemporaryAccess | str]:
            result: dict[str, TemporaryAccess | str] = {}
            for filename in filenames:
                self._counter += 1
                file_uuid = f"file-{self._counter}"
                self.issued.append((filename, file_uuid))
                result[filename] = TemporaryAccess(
                    bucket="bucket",
                    file_name=filename,
                    file_uuid=file_uuid,
                    access_key="key",
                    secret_key="secret",
                    session_token="session",
                )
            return result

        def fake_put_object(local_path: Path, access: TemporaryAccess) -> str:
            data = Path(local_path).read_bytes()
            self.puts.append((access.file_uuid, data.decode("utf-8")))
            return "md5-base64"

        def fake_confirm_upload(
            file_uuid: str,
            md5: str,
            token: str,
            *,
            source: str = "RDS",
            metadata: dict[str, Any] | None = None,
        ) -> None:
            self.confirms.append(
                {
                    "file_uuid": file_uuid,
                    "md5": md5,
                    "source": source,
                    "metadata": dict(metadata or {}),
                }
            )

        def fake_delete_files(uuids: list[str], mission_uuid: str, token: str) -> None:
            self.deleted.append(list(uuids))

        def fake_find_file_uuid(
            mission_uuid: str, filename: str, token: str
        ) -> str | None:
            return None

        def fake_cancel_upload(uuids: list[str], mission_uuid: str, token: str) -> None:
            self.cancelled.append(list(uuids))

        monkeypatch.setattr(
            service_module,
            "request_temporary_access",
            fake_request_temporary_access,
        )
        monkeypatch.setattr(service_module, "put_object", fake_put_object)
        monkeypatch.setattr(service_module, "confirm_upload", fake_confirm_upload)
        monkeypatch.setattr(service_module, "delete_files", fake_delete_files)
        monkeypatch.setattr(service_module, "find_file_uuid", fake_find_file_uuid)
        monkeypatch.setattr(service_module, "cancel_upload", fake_cancel_upload)
        return self


def _write_act_episode(path: Path, frames: int = 4) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with h5py.File(path, "w") as file:
        file.create_dataset("action", data=np.zeros((frames, 2), dtype=np.float32))
        observations = file.create_group("observations")
        observations.create_dataset(
            "qpos", data=np.zeros((frames, 2), dtype=np.float32)
        )
        observations.create_dataset(
            "timestamp", data=np.arange(frames, dtype=np.float64) / 30.0
        )


def _quality(index: int, status: str = "passed") -> EpisodeQualityResult:
    return EpisodeQualityResult(
        episode_index=index,
        score=0.9 if status == "passed" else 0.4,
        status=status,  # type: ignore[arg-type]
        source="auto",
        per_attribute_scores={"visual_quality": 1.0},
        findings=[],
        updated_at=UPDATED_AT,
    )


def _seed_quality(
    artifacts: Path,
    project_id: str,
    results: list[EpisodeQualityResult],
) -> None:
    summary = CleaningSummary(
        total=len(results),
        passed_count=sum(1 for result in results if result.status == "passed"),
        review_count=sum(1 for result in results if result.status == "review"),
        excluded_count=sum(1 for result in results if result.status == "excluded"),
        unscored_count=sum(1 for result in results if result.status == "unscored"),
        results=results,
        config=CleaningConfig(),
        scorer_version=SCORER_VERSION,
    )
    path = artifacts / "projects" / project_id / "cleaning_state.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(summary.model_dump_json(indent=2), encoding="utf-8")


def _index_path(artifacts: Path, project_id: str, episode_index: int) -> Path:
    episode_id = f"{project_id}/ep-{episode_index}"
    digest = hashlib.sha256(episode_id.encode("utf-8")).hexdigest()
    return artifacts / "label-timeline-index" / f"{digest}.json"


def _drop_current_label(artifacts: Path, project_id: str, episode_index: int) -> None:
    path = _index_path(artifacts, project_id, episode_index)
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["refs"], "test requires a historical package to remain recorded"
    document["current_ref"] = None
    path.write_text(json.dumps(document), encoding="utf-8")


def _project(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    episodes: int = 1,
    with_provenance: bool = True,
    transport: ArchiveTransport | None = None,
) -> tuple[TestClient, str, Path, ArchiveTransport]:
    dataset = tmp_path / "dataset"
    for index in range(episodes):
        _write_act_episode(dataset / f"episode_{index}.hdf5")
    artifacts = tmp_path / "artifacts"
    if with_provenance:
        ProjectService(artifacts).bind_upload_provenance(
            str(dataset),
            "real",
            signals_json=RECORDED,
            asset_id="ds",
        )
    client = TestClient(create_app(artifact_root=artifacts))
    client.cookies.set("authtoken", "test-token")
    created = client.post(
        "/api/projects",
        json={"path": str(dataset), "format_hint": "act_hdf5"},
    )
    assert created.status_code == 201, created.text
    project_id = created.json()["id"]

    def fake_export_episode_file(
        self: ProjectService, project_id: str, episode_index: int
    ) -> Path:
        path = tmp_path / f"export-{project_id}-{episode_index}.hdf5"
        path.write_text(f"hdf5:{project_id}:{episode_index}", encoding="utf-8")
        return path

    monkeypatch.setattr(
        ProjectService, "export_episode_file", fake_export_episode_file
    )
    recorder = (transport or ArchiveTransport()).install(monkeypatch)
    return client, project_id, artifacts, recorder


def _produce_label(client: TestClient, project_id: str, episode_index: int) -> dict[str, Any]:
    response = client.post(
        f"/api/projects/{project_id}/episodes/{episode_index}/label-timeline"
    )
    assert response.status_code == 201, response.text
    return response.json()


def _archive(
    client: TestClient,
    project_id: str,
    indexes: list[int],
    *,
    mission: str = "mission-1",
    force: bool = False,
) -> list[dict[str, Any]]:
    response = client.post(
        f"/api/projects/{project_id}/archive",
        json={
            "episode_indexes": indexes,
            "mission_uuid": mission,
            "force": force,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["results"]


def _archive_state(client: TestClient, project_id: str) -> dict[str, Any]:
    response = client.get(f"/api/projects/{project_id}/archive")
    assert response.status_code == 200, response.text
    return response.json()


def _evidence(client: TestClient, project_id: str, episode_index: int) -> dict[str, Any]:
    response = client.get(
        f"/api/projects/{project_id}/archive/evidence/{episode_index}"
    )
    assert response.status_code == 200, response.text
    return response.json()


def _import_motioncore_signal(artifacts: Path, project_id: str, *, mode: str) -> None:
    store = MotionCoreSignalStore(artifacts / "projects" / project_id)
    store.register("mc.speed", value_type="scalar", derivation="estimated")
    store.import_episode(
        0,
        frame_count=4,
        signals=[{"name": "mc.speed", "values": [0.1, 0.2, 0.3, 0.4]}],
        lineage={
            "provenance_ref": "motioncore/task-1/artifact-1",
            "provenance_hash": "a" * 64,
            "remote_task_id": "task-1",
            "artifact_id": "artifact-1",
            "mode": mode,
        },
    )


def _member_result(
    evidence: dict[str, Any], role: str
) -> dict[str, Any]:
    matches = [member for member in evidence["members"] if member["role"] == role]
    assert len(matches) == 1, evidence
    return matches[0]


def test_complete_archive_binds_bundle_and_verifies_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, project_id, artifacts, transport = _project(tmp_path, monkeypatch)
    label = _produce_label(client, project_id, 0)
    _seed_quality(artifacts, project_id, [_quality(0)])

    results = _archive(client, project_id, [0])
    assert len(results) == 1
    result = results[0]
    assert result["status"] == "archived"
    assert result["error"] is None
    assert result["bundle_status"] == "complete"
    assert result["bundle_ref"].startswith(
        f"projects/{project_id}/archive-evidence/bundle-"
    )
    assert len(result["bundle_sha256"]) == 64
    assert result["bundle_error"] is None
    assert result["missing_members"] == []
    assert result["label_version"] == label["label_version"]
    assert result["label_package_ref"] == label["reference"]
    assert result["file_uuid"] == "file-1"
    assert result["filename"].endswith("_ep000000.hdf5")
    assert (artifacts / result["bundle_ref"]).is_file()
    assert len(transport.confirms) == 1
    metadata = transport.confirms[0]["metadata"]
    assert metadata["origin"] == "real"
    assert metadata["provenance_sha256"]
    assert metadata["provenance_ref"] == "file-1#/attrs/provenance_json"

    state = _archive_state(client, project_id)
    assert state["summary"] == {
        "archived": 1,
        "failed": 0,
        "passed": 1,
        "archived_episodes": 1,
        "complete_bundles": 1,
        "legacy_unverified": 0,
        "artifact_completeness": 1.0,
    }
    entry = state["items"][0]
    assert entry["status"] == "archived"
    assert entry["bundle_status"] == "complete"
    assert entry["bundle_ref"] == result["bundle_ref"]
    assert entry["bundle_sha256"] == result["bundle_sha256"]
    assert entry["file_uuid"] == "file-1"
    assert entry["label_version"] == label["label_version"]

    evidence = _evidence(client, project_id, 0)
    assert evidence["bundle_status"] == "complete"
    assert evidence["bundle_ref"] == result["bundle_ref"]
    assert evidence["bundle_sha256"] == result["bundle_sha256"]
    assert evidence["verification"] == {"valid": True, "errors": []}
    manifest = evidence["manifest"]
    assert manifest["episode_id"] == f"{project_id}/ep-0"
    assert manifest["mission_uuid"] == "mission-1"
    assert set(manifest["members"]) == {
        "audit_report",
        "label_package",
        "provenance",
    }
    assert [member["role"] for member in evidence["members"]] == [
        "audit_report",
        "label_package",
        "provenance",
    ]
    assert all(member["valid"] for member in evidence["members"])
    assert all(member["errors"] == [] for member in evidence["members"])


def test_missing_quality_and_legacy_provenance_reject_without_bundle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, project_id, artifacts, transport = _project(tmp_path, monkeypatch)
    _produce_label(client, project_id, 0)
    _seed_quality(artifacts, project_id, [])

    results = _archive(client, project_id, [0])
    result = results[0]
    assert result["status"] == "failed"
    assert result["bundle_status"] == "incomplete"
    assert result["bundle_ref"] is None
    assert result["bundle_sha256"] is None
    assert result["missing_members"] == ["audit_report"]
    assert result["error"] == "该集还没有质检结果"
    assert result["bundle_error"] == "audit_report: quality result is missing"
    assert transport.confirms == []
    assert not (artifacts / "projects" / project_id / "archive-evidence").exists()

    state = _archive_state(client, project_id)
    assert state["summary"]["archived_episodes"] == 0
    assert state["summary"]["complete_bundles"] == 0
    assert state["summary"]["artifact_completeness"] is None
    entry = state["items"][0]
    assert entry["status"] == "failed"
    assert entry["bundle_status"] == "incomplete"
    assert entry["missing_members"] == ["audit_report"]
    assert entry["bundle_error"] == "audit_report: quality result is missing"
    evidence = _evidence(client, project_id, 0)
    assert evidence["bundle_status"] == "incomplete"
    assert evidence["verification"]["valid"] is False
    assert evidence["verification"]["errors"] == [
        "audit_report: quality result is missing"
    ]


def test_production_motioncore_artifact_is_archived_and_verified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, project_id, artifacts, _transport = _project(tmp_path, monkeypatch)
    _produce_label(client, project_id, 0)
    _seed_quality(artifacts, project_id, [_quality(0)])
    _import_motioncore_signal(artifacts, project_id, mode="production")

    result = _archive(client, project_id, [0])[0]
    assert result["status"] == "archived"
    evidence = _evidence(client, project_id, 0)
    member = evidence["manifest"]["members"]["motioncore"]
    assert member["mode"] == "production"
    assert member["remote_task_id"] == "task-1"
    assert any(item["role"] == "motioncore" and item["valid"] for item in evidence["members"])


def test_mock_motioncore_is_excluded_and_missing_production_is_visible(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, project_id, artifacts, transport = _project(tmp_path, monkeypatch)
    _produce_label(client, project_id, 0)
    _seed_quality(artifacts, project_id, [_quality(0)])
    _import_motioncore_signal(artifacts, project_id, mode="mock")

    result = _archive(client, project_id, [0])[0]
    assert result["status"] == "failed"
    assert result["bundle_status"] == "incomplete"
    assert result["missing_members"] == ["motioncore"]
    assert "production artifact is missing" in result["bundle_error"]
    assert transport.confirms == []


def test_legacy_unclassified_provenance_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, project_id, artifacts, transport = _project(
        tmp_path, monkeypatch, with_provenance=False
    )
    _produce_label(client, project_id, 0)
    _seed_quality(artifacts, project_id, [_quality(0)])

    results = _archive(client, project_id, [0])
    result = results[0]
    assert result["status"] == "failed"
    assert result["bundle_status"] == "incomplete"
    assert result["missing_members"] == ["provenance"]
    assert "provenance" in result["error"]
    assert "missing" in result["error"]
    assert transport.confirms == []
    assert not (artifacts / "projects" / project_id / "archive-evidence").exists()
    state = _archive_state(client, project_id)
    assert state["summary"]["archived_episodes"] == 0
    assert state["summary"]["artifact_completeness"] is None
    assert state["items"][0]["status"] == "failed"
    assert state["items"][0]["missing_members"] == ["provenance"]


def test_missing_current_label_package_with_history_is_rejected_and_retry_succeeds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, project_id, artifacts, transport = _project(tmp_path, monkeypatch)
    label = _produce_label(client, project_id, 0)
    _seed_quality(artifacts, project_id, [_quality(0)])
    _drop_current_label(artifacts, project_id, 0)

    failed = _archive(client, project_id, [0])[0]
    assert failed["status"] == "failed"
    assert failed["bundle_status"] == "incomplete"
    assert failed["missing_members"] == ["label_package"]
    assert failed["error"] == "label_package: current label package is missing"
    assert transport.confirms == []
    assert not (artifacts / "projects" / project_id / "archive-evidence").exists()
    state = _archive_state(client, project_id)
    assert [item["episode_index"] for item in state["items"]] == [0]
    assert state["items"][0]["status"] == "failed"
    assert state["items"][0]["missing_members"] == ["label_package"]

    # Republishing the current package repairs the missing member; retry replaces the failed entry.
    repaired = _produce_label(client, project_id, 0)
    assert repaired["reference"] == label["reference"]
    retried = _archive(client, project_id, [0])[0]
    assert retried["status"] == "archived"
    assert retried["bundle_status"] == "complete"
    assert len(transport.confirms) == 1
    state = _archive_state(client, project_id)
    assert [item["episode_index"] for item in state["items"]] == [0]
    assert state["items"][0]["status"] == "archived"
    assert state["items"][0]["bundle_status"] == "complete"
    assert state["summary"]["artifact_completeness"] == 1.0
    assert _evidence(client, project_id, 0)["verification"]["valid"] is True


def test_invalid_label_package_rejects_archive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, project_id, artifacts, transport = _project(tmp_path, monkeypatch)
    label = _produce_label(client, project_id, 0)
    _seed_quality(artifacts, project_id, [_quality(0)])
    (artifacts / label["reference"]).write_bytes(b"{not-json")

    result = _archive(client, project_id, [0])[0]
    assert result["status"] == "failed"
    assert result["bundle_status"] == "incomplete"
    assert result["bundle_ref"] is None
    assert "label_package" in result["error"]
    assert transport.confirms == []
    assert not (artifacts / "projects" / project_id / "archive-evidence").exists()
    state = _archive_state(client, project_id)
    assert state["items"][0]["status"] == "failed"
    assert "label_package" in state["items"][0]["bundle_error"]
    assert state["summary"]["artifact_completeness"] is None


def test_source_change_rearchives_and_failed_rearchive_preserves_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, project_id, artifacts, transport = _project(tmp_path, monkeypatch)
    _produce_label(client, project_id, 0)
    _seed_quality(artifacts, project_id, [_quality(0)])

    first = _archive(client, project_id, [0])[0]
    assert first["status"] == "archived"
    assert len(transport.confirms) == 1
    first_manifest_bytes = (artifacts / first["bundle_ref"]).read_bytes()
    first_evidence = _evidence(client, project_id, 0)
    report_ref = first_evidence["manifest"]["members"]["audit_report"]["ref"]
    provenance_ref = first_evidence["manifest"]["members"]["provenance"]["ref"]
    first_report_bytes = (artifacts / report_ref).read_bytes()
    first_provenance_bytes = (artifacts / provenance_ref).read_bytes()

    skipped = _archive(client, project_id, [0])[0]
    assert skipped["status"] == "skipped"
    assert skipped["file_uuid"] == first["file_uuid"]
    assert skipped["bundle_sha256"] == first["bundle_sha256"]
    assert len(transport.confirms) == 1
    assert len(transport.puts) == 1

    changed_provenance = {
        "schema_version": "1.0",
        "asset_type": "episode",
        "asset_id": "0",
        "source": "real",
        "signals": [
            {"signal": "observation.state", "derivation": "recorded"},
            {"signal": "action", "derivation": "recorded"},
            {"signal": "timestamp", "derivation": "recorded"},
        ],
    }
    persist_provenance_binding(
        changed_provenance,
        artifacts / "projects" / project_id / "provenance",
    )

    rearchived = _archive(client, project_id, [0])[0]
    assert rearchived["status"] == "archived"
    assert rearchived["bundle_status"] == "complete"
    assert rearchived["bundle_sha256"] != first["bundle_sha256"]
    assert rearchived["bundle_ref"] != first["bundle_ref"]
    assert rearchived["file_uuid"] == "file-2"
    assert len(transport.confirms) == 2
    assert transport.deleted == [["file-1"]]
    assert (artifacts / first["bundle_ref"]).read_bytes() == first_manifest_bytes
    assert (artifacts / report_ref).read_bytes() == first_report_bytes
    assert (artifacts / provenance_ref).read_bytes() == first_provenance_bytes
    rearchived_state = _archive_state(client, project_id)
    assert rearchived_state["items"][0]["bundle_sha256"] == rearchived["bundle_sha256"]
    assert _evidence(client, project_id, 0)["verification"]["valid"] is True

    _drop_current_label(artifacts, project_id, 0)
    failed = _archive(client, project_id, [0])[0]
    assert failed["status"] == "failed"
    assert failed["missing_members"] == ["label_package"]
    assert len(transport.confirms) == 2
    preserved_state = _archive_state(client, project_id)
    preserved = preserved_state["items"][0]
    assert preserved["status"] == "archived"
    assert preserved["bundle_ref"] == rearchived["bundle_ref"]
    assert preserved["bundle_sha256"] == rearchived["bundle_sha256"]
    assert preserved["file_uuid"] == "file-2"
    assert preserved_state["summary"]["archived_episodes"] == 1
    assert preserved_state["summary"]["complete_bundles"] == 1
    assert preserved_state["summary"]["artifact_completeness"] == 1.0
    assert _evidence(client, project_id, 0)["verification"]["valid"] is True


def test_batch_isolation_and_retry_after_repair(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, project_id, artifacts, transport = _project(
        tmp_path, monkeypatch, episodes=2
    )
    _produce_label(client, project_id, 0)
    _seed_quality(artifacts, project_id, [_quality(0), _quality(1)])

    results = _archive(client, project_id, [0, 1])
    assert [item["episode_index"] for item in results] == [0, 1]
    assert results[0]["status"] == "archived"
    assert results[0]["bundle_status"] == "complete"
    assert results[1]["status"] == "failed"
    assert results[1]["bundle_status"] == "incomplete"
    assert results[1]["missing_members"] == ["label_package"]
    assert "label_package" in results[1]["error"]
    assert len(transport.confirms) == 1

    state = _archive_state(client, project_id)
    assert state["summary"] == {
        "archived": 1,
        "failed": 1,
        "passed": 2,
        "archived_episodes": 1,
        "complete_bundles": 1,
        "legacy_unverified": 0,
        "artifact_completeness": 1.0,
    }
    by_index = {item["episode_index"]: item for item in state["items"]}
    assert by_index[0]["status"] == "archived"
    assert by_index[1]["status"] == "failed"
    assert by_index[1]["bundle_status"] == "incomplete"
    assert by_index[1]["bundle_error"]
    assert by_index[1]["missing_members"] == ["label_package"]

    _produce_label(client, project_id, 1)
    retried = _archive(client, project_id, [1])[0]
    assert retried["status"] == "archived"
    assert retried["bundle_status"] == "complete"
    assert len(transport.confirms) == 2
    state = _archive_state(client, project_id)
    assert [item["status"] for item in state["items"]] == ["archived", "archived"]
    assert state["summary"]["archived_episodes"] == 2
    assert state["summary"]["complete_bundles"] == 2
    assert state["summary"]["artifact_completeness"] == 1.0
    assert _evidence(client, project_id, 0)["verification"]["valid"] is True
    assert _evidence(client, project_id, 1)["verification"]["valid"] is True


def test_empty_and_legacy_archive_state_and_evidence_contracts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, project_id, artifacts, _ = _project(
        tmp_path, monkeypatch, episodes=2
    )
    empty = _archive_state(client, project_id)
    assert empty["summary"] == {
        "archived": 0,
        "failed": 0,
        "passed": 0,
        "archived_episodes": 0,
        "complete_bundles": 0,
        "legacy_unverified": 0,
        "artifact_completeness": None,
    }
    missing = client.get(
        f"/api/projects/{project_id}/archive/evidence/0"
    )
    assert missing.status_code == 404

    state_path = artifacts / "projects" / project_id / "archive_state.json"
    state_path.write_text(
        json.dumps(
            {
                "mission_uuid": "mission-legacy",
                "dataset_name": "dataset",
                "items": [
                    {
                        "episode_index": 0,
                        "status": "archived",
                        "filename": "dataset_ep000000.hdf5",
                        "mission_uuid": "mission-legacy",
                        "file_uuid": "old-file",
                        "archived_at": "2026-01-01T00:00:00+00:00",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    legacy_state = _archive_state(client, project_id)
    assert legacy_state["summary"] == {
        "archived": 1,
        "failed": 0,
        "passed": 0,
        "archived_episodes": 1,
        "complete_bundles": 0,
        "legacy_unverified": 1,
        "artifact_completeness": 0.0,
    }
    legacy_entry = legacy_state["items"][0]
    assert legacy_entry["bundle_status"] == "legacy_unverified"
    assert legacy_entry["bundle_ref"] is None
    assert legacy_entry["bundle_sha256"] is None
    assert legacy_entry["missing_members"] == []
    assert legacy_entry["file_uuid"] == "old-file"

    legacy_evidence = _evidence(client, project_id, 0)
    assert legacy_evidence["bundle_status"] == "legacy_unverified"
    assert legacy_evidence["bundle_ref"] is None
    assert legacy_evidence["manifest"] is None
    assert legacy_evidence["members"] == []
    assert legacy_evidence["verification"]["valid"] is False
    assert "legacy" in legacy_evidence["verification"]["errors"][0]

    not_recorded = client.get(
        f"/api/projects/{project_id}/archive/evidence/1"
    )
    assert not_recorded.status_code == 404
    unknown_episode = client.get(
        f"/api/projects/{project_id}/archive/evidence/99"
    )
    assert unknown_episode.status_code == 404


def test_evidence_endpoint_detects_tamper_missing_and_invalid_members(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, project_id, artifacts, _ = _project(tmp_path, monkeypatch)
    _produce_label(client, project_id, 0)
    _seed_quality(artifacts, project_id, [_quality(0)])
    archived = _archive(client, project_id, [0])[0]
    baseline = _evidence(client, project_id, 0)
    assert baseline["verification"]["valid"] is True
    manifest = baseline["manifest"]
    manifest_path = artifacts / archived["bundle_ref"]
    manifest_bytes = manifest_path.read_bytes()
    report_path = artifacts / manifest["members"]["audit_report"]["ref"]
    report_bytes = report_path.read_bytes()
    provenance_path = artifacts / manifest["members"]["provenance"]["ref"]
    provenance_bytes = provenance_path.read_bytes()
    label_path = artifacts / manifest["members"]["label_package"]["ref"]
    label_bytes = label_path.read_bytes()

    report_path.write_bytes(b"{tampered")
    tampered_report = _evidence(client, project_id, 0)
    assert tampered_report["verification"]["valid"] is False
    report_member = _member_result(tampered_report, "audit_report")
    assert report_member["valid"] is False
    assert report_member["errors"]
    report_path.write_bytes(report_bytes)

    provenance_path.unlink()
    missing_provenance = _evidence(client, project_id, 0)
    assert missing_provenance["verification"]["valid"] is False
    provenance_member = _member_result(missing_provenance, "provenance")
    assert provenance_member["valid"] is False
    assert "provenance" in provenance_member["errors"][0]
    provenance_path.write_bytes(provenance_bytes)

    label_path.write_bytes(b"{broken")
    invalid_label = _evidence(client, project_id, 0)
    assert invalid_label["verification"]["valid"] is False
    label_member = _member_result(invalid_label, "label_package")
    assert label_member["valid"] is False
    assert "label_package" in label_member["errors"][0]
    label_path.write_bytes(label_bytes)

    manifest_path.write_bytes(b"{tampered")
    tampered_manifest = _evidence(client, project_id, 0)
    assert tampered_manifest["verification"]["valid"] is False
    assert tampered_manifest["verification"]["errors"]
    manifest_path.write_bytes(manifest_bytes)
    assert _evidence(client, project_id, 0)["verification"]["valid"] is True

    # Rebind the entry to a matching-hash but contract-invalid provenance member.
    invalid_provenance = {
        "schema_version": "1.0",
        "asset_type": "episode",
        "asset_id": "0",
        "source": "unclassified",
        "signals": [],
    }
    invalid_bytes = canonical_bytes(invalid_provenance)
    invalid_sha = hashlib.sha256(invalid_bytes).hexdigest()
    invalid_ref = (
        f"projects/{project_id}/archive-evidence/provenance-{invalid_sha}.json"
    )
    (artifacts / invalid_ref).write_bytes(invalid_bytes)
    rebound_manifest = json.loads(json.dumps(manifest))
    rebound_manifest["provenance_sha256"] = invalid_sha
    rebound_manifest["members"]["provenance"] = {
        "ref": invalid_ref,
        "sha256": invalid_sha,
    }
    rebound_bytes = canonical_bytes(rebound_manifest)
    rebound_sha = hashlib.sha256(rebound_bytes).hexdigest()
    rebound_ref = f"projects/{project_id}/archive-evidence/bundle-{rebound_sha}.json"
    (artifacts / rebound_ref).write_bytes(rebound_bytes)
    state_path = artifacts / "projects" / project_id / "archive_state.json"
    state_document = json.loads(state_path.read_text(encoding="utf-8"))
    for item in state_document["items"]:
        if item["episode_index"] == 0:
            item["bundle_ref"] = rebound_ref
            item["bundle_sha256"] = rebound_sha
            item["provenanceSha256"] = invalid_sha
    state_path.write_text(json.dumps(state_document), encoding="utf-8")

    invalid_provenance_result = _evidence(client, project_id, 0)
    assert invalid_provenance_result["bundle_status"] == "incomplete"
    assert invalid_provenance_result["verification"]["valid"] is False
    invalid_member = _member_result(invalid_provenance_result, "provenance")
    assert invalid_member["valid"] is False
    assert "provenance" in invalid_member["errors"][0]
