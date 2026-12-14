"""TrainingService 的门禁时序: 校验不过时不许留下一个「待启动」的任务。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from robot_data_studio.training.models import CreateTrainingJobRequest
from robot_data_studio.training.service import TrainingService

TWO_FREE_GPUS = (
    "0, GPU-aaaa, NVIDIA GeForce RTX 5090, 32607, 0, 32607, 0\n"
    "1, GPU-bbbb, NVIDIA GeForce RTX 5090, 32607, 0, 32607, 0\n"
)
HASH_A = "a" * 64
HASH_B = "b" * 64


def _runner(args: list[str]) -> str:
    return "" if "compute-apps" in args[1] else TWO_FREE_GPUS


def _service(tmp_path: Path, resolver: Any) -> TrainingService:
    configs = tmp_path / "configs"
    configs.mkdir()
    dataset = tmp_path / "dataset"
    dataset.mkdir()
    (dataset / "data.bin").write_bytes(b"training data")
    (configs / "job.yaml").write_text(
        f"train:\n  max_steps: 20\ndataset:\n  root: {dataset}\n", encoding="utf-8"
    )
    return TrainingService(
        tmp_path / "artifacts",
        out_root=tmp_path / "out",
        config_root=configs,
        runner=_runner,
        provenance_resolver=resolver,
    )


def _record(origin: str, sha256: str) -> dict[str, Any]:
    return {
        "episode_id": "ep-0",
        "origin": origin,
        "provenance_sha256": sha256,
        "signal_derivations": {"observation.state": "recorded", "action": "recorded"},
    }


def test_launch_requires_a_verified_loader_adapter(tmp_path: Path) -> None:
    service = _service(tmp_path, lambda _: _record("real", HASH_A))
    service.launcher = object()
    with pytest.raises(ValueError, match="data loader has no verified input-manifest adapter"):
        service.create(CreateTrainingJobRequest(config_id="job", run_name="rds_smoke", max_steps=20))
    assert service.jobs() == []


def test_inputs_changing_before_launch_refuse_to_launch_and_persist_nothing(
    tmp_path: Path,
) -> None:
    """落盘到拉起之间的窗口里数据变了, 必须当场拒 —— 而且要拒在 job 落盘之前。

    以前「重新核对」只是拿内存清单比磁盘上同一份清单, 永远相等; 真按配置与
    provenance 重解析, 这份清单的哈希就会变。
    """
    calls = {"count": 0}

    def resolver(_dataset_path: str) -> dict[str, Any]:
        calls["count"] += 1
        return _record("real", HASH_A) if calls["count"] == 1 else _record("synthetic", HASH_B)

    service = _service(tmp_path, resolver)

    with pytest.raises(ValueError, match="changed after the manifest was persisted"):
        service.create(
            CreateTrainingJobRequest(config_id="job", run_name="rds_smoke", max_steps=20)
        )

    assert calls["count"] == 2
    assert service.jobs() == []


def test_stable_inputs_are_re_resolved_and_the_job_is_persisted(tmp_path: Path) -> None:
    calls = {"count": 0}

    def resolver(_dataset_path: str) -> dict[str, Any]:
        calls["count"] += 1
        return _record("real", HASH_A)

    service = _service(tmp_path, resolver)

    job = service.create(
        CreateTrainingJobRequest(config_id="job", run_name="rds_smoke", max_steps=20)
    )

    assert calls["count"] == 2
    assert service.jobs()[0].id == job.id
    assert job.spec.manifest_sha256 != ""
