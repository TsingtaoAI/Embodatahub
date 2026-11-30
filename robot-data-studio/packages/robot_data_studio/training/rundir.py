"""从 run_dir 里读出真相。

训练任务的**唯一硬证据是 run_dir**, ``jobs.json`` 只是索引/UI 缓存。后端会被重启、进程会被
OOM、机器会断电, 而 run_dir 里那几个文件(``exit_code`` / ``DONE`` / ``train.log`` /
``checkpoints/``)是宿主留下的、不会因为谁重启而改口的记录。所以「对账」这件事的写法就是:
一切结论都从这几个文件推出来, 推不出来才谈状态。

文件名常量集中在这里, 生成侧(``launcher.py``)与读取侧(``reconciler.py`` / ``service.py``)
共用一份 —— 两边各写一遍字符串是这类模块最容易长出来的静默 bug。
"""

from __future__ import annotations

import re
from pathlib import Path

from .models import CheckpointInfo

RUN_SCRIPT_NAME = "run.sh"
CONFIG_NAME = "config.yaml"
LOG_NAME = "train.log"
DONE_NAME = "DONE"
EXIT_CODE_NAME = "exit_code"
CHECKPOINT_DIR_NAME = "checkpoints"

# 训练器的进度行(``tasks/vla/train_lingbotvla.py`` 的 logger.info_rank0):
#
#   Step 12/8623, Epoch 1, Loss 0.8123, VLA_Loss 0.7, ...
#
# ⚠️ 分母是**每个 epoch 的步数**, 不是总进度 —— 长跑时它是 8623, 界面上千万别拿它当百分比,
#    否则 20 步的冒烟会显示成 0%, 而 200000 步的长跑永远停在 0.2%。
STEP_LOSS_RE = re.compile(r"Step\s+(\d+)/\d+,\s*Epoch\s+\d+,\s*Loss\s+(-?[0-9.]+)")


def log_path(run_dir: Path | str) -> Path:
    return Path(run_dir) / LOG_NAME


def done_marker(run_dir: Path | str) -> Path:
    return Path(run_dir) / DONE_NAME


def exit_code_path(run_dir: Path | str) -> Path:
    return Path(run_dir) / EXIT_CODE_NAME


def read_exit_code(run_dir: Path | str) -> int | None:
    """run.sh 自己写的退出码。

    **它是 ``failed`` 与 ``lost`` 的分界**: 有它就说明训练进程正常走到了终点(不管 rc 是 0
    还是 137), 那是 ``succeeded``/``failed``; 没有它说明整条 run.sh 都被杀了 —— 机器重启、
    被 OOM killer 连坐、被人 pkill, 那才是 ``lost``。分不开这两者的话, 一次重启会让所有
    在跑的任务都变成「失败」, 用户会去查一个根本不存在的训练 bug。
    """
    path = exit_code_path(run_dir)
    if not path.is_file():
        return None
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def read_new_log(
    run_dir: Path | str, offset: int = 0, limit: int = 64 * 1024
) -> tuple[str, int]:
    """从 *offset* 字节处读一段日志, 返回 ``(文本, 新偏移)``。

    按**字节**定位而不是字符: 偏移要落进 jobs.json 跨进程复用, 用字符索引在多字节内容上
    会越读越偏。``offset`` 落在文件之外(日志被轮转、目录被重建)时从头来。
    """
    path = log_path(run_dir)
    if not path.is_file():
        return "", 0
    size = path.stat().st_size
    if offset < 0 or offset > size:
        offset = 0
    with path.open("rb") as handle:
        handle.seek(offset)
        chunk = handle.read(max(limit, 1))
    return chunk.decode("utf-8", errors="replace"), offset + len(chunk)


def read_complete_lines(
    run_dir: Path | str, offset: int = 0, limit: int = 256 * 1024
) -> tuple[str, int]:
    """只读到**最后一个换行**为止, 返回 ``(完整行文本, 新偏移)``。

    对账要边读边解析 ``Step N/M``, 半行会让正则匹配不上而漏掉一步。把偏移停在最后一个换行
    处、半行留到下次读, 既不漏也不重 —— 代价是日志末尾那半行要等下一次对账才被看见, 而这对
    一个每步都要跑 ~19 秒的训练来说完全无所谓。
    """
    path = log_path(run_dir)
    if not path.is_file():
        return "", 0
    size = path.stat().st_size
    if offset < 0 or offset > size:
        offset = 0
    with path.open("rb") as handle:
        handle.seek(offset)
        chunk = handle.read(max(limit, 1))
    if not chunk:
        return "", offset
    cut = chunk.rfind(b"\n")
    if cut < 0:
        # 整块里连一个换行都没有: 要么只有半行, 要么这一步的输出长得离谱。
        # 无论哪种, 都不能把偏移停住不动 —— 那会让每次对账都从头重读同一块。
        return "", offset + len(chunk)
    return chunk[: cut + 1].decode("utf-8", errors="replace"), offset + cut + 1


def parse_progress(text: str) -> tuple[int | None, float | None]:
    """从日志文本里取**最后一条**进度行的 ``(step, loss)``。

    取最后一条而不是全部: 对账每 15 秒跑一次, 一次可能吞掉好几步, 只有最新的那步是「现在」。
    """
    step: int | None = None
    loss: float | None = None
    for match in STEP_LOSS_RE.finditer(text):
        step = int(match.group(1))
        loss = float(match.group(2))
    return step, loss


def checkpoints_from_run_dir(run_dir: Path | str) -> list[CheckpointInfo]:
    """扫 ``checkpoints/global_step_*/``, 按步数升序返回。

    ⚠️ 步数一律按**目录名里的数字**排, 绝不 ``sort -t_ -k3``: 绝对路径上 ``-`` 分隔的第 3 个
    字段是常量, 历史已经因此把「最新」的 checkpoint 当成「最旧」删掉过, 12000/15000/18000
    三个就是这么没的(见 plans/47 §10)。训练器自己的 resume 逻辑也是按数字排序的
    (``train_lingbotvla.py`` 里 ``tmp.sort(key=lambda x: x[0])``), 两边得一致。

    ``hf_ckpt/`` 是评测唯一认的形态, 所以单独标出来 —— 一个只有 ``model/`` 的目录说明保存
    中途被打断了, 拿它去评测只会得到一个看不懂的报错。
    """
    root = Path(run_dir) / CHECKPOINT_DIR_NAME
    if not root.is_dir():
        return []
    found: list[CheckpointInfo] = []
    for path in root.glob("global_step_*"):
        if not path.is_dir():
            continue
        try:
            step = int(path.name.rsplit("_", 1)[-1])
        except ValueError:
            continue
        found.append(
            CheckpointInfo(step=step, path=str(path), has_hf_ckpt=(path / "hf_ckpt").is_dir())
        )
    return sorted(found, key=lambda item: item.step)
