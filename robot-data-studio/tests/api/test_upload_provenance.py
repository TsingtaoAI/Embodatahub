"""上传 provenance 的绑定与多集导出的来源字段。

两条链以前都是「看起来做了」: 上传时把声明写进 ``_uploads`` 占位作用域, 而
``provenance_index`` 只读项目目录; 多集导出干脆把 provenance 置成 ``None``, 导出的
HDF5 里没有任何来源字段。这里盯住这两件事真正落到项目与文件上。
"""

from __future__ import annotations

import json
from pathlib import Path

import h5py
import numpy as np
from fastapi.testclient import TestClient
from robot_data_studio.projects.models import ExportOptions
from robot_data_studio.projects.provenance_boundary import persist_provenance_binding
from robot_data_studio.projects.service import ProjectService

from apps.api.main import create_app

RECORDED = '{"observation.state": "recorded", "action": "recorded"}'


def _write_act_episode(path: Path, frames: int = 3) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with h5py.File(path, "w") as file:
        file.create_dataset("action", data=np.zeros((frames, 2), dtype=np.float32))
        observations = file.create_group("observations")
        observations.create_dataset("qpos", data=np.zeros((frames, 2), dtype=np.float32))
        observations.create_dataset(
            "timestamp", data=np.arange(frames, dtype=np.float64) / 30.0
        )
    return path


def _dataset_with_two_episodes(root: Path) -> Path:
    _write_act_episode(root / "episode_0.hdf5")
    _write_act_episode(root / "episode_1.hdf5")
    return root


def test_training_resolver_rejects_tampered_provenance(tmp_path: Path) -> None:
    dataset = _dataset_with_two_episodes(tmp_path / "dataset")
    service = ProjectService(tmp_path / "artifacts")
    service.bind_upload_provenance(str(dataset), "real", signals_json=RECORDED, asset_id="ds")
    service.create(str(dataset), format_hint="act_hdf5")
    records = service.training_provenance(str(dataset))
    assert [record["origin"] for record in records] == ["real", "real"]
    artifact = Path(records[0]["provenance_ref"])
    artifact.chmod(0o644)
    artifact.write_text('{"source":"real"}')
    assert all(record["origin"] == "unclassified" for record in service.training_provenance(str(dataset)))


def test_mixed_dataset_does_not_invent_episode_origins(tmp_path: Path) -> None:
    dataset = _dataset_with_two_episodes(tmp_path / "dataset")
    service = ProjectService(tmp_path / "artifacts")
    project = service.create(str(dataset), format_hint="act_hdf5")
    persist_provenance_binding(
        {
            "schema_version": "1.0", "asset_type": "dataset", "asset_id": "ds",
            "source": "mixed", "generators": [{"name": "generator", "version": "1", "asset_refs": ["1"]}],
            "signals": [{"signal": "action", "derivation": "recorded"}],
        },
        service.project_artifact_dir(project.id) / "provenance",
    )
    assert [record["origin"] for record in service.provenance_index(project.id)] == [
        "unclassified", "unclassified"
    ]


def test_a_deduped_upload_still_binds_provenance_to_the_created_project(
    tmp_path: Path,
) -> None:
    """重名被改名之后, 声明仍然按**最终路径**落到项目上。"""
    artifacts = tmp_path / "artifacts"
    samples = tmp_path / "samples"
    client = TestClient(create_app(artifact_root=artifacts, samples_dir=samples))
    payload = _write_act_episode(tmp_path / "incoming.hdf5").read_bytes()

    uploaded = []
    for _ in range(2):
        response = client.post(
            "/api/datasets/upload",
            files={"file": ("episode.hdf5", payload, "application/octet-stream")},
            data={"origin": "real", "signals_json": RECORDED},
        )
        assert response.status_code == 200, response.text
        uploaded.append(response.json()["path"])

    assert uploaded[0] != uploaded[1], "同名上传必须被去重, 否则这条测试没有意义"

    # 换一个 service 实例建项目: 声明是落盘的, 不是这个进程的内存态。
    service = ProjectService(artifacts)
    for path in uploaded:
        project = service.create(path, format_hint="act_hdf5")
        records = service.provenance_index(project.id)
        assert [record["origin"] for record in records] == ["real"]
        assert records[0]["provenance_sha256"]


