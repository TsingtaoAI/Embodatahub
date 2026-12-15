"""鉴权收口 + 数据集归属的端到端断言。

身份由 conftest 打桩(默认 ADMIN), 这里只切身份、不碰被测代码 —— 授权判定、白名单、可见性
过滤全是真跑的。
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from apps.api.main import create_app
from robot_data_studio.identity import Actor

from tests.conftest import ADMIN_ACTOR, MEMBER_ACTOR
from tests.formats.test_mapped_hdf5 import (
    PRIVATE_MAPPING,
    save_field_mapping,
    write_private_episode,
)

# 既不是归属人也不是管理员的路人。
OTHER_ACTOR = Actor(
    uuid="test-other-uuid", name="路人", email="other@test.local", role="USER", anonymous=False
)

# 一个能通过 probe 的目录数据集: 私有 schema + 字段映射, 走 mapped_hdf5 那条路。
def make_dataset(root: Path, name: str = "private_ds") -> Path:
    dataset = root / name
    write_private_episode(dataset, 1, frames=5)
    save_field_mapping(dataset, PRIVATE_MAPPING)
    return dataset


def make_app(tmp_path: Path, monkeypatch) -> TestClient:
    # 上传/建档都往 samples 目录里写, 必须挪到 tmp_path —— 否则会写进仓库里真的 data/samples。
    samples = tmp_path / "samples"
    samples.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("RDS_SAMPLES_DIR", str(samples))
    return TestClient(create_app(artifact_root=tmp_path / "artifacts"))


def _mark_private(client: TestClient, path: Path, owner_email: str) -> None:
    response = client.post(
        "/api/ownership",
        json={"path": str(path), "owner_email": owner_email, "visibility": "private"},
    )
    assert response.status_code == 200, response.text


# ── 匿名 ─────────────────────────────────────────────────────────────────
def test_anonymous_is_rejected_everywhere(tmp_path: Path, monkeypatch, as_anonymous) -> None:
    client = make_app(tmp_path, monkeypatch)

    for method, url, body in (
        ("get", "/api/dataset-paths", None),
        ("get", "/api/fs/list", None),
        ("post", "/api/projects", {"path": str(tmp_path)}),
        ("get", "/api/projects/unknown-id/cleaning", None),
    ):
        response = getattr(client, method)(url, json=body) if body else getattr(client, method)(url)
        assert response.status_code == 401, url


# ── 归属登记(ADMIN) ──────────────────────────────────────────────────────
def test_ownership_endpoints_are_admin_only(tmp_path: Path, monkeypatch, as_actor) -> None:
    client = make_app(tmp_path, monkeypatch)

    as_actor(MEMBER_ACTOR)
    assert client.get("/api/ownership").status_code == 403
    assert client.post("/api/ownership", json={"path": str(tmp_path)}).status_code == 403

    as_actor(ADMIN_ACTOR)
    assert client.get("/api/ownership").status_code == 200


def test_ownership_round_trip_and_validation(tmp_path: Path, monkeypatch) -> None:
    client = make_app(tmp_path, monkeypatch)
    dataset = make_dataset(tmp_path)

    _mark_private(client, dataset, MEMBER_ACTOR.email)
    listed = client.get("/api/ownership").json()["datasets"]
    assert [entry["path"] for entry in listed] == [str(dataset)]
    assert listed[0]["visibility"] == "private"

    # 非法的 visibility 是 400(参数错), 不在白名单里的路径是 403(越界), 两者别混。
    bogus = client.post("/api/ownership", json={"path": str(dataset), "visibility": "bogus"})
    assert bogus.status_code == 400
    outside = client.post("/api/ownership", json={"path": "/etc", "visibility": "private"})
    assert outside.status_code == 403

    released = client.delete("/api/ownership", params={"path": str(dataset)})
    assert released.status_code == 200
    assert released.json()["released"] is True
    assert client.get("/api/ownership").json()["datasets"] == []


# ── 私有数据集 ────────────────────────────────────────────────────────────
def test_private_dataset_is_forbidden_to_others(tmp_path: Path, monkeypatch, as_actor) -> None:
    client = make_app(tmp_path, monkeypatch)
    dataset = make_dataset(tmp_path)
    _mark_private(client, dataset, MEMBER_ACTOR.email)

    as_actor(MEMBER_ACTOR)
    assert client.post("/api/projects", json={"path": str(dataset)}).status_code == 201

    as_actor(OTHER_ACTOR)
    denied = client.post("/api/projects", json={"path": str(dataset)})
    assert denied.status_code == 403
    # 路径收进来的每一处都得拦: 光堵建档, scan/inspect 还是能读。
    assert client.post("/api/datasets/scan", json={"path": str(dataset)}).status_code == 403
    assert client.get(
        "/api/datasets/inspect", params={"path": str(dataset)}
    ).status_code == 403

    as_actor(ADMIN_ACTOR)
    assert client.post("/api/projects", json={"path": str(dataset)}).status_code == 201


def test_fs_list_and_dataset_paths_hide_other_peoples_private_datasets(
    tmp_path: Path, monkeypatch, as_actor
) -> None:
    client = make_app(tmp_path, monkeypatch)
    samples = tmp_path / "samples"
    shared = make_dataset(samples, "shared_ds")
    private = make_dataset(samples, "private_ds")
    _mark_private(client, private, MEMBER_ACTOR.email)

    as_actor(OTHER_ACTOR)
    names = [
        entry["name"]
        for entry in client.get("/api/fs/list", params={"path": str(samples)}).json()["entries"]
    ]
    assert "shared_ds" in names
    assert "private_ds" not in names
    assert str(private) not in client.get("/api/dataset-paths").json()
    assert str(shared) in client.get("/api/dataset-paths").json()

    # 归属人自己还看得见 —— 藏的是「别人」, 不是「所有人」。
    as_actor(MEMBER_ACTOR)
    names = [
        entry["name"]
        for entry in client.get("/api/fs/list", params={"path": str(samples)}).json()["entries"]
    ]
    assert "private_ds" in names


# ── 项目族路由 ────────────────────────────────────────────────────────────
def test_unknown_project_is_still_404(tmp_path: Path, monkeypatch) -> None:
    # 依赖跑在 handler 之前, 但「查不到项目」仍然是 404 —— 别把 404 变成 403。
    client = make_app(tmp_path, monkeypatch)

    assert client.get("/api/projects/unknown-id/cleaning").status_code == 404


def test_project_routes_answer_401_without_a_cookie(
    tmp_path: Path, monkeypatch, as_anonymous
) -> None:
    client = make_app(tmp_path, monkeypatch)

    # 没带 cookie 是 401(没登录), 不是 404 —— 别把「没登录」伪装成「不存在」。
    assert client.get("/api/projects/unknown-id/cleaning").status_code == 401


# ── 训练任务 ──────────────────────────────────────────────────────────────
def test_training_jobs_are_admin_only(tmp_path: Path, monkeypatch, as_actor) -> None:
    client = make_app(tmp_path, monkeypatch)

    as_actor(MEMBER_ACTOR)
    assert client.post("/api/training/jobs", json={}).status_code == 403

    as_actor(ADMIN_ACTOR)
    # 管理员能进去(这里只关心不再是 403; 参数/环境问题由别的用例覆盖)。
    assert client.post("/api/training/jobs", json={}).status_code != 403


# ── 上传: 路径穿越与 zip-slip ─────────────────────────────────────────────
def test_upload_filename_cannot_escape_the_samples_dir(tmp_path: Path, monkeypatch) -> None:
    client = make_app(tmp_path, monkeypatch)
    samples = tmp_path / "samples"

    response = client.post(
        "/api/datasets/upload",
        files={"file": ("../../pwned.hdf5", b"not empty", "application/octet-stream")},
        data={"origin": "real", "signals_json": '{"observation.state": "recorded", "action": "recorded"}'},
    )

    assert response.status_code == 200
    assert not (tmp_path / "pwned.hdf5").exists()
    assert (samples / ".uploads" / "pwned.hdf5").is_file()


def test_archive_with_traversal_members_is_rejected(tmp_path: Path, monkeypatch) -> None:
    client = make_app(tmp_path, monkeypatch)

    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w") as bundle:
        bundle.writestr("../../pwned.txt", "x")
    response = client.post(
        "/api/datasets/upload",
        files={"file": ("evil.zip", payload.getvalue(), "application/zip")},
        data={"origin": "real", "signals_json": '{"observation.state": "recorded", "action": "recorded"}'},
    )

    assert response.status_code == 400
    assert "越界" in response.json()["detail"]
    assert not (tmp_path / "pwned.txt").exists()
    assert not (tmp_path.parent / "pwned.txt").exists()

    # 反面对照: 成员路径正常的归档照旧解得开, 别把正常上传也一起拒了。
    good = io.BytesIO()
    with zipfile.ZipFile(good, "w") as bundle:
        bundle.writestr("inner/readme.txt", "x")
    accepted = client.post(
        "/api/datasets/upload",
        files={"file": ("good.zip", good.getvalue(), "application/zip")},
        data={"origin": "real", "signals_json": '{"observation.state": "recorded", "action": "recorded"}'},
    )
    assert accepted.status_code == 200
    assert accepted.json()["extracted"] is True
    assert (tmp_path / "samples" / "good" / "inner" / "readme.txt").is_file()


def test_upload_folder_rejects_relative_paths_pointing_outside(
    tmp_path: Path, monkeypatch
) -> None:
    client = make_app(tmp_path, monkeypatch)
    samples = tmp_path / "samples"

    response = client.post(
        "/api/datasets/upload-folder",
        files=[
            ("files", ("top/ok.txt", b"x", "text/plain")),
            ("files", ("top/../../escape.txt", b"x", "text/plain")),
        ],
        data={"origin": "real", "signals_json": '{"observation.state": "recorded", "action": "recorded"}'},
    )

    assert response.status_code == 400
    assert not (tmp_path / "escape.txt").exists()
    assert not (tmp_path.parent / "escape.txt").exists()
    # 路径全部预检过再落盘: 被拒的请求不该在磁盘上留下半个数据集。
    assert not (samples / "top").exists()


def test_upload_folder_accepts_a_normal_tree(tmp_path: Path, monkeypatch) -> None:
    client = make_app(tmp_path, monkeypatch)
    samples = tmp_path / "samples"

    response = client.post(
        "/api/datasets/upload-folder",
        files=[
            ("files", ("top/inner/a.txt", b"a", "text/plain")),
            ("files", ("top/inner/b.txt", b"b", "text/plain")),
        ],
        data={"origin": "real", "signals_json": '{"observation.state": "recorded", "action": "recorded"}'},
    )

    assert response.status_code == 200
    assert response.json()["files_saved"] == 2
    assert (samples / "top" / "inner" / "a.txt").read_bytes() == b"a"
