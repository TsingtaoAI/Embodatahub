"""launcher + reconciler 的端到端(用**假训练器**)。

真训练器要 6B 权重、两张 5090 和 ~7 分钟; 这里要验的是**平台自己的机制**: run.sh 生成得对
不对、进程组起没起、退出码有没有落盘、停止是不是「先 DONE 后杀」、后端重启后状态能不能从
run_dir 复活。这些全都与「训练里跑的是什么」无关, 所以用一个 ``sys.executable`` 跑的假训练器
来演 —— 它照抄真训练器那两个关键行为: 每步打一行 ``Step N/M, Epoch 1, Loss x``,
以及往 ``checkpoints/global_step_N/hf_ckpt`` 落目录。

假训练器**故意不读 DONE**。真训练器也不读(DONE 是给 watch_train.sh 看的), 所以哪天有人
「顺手」把停止实现成「只 touch DONE 就完事」, 这些用例会直接红。
"""

from __future__ import annotations

import json
import os
import signal
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest
import yaml

from robot_data_studio.training import gpu as gpu_module
from robot_data_studio.training.launcher import TrainingLauncher, boot_id, group_members
from robot_data_studio.training.models import (
    CreateTrainingJobRequest,
    TrainingJob,
    TrainingSpec,
)
from robot_data_studio.training.reconciler import TrainingReconciler
from robot_data_studio.training.rundir import done_marker, parse_progress, read_exit_code
from robot_data_studio.training.service import TrainingService
from robot_data_studio.training.store import TrainingJobStore

TWO_FREE_GPUS = (
    "0, GPU-aaaa, NVIDIA GeForce RTX 5090, 32607, 0, 32607, 0\n"
    "1, GPU-bbbb, NVIDIA GeForce RTX 5090, 32607, 0, 32607, 0\n"
)

