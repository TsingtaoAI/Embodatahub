"""``/api/training`` 的路由测试。

不碰真卡: nvidia-smi 由 monkeypatch 掉 ``gpu._default_runner`` 顶替, 配置目录与输出目录
都指到 tmp_path。这条链在没有 GPU 的机器上(开发机 / CI)也该全绿。
"""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from robot_data_studio.training import gpu as gpu_module

from apps.api.main import create_app

TWO_FREE_GPUS = (
    "0, GPU-aaaa, NVIDIA GeForce RTX 5090, 32607, 0, 32607, 0\n"
    "1, GPU-bbbb, NVIDIA GeForce RTX 5090, 32607, 0, 32607, 0\n"
)
ALL_BUSY_GPUS = (
    "0, GPU-aaaa, NVIDIA GeForce RTX 5090, 32607, 32607, 0, 99\n"
    "1, GPU-bbbb, NVIDIA GeForce RTX 5090, 32607, 32607, 0, 99\n"
)


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    configs = tmp_path / "configs"
    configs.mkdir()
    # 生效配置必须真的解析出一个训练输入: 门禁拿不到 episode 清单就该拒, 不能放行
    # 一个「什么都没加载」的任务。来源声明落在数据集目录的 provenance.json 里。
    dataset = tmp_path / "dataset" / "ep-0"
    dataset.mkdir(parents=True)
    (dataset / "provenance.json").write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "asset_type": "episode",
                "asset_id": "ep-0",
                "source": "real",
                "signals": [
                    {"signal": "observation.state", "derivation": "recorded"},
                    {"signal": "action", "derivation": "recorded"},
                ],
            }
        ),
        encoding="utf-8",
    )
    (configs / "robotwin_local_lora50.yaml").write_text(
        f"train:\n  max_steps: 20\ndataset:\n  root: {tmp_path / 'dataset'}\n",
        encoding="utf-8",
    )
    # 训练仓里躺着这些变体, 它们不该出现在下拉框里。
    (configs / "robotwin_local_lora50.yaml.gbs32").write_text("", encoding="utf-8")
    (configs / "robotwin_local_smoke.yaml.bak").write_text("", encoding="utf-8")
    monkeypatch.setenv("RDS_TRAINING_CONFIG_ROOT", str(configs))
    monkeypatch.setenv("RDS_TRAINING_OUT_ROOT", str(tmp_path / "out"))
    monkeypatch.setattr(
        gpu_module,
        "_default_runner",
        lambda args: "" if "compute-apps" in args[1] else TWO_FREE_GPUS,
    )
    return TestClient(create_app(artifact_root=tmp_path / "artifacts"))


def new_job(**overrides) -> dict:
    payload = {"config_id": "robotwin_local_lora50", "run_name": "rds_smoke", "max_steps": 20}
    payload.update(overrides)
    return payload


def test_health_still_works(client: TestClient) -> None:
    assert client.get("/api/health").json() == {"status": "ok"}


def test_configs_lists_only_whitelisted_yaml(client: TestClient) -> None:
    response = client.get("/api/training/configs")

    assert response.status_code == 200
    assert [item["config_id"] for item in response.json()] == ["robotwin_local_lora50"]


def test_gpus_reports_free_cards_as_eligible(client: TestClient) -> None:
    response = client.get("/api/training/gpus")

    assert response.status_code == 200
    gpus = response.json()
    assert [gpu["index"] for gpu in gpus] == [0, 1]
    assert all(gpu["eligible"] for gpu in gpus)


