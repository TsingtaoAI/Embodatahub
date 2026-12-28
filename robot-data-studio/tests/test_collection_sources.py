import json
from pathlib import Path
from urllib.error import HTTPError

import pytest
from fastapi.testclient import TestClient

from apps.api.main import create_app
from robot_data_studio.collection import (
    CollectionSourceDescription,
    CollectionSourceField,
    CollectionSourceRegistry,
    DuplicateCollectionSource,
    OpenDatasetSourceAdapter,
    ServerPathSourceAdapter,
    UploadSourceAdapter,
    compare_manifests,
    UnknownCollectionSource,
    read_manifest,
    safe_extract_zip,
)
from robot_data_studio.collection import coordinator as coordinator_module
from robot_data_studio.collection import adapters as adapters_module


def test_registry_lists_only_enabled_builtin_sources() -> None:
    registry = CollectionSourceRegistry()

    assert [source.source_type for source in registry.list_enabled()] == [
        "upload",
        "server_path",
        "open_dataset",
    ]


def test_registry_rejects_unknown_and_disabled_sources() -> None:
    registry = CollectionSourceRegistry(
        (
            CollectionSourceDescription(
                source_type="disabled",
                label="Disabled",
                fields=(),
                capabilities=(),
                enabled=False,
            ),
        )
    )

    with pytest.raises(UnknownCollectionSource) as error:
        registry.resolve("disabled")

    assert error.value.available == []


def test_registry_rejects_duplicate_source_registration() -> None:
    registry = CollectionSourceRegistry()
    source = CollectionSourceDescription(
        source_type="upload",
        label="Duplicate upload",
        fields=(CollectionSourceField("manifest", "Manifest", "manifest"),),
        capabilities=(),
    )

    with pytest.raises(DuplicateCollectionSource):
        registry.register(source)


def test_api_returns_enabled_source_descriptions(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path))

    response = client.get("/api/collection/source-types")

    assert response.status_code == 200
    assert [source["source_type"] for source in response.json()] == [
        "upload",
        "server_path",
        "open_dataset",
    ]
    assert "multipart_upload" in response.json()[0]["capabilities"]


def test_api_rejects_unregistered_collection_source(tmp_path: Path) -> None:
    client = TestClient(create_app(artifact_root=tmp_path, samples_dir=tmp_path))

    response = client.post(
        "/api/collection/prepare",
        json={"source_type": "missing", "source_ref": {"path": str(tmp_path)}},
    )

    assert response.status_code == 400
    assert "Unknown or disabled" in response.json()["detail"]


def test_api_rejects_server_path_outside_allowed_roots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    allowed = tmp_path / "allowed"
    outside = tmp_path / "outside"
    allowed.mkdir()
    outside.mkdir()
    monkeypatch.setenv("RDS_FS_ROOTS", str(allowed))
    client = TestClient(create_app(artifact_root=allowed, samples_dir=allowed))

    response = client.post(
        "/api/collection/prepare",
        json={"source_type": "server_path", "source_ref": {"path": str(outside)}},
    )

    assert response.status_code == 403, response.text


def test_manifest_uses_relative_paths_and_hashes_files(tmp_path: Path) -> None:
    root = tmp_path / "dataset"
    (root / "episodes").mkdir(parents=True)
    (root / "episodes" / "data.bin").write_bytes(b"robot data")

    assert read_manifest(root) == [
        {
            "path": "episodes/data.bin",
            "size": 10,
            "sha256": "dd836dda9a71c997040b033db10f944f06b23edd21c7b04426b30af6019a492b",
        }
    ]


def test_manifest_rejects_symlink(tmp_path: Path) -> None:
    root = tmp_path / "dataset"
    root.mkdir()
    external = tmp_path / "outside.bin"
    external.write_bytes(b"outside")
    (root / "linked.bin").symlink_to(external)

    with pytest.raises(ValueError, match="Symbolic links"):
        read_manifest(root)


def test_zip_extract_rejects_path_traversal(tmp_path: Path) -> None:
    import zipfile

    archive = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("../escape.txt", "outside")

    with pytest.raises(ValueError, match="Unsafe relative path"):
        safe_extract_zip(archive, tmp_path / "out")


def test_manifest_comparison_reports_missing_extra_duplicate_and_size() -> None:
    errors = compare_manifests(
        [{"path": "a.bin", "size": 4}, {"path": "a.bin", "size": 4}, {"path": "b.bin", "size": 3}],
        [{"path": "a.bin", "size": 5}, {"path": "c.bin", "size": 2}],
    )

    assert {error["kind"] for error in errors} == {
        "duplicate_path",
        "missing",
        "extra",
        "size_mismatch",
    }


def test_server_path_rejects_unknown_format(tmp_path: Path) -> None:
    source = tmp_path / "not-a-dataset"
    source.mkdir()
    (source / "readme.txt").write_text("not a dataset")

    with pytest.raises(ValueError, match="Cannot detect dataset format"):
        ServerPathSourceAdapter().prepare({"path": str(source)})


def test_server_path_prepares_a_valid_dataset_manifest(tmp_path: Path) -> None:
    class KnownFormat:
        def probe_dataset(self, _path: str) -> str:
            return "robot_demo"

    source = tmp_path / "dataset"
    source.mkdir()
    (source / "episode.bin").write_bytes(b"episode")

    prepared = ServerPathSourceAdapter(KnownFormat()).prepare({"path": str(source)})  # type: ignore[arg-type]

    assert prepared["format"] == "robot_demo"
    assert prepared["manifest"][0]["path"] == "episode.bin"
    assert prepared["manifest"][0]["size"] == 7