# 每步一行进度 + 每 2 步落一个 ckpt, 然后正常退出(rc=0)。步间隔刻意很小 —— 这是单测。
# 步数**从平台生成的 config 里读** —— 顺带验证 max_steps 那个覆盖真的落到了配置里。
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
        if step % 2 == 0:
            (run_dir / "checkpoints" / f"global_step_{step}" / "hf_ckpt").mkdir(
                parents=True, exist_ok=True
            )
        time.sleep(0.05)
    print("=== 假训练器正常收工 ===", flush=True)
    """
)

# 一直转, 等被杀。用来验停止路径。
FAKE_FOREVER = textwrap.dedent(
    """
    import sys, time
    from pathlib import Path

    step = 0
    while True:
        step += 1
        print(f"Step {step}/999999, Epoch 1, Loss 0.1234", flush=True)
        time.sleep(0.1)
    """
)

# 立刻以非零码退出。用来验 failed 与退出码落盘。
FAKE_CRASH = textwrap.dedent(
    """
    import sys
    print("CUDA out of memory", flush=True)
    sys.exit(7)
    """
)

# 装死, 逼平台动 SIGKILL。
FAKE_STUBBORN = textwrap.dedent(
    """
    import signal, time

    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    print("Step 1/999999, Epoch 1, Loss 0.1", flush=True)
    while True:
        time.sleep(0.1)
    """
)

# fork 一个孩子并留在同一个进程组里 —— 只杀 leader 会把它留成抱着显存的孤儿。
FAKE_CHILD_SPAWNER = textwrap.dedent(
    """
    import os, sys, time
    from pathlib import Path

    run_dir = Path(sys.argv[1]).parent
    child = os.fork()
    if child == 0:
        time.sleep(60)
        os._exit(0)
    (run_dir / "child.pid").write_text(str(child))
    while True:
        print("Step 1/999999, Epoch 1, Loss 0.1", flush=True)
        time.sleep(0.1)
    """
)


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """一套最小但完整的平台环境: 一个白名单配置 + 一个输出根目录 + 两张"空卡"。

    选卡这一步没有替身就不能测: 它会去问真的 nvidia-smi, 而开发机上要么没有、要么卡上都
    有人用 —— 那样每个用例都会先挂在「没有可用 GPU」, 跟要验的机制毫无关系。
    """
    configs = tmp_path / "configs"
    configs.mkdir()
    # 门禁要求生效配置真的解析出一个实际训练输入, 并且来源可核 —— 这两样跟
    # launcher 要验的机制无关, 但少了它任务在选卡之前就被拒了。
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
    (configs / "robotwin_local_smoke.yaml").write_text(
        textwrap.dedent(
            f"""
            model:
              model_path: /nonexistent/6b
            data:
              root: {tmp_path / 'dataset'}
              train_path: assets/training_data/robotwin_smoke1.txt
            train:
              output_dir: /somewhere/else
              max_steps: 999
              save_steps: 10
            """
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("RDS_TRAINING_CONFIG_ROOT", str(configs))
    monkeypatch.setenv("RDS_TRAINING_OUT_ROOT", str(tmp_path / "out"))
    monkeypatch.setattr(
        gpu_module,
        "_default_runner",
        lambda args: "" if "compute-apps" in args[1] else TWO_FREE_GPUS,
    )
    return tmp_path


def make_launcher(tmp_path: Path, script: str, *, stop_grace: float = 2.0) -> TrainingLauncher:
    """把假训练器接到**真的** launcher 上。

    只换掉 torchrun 那一行; run.sh 生成、进程组、退出码、DONE、停止顺序全走真代码 ——
    要验的正是那些。
    """
    trainer = tmp_path / "fake_trainer.py"
    trainer.write_text(script, encoding="utf-8")
    return TrainingLauncher(
        repo=tmp_path,
        env_bin=Path(sys.executable).parent,
        stop_grace=stop_grace,
        command_builder=lambda job, config: f"{sys.executable} {trainer} {config}",
    )


def make_service(tmp_path: Path, launcher: TrainingLauncher) -> TrainingService:
    return TrainingService(tmp_path / "artifacts", launcher=launcher)


def make_reconciler(service: TrainingService, launcher: TrainingLauncher) -> TrainingReconciler:
    return TrainingReconciler(service, launcher)


def create_job(service: TrainingService, **overrides) -> TrainingJob:
    payload = {
        "config_id": "robotwin_local_smoke",
        "run_name": "rds_smoke",
        "max_steps": 4,
        "gpu_count": 1,
    }
    payload.update(overrides)
    return service.create(CreateTrainingJobRequest(**payload))


def wait_for(predicate, timeout: float = 20.0, interval: float = 0.05):
    """等一个条件成立。比 sleep 固定秒数稳 —— 假训练器的时序不该被写死进用例。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    raise AssertionError("等待超时")


def settled(service: TrainingService, reconciler: TrainingReconciler, job_id: str):
    """对账一次; 任务进入终态就把终态返回, 否则返回 None —— 给 wait_for 当谓词。"""
    job = reconciler.resolve(service.job(job_id))
    return job if job.is_terminal else None


def advance(service: TrainingService, reconciler: TrainingReconciler, job_id: str) -> TrainingJob:
    """对账一次并返回最新状态。

    这些用例里没有后台循环(那个跑在 uvicorn 的 lifespan 里), 所以 step/loss **只能**靠对账
    推进 —— 直接读 ``service.job()`` 永远看不到变化, 那正是最初几个用例超时的原因。
    """
    return reconciler.resolve(service.job(job_id))


def wait_for_log(run_dir: str) -> None:
    """等到 train.log 里真的出现字节。

    比 ``sleep`` 稳, 也比「进程还在」硬: 判进程活着容易被 pid 复用骗到, 而日志有内容说明
    训练器真的跑起来了(同一个教训见 memory: pgrep 自匹配陷阱)。
    """
    wait_for(lambda: Path(run_dir, "train.log").is_file() and Path(run_dir, "train.log").stat().st_size > 0)


# ── run.sh 与生成的配置 ───────────────────────────────────────────────


