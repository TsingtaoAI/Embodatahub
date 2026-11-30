"""把训练真正拉起来 —— 平台在这个功能上是「控制面 + 宿主进程」的关系。

RDS 后端自己不训练: 它生成一个 ``run.sh``, 起一个**独立会话**的进程组, 然后只负责记账。
这样后端重启(8003 后面天天有人动)不会碰到训练进程, 而训练进程也不需要后端活着。

四个必须守住的约定, 每一条都是踩过的:

* **DONE 是给看门狗看的, 不是给训练器看的。** ``train_lingbotvla.py`` 全文没有一处读 DONE;
  真正读它的是 ``scripts/watch_train.sh``, 而它只在「训练进程不在 **且** DONE 存在」时才肯
  退出。所以停止顺序只能是「先 touch DONE, 再杀」—— 反了, 看门狗会在进程消失的瞬间把刚刚
  停掉的竞赛训练再拉起来。
* **退出码只能由 run.sh 记。** 我们不是训练进程的父进程, 拿不到 ``waitpid`` 的退出码, 所以
  run.sh 自己写 ``exit_code``。有它就说明训练走到了终点(``failed``/``succeeded``), 没有它
  说明整条 run.sh 都被杀了 —— 这正是 ``lost`` 与 ``failed`` 的分界。
* **run.sh 直接调 torchrun, 不经过 ``train.sh``。** ``train.sh`` 会 ``| tee log.txt`` 把日志
  撕成两份, 其中一份落在训练仓**根目录**(共享机上的公共暂存文件), 而且它 ``set -x``。我们
  需要一条干净的、可以按字节增量读的 ``train.log``。
* **cwd 必须是训练仓根目录。** 配置里的 ``assets/norm_stats/...``、``./configs/robot_configs``
  都是相对 cwd 的, 而生成的 config.yaml 在 run_dir 里 —— 路径不会跟着配置文件走。
* **「还在跑」要问整个进程组, 不能问组长。** 停止时 SIGTERM 先带走的是那个 bash, 而
  torchrun 和 worker 还在退出中(有的干脆忽略 SIGTERM)。拿组长当判据会出现最难查的一种事故:
  平台说任务已停、并发额度放出来了, 显卡上却还压着几十 GB —— 下一个任务选卡时看到「显存没了」,
  看起来像平台自己把自己堵死。判据是 :func:`group_members`。
"""

from __future__ import annotations

import os
import shlex
import signal
import subprocess
import threading
import time
import zlib
from pathlib import Path

import yaml

from .configs import config_root as default_config_root
from .configs import resolve_config_path
from .gpu import proc_cmdline
from .models import TrainingJob
from .rundir import (
    CONFIG_NAME,
    DONE_NAME,
    LOG_NAME,
    RUN_SCRIPT_NAME,
    exit_code_path,
)
from .store import transition

DEFAULT_REPO = "/data/mashideng/lingbot-vla-v2-main"
# 训练环境与后端环境不同: 后端的 quadruped 里没有 torch 6B 那套, torchrun 只在这个 env 里。
DEFAULT_ENV_BIN = "/data/mashideng/miniconda3/envs/lingbotvla/bin"
DEFAULT_TRAINER = "tasks/vla/train_lingbotvla.py"

# MASTER_PORT 由 job_id 派生而不是写死: 竞赛侧长跑占着 62900, 平台任务再撞上去,
# 两个训练会以一个非常难懂的 NCCL 报错互相打死。
PORT_BASE = 29500
PORT_SPAN = 400

STOP_GRACE_SECONDS = 10.0
STOP_POLL_SECONDS = 0.25


def boot_id() -> str:
    """本次开机的标识。

    用来把「机器重启」和「进程被 OOM」分开 —— 两者在 ``/proc`` 里都表现为「pid 不见了」,
    但重启之后**所有** pid 都失效, 拿老 pid 去查只会查到别人(或者什么都查不到)。没有这个
    判据, 一次重启会把所有在跑的任务判成 lost 并就此锁死。
    """
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def process_alive(pid: int | None, marker: str | None = None) -> bool:
    """pid 还在不在, 可选地用 *marker* 再确认一次它是**我们那个**进程。

    只看 ``/proc/<pid>`` 存在是不够的: pid 会被复用, 尤其机器重启之后, 老 pid 很可能落到
    一个无关进程上 —— 那时「还在跑」是假象, 而顺着这个假象去 ``killpg`` 是事故。
    """
    if not pid or pid <= 1:
        return False
    if not Path(f"/proc/{pid}").exists():
        return False
    if marker is None:
        return True
    return marker in proc_cmdline(pid)