def test_gpus_returns_502_when_nvidia_smi_is_broken(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def explode(args: list[str]) -> str:
        raise gpu_module.GpuUnavailableError("nvidia-smi 跑不起来: No such file")

    monkeypatch.setattr(gpu_module, "_default_runner", explode)

    response = client.get("/api/training/gpus")

    assert response.status_code == 502
    assert "nvidia-smi" in response.json()["detail"]


def test_jobs_starts_empty(client: TestClient) -> None:
    assert client.get("/api/training/jobs").json() == []


def test_create_job_returns_201(client: TestClient) -> None:
    response = client.post("/api/training/jobs", json=new_job())

    assert response.status_code == 201
    job = response.json()
    assert job["spec"]["config_id"] == "robotwin_local_lora50"
    assert job["spec"]["gpu_indexes"] == [0]
    assert job["state"] == "pending"
    assert job["run_dir"].endswith(f"rds_{job['id']}")
    assert client.get("/api/training/jobs").json()[0]["id"] == job["id"]


def test_create_job_can_ask_for_two_cards(client: TestClient) -> None:
    response = client.post("/api/training/jobs", json=new_job(gpu_count=2))

    assert response.status_code == 201
    assert response.json()["spec"]["gpu_indexes"] == [0, 1]


def test_create_job_records_lineage_projects(client: TestClient) -> None:
    response = client.post("/api/training/jobs", json=new_job(project_ids=["p1", "p2"]))

    assert response.status_code == 201
    assert response.json()["project_ids"] == ["p1", "p2"]


def test_unknown_config_is_a_404(client: TestClient) -> None:
    response = client.post("/api/training/jobs", json=new_job(config_id="nope"))

    assert response.status_code == 404


def test_a_config_without_resolved_inputs_is_a_400(
    client: TestClient, tmp_path: Path
) -> None:
    """空 episode 清单不是「没有非真实数据」, 而是**根本没解析出训练输入**。

    以前这里会放行一个什么都没加载的任务; 门禁必须要求至少一个实际输入。
    """
    (tmp_path / "configs" / "no_inputs.yaml").write_text(
        "train:\n  max_steps: 20\n", encoding="utf-8"
    )

    response = client.post("/api/training/jobs", json=new_job(config_id="no_inputs"))

    assert response.status_code == 400
    assert "at least one resolved input" in response.json()["detail"]
    assert client.get("/api/training/jobs").json() == []


def test_bad_run_name_is_a_400(client: TestClient) -> None:
    response = client.post("/api/training/jobs", json=new_job(run_name="rds smoke/../x"))

    assert response.status_code == 400


def test_max_steps_must_be_positive(client: TestClient) -> None:
    assert client.post("/api/training/jobs", json=new_job(max_steps=0)).status_code == 422


def test_a_second_job_conflicts(client: TestClient) -> None:
    assert client.post("/api/training/jobs", json=new_job()).status_code == 201

    response = client.post("/api/training/jobs", json=new_job(run_name="rds_second"))

    assert response.status_code == 409
    assert "已有训练任务" in response.json()["detail"]


def test_no_free_gpu_conflicts(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        gpu_module, "_default_runner", lambda args: "" if "compute-apps" in args[1] else ALL_BUSY_GPUS
    )

    response = client.post("/api/training/jobs", json=new_job())

    assert response.status_code == 409
    assert "可用 GPU" in response.json()["detail"]


def test_unknown_job_is_a_404(client: TestClient) -> None:
    assert client.get("/api/training/jobs/nope").status_code == 404
    assert client.post("/api/training/jobs/nope/stop").status_code == 404
    assert client.delete("/api/training/jobs/nope").status_code == 404
    assert client.get("/api/training/jobs/nope/logs").status_code == 404


def test_logs_are_empty_before_the_run_directory_exists(client: TestClient) -> None:
    job_id = client.post("/api/training/jobs", json=new_job()).json()["id"]

    response = client.get(f"/api/training/jobs/{job_id}/logs")

    assert response.status_code == 200
    assert response.json() == {"text": "", "offset": 0}


def test_logs_are_read_from_the_byte_offset(client: TestClient, tmp_path: Path) -> None:
    job = client.post("/api/training/jobs", json=new_job()).json()
    log = Path(job["run_dir"]) / "train.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("step 1 loss 1.0\nstep 2 loss 0.5\n", encoding="utf-8")
    first_len = len("step 1 loss 1.0\n")

    first = client.get(f"/api/training/jobs/{job['id']}/logs").json()
    second = client.get(
        f"/api/training/jobs/{job['id']}/logs", params={"offset": first["offset"]}
    ).json()

    assert first["text"] == "step 1 loss 1.0\nstep 2 loss 0.5\n"
    assert second == {"text": "", "offset": first_len + len("step 2 loss 0.5\n")}


def test_stop_moves_a_pending_job_to_stopped(client: TestClient) -> None:
    job_id = client.post("/api/training/jobs", json=new_job()).json()["id"]

    response = client.post(f"/api/training/jobs/{job_id}/stop")

    assert response.status_code == 200
    assert response.json()["state"] == "stopped"


def test_stop_on_a_finished_job_conflicts(client: TestClient) -> None:
    job_id = client.post("/api/training/jobs", json=new_job()).json()["id"]
    client.post(f"/api/training/jobs/{job_id}/stop")

    response = client.post(f"/api/training/jobs/{job_id}/stop")

    assert response.status_code == 409


def test_stopping_frees_the_single_concurrency_slot(client: TestClient) -> None:
    first = client.post("/api/training/jobs", json=new_job()).json()["id"]
    client.post(f"/api/training/jobs/{first}/stop")

    assert client.post("/api/training/jobs", json=new_job(run_name="rds_next")).status_code == 201


def test_delete_is_refused_while_the_job_is_active(client: TestClient) -> None:
    job_id = client.post("/api/training/jobs", json=new_job()).json()["id"]

    response = client.delete(f"/api/training/jobs/{job_id}")

    assert response.status_code == 409
    assert "先停止" in response.json()["detail"]


def test_delete_removes_a_finished_job(client: TestClient) -> None:
    job_id = client.post("/api/training/jobs", json=new_job()).json()["id"]
    client.post(f"/api/training/jobs/{job_id}/stop")

    response = client.delete(f"/api/training/jobs/{job_id}")

    assert response.status_code == 204
    assert client.get("/api/training/jobs").json() == []


def test_resume_from_outside_the_output_root_is_a_400(client: TestClient, tmp_path: Path) -> None:
    response = client.post(
        "/api/training/jobs", json=new_job(resume_from=str(tmp_path / "elsewhere"))
    )

    assert response.status_code == 400
    assert "resume_from" in response.json()["detail"]