def test_run_script_pins_the_env_the_training_repo_needs(env: Path) -> None:
    launcher = make_launcher(env, FAKE_FOREVER)
    job = create_job(make_service(env, launcher), max_steps=7)
    try:
        script = (Path(job.run_dir) / "run.sh").read_text(encoding="utf-8")

        # EMFILE 的坑(plans/46): 软限 1024 会让长跑在几小时后炸在一个莫名其妙的 open()。
        assert "ulimit -n 65536" in script
        assert "PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True" in script
        # 只让训练看见分给它的卡。
        assert f"CUDA_VISIBLE_DEVICES={job.spec.gpu_indexes[0]}" in script
        # 离线模式: 共享机出口不稳, 联网等超时会把启动拖成几分钟。
        assert "HF_HUB_OFFLINE=1" in script
    finally:
        launcher.terminate(job)


def test_master_port_is_derived_from_the_job_id(env: Path) -> None:
    launcher = make_launcher(env, FAKE_FOREVER)
    spec = TrainingSpec(config_id="x", run_name="a", gpu_indexes=[0], max_steps=1)
    first = TrainingJob(id="aaaa1111", spec=spec, run_dir="/tmp/a")
    second = TrainingJob(id="bbbb2222", spec=spec, run_dir="/tmp/b")

    # 撞上竞赛侧长跑占着的 62900, 两个训练会以一个非常难懂的 NCCL 报错互相打死。
    assert 29500 <= launcher.master_port(first) < 29900
    assert launcher.master_port(first) != launcher.master_port(second)
    assert launcher.master_port(first) == launcher.master_port(first)  # 可重算, 不是随机


def test_generated_config_overrides_only_what_the_platform_knows(env: Path) -> None:
    launcher = make_launcher(env, FAKE_FOREVER)
    job = create_job(make_service(env, launcher), max_steps=7)
    try:
        generated = yaml.safe_load((Path(job.run_dir) / "config.yaml").read_text(encoding="utf-8"))

        # 原配置写的是 /somewhere/else 和 999, 平台必须把它们改成自己的。
        assert generated["train"]["output_dir"] == job.run_dir
        assert generated["train"]["max_steps"] == 7
        # 其余字段原样保留 —— 平台只该动它知道的那些值。
        assert generated["train"]["save_steps"] == 10
        assert generated["data"]["train_path"] == "assets/training_data/robotwin_smoke1.txt"
        assert generated["model"]["model_path"] == "/nonexistent/6b"
    finally:
        launcher.terminate(job)


def test_resume_from_is_written_as_the_load_checkpoint(env: Path) -> None:
    """续训点写进 ``load_checkpoint_path``: 训练器里它的优先级高于 enable_resume 的自动扫描。"""
    launcher = make_launcher(env, FAKE_FOREVER)
    service = make_service(env, launcher)
    first = create_job(service, max_steps=4)
    resume_from = f"{first.run_dir}/checkpoints/global_step_2"
    Path(resume_from).mkdir(parents=True, exist_ok=True)
    # 走 service.stop 而不是 launcher.terminate: latter 只动进程不动索引(那是刻意的分工),
    # 而并发额度是按索引算的, 不落盘的话第二个任务会撞上「已有训练任务在进行中」。
    service.stop(first.id)

    second = create_job(service, run_name="rds_resume", resume_from=resume_from)

    generated = yaml.safe_load((Path(second.run_dir) / "config.yaml").read_text(encoding="utf-8"))
    assert generated["train"]["load_checkpoint_path"] == resume_from
    # 续训是**新目录**, 不是往老 run_dir 里再写一遍 —— 这一版模型是哪一次跑的必须说得清。
    assert second.run_dir != first.run_dir
    launcher.terminate(second)


def test_a_job_starts_in_its_own_process_group(env: Path) -> None:
    launcher = make_launcher(env, FAKE_FOREVER)
    job = create_job(make_service(env, launcher))
    try:
        assert job.state == "launching"
        assert job.pid and job.pgid == job.pid  # 新会话首进程 ⇒ pgid == pid
        assert job.boot_id == boot_id()
        # 进程组是新的 ⇒ 后端重启、终端关闭都打不到它。
        assert os.getpgid(job.pid) == job.pid
    finally:
        launcher.terminate(job)


def test_run_name_can_t_not_escape_the_output_root(env: Path) -> None:
    launcher = make_launcher(env, FAKE_FOREVER)
    service = make_service(env, launcher)

    with pytest.raises(ValueError):
        create_job(service, run_name="../../etc/passwd")