def group_members(pgid: int | None) -> list[int]:
    """进程组 *pgid* 里还活着的成员 pid, **不算僵尸**。

    为什么不直接问 ``/proc/<pgid>``(组长): ``run.sh`` 那个 bash 收到 SIGTERM 会**立刻**走,
    而它拉起来的 torchrun 和 worker 还在退出中 —— 有的还会专门忽略 SIGTERM。拿组长问
    「杀干净了吗」, 答案恰好在最危险的时刻变成「是」, 于是平台宣布任务已停止、放出并发额度,
    而显卡上还压着几十 GB。僵尸要剔掉: 它占着 ``/proc`` 却早已不占任何资源, 数进去会让
    「还在跑」永远成立。
    """
    members: list[int] = []
    if not pgid or pgid <= 1:
        return members
    for entry in Path("/proc").iterdir():
        name = entry.name
        if not name.isdigit():
            continue
        try:
            stat = (entry / "stat").read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue  # 读的这一瞬间它没了
        # comm 里可能有空格和右括号(命令行是自己拼的, 不作数), 所以从**最后一个** ')' 之后切。
        # 之后的字段序是: state, ppid, pgrp, ...
        fields = stat.rpartition(")")[2].split()
        if len(fields) < 3 or fields[0] == "Z":
            continue
        try:
            if int(fields[2]) == pgid:
                members.append(int(name))
        except ValueError:
            continue
    return members