def test_open_dataset_prepares_a_completed_job_manifest(tmp_path: Path) -> None:
    class CompletedJobs:
        def job(self, _job_id: str) -> dict[str, object]:
            return {"status": "succeeded", "path": str(tmp_path)}

    class KnownFormat:
        def probe_dataset(self, _path: str) -> str:
            return "robot_demo"

    (tmp_path / "episode.bin").write_bytes(b"episode")
    prepared = OpenDatasetSourceAdapter(
        CompletedJobs(), KnownFormat()  # type: ignore[arg-type]
    ).prepare({"job_id": "job-1"})

    assert prepared["format"] == "robot_demo"
    assert prepared["manifest"][0]["path"] == "episode.bin"


def test_upload_requires_local_path() -> None:
    with pytest.raises(ValueError, match="requires a local path"):
        UploadSourceAdapter().prepare({})


def test_upload_materialization_rejects_unsafe_relative_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        adapters_module.boto3,
        "client",
        lambda *_args, **_kwargs: pytest.fail("unsafe path must fail before storage access"),
    )
    adapter = UploadSourceAdapter()

    with pytest.raises(ValueError, match="Unsafe relative path"):
        adapter.materialize(
            [
                {
                    "relativePath": "../escape.bin",
                    "objectKey": "task/escape.bin",
                    "size": 1,
                    "accessCredentials": {
                        "accessKey": "temporary",
                        "secretKey": "temporary",
                        "sessionToken": "temporary",
                    },
                }
            ],
            endpoint="http://storage.test",
            bucket="data",
            region="us-east-1",
            destination=tmp_path / "staging",
        )


def test_open_dataset_rejects_missing_download_job() -> None:
    class MissingJobs:
        def job(self, job_id: str) -> dict[str, object]:
            raise KeyError(job_id)

    with pytest.raises(ValueError, match="does not exist"):
        OpenDatasetSourceAdapter(MissingJobs()).prepare({"job_id": "missing"})  # type: ignore[arg-type]


def test_coordinator_forwards_idempotency_key_and_auth_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, object]] = []

    def fake_request(method: str, path: str, **kwargs: object) -> object:
        calls.append({"method": method, "path": path, **kwargs})
        return {"taskUuid": "task-id"}

    monkeypatch.setattr(coordinator_module, "nestjs_request", fake_request)
    result = coordinator_module.CollectionTaskCoordinator().initialize(
        {"sourceType": "upload"}, "cookie-token", "stable-request-key"
    )

    assert result == {"taskUuid": "task-id"}
    assert calls[0]["token"] == "cookie-token"
    assert calls[0]["headers"] == {"idempotency-key": "stable-request-key"}


def test_coordinator_binds_legacy_archive_mission(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, object]] = []

    def fake_request(method: str, path: str, **kwargs: object) -> object:
        calls.append({"method": method, "path": path, **kwargs})
        return {"missionUuid": "mission-id"}

    monkeypatch.setattr(coordinator_module, "nestjs_request", fake_request)
    result = coordinator_module.CollectionTaskCoordinator().ensure_archive_mission(
        "task-id", "cookie-token", "legacy-mission-id"
    )

    assert result == {"missionUuid": "mission-id"}
    assert calls[0]["method"] == "POST"
    assert calls[0]["path"] == "/rds/collection-tasks/task-id/archive-mission"
    assert calls[0]["token"] == "cookie-token"
    assert calls[0]["body"] == {"missionUuid": "legacy-mission-id"}


def test_dataset_context_api_opens_stable_dataset_context(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dataset_path = Path("data/samples/lerobot-pusht").resolve()
    dataset_uuid = "6d3d8cf2-5e26-4c84-a4cc-8abb5e43512b"
    legacy_artifact = tmp_path / "projects" / "old-project-key" / "archive_state.json"
    legacy_artifact.parent.mkdir(parents=True)
    legacy_artifact.write_text('{"mission_uuid":"legacy-mission"}')
    def fake_request(method: str, path: str, **_kwargs: object) -> object:
        if method == "POST" and path.endswith("/archive-mission"):
            return {"missionUuid": "legacy-mission"}
        return {
            "uuid": dataset_uuid,
            "status": "ready",
            "path": str(dataset_path),
            "format": "lerobot_v2_1",
            "projectUuid": "c2d1a19f-169a-4dd7-8bc4-938b1dc732fe",
            "collectionTaskUuid": "d30addd0-fbf2-41ef-9216-fb8d257c8a8d",
            "rdsProjectId": "old-project-key",
            "sourceType": "legacy",
        }

    monkeypatch.setattr(coordinator_module, "nestjs_request", fake_request)
    client = TestClient(create_app(artifact_root=tmp_path, samples_dir=Path("data/samples")))
    client.cookies.set("authtoken", "test-token")

    response = client.get(f"/api/datasets/{dataset_uuid}/context")

    assert response.status_code == 200, response.text
    assert response.json()["id"] == dataset_uuid
    assert (tmp_path / "projects" / "old-project-key" / "project.json").is_file()
    assert response.status_code == 200
    assert '"archive_mission_uuid": "legacy-mission"' in (
        tmp_path / "projects" / "old-project-key" / "project.json"
    ).read_text()
    assert json.loads(legacy_artifact.read_text())["mission_uuid"] == "legacy-mission"


def test_dataset_context_returns_not_found_for_unknown_dataset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing_dataset(*_args: object, **_kwargs: object) -> object:
        raise HTTPError("/rds/datasets/unknown-id", 404, "Not Found", {}, None)

    monkeypatch.setattr(coordinator_module, "nestjs_request", missing_dataset)
    client = TestClient(create_app(artifact_root=tmp_path, samples_dir=Path("data/samples")))
    client.cookies.set("authtoken", "test-token")

    response = client.get("/api/datasets/unknown-id/context")

    assert response.status_code == 404
