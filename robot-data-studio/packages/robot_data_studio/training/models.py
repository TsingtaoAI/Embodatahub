"""训练模块的数据形态。

与质检/归档的区别在于**时间尺度**: 一次训练是几小时到几十小时, 而 RDS 后端会被重启、
机器会重启、进程会被 OOM 杀掉。所以这里的模型要能回答「现在到底在不在跑」——
:id:`TrainingJob` 里的 ``pid``/``pgid``/``boot_id``/``run_dir`` 全是为此存在的。

**状态机的终态不再接受任何跃迁**。一个跑完/失败/被杀的任务要重来, 就新建一个 job,
而不是把同一个 job 反复改状态 —— 那会让「这一版模型是哪次跑的」再也说不清。
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from robot_data_studio.quality.models import utc_now


TrainingState = Literal[
    "pending",     # 已登记, 还没拉起
    "launching",   # run.sh 已生成并 setsid 起进程, 尚未确认存活
    "running",     # 进程在, 且没看到 DONE
    "succeeded",   # DONE 存在且进程已退出 0 —— 正常收工
    "failed",      # 进程非零退出, 或启动阶段就报错
    "stopped",     # 用户点了停止: 先落 DONE 再杀, 所以是干净的中断
    "lost",        # 进程没了、DONE 也没有: OOM / 机器重启 / 被外人杀掉
]

TERMINAL_STATES: frozenset[str] = frozenset({"succeeded", "failed", "stopped", "lost"})

# 「这个 job 还在动」——用于判重与 UI 上该不该画进度条。
ACTIVE_STATES: frozenset[str] = frozenset({"pending", "launching", "running"})

# 允许的跃迁。pending→stopped 是「排队中被取消」; launching→running 是启动确认。
# launching 也直接放行 succeeded —— 冒烟任务(20 步)可能在第一次对账之前就写完了 DONE,
# 状态机不能因为「没人看见它 running 过」而拒绝记录现实。
_ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "pending": frozenset({"launching", "failed", "stopped"}),
    "launching": frozenset({"running", "succeeded", "failed", "stopped", "lost"}),
    "running": frozenset({"succeeded", "failed", "stopped", "lost"}),
    "succeeded": frozenset(),
    "failed": frozenset(),
    "stopped": frozenset(),
    "lost": frozenset(),
}


class TrainingTransitionError(ValueError):
    """非法状态跃迁。由 service/api 层变成 409 —— 并发的手点两下不该改坏状态。"""


class TrainingConflictError(RuntimeError):
    """资源冲突: 已有任务在跑、没有可用 GPU、想删一个还在跑的任务。API 变 409。"""


class ConfigInfo(BaseModel):
    """训练配置白名单里的一项。config_id 就是文件名去后缀, 也是 API 唯一认的标识。"""

    config_id: str
    path: str


class GpuInfo(BaseModel):
    """一张卡的现状 + 本模块的判断。``eligible`` 与 ``reason`` 一起看:
    不合格的卡也要返回, 否则用户会以为卡不见了。"""

    index: int
    uuid: str
    name: str
    memory_total_mb: int
    memory_used_mb: int
    memory_free_mb: int
    utilization: int | None = None
    processes: list[str] = Field(default_factory=list)
    reserved_by: str | None = None
    eligible: bool = False
    reason: str | None = None


class TrainingSpec(BaseModel):
    config_id: str
    run_name: str
    gpu_indexes: list[int]
    max_steps: int
    resume_from: str | None = None
    # 不可变输入清单的绑定证据。旧任务没有这些字段, 默认值保证历史 job 仍能反序列化。
    manifest_ref: str | None = None
    manifest_sha256: str | None = None


class CheckpointInfo(BaseModel):
    """扫 ``checkpoints/global_step_*/`` 得来。``hf_ckpt`` 是评测唯一认的形态。"""

    step: int
    path: str
    has_hf_ckpt: bool = False
    created_at: datetime | None = None


class TrainingJob(BaseModel):
    id: str
    spec: TrainingSpec
    project_ids: list[str] = Field(default_factory=list)
    state: TrainingState = "pending"
    run_dir: str
    pid: int | None = None
    pgid: int | None = None
    boot_id: str | None = None
    exit_code: int | None = None
    log_offset: int = 0
    last_step: int | None = None
    last_loss: float | None = None
    checkpoints: list[CheckpointInfo] = Field(default_factory=list)
    error: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    @property
    def is_active(self) -> bool:
        return self.state in ACTIVE_STATES

    @property
    def is_terminal(self) -> bool:
        return self.state in TERMINAL_STATES

    def can_transition_to(self, state: str) -> bool:
        return state in _ALLOWED_TRANSITIONS[self.state]


class CreateTrainingJobRequest(BaseModel):
    config_id: str
    run_name: str
    gpu_count: int = Field(default=1, ge=1)
    max_steps: int = Field(gt=0)
    project_ids: list[str] = Field(default_factory=list)
    resume_from: str | None = None