class TrainingLauncher:
    """生成 run.sh、把进程组拉起来、把它停干净。

    **不碰 store**: 记账由 ``service`` / ``reconciler`` 负责, 这样这个类可以被单测单独驱动,
    不用先造一个后端。
    """

    def __init__(
        self,
        *,
        repo: str | Path = DEFAULT_REPO,
        env_bin: str | Path = DEFAULT_ENV_BIN,
        trainer: str = DEFAULT_TRAINER,
        config_root: str | Path | None = None,
        port_base: int = PORT_BASE,
        stop_grace: float = STOP_GRACE_SECONDS,
        command_builder=None,
        popen=None,
        sleep=time.sleep,
        clock=time.monotonic,
    ) -> None:
        self.repo = Path(repo)
        self.env_bin = Path(env_bin)
        self.trainer = trainer
        self.config_root = Path(config_root) if config_root else default_config_root()
        self.port_base = port_base
        self.stop_grace = stop_grace
        # 换掉 torchrun 那一行(测试用假训练器)。返回值必须是**已经 shell 安全**的整行命令。
        self._command_builder = command_builder or self._torchrun_command
        # 只给测试注入, 生产走真 subprocess。
        self._popen = popen or subprocess.Popen
        self._sleep = sleep
        self._clock = clock

    # ── 生成物 ────────────────────────────────────────────────────────

    def master_port(self, job: TrainingJob) -> int:
        return self.port_base + zlib.crc32(job.id.encode("utf-8")) % PORT_SPAN

    def run_script_path(self, job: TrainingJob) -> Path:
        return Path(job.run_dir) / RUN_SCRIPT_NAME

    def build_config(self, job: TrainingJob) -> Path:
        """把白名单里的配置抄一份进 run_dir, 顺带改写三个**只有平台知道**的值。

        抄一份而不是原地改: 原配置是训练仓的资产, 平台没有资格改它; 而 run_dir 里这一份本身
        就是归档证据 —— 事后要回答「这个 checkpoint 是拿哪份配置跑出来的」, 看它就够了。
        """
        source = resolve_config_path(job.spec.config_id, self.config_root)
        document = yaml.safe_load(source.read_text(encoding="utf-8"))
        if not isinstance(document, dict):
            raise ValueError(f"Training config {source} is not a mapping")
        train = document.setdefault("train", {})
        if not isinstance(train, dict):
            raise ValueError(f"Training config {source} has a non-mapping 'train' section")

        # output_dir 由 job_id 派生, **UI 不可传** —— 否则用户能把产物写到别人目录里,
        # 也能靠两个 job 指同一个 output_dir 来互相踩 checkpoint。
        train["output_dir"] = str(job.run_dir)
        # max_steps 是唯一的停止旋钮: 训练器里 num_train_epochs/max_steps 谁小谁生效。
        train["max_steps"] = job.spec.max_steps
        if job.spec.resume_from:
            # 训练器里 load_checkpoint_path 的优先级高于 enable_resume 的自动扫描,
            # 所以续训点写这里就够了, 不用去猜它 output_dir 里到底躺着什么。
            train["load_checkpoint_path"] = job.spec.resume_from

        target = Path(job.run_dir) / CONFIG_NAME
        # safe_dump 会丢掉原文件里的注释 —— 可以接受: 这份是要归档的**生效配置**, 而带注释的
        # 原文件在训练仓里原封不动地躺着, 配置的来源(config_id)也记在 job 上。
        target.write_text(
            yaml.safe_dump(document, allow_unicode=True, sort_keys=False), encoding="utf-8"
        )
        return target

    def write_run_script(self, job: TrainingJob, config_path: Path) -> Path:
        script = self.run_script_path(job)
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text(self._script_text(job, config_path), encoding="utf-8")
        script.chmod(0o755)
        return script

    def _torchrun_command(self, job: TrainingJob, config_path: Path) -> str:
        """``torchrun`` 那一行。``$MASTER_ADDR``/``$MASTER_PORT`` 故意不加引号 ——
        它们要留给 shell 展开, 而它们是上面刚由平台自己写死的字面量, 不是外部输入。"""
        return (
            f"torchrun --nnodes=1 --nproc-per-node={len(job.spec.gpu_indexes)} --node-rank=0 \\\n"
            '  --master-addr="$MASTER_ADDR" --master-port="$MASTER_PORT" \\\n'
            f"  {shlex.quote(self.trainer)} {shlex.quote(str(config_path))}"
        )

    def _script_text(self, job: TrainingJob, config_path: Path) -> str:
        devices = ",".join(str(index) for index in job.spec.gpu_indexes)
        port = self.master_port(job)
        return "\n".join(
            [
                "#!/usr/bin/env bash",
                "# 由 RDS 训练模块生成 —— 这个文件本身就是要归档的证据, 别手改。",
                f"# job={job.id}  run_name={job.spec.run_name}  config={job.spec.config_id}  gpus={devices}",
                "",
                "# 不用 set -e: 要把 rc 拿到手并落盘, 而不是自己先退出。",
                "set -uo pipefail",
                "trap '' HUP",
                "",
                "ulimit -n 65536 || true   # EMFILE: 软限默认只有 1024(见 plans/46)",
                f"export PATH={shlex.quote(str(self.env_bin))}:$PATH",
                "",
                "# train.sh 里那几个 OFFLINE 变量照搬 —— 共享机出口不稳, 离线模式省掉全部等待。",
                "export TOKENIZERS_PARALLELISM=false",
                "export HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1 TRANSFORMERS_OFFLINE=1",
                "export HF_HUB_DISABLE_TELEMETRY=1 DISABLE_TELEMETRY=1",
                # 碎片化显存的老坑: 不开这个, 长跑跑着跑着会 OOM 在一个毫无道理的地方。
                "export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True",
                f"export CUDA_VISIBLE_DEVICES={shlex.quote(devices)}",
                "export MASTER_ADDR=127.0.0.1",
                f"export MASTER_PORT={port}",
                "",
                f"cd {shlex.quote(str(self.repo))}",
                f'echo "=== RDS 训练任务 {job.id} 启动 $(date -Is) ==="',
                "",
                self._command_builder(job, config_path),
                "rc=$?",
                "",
                "# 这两个标记是给两拨不同读者的, 都得留:",
                "#   exit_code -> 平台。只有 run.sh 拿得到它, 它区分「跑完/跑挂」与「整条被杀」。",
                f'echo "$rc" > {shlex.quote(str(exit_code_path(job.run_dir)))}',
                'echo "=== 训练进程退出 rc=$rc $(date -Is) ==="',
                "#   DONE -> watch_train.sh。平台任务正常收工也要留这个标记, 否则看门狗会以为",
                "#   竞赛训练掉了而把它拉起来。",
                f"touch {shlex.quote(str(Path(job.run_dir) / DONE_NAME))}",
                'exit "$rc"',
                "",
            ]
        )

    # ── 起 / 停 ───────────────────────────────────────────────────────

    def _group_is_ours(self, job: TrainingJob, pgid: int) -> bool:
        """*pgid* 里有没有一个进程能认成**我们起的**。

        组长活着时看它自己的 cmdline 就够; 组长已经死了、只剩孤立的 worker 时, 就去看组里
        别的成员 —— 它们的命令行上至少带着 ``run_dir``(训练器的 config 就躺在那里)。
        一个都认不出来时**坚决不动手**: ``killpg`` 不可逆, 宁可留个孤儿也不能打到别人的
        进程组上(pid 复用之后, 那个组可能是别人的数据库)。
        """
        marker = str(self.run_script_path(job))
        run_dir = str(job.run_dir)
        for pid in group_members(pgid):
            cmdline = proc_cmdline(pid)
            if marker in cmdline or run_dir in cmdline:
                return True
        return False

    def is_alive(self, job: TrainingJob) -> bool:
        """这条 job 还在不在跑。**看整个进程组, 不看组长。**

        开机标识是最先过的闸: 重启之后老 pid 会落到别人身上, 光看 /proc 会把别人的进程认成
        自己的训练。过了这关再按组里有没有认出我们的人来判断 —— 组长(bash)死了而 worker 还在
        的窗口是真实存在的(SIGTERM 先杀死的正是 bash), 那时说「不在了」会把这个任务判成 lost
        并放出并发额度, 而它其实还在烧显卡。
        """
        if job.boot_id and job.boot_id != boot_id():
            return False
        return self._group_is_ours(job, job.pgid or job.pid or 0)

    def start(self, job: TrainingJob) -> TrainingJob:
        run_dir = Path(job.run_dir)
        run_dir.mkdir(parents=True, exist_ok=True)
        config_path = self.build_config(job)
        script = self.write_run_script(job, config_path)

        # 追加而不是截断: 同一个 run_dir 被续训第二次时, 第一次的日志是证据, 不能糊掉。
        with (run_dir / LOG_NAME).open("ab") as handle:
            process = self._popen(
                ["bash", str(script)],
                cwd=str(self.repo),
                stdin=subprocess.DEVNULL,
                stdout=handle,
                stderr=handle,
                # 新会话 == setsid(2)。子进程成为会话首进程, 于是 **pid == pgid**,
                # 停止时 killpg 一次带走 torchrun 和它的全部 worker。同时也是「后端重启
                # 打不到它」的原因: 它已经不在后端那个会话/进程组里了。
                start_new_session=True,
            )
        # 收尸。bash 退出后会一直是僵尸, 直到有人 wait 它 —— 而我们把这个 Popen 对象随手丢了
        # 之后, 就再没人会 wait。僵尸不占内存, 但它**占着 /proc/<pid>**, 于是任何按
        # 「/proc/<pid> 在不在」判断进程死活的代码(包括这个模块自己的 is_alive)都会被它骗到。
        # 一个任务一个收尸线程, 而并发上限是 1。
        threading.Thread(target=process.wait, daemon=True).start()
        return transition(
            job,
            "launching",
            pid=process.pid,
            pgid=process.pid,
            boot_id=boot_id(),
            error=None,
        )

    def stop(self, job: TrainingJob) -> TrainingJob:
        run_dir = Path(job.run_dir)
        run_dir.mkdir(parents=True, exist_ok=True)
        # ⚠️ 顺序不能反, 见模块开头。DONE 必须在进程消失**之前**就在盘上。
        (run_dir / DONE_NAME).touch()
        self.terminate(job)
        return transition(job, "stopped")

    def terminate(self, job: TrainingJob, grace: float | None = None) -> bool:
        """SIGTERM 整个进程组, 宽限期内不退就 SIGKILL。返回「确认整棵进程树都退出了」。

        判据是**进程组空没空**, 不是「组长还在不在」—— 组长是最先死的那个, 拿它当判据等于
        在 worker 还活着的时候宣布停完了(见 :func:`group_members`)。

        宽限期不是礼貌, 是留给 torchrun 收尸的: worker 被孤立之后会各自抱着几十 GB 显存
        不放, 下一次选卡就会因为「显存没释放」而选不到卡, 看起来像平台自己把自己堵死了。
        """
        pgid = job.pgid or job.pid
        if not pgid or pgid <= 1:
            return False
        if not group_members(pgid):
            return True  # 组已经空了, 本来就没得杀
        if not self._group_is_ours(job, pgid):
            return False  # 认不出自己人, 不赌
        if not self._signal_group(job, signal.SIGTERM):
            return False
        deadline = self._clock() + (self.stop_grace if grace is None else grace)
        while self._clock() < deadline:
            if not group_members(pgid):
                return True
            self._sleep(STOP_POLL_SECONDS)
        self._signal_group(job, signal.SIGKILL)
        self._sleep(STOP_POLL_SECONDS)
        return not group_members(pgid)

    def _signal_group(self, job: TrainingJob, sig: int) -> bool:
        pgid = job.pgid or job.pid
        # pgid<=1 会打到 init 或者我们自己所在的组, 那是不可逆的。
        if not pgid or pgid <= 1:
            return False
        # 身份由 terminate 开头验过(组长可能已经不在了, 那里是整组一起认的), 这里只管发信号。
        try:
            os.killpg(pgid, sig)
        except ProcessLookupError:
            return True  # 已经没了, 目的达成
        except OSError:
            return False
        return True
