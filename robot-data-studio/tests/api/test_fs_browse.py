import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from apps.api.main import create_app
from robot_data_studio.fs_browse import FsRoots, list_directory, roots_from_env

from tests.formats.test_mapped_hdf5 import PRIVATE_MAPPING, save_field_mapping, write_private_episode


def read_client(tmp_path: Path) -> TestClient:
    """浏览端点有白名单, 所以测试默认把 tmp_path 整棵树开放出去。"""
    return TestClient(create_app(artifact_root=tmp_path / "artifacts"))


@pytest.fixture
def open_tree(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setenv("RDS_FS_ROOTS", str(tmp_path))
    return tmp_path


def test_fs_list_returns_directories_first_and_skips_dotfiles(tmp_path: Path, open_tree: Path) -> None:
    root = tmp_path / "browse"
    root.mkdir()
    (root / "zeta_dir").mkdir()
    (root / "alpha_dir").mkdir()
    write_private_episode(root / "dataset_a", 1, frames=5)
    (root / "loose.hdf5").write_bytes(b"not really hdf5")
    (root / "notes.txt").write_text("ignore me", encoding="utf-8")
    (root / ".hidden_dir").mkdir()

    client = read_client(tmp_path)
    response = client.get("/api/fs/list", params={"path": str(root)})

    assert response.status_code == 200
    payload = response.json()
    assert payload["path"] == str(root)
    assert payload["parent"] == str(tmp_path)
    assert payload["truncated"] is False
    # 目录在前、同类按名字排; 非 HDF5 的文件和点文件都不出现。
    assert [(entry["name"], entry["kind"]) for entry in payload["entries"]] == [
        ("alpha_dir", "dir"),
        ("dataset_a", "dir"),
        ("zeta_dir", "dir"),
        ("loose.hdf5", "hdf5"),
    ]
    assert payload["entries"][3]["size_bytes"] == len(b"not really hdf5")


def test_fs_list_marks_entries_that_already_have_a_fieldmap(tmp_path: Path, open_tree: Path) -> None:
    root = tmp_path / "browse"
    mapped = root / "private_mapped"
    write_private_episode(mapped, 1, frames=5)
    save_field_mapping(mapped, PRIVATE_MAPPING)
    write_private_episode(root / "private_unmapped", 1, frames=5)

    client = read_client(tmp_path)
    entries = {entry["name"]: entry for entry in client.get("/api/fs/list", params={"path": str(root)}).json()["entries"]}

    assert entries["private_mapped"]["has_fieldmap"] is True
    assert entries["private_unmapped"]["has_fieldmap"] is False


def test_fs_list_reports_missing_path_and_non_directory(tmp_path: Path, open_tree: Path) -> None:
    client = read_client(tmp_path)
    file_path = tmp_path / "loose.hdf5"
    file_path.write_bytes(b"x")

    missing = client.get("/api/fs/list", params={"path": str(tmp_path / "nope")})
    not_dir = client.get("/api/fs/list", params={"path": str(file_path)})

    assert missing.status_code == 404
    assert not_dir.status_code == 400


def test_fs_list_defaults_to_the_samples_directory(tmp_path: Path, monkeypatch) -> None:
    samples = tmp_path / "samples"
    (samples / "one_dataset").mkdir(parents=True)
    monkeypatch.setenv("RDS_SAMPLES_DIR", str(samples))
    monkeypatch.delenv("RDS_FS_ROOTS", raising=False)

    client = TestClient(create_app(artifact_root=tmp_path / "artifacts"))
    payload = client.get("/api/fs/list").json()

    # 前端第一次打开浏览面板时是空路径, 落到 samples 目录比落到 "/" 有用得多。
    assert payload["path"] == str(samples)
    assert [entry["name"] for entry in payload["entries"]] == ["one_dataset"]


def test_fs_list_truncates_beyond_the_cap(tmp_path: Path) -> None:
    root = tmp_path / "many"
    for index in range(5):
        (root / f"dir_{index}").mkdir(parents=True)

    listing = list_directory(root, FsRoots([tmp_path]), max_entries=3)

    assert len(listing.entries) == 3
    assert listing.truncated is True


def test_fs_list_refuses_paths_outside_the_allowed_roots(tmp_path: Path, monkeypatch) -> None:
    allowed = tmp_path / "allowed"
    (allowed / "inner").mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    monkeypatch.setenv("RDS_FS_ROOTS", str(allowed))

    client = read_client(tmp_path)

    for target in (str(outside), "/etc", "/"):
        response = client.get("/api/fs/list", params={"path": target})
        assert response.status_code == 403, target
        assert "outside the browsable roots" in response.json()["detail"]


def test_fs_list_treats_each_root_as_a_ceiling(tmp_path: Path, monkeypatch) -> None:
    allowed = tmp_path / "allowed"
    (allowed / "inner").mkdir(parents=True)
    monkeypatch.setenv("RDS_FS_ROOTS", str(allowed))
    client = read_client(tmp_path)

    inside = client.get("/api/fs/list", params={"path": str(allowed / "inner")}).json()
    at_root = client.get("/api/fs/list", params={"path": str(allowed)}).json()

    # 根以内的正常父子关系还在……
    assert inside["parent"] == str(allowed)
    # ……但白名单根自身没有上级, 前端的上移按钮到这儿就灰了。
    assert at_root["parent"] is None


def test_roots_from_env_falls_back_to_the_data_dirs(tmp_path: Path, monkeypatch) -> None:
    samples = tmp_path / "samples"
    artifacts = tmp_path / "artifacts"
    samples.mkdir()
    artifacts.mkdir()
    monkeypatch.delenv("RDS_FS_ROOTS", raising=False)

    roots = roots_from_env(samples, artifacts)

    assert roots.roots == [samples.resolve(), artifacts.resolve()]
    # 缺省窄是刻意的: 忘了配 RDS_FS_ROOTS 不该等于把整个服务器开放出去。
    with pytest.raises(PermissionError):
        roots.resolve(tmp_path)


def test_roots_from_env_ignores_blank_entries(tmp_path: Path, monkeypatch) -> None:
    # 空串会被解析成当前工作目录, 等于把代码目录也开放出去 —— 必须滤掉。
    # 配置侧和参数侧各来一次: "a:" 这种尾随冒号同样要安全。
    monkeypatch.setenv("RDS_FS_ROOTS", f"{tmp_path}{os.pathsep}")
    configured = roots_from_env("/nonexistent", "")

    monkeypatch.delenv("RDS_FS_ROOTS", raising=False)
    fallback = roots_from_env(tmp_path, "")

    assert configured.roots == [tmp_path.resolve()]
    assert fallback.roots == [tmp_path.resolve()]
