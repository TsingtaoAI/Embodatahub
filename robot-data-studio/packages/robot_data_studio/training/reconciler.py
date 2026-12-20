"""状态对账 —— 当 ``jobs.json`` 说的和宿主上真正发生的不一致时, **以宿主为准**。

这不是「定时刷新」, 这里是状态的来源之一。训练进程活在另一个会话里, 它可以: 后端重启了
还在跑、被 OOM 杀了没人知道、机器重启后整个消失、用户 SSH 上去顺手 pkill 了 —— 这些事没有
一件会通知 RDS。所以只能反过来, 每隔十几秒去 ``/proc`` 和 run_dir 里各问一遍。

判状态只认三样东西, 顺序不能换:

1. **``exit_code`` 与 DONE 同时存在** → run.sh 已经走到了终点。此时组长可能还在退出中,
   但 rc 和 DONE 都是它自己写的, 不必再等 ``/proc`` 清空。
2. **进程还在** → 还在跑。顺手把日志增量读掉, 推进 step/loss, 扫一遍 checkpoint。
3. **进程不在, 但有 ``exit_code``** → run.sh 走到了终点。rc=0 是 succeeded, 否则 failed。
4. **进程不在, 也没有 ``exit_code``** → 整条 run.sh 都被杀了。若盘上有 DONE(停止是我们做
   的)就是 stopped, 否则是 lost(机器重启 / OOM / 被人 pkill)。

先看终点标记再看进程: 一个刚被停掉的进程可能只留下 DONE 而没有 exit_code, 那种情况仍按
「进程是否还在」判断, 不会把还在退出的 worker 误报成 stopped。
"""

from __future__ import annotations

from .launcher import TrainingLauncher, boot_id
from .models import TrainingJob
from .rundir import (
    checkpoints_from_run_dir,
    done_marker,
    parse_progress,
    read_complete_lines,
    read_exit_code,
)
from .store import touch, transition

# 15 秒一次。训练一步要 ~19 秒, 这个频率足够让界面看起来是「活的」, 又不至于每 tick 都为
# 6 个 checkpoint 目录做一次无谓的 stat 风暴。
RECONCILE_INTERVAL_SECONDS = 15.0


class TrainingReconciler:
    def __init__(
        self,
        service,
        launcher: TrainingLauncher,
        *,
        interval: float = RECONCILE_INTERVAL_SECONDS,
    ) -> None:
        self.service = service
        self.launcher = launcher
        self.interval = interval

    def reconcile(self) -> list[TrainingJob]:
        """对一遍全部任务, 返回**状态真的变了**的那些(给日志用)。

        没变状态的任务也已经回写过了 —— step/loss/checkpoint 都可能是新信息。
        """
        changed: list[TrainingJob] = []
        for job in self.service.store.load():
            try:
                after = self.reconcile_job(job)
            except Exception:
                # 一条 job 的 run_dir 有问题(被手工删了、状态机里躺着个说不清的状态)不该让整个
                # 对账停摆 —— 后面还有别的任务等着。下一个 tick 会再试一次。
                continue
            self.service.store.upsert(after)
            if after.state != job.state:
                changed.append(after)
        return changed

    def reconcile_job(self, job: TrainingJob) -> TrainingJob:
        if job.is_terminal:
            # 终态不再改状态, 但 checkpoint 列表还要刷: 被 stop 的任务收尾时仍在往盘上落
            # ckpt, 用户要拿到最后那个的路径。
            return self._refresh_checkpoints(job)

        if job.pid is None:
            # 从没被拉起过(launcher 缺失, 或者启动前就中断了) —— 没有进程可对, 保持 pending。
            return job

        exit_code = read_exit_code(job.run_dir)
        finished = done_marker(job.run_dir).exists()
        alive = self.launcher.is_alive(job)
        if exit_code is not None and (finished or not alive):
            # run.sh 写完 rc 才 touch DONE; 两个标记同时出现就是确定的终点。
            # 这时 bash 可能还在退出中, 再等 /proc 清空只会把已完成的训练误报成 running。
            state = "succeeded" if exit_code == 0 else "failed"
            job = transition(job, state, exit_code=exit_code, **self._log_fields(job))
            if state == "failed" and not job.error:
                job = touch(job, error=f"训练进程非零退出 (rc={exit_code})")
            return self._refresh_checkpoints(job)

        if alive:
            return self._reconcile_running(job)

        if finished:
            # DONE 且没有 exit_code: 停止是我们做的 —— run.sh 跟着进程组一起被 SIGTERM,
            # 没来得及记 rc。所以这是干净的中断, 不是丢失。
            return self._refresh_checkpoints(
                transition(job, "stopped", **self._log_fields(job))
            )

        # 进程没了、没有退出码、也没有 DONE: 没人说得出它是怎么没的。只能如实记 lost, 并把
        # 开机标识是否变过写进 error —— 是机器重启还是被 OOM, 用户一眼就能判断。
        rebooted = bool(job.boot_id) and job.boot_id != boot_id()
        return self._refresh_checkpoints(
            transition(
                job,
                "lost",
                error=(
                    f"机器重启后进程消失(上次开机标识 {job.boot_id})"
                    if rebooted
                    else "训练进程消失, 且没有留下退出码 —— 可能是 OOM 或被人杀掉"
                ),
                **self._log_fields(job),
            )
        )

    def resolve(self, job: TrainingJob) -> TrainingJob:
        """立刻判一条并落盘。给「后端刚起来」用: 不能等第一个 tick, 否则用户刷新页面时看到
        的还是重启前那份过期的 jobs.json。"""
        return self.service.store.upsert(self.reconcile_job(job))

    # ── 内部 ──────────────────────────────────────────────────────────

    def _log_fields(self, job: TrainingJob) -> dict[str, object]:
        """把还没读的那截日志读掉, 返回 ``log_offset`` + 抽到的 ``last_step`` / ``last_loss``。

        进程**已经不在**时也要读一次。一个短任务完全可能整条命都活在两次对账之间 ——
        P2 那个 20 步冒烟就是这样: 一次 tick 都没赶上, 于是它跑完了却一步都没记下来,
        界面上是「succeeded, 但不知道跑到哪」。所以终态那几条分支也要收一次尾。
        """
        text, offset = read_complete_lines(job.run_dir, offset=job.log_offset)
        step, loss = parse_progress(text)

        fields: dict[str, object] = {"log_offset": offset}
        if step is not None:
            fields["last_step"] = step
        if loss is not None:
            fields["last_loss"] = loss
        return fields

    def _reconcile_running(self, job: TrainingJob) -> TrainingJob:
        fields = self._log_fields(job)
        # launching→running 是「启动确认」: 进程真的活着且被 cmdline 认出来了, 才敢说在跑。
        job = (
            transition(job, "running", **fields)
            if job.state == "launching"
            else touch(job, **fields)
        )
        return self._refresh_checkpoints(job)

    def _refresh_checkpoints(self, job: TrainingJob) -> TrainingJob:
        found = checkpoints_from_run_dir(job.run_dir)
        # 空列表不该把已知的 ckpt 擦掉: 目录可能只是一时读不到(磁盘在忙)。
        if not found or [item.model_dump() for item in found] == [
            item.model_dump() for item in job.checkpoints
        ]:
            return job
        return touch(job, checkpoints=found)
