from __future__ import annotations

import os
from pathlib import Path

import pytest

from robot_data_studio.retention import retention_days, sweep_expired_recordings

DAY = 86_400.0


def _age(path: Path, days: float) -> None:
    """把 mtime 挪到 *days* 天前。"""
    stamp = path.stat().st_mtime - days * DAY
    os.utime(path, (stamp, stamp))


def test_deletes_only_expired_top_level_rrd(tmp_path: Path) -> None:
    stale = tmp_path / "aaaaaaaaaaaa-episode-000000.rrd"
    stale.write_bytes(b"x" * 100)
    _age(stale, 6)

    fresh = tmp_path / "bbbbbbbbbbbb-episode-000000.rrd"
    fresh.write_bytes(b"y" * 50)
    _age(fresh, 1)

    removed, freed = sweep_expired_recordings(tmp_path, days=5)

    assert removed == 1
    assert freed == 100
    assert not stale.exists()
    assert fresh.exists()


def test_keeps_non_rrd_artifacts_even_when_expired(tmp_path: Path) -> None:
    """顶层还有用户导出产物, 不管多老都不能动。"""
    keepers = {
        "cccccccccccc-episode-000000-act_hdf5.hdf5": b"hdf5",
        "dddddddddddd-episode-000003-montage-0123456789abcdef.mp4": b"mp4",
        "conversion_report.json": b"{}",
    }
    for name, body in keepers.items():
        path = tmp_path / name
        path.write_bytes(body)
        _age(path, 30)

    removed, _ = sweep_expired_recordings(tmp_path, days=5)

    assert removed == 0
    for name in keepers:
        assert (tmp_path / name).exists(), name


def test_keeps_per_project_state_inside_subdirectories(tmp_path: Path) -> None:
    """非递归: projects/<id>/ 里是手工标注的集决策, 删掉不可再生。"""
    state = tmp_path / "projects" / "eeeeeeeeeeee" / "cleaning_state.json"
    state.parent.mkdir(parents=True)
    state.write_bytes(b'{"decisions": []}')
    _age(state, 60)
    _age(state.parent, 60)

    removed, _ = sweep_expired_recordings(tmp_path, days=5)

    assert removed == 0
    assert state.exists()


def test_collects_stale_partial_writes_too(tmp_path: Path) -> None:
    """崩掉的写会留下 .part.rrd, 同样是垃圾。"""
    partial = tmp_path / "ffffffffffff-episode-000000.rrd.1234.part.rrd"
    partial.write_bytes(b"z" * 10)
    _age(partial, 9)

    removed, freed = sweep_expired_recordings(tmp_path, days=5)

    assert (removed, freed) == (1, 10)
    assert not partial.exists()


@pytest.mark.parametrize("value", ["0", "-1"])
def test_disabled_retention_sweeps_nothing(
    tmp_path: Path, value: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    stale = tmp_path / "999999999999-episode-000000.rrd"
    stale.write_bytes(b"x")
    _age(stale, 365)
    monkeypatch.setenv("RDS_ARTIFACT_RETENTION_DAYS", value)

    assert sweep_expired_recordings(tmp_path) == (0, 0)
    assert stale.exists()


def test_invalid_retention_falls_back_to_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stale = tmp_path / "999999999999-episode-000000.rrd"
    stale.write_bytes(b"x")
    _age(stale, 365)
    monkeypatch.setenv("RDS_ARTIFACT_RETENTION_DAYS", "abc")

    assert sweep_expired_recordings(tmp_path)[0] == 1
    assert not stale.exists()


def test_retention_days_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RDS_ARTIFACT_RETENTION_DAYS", raising=False)
    assert retention_days() == 5.0
    monkeypatch.setenv("RDS_ARTIFACT_RETENTION_DAYS", "12")
    assert retention_days() == 12.0
    monkeypatch.setenv("RDS_ARTIFACT_RETENTION_DAYS", "0")
    assert retention_days() is None
    monkeypatch.setenv("RDS_ARTIFACT_RETENTION_DAYS", "  ")
    assert retention_days() == 5.0


def test_missing_artifact_root_is_not_fatal(tmp_path: Path) -> None:
    """调用点挂在录制请求路径上, 目录不在也只能是空扫。"""
    assert sweep_expired_recordings(tmp_path / "nope", days=5) == (0, 0)
