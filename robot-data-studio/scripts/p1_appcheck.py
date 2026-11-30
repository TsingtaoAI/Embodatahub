"""P1 验收: 走**真的 create_app + 真的 HTTP 层**, 但把训练器换成 sys.executable 跑的假货。

为什么不直接在 5090 上 POST 真任务: TrainingService.create 会选卡并立刻拉起 LingBot 6B 训练
—— 那会真的占掉这台共享机上别人的卡。这个脚本要验的只是平台机制(lifespan 起没起对账循环、
路由通不通、stop 是不是先 DONE), 与"训练里跑的是什么"无关。

打补丁的位置是 apps.api.main._build_training_launcher —— create_app 在函数体里调它, 所以
在调 create_app 之前换掉模块属性就够了, 不用改任何生产代码。
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import textwrap
import time
from pathlib import Path

ROOT = Path("/data/mashideng/rslstudio/robot-data-studio")
# ROOT 本身也要在 path 上: ``apps.api.main`` 是从仓库根往下数的包名。以前这脚本是
# ``cd $ROOT && python - < 脚本`` 跑的, cwd 恰好补上了这一格; 搬进 scripts/ 后就露馅了。
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "apps"))
sys.path.insert(0, str(ROOT / "packages"))

from fastapi.testclient import TestClient  # noqa: E402

from apps.api import main as api_main  # noqa: E402
from robot_data_studio.training import gpu as gpu_module  # noqa: E402
from robot_data_studio.training.launcher import TrainingLauncher, group_members  # noqa: E402
from robot_data_studio.training.rundir import done_marker, read_exit_code  # noqa: E402

TWO_FREE_GPUS = (
    "0, GPU-aaaa, NVIDIA GeForce RTX 5090, 32607, 0, 32607, 0\n"
    "1, GPU-bbbb, NVIDIA GeForce RTX 5090, 32607, 0, 32607, 0\n"
)

# 跑得**比一次对账间隔(15s)长**: 这个脚本要验的正是「对账循环真的在 tick」以及停止路径,
# 一个两秒就跑完的训练器两头都验不到(它会在第一次 tick 之前就 succeeded)。
FAKE_TRAINER = textwrap.dedent(
    """
    import sys, time
    from pathlib import Path
    import yaml
    config = Path(sys.argv[1])
    run_dir = config.parent
    steps = int(yaml.safe_load(config.read_text())["train"]["max_steps"])
    for step in range(1, steps + 1):
        print(f"Step {step}/{steps}, Epoch 1, Loss {1.0 / step:.4f}, VLA_Loss 0.5", flush=True)
        if step % 5 == 0:
            (run_dir / "checkpoints" / f"global_step_{step}" / "hf_ckpt").mkdir(
                parents=True, exist_ok=True
            )
        time.sleep(0.25)
    print("=== 假训练器正常收工 ===", flush=True)
    """
)

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}  {detail}", flush=True)


def wait_for(predicate, timeout: float = 25.0, interval: float = 0.05):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    return None


def build_env(tmp: Path) -> tuple[Path, Path]:
    configs = tmp / "configs"
    configs.mkdir(parents=True)
    (configs / "robotwin_local_smoke.yaml").write_text(
        textwrap.dedent(
            """
            model:
              model_path: /nonexistent/6b
            data:
              train_path: assets/training_data/robotwin_smoke1.txt
            train:
              output_dir: /somewhere/else
              max_steps: 999
              save_steps: 10
            """
        ),
        encoding="utf-8",
    )
    trainer = tmp / "fake_trainer.py"
    trainer.write_text(FAKE_TRAINER, encoding="utf-8")
    return configs, trainer


def install_launcher(configs: Path, trainer: Path, repo: Path) -> None:
    def fake_builder() -> TrainingLauncher:
        return TrainingLauncher(
            repo=repo,
            env_bin=Path(sys.executable).parent,
            config_root=configs,
            stop_grace=2.0,
            command_builder=lambda job, config: f"{sys.executable} {trainer} {config}",
        )

    api_main._build_training_launcher = fake_builder  # type: ignore[assignment]


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="rds_p1_appcheck_"))
    try:
        configs, trainer = build_env(tmp)
        repo = tmp / "repo"
        repo.mkdir()
        os.environ["RDS_TRAINING_CONFIG_ROOT"] = str(configs)
        os.environ["RDS_TRAINING_OUT_ROOT"] = str(tmp / "out")
        gpu_module._default_runner = lambda args: (  # type: ignore[assignment]
            "" if "compute-apps" in args[1] else TWO_FREE_GPUS
        )
        # ── 情形 A: 开关关着, 任务必须停在 pending(不占卡、不起进程) ──
        # 这一步**不换** builder, 用的是真的 _build_training_launcher —— 验的正是那个开关。
        os.environ.pop("RDS_TRAINING_LAUNCHER", None)
        with TestClient(api_main.create_app(tmp / "artifacts_off")) as client:
            check("未开开关时 /gpus 可用", client.get("/api/training/gpus").status_code == 200)
            created = client.post(
                "/api/training/jobs",
                json={
                    "config_id": "robotwin_local_smoke",
                    "run_name": "rds_off",
                    "max_steps": 4,
                    "gpu_count": 1,
                },
            )
            check("POST /api/training/jobs -> 201", created.status_code == 201,
                  f"rc={created.status_code}")
            check("launcher 关闭时任务停在 pending", created.json()["state"] == "pending",
                  created.json()["state"])
            check("launcher 关闭时不落 run_dir",
                  not Path(created.json()["run_dir"]).exists(), created.json()["run_dir"])

        # ── 情形 B: 换上假训练器, 走完整生命周期 ──
        # 另开一个 artifact_root: 上面那个 pending 任务占着唯一的并发额度, 会 409 掉这里。
        artifacts = tmp / "artifacts"
        install_launcher(configs, trainer, repo)
        app_on = api_main.create_app(artifacts)
        with TestClient(app_on) as client:
            payload = {
                "config_id": "robotwin_local_smoke",
                "run_name": "rds_on",
                "max_steps": 200,  # 200 × 0.25s = 50s, 足够跨越好几个对账间隔
                "gpu_count": 1,
            }
            created = client.post("/api/training/jobs", json=payload)
            check("开开关后 POST -> 201", created.status_code == 201, f"rc={created.status_code}")
            job = created.json()
            job_id = job["id"]
            run_dir = Path(job["run_dir"])
            check("启动后 pid/pgid 已落盘", bool(job["pid"]) and job["pgid"] == job["pid"],
                  f"pid={job['pid']} pgid={job['pgid']}")
            check("run.sh 与归档 config 都在 run_dir", (run_dir / "run.sh").is_file()
                  and (run_dir / "config.yaml").is_file())

            # lifespan 起了对账循环 —— 不用手动 advance, 状态自己会走。
            running = wait_for(
                lambda: (lambda r: r.json() if r.json()["state"] == "running" else None)(
                    client.get(f"/api/training/jobs/{job_id}")
                )
            )
            check("对账循环把状态推到 running", running is not None,
                  running["state"] if running else "timeout")

            progressed = wait_for(
                lambda: (lambda r: r.json() if r.json()["last_step"] else None)(
                    client.get(f"/api/training/jobs/{job_id}")
                )
            )
            check("对账循环从日志里抽出 step/loss", progressed is not None,
                  f"step={progressed['last_step']} loss={progressed['last_loss']}" if progressed else "timeout")

            logs = client.get(f"/api/training/jobs/{job_id}/logs")
            body = logs.json()
            check("GET logs 有内容且带 offset", bool(body.get("text")) and "offset" in body,
                  f"{len(body.get('text', ''))} bytes, offset={body.get('offset')}")

            stop_rc = client.post(f"/api/training/jobs/{job_id}/stop")
            check("POST stop -> 200 stopped", stop_rc.status_code == 200
                  and stop_rc.json()["state"] == "stopped", f"rc={stop_rc.status_code}")

            # 停止顺序: DONE 必须在进程消失之前就在盘上。进程已经没了, 但 DONE 必须存在。
            check("停止后 DONE 落盘", done_marker(run_dir).exists())
            check("被杀的 run.sh 不写 exit_code(区别于 failed)",
                  read_exit_code(run_dir) is None, f"exit_code={read_exit_code(run_dir)}")
            gone = wait_for(lambda: not Path(f"/proc/{job['pid']}").exists(), timeout=10)
            check("组长进程 /proc 条目消失", gone is not None)
            # 真正的判据: 整个进程组空了。只看组长的话, 一个还在跑的训练进程会被漏掉。
            group_gone = wait_for(lambda: not group_members(job["pgid"]), timeout=10)
            check("整个进程组清零(含 worker)", group_gone is not None,
                  f"残留 {group_members(job['pgid'])}")

            # ── 情形 C: 后端重启(丢掉 app 实例, 只用同一份 jobs.json) ──
            reborn = api_main.create_app(artifacts)
            with TestClient(reborn) as client:
                after = client.get(f"/api/training/jobs/{job_id}").json()
                check("重启后状态从 run_dir 复活为 stopped", after["state"] == "stopped",
                      after["state"])
                # 停止不动日志, 所以这里的值是停止那一刻索引里那份 —— 只可能比探测到的更高,
                # 绝不会变回 null。
                check("重启后 last_step 没丢",
                      after["last_step"] is not None
                      and after["last_step"] >= progressed["last_step"],
                      f"{after['last_step']} vs 探测到 {progressed['last_step']}")
                listed = client.get("/api/training/jobs").json()
                check("重启后任务仍在索引里", any(item["id"] == job_id for item in listed),
                      f"{len(listed)} jobs")
                deleted = client.delete(f"/api/training/jobs/{job_id}")
                check("DELETE 终态任务 -> 204", deleted.status_code == 204,
                      f"rc={deleted.status_code}")
    finally:
        failed = [name for name, ok, _ in results if not ok]
        summary = {"total": len(results), "failed": failed}
        print("\n=== SUMMARY " + json.dumps(summary, ensure_ascii=False) + " ===")
        shutil.rmtree(tmp, ignore_errors=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