def test_multi_episode_export_carries_each_episodes_provenance(tmp_path: Path) -> None:
    dataset = _dataset_with_two_episodes(tmp_path / "dataset")
    service = ProjectService(tmp_path / "artifacts")
    service.bind_upload_provenance(str(dataset), "real", signals_json=RECORDED, asset_id="ds")
    project = service.create(str(dataset), format_hint="act_hdf5")
    expected_hash = service.provenance_index(project.id)[0]["provenance_sha256"]

    result = service.export_dataset(project.id, "act_hdf5", [0, 1])

    exported = sorted(Path(result.output_path).glob("episode_*.hdf5"))
    assert len(exported) == 2
    for path in exported:
        with h5py.File(path, "r") as file:
            assert file.attrs["asset_source"] == "real"
            assert bool(file.attrs["sim"]) is False
            assert file.attrs["provenance_sha256"] == expected_hash
            assert str(file.attrs["provenance_ref"])


def test_legacy_episode_with_v2_profile_read_stays_unclassified(tmp_path: Path) -> None:
    dataset = _dataset_with_two_episodes(tmp_path / "dataset")
    service = ProjectService(tmp_path / "artifacts")
    project = service.create(str(dataset), format_hint="act_hdf5")

    records = service.provenance_index(project.id, profile="v2")

    assert [record["origin"] for record in records] == ["unclassified", "unclassified"]
    assert all(record["signal_derivations"] == {} for record in records)
    assert all(record["provenance_sha256"] is None for record in records)


def test_v2_sidecar_is_not_read_as_v1_provenance(tmp_path: Path) -> None:
    dataset = _dataset_with_two_episodes(tmp_path / "dataset")
    service = ProjectService(tmp_path / "artifacts")
    project = service.create(str(dataset), format_hint="act_hdf5")
    sidecar_dir = service.project_artifact_dir(project.id) / "provenance"
    sidecar_dir.mkdir(parents=True, exist_ok=True)
    (sidecar_dir / ("a" * 64 + ".json")).write_text(
        json.dumps(
            {
                "schema_version": "2.0",
                "profile": "rds-repo-owned-v2",
                "asset_type": "dataset",
                "asset_id": "dataset",
                "source": "synthetic",
                "generators": [{"name": "g", "version": "1", "asset_refs": ["ds"]}],
                "signals": [{"signal": "action", "derivation": "recorded"}],
            }
        ),
        encoding="utf-8",
    )

    records = service.provenance_index(project.id)

    assert [record["origin"] for record in records] == ["unclassified", "unclassified"]
    assert all(record["signal_derivations"] == {} for record in records)


def test_registered_v2_upload_is_bound_and_persisted(tmp_path: Path) -> None:
    artifacts = tmp_path / "artifacts"
    samples = tmp_path / "samples"
    client = TestClient(create_app(artifact_root=artifacts, samples_dir=samples))
    payload = _write_act_episode(tmp_path / "incoming-v2.hdf5").read_bytes()
    document = {
        "schema_version": "2.0",
        "profile": "rds-repo-owned-v2",
        "asset_type": "dataset",
        "asset_id": "incoming-v2.hdf5",
        "source": "synthetic",
        "generators": [{"name": "g", "version": "1", "asset_refs": ["ds"]}],
        "signals": [{"signal": "action", "derivation": "estimated"}],
    }

    response = client.post(
        "/api/datasets/upload",
        files={"file": ("incoming-v2.hdf5", payload, "application/octet-stream")},
        data={"origin": "synthetic", "provenance_json": json.dumps(document)},
    )

    assert response.status_code == 200, response.text
    service = ProjectService(artifacts)
    project = service.create(response.json()["path"], format_hint="act_hdf5")
    records = service.provenance_index(project.id)
    assert [record["origin"] for record in records] == ["synthetic"]
    assert records[0]["provenance_document"]["schema_version"] == "2.0"
    assert records[0]["provenance_document"]["profile"] == "rds-repo-owned-v2"
    assert list((artifacts / "uploads" / "provenance" / "profile-rejections").glob("*.json")) == []