# ── 对账 ──────────────────────────────────────────────────────────────


def test_reconcile_advances_a_running_job_from_its_log(env: Path) -> None:
    launcher = make_launcher(env, FAKE_FOREVER)
    service = make_service(env, launcher)
    reconciler = make_reconciler(service, launcher)
    job = create_job(service)
    try:
        progressed = wait_for(
            lambda: (
                latest
                if (latest := advance(service, reconciler, job.id)).last_step
                else None
            )
        )

        assert progressed.state == "running"  # launching → running 是「启动确认」
        assert progressed.last_loss == pytest.approx(0.1234)
        assert progressed.log_offset > 0  # 偏移推进了, 下次不会从头再读一遍
    finally:
        launcher.terminate(service.job(job.id))


def test_a_finished_run_is_succeeded_and_its_checkpoints_are_listed(env: Path) -> None:
    launcher = make_launcher(env, FAKE_TRAINER)
    service = make_service(env, launcher)
    reconciler = make_reconciler(service, launcher)
    job = create_job(service)

    final = wait_for(lambda: settled(service, reconciler, job.id))

    assert final.state == "succeeded"
    # 退出码只有 run.sh 拿得到(我们不是训练进程的父进程) —— 所以它必须自己落盘才对得上。
    assert final.exit_code == 0
    assert read_exit_code(final.run_dir) == 0
    assert done_marker(final.run_dir).exists()  # 收工也要落 DONE, 看门狗才肯退出
    # 假训练器每 2 步落一个 ckpt, 4 步 ⇒ 两个, 且都认 hf_ckpt。
    assert [item.step for item in final.checkpoints] == [2, 4]
    assert all(item.has_hf_ckpt for item in final.checkpoints)


def test_a_run_that_finishes_between_two_ticks_still_records_its_progress(env: Path) -> None:
    """短任务可能整条命都活在两次对账之间, 终态分支也得把日志读掉。

    P2 那个 20 步冒烟就是这个形状: 对账 15 秒一次, 而它几秒就跑完了。终态分支要是不读日志,
    用户拿到的就是一个「succeeded, 但不知道跑到哪」的任务。
    """
    launcher = make_launcher(env, FAKE_TRAINER)
    service = make_service(env, launcher)
    reconciler = make_reconciler(service, launcher)
    job = create_job(service, max_steps=4)

    # 一次都不对账, 等 run.sh 自己走到终点: 落完 exit_code 再说再见。
    wait_for(
        lambda: read_exit_code(job.run_dir) is not None
        and not Path(f"/proc/{job.pid}").exists()
    )

    final = reconciler.resolve(service.job(job.id))  # 第一次对账时它已经死了

    assert final.state == "succeeded"
    assert final.last_step == 4
    assert final.last_loss == pytest.approx(0.25)  # 假训练器第 4 步打的是 1/4


def test_a_crash_is_failed_with_the_real_exit_code(env: Path) -> None:
    launcher = make_launcher(env, FAKE_CRASH)
    service = make_service(env, launcher)
    reconciler = make_reconciler(service, launcher)
    job = create_job(service)

    final = wait_for(lambda: settled(service, reconciler, job.id))

    assert final.state == "failed"
    assert final.exit_code == 7
    assert "rc=7" in (final.error or "")


def test_a_vanished_process_without_markers_is_lost(env: Path) -> None:
    """机器重启 / OOM / 被人 pkill 的共同样子: 进程没了, 什么都没留下。

    用 SIGKILL 抹掉痕迹来模拟。这比真去 OOM 更能说明判据: 决定 lost 的不是「怎么死的」,
    而是「有没有留下痕迹」—— 所以 exit_code 的有无才是那条分界线。
    """
    launcher = make_launcher(env, FAKE_FOREVER)
    service = make_service(env, launcher)
    reconciler = make_reconciler(service, launcher)
    job = create_job(service)

    wait_for(lambda: advance(service, reconciler, job.id).last_step)
    os.killpg(job.pgid, signal.SIGKILL)
    for leftover in (done_marker(job.run_dir), Path(job.run_dir) / "exit_code"):
        leftover.unlink(missing_ok=True)

    final = reconciler.resolve(service.job(job.id))

    assert final.state == "lost"
    assert "OOM" in (final.error or "")


def test_a_job_from_a_previous_boot_is_not_treated_as_running(env: Path) -> None:
    """重启之后老 pid 会落到别人身上 —— 光看 /proc 存在会把别人的进程当成自己的训练。"""
    launcher = make_launcher(env, FAKE_FOREVER)
    service = make_service(env, launcher)
    reconciler = make_reconciler(service, launcher)
    job = create_job(service)
    try:
        stale = service.store.upsert(job.model_copy(update={"boot_id": "00000000-dead-beef"}))
        # 进程其实还活着(它根本不认识 boot_id), 但按记录它是上一次开机的产物。
        assert launcher.is_alive(stale) is False

        resolved = reconciler.resolve(service.job(job.id))
        assert resolved.state == "lost"
        assert "重启" in (resolved.error or "")
    finally:
        launcher.terminate(service.job(job.id))


# ── 停止 ──────────────────────────────────────────────────────────────


def test_stop_touches_done_before_killing(env: Path) -> None:
    """DONE 必须在进程消失**之前**就在盘上。

    watch_train.sh 的判据是「训练进程不在 **且** DONE 存在」。反过来的话, 看门狗会在进程消失
    的一瞬间看到「进程不在但没 DONE」, 于是把刚停掉的训练再拉起来 —— 在竞赛侧那意味着训练
    永远停不掉, 只能靠 pkill 看门狗。
    """
    launcher = make_launcher(env, FAKE_FOREVER)
    service = make_service(env, launcher)
    job = create_job(service)
    wait_for_log(job.run_dir)
    marker = done_marker(job.run_dir)
    seen: list[tuple[bool, bool]] = []
    original = launcher._signal_group

    def spy(target: TrainingJob, sig: int) -> bool:
        # 落信号之前先记一笔: 此刻 DONE 在不在? 进程还活着吗?
        seen.append((marker.exists(), launcher.is_alive(target)))
        return original(target, sig)

    launcher._signal_group = spy  # type: ignore[method-assign]
    stopped = service.stop(job.id)

    assert seen == [(True, True)]  # DONE 已落盘, 而进程**还没死**
    assert stopped.state == "stopped"
    assert not launcher.is_alive(stopped)
    # 收尸是异步的: launcher 把 Popen 交给一个 daemon 线程去 wait, /proc 条目晚一点才消失。
    wait_for(lambda: not Path(f"/proc/{job.pid}").exists())


def test_stop_kills_the_whole_group_not_just_the_leader(env: Path) -> None:
    launcher = make_launcher(env, FAKE_CHILD_SPAWNER)
    service = make_service(env, launcher)
    job = create_job(service)

    child_pid = wait_for(lambda: read_child_pid(job.run_dir))
    assert Path(f"/proc/{child_pid}").exists()

    service.stop(job.id)

    # 只杀 leader 会把 worker 留成孤儿抱着几十 GB 显存不放, 下一次选卡就选不出来了。
    wait_for(lambda: not Path(f"/proc/{child_pid}").exists())


def test_stop_escapes_to_sigkill_when_the_process_ignores_sigterm(env: Path) -> None:
    """SIGTERM 先带走的永远是 bash, 而训练进程可能根本不理会它。

    这条用例要断言的是**整个进程组空了**, 不是「组长不在了」—— 后者在 bash 被 SIGTERM 带走
    的那一刻就成了真, 于是平台会在一个还在跑、还在占显存的任务上宣布「已停止」。
    """
    launcher = make_launcher(env, FAKE_STUBBORN, stop_grace=0.5)
    service = make_service(env, launcher)
    job = create_job(service)
    wait_for_log(job.run_dir)

    stopped = service.stop(job.id)

    assert stopped.state == "stopped"
    assert not launcher.is_alive(stopped)
    wait_for(lambda: not group_members(job.pgid))


def read_child_pid(run_dir: str) -> int | None:
    path = Path(run_dir) / "child.pid"
    if not path.is_file():
        return None
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


# ── 后端重启 ──────────────────────────────────────────────────────────