def test_unregistered_v2_upload_rejected_with_contract_gap_and_rejection_audit(
    tmp_path: Path,
) -> None:
    artifacts = tmp_path / "artifacts"
    samples = tmp_path / "samples"
    client = TestClient(create_app(artifact_root=artifacts, samples_dir=samples))
    payload = _write_act_episode(tmp_path / "incoming.hdf5").read_bytes()
    document = {
        "schema_version": "2.0",
        "profile": "v2-appendix-c",
        "asset_type": "dataset",
        "asset_id": "incoming.hdf5",
        "source": "synthetic",
        "generators": [{"name": "g", "version": "1", "asset_refs": ["ds"]}],
        "signals": [{"signal": "action", "derivation": "recorded"}],
    }

    response = client.post(
        "/api/datasets/upload",
        files={"file": ("incoming.hdf5", payload, "application/octet-stream")},
        data={"origin": "synthetic", "provenance_json": json.dumps(document)},
    )

    assert response.status_code == 400
    detail = response.json()["detail"]
    assert "v2 provenance profile is not registered" in detail
    assert "rds-repo-owned-v2" in detail
    upload_provenance = artifacts / "uploads" / "provenance"
    assert list(upload_provenance.glob("*.json")) == []
    rejections = list((upload_provenance / "profile-rejections").glob("*.json"))
    assert len(rejections) == 1
    record = json.loads(rejections[0].read_text(encoding="utf-8"))
    assert record["profile"] == "v2"
    assert record["document_ref"].endswith("#provenance_json")


def test_a_merged_export_writes_aggregate_and_per_demo_provenance(tmp_path: Path) -> None:
    dataset = _dataset_with_two_episodes(tmp_path / "dataset")
    service = ProjectService(tmp_path / "artifacts")
    service.bind_upload_provenance(str(dataset), "real", signals_json=RECORDED, asset_id="ds")
    project = service.create(str(dataset), format_hint="act_hdf5")

    result = service.export_dataset(project.id, "robomimic_hdf5", [0, 1])

    with h5py.File(result.output_path, "r") as file:
        assert file.attrs["asset_source"] == "real"
        assert bool(file.attrs["sim"]) is False
        assert file.attrs["provenance_sha256"]
        for demo in file["data"].values():
            assert demo.attrs["asset_source"] == "real"
            assert demo.attrs["provenance_sha256"]


def test_a_merged_export_of_differing_origins_is_mixed_and_omits_sim(
    tmp_path: Path,
) -> None:
    """混合内容不能塌成一份来源: 根写 mixed 且不写 sim, 逐 demo 保留各自的工件。"""
    dataset = _dataset_with_two_episodes(tmp_path / "dataset")
    service = ProjectService(tmp_path / "artifacts")
    service.bind_upload_provenance(str(dataset), "real", signals_json=RECORDED, asset_id="ds")
    project = service.create(str(dataset), format_hint="act_hdf5")
    persist_provenance_binding(
        {
            "schema_version": "1.0",
            "asset_type": "episode",
            "asset_id": "1",
            "source": "synthetic",
            "generators": [{"name": "sim", "version": "1.0", "asset_refs": ["episode_1"]}],
            "signals": [
                {"signal": "observation.state", "derivation": "recorded"},
                {"signal": "action", "derivation": "recorded"},
            ],
        },
        service.project_artifact_dir(project.id) / "provenance",
    )

    result = service.export_dataset(
        project.id,
        "robomimic_hdf5",
        [0, 1],
        export_options=ExportOptions(
            confirm_non_real_export=True, actor_id="tester"
        ),
    )

    with h5py.File(result.output_path, "r") as file:
        assert file.attrs["asset_source"] == "mixed"
        assert "sim" not in file.attrs
        origins = [demo.attrs["asset_source"] for demo in file["data"].values()]
        assert origins == ["real", "synthetic"]