def test_state_survives_a_backend_restart(env: Path) -> None:
    """后端重启前后, 从 run_dir + /proc 复活出来的状态必须一致。

    这里「重启」= 丢掉内存里的 service/reconciler, 只用同一份 jobs.json 在新实例里重建一遍
    —— 那正是 uvicorn 重启时发生的事。训练进程不在这个进程里, 所以它毫发无损。
    """
    launcher = make_launcher(env, FAKE_FOREVER)
    service = make_service(env, launcher)
    reconciler = make_reconciler(service, launcher)
    job = create_job(service)
    # 等 last_step 而不是等 state: _reconcile_running 只要确认进程活着就把状态改成 running,
    # 那一刻日志里可能还没有一行完整的进度 —— 那时重启, 复活出来的就没有进度可比了。
    before = wait_for(lambda: (latest if (latest := advance(service, reconciler, job.id)).last_step else None))
    assert before.state == "running"

    # ── 重启 ──
    reborn_launcher = TrainingLauncher(
        repo=env, env_bin=Path(sys.executable).parent, trainer="irrelevant"
    )
    reborn_service = TrainingService(env / "artifacts", launcher=reborn_launcher)
    reborn = make_reconciler(reborn_service, reborn_launcher)

    try:
        assert reborn_service.job(job.id).state == "running"  # 还没对账, 索引里写的就是看到的
        after = reborn.resolve(reborn_service.job(job.id))

        assert after.state == "running"  # 进程真的还在, 而且被 cmdline 认出来了
        assert after.pid == job.pid
        assert after.boot_id == job.boot_id
        assert after.last_step >= before.last_step
    finally:
        reborn_launcher.terminate(reborn_service.job(job.id))


def test_a_run_that_finished_while_the_backend_was_down_is_succeeded(env: Path) -> None:
    """后端不在的那段时间里训练跑完了 —— 重启后必须得出 succeeded, 而不是卡在 running。"""
    launcher = make_launcher(env, FAKE_TRAINER)
    service = make_service(env, launcher)
    job = create_job(service, max_steps=2)

    # 等进程真的退出、退出码落盘; 这期间**完全不碰对账** —— 模拟后端全程不在。
    wait_for(lambda: read_exit_code(job.run_dir) is not None)

    reborn_launcher = TrainingLauncher(repo=env, env_bin=Path(sys.executable).parent)
    reborn_service = TrainingService(env / "artifacts", launcher=reborn_launcher)
    reborn = make_reconciler(reborn_service, reborn_launcher)

    revived = reborn.resolve(reborn_service.job(job.id))

    assert revived.state == "succeeded"
    assert revived.exit_code == 0
    assert [item.step for item in revived.checkpoints] == [2]


# ── 纯函数 ────────────────────────────────────────────────────────────


def test_progress_parsing_takes_the_last_step_and_ignores_half_lines() -> None:
    text = (
        "noise\n"
        "Step 1/8623, Epoch 1, Loss 1.5000, VLA_Loss 0.4\n"
        "Step 2/8623, Epoch 1, Loss 1.2500, VLA_Loss 0.4\n"
    )

    assert parse_progress(text) == (2, 1.25)
    assert parse_progress("Step 3/8623, Epoch 1, Loss") == (None, None)
    assert parse_progress("") == (None, None)


def test_the_store_lock_covers_the_whole_read_modify_write(tmp_path: Path) -> None:
    """对账线程与 API 线程会同时改索引。

    锁只罩写盘的话, 一次并发就能让刚建的任务从索引里凭空消失(而它的训练还在跑)——
    这类丢失只在有人同时看页面时才复现, 是最难查的一类。
    """
    store = TrainingJobStore(tmp_path / "jobs.json")
    spec = TrainingSpec(config_id="c", run_name="r", gpu_indexes=[0], max_steps=1)
    errors: list[Exception] = []

    def hammer(prefix: str) -> None:
        try:
            for index in range(30):
                store.upsert(TrainingJob(id=f"{prefix}{index}", spec=spec, run_dir="/tmp/x"))
        except Exception as error:  # noqa: BLE001
            errors.append(error)

    threads = [threading.Thread(target=hammer, args=(prefix,)) for prefix in ("a", "b", "c")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert len(store.load()) == 90
