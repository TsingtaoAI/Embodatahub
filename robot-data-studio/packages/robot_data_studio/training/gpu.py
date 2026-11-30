"""GPU 现状盘点与选卡。

这台机器是共享的: isaacsim 常驻占着 GPU0, 竞赛侧的训练长跑占着 GPU1/2, 还有看门狗在
上面转。平台自己起一个训练任务时, **必须不去碰别人的卡** —— 抢了显存不只是训练慢,
而是会把别人跑了几天的任务 OOM 掉。

所以这里的判断是「宁可说没有可用卡, 也不要选一张有疑问的卡」。宁可让用户看到
「没有可用 GPU」并自己去停掉什么, 也不要自作聪明。

解析与判断全是纯函数(:func:`parse_gpus` / :func:`parse_apps` / :func:`evaluate` /
:func:`select_eligible`), 只有 :func:`inventory` 会真的跑 nvidia-smi —— 测试直接喂
fixture 文本, 无卡机器上也能全绿。
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from .models import GpuInfo


GPU_QUERY_FIELDS = (
    "index",
    "uuid",
    "name",
    "memory.total",
    "memory.used",
    "memory.free",
    "utilization.gpu",
)
APPS_QUERY_FIELDS = ("gpu_uuid", "pid", "process_name", "used_memory")

# 卡上有这些进程就绝不碰。
#
# ⚠️ 必须拿 **/proc/<pid>/cmdline** 来匹配, 不能只看 nvidia-smi 的 process_name ——
# 实测这台机器上后者只会是 `/data/isaac-env/bin/python3` 或裸的 `python`, 四个模式一个都
# 匹配不上, 拒绝列表等于形同虚设。cmdline 才带得出 `isaacsim` / `veyforge_app.py` /
# `train_lingbotvla.py` / `run_web_sim.py` 这些真正能认人的字眼。
#
# 没把 GoAI 的 `app.py`(pid 12977)列进来: `app.py` 作为子串太泛, 会误伤同名脚本 ——
# 而它所在的 GPU3 本来就被下面的显存门槛挡着, 不加也选不到。
DENY_PROCESS_PATTERNS = ("isaacsim", "veyforge", "run_web_sim", "train_lingbotvla")

# 5090 单卡 32.6 GB。留 24 GB 是因为 fp32 的 6B 权重就要 ~26 GB, 而训练按 bf16 也要
# 每卡 22.6 GB —— 低于这个数的卡就算「有进程漏掉没认出来」也不该选。
MIN_FREE_MB = 24000

# 拒绝列表要**同时**满足两个条件才生效: 认出是竞争进程, 且它在这张卡上占得够多。
#
# 只按进程判会误伤到没法用: 实测 isaacsim(pid 846959) 在**四张卡上都**挂着一小块显存
# (1625~3174 MiB), 于是四张卡永远都是「卡上有 isaacsim」—— 10/16 训练停了也照样选不出卡,
# P2 的冒烟根本起不来。
#
# 反过来, 只看显存也不够: 竞争进程占 4~8.6 GB 时, 剩余显存仍在门槛之上(>24 GB),
# 显存规则会放行, 而那恰恰是「有人在用这张卡」的区间。两个条件叠起来才对准这个区间。
SIGNIFICANT_HOLD_MB = 4096

NVIDIA_SMI_TIMEOUT = 15


class GpuUnavailableError(RuntimeError):
    """nvidia-smi 跑不起来(没装/超时/挂了)。API 变 502 —— 是环境问题, 不是请求问题。"""


def _to_int(value: str) -> int | None:
    """nvidia-smi 在权限不足/字段不支持时会吐 ``[N/A]`` / ``[Not Supported]``。"""
    text = value.strip().strip("[]")
    if not text or text.lower() in {"n/a", "not supported", "unknown"}:
        return None
    try:
        return int(float(text))
    except ValueError:
        return None


def _rows(text: str) -> list[list[str]]:
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if line:
            rows.append([cell.strip() for cell in line.split(",")])
    return rows


def parse_gpus(text: str) -> list[dict[str, object]]:
    gpus: list[dict[str, object]] = []
    for cells in _rows(text):
        if len(cells) < len(GPU_QUERY_FIELDS):
            continue
        index = _to_int(cells[0])
        if index is None:
            continue
        gpus.append(
            {
                "index": index,
                "uuid": cells[1],
                "name": cells[2],
                "memory_total_mb": _to_int(cells[3]),
                "memory_used_mb": _to_int(cells[4]),
                "memory_free_mb": _to_int(cells[5]),
                "utilization": _to_int(cells[6]),
            }
        )
    return gpus


def parse_apps(text: str) -> list[dict[str, object]]:
    apps: list[dict[str, object]] = []
    for cells in _rows(text):
        if len(cells) < len(APPS_QUERY_FIELDS):
            continue
        name = cells[2].strip("\"'")
        if not name or name.lower().startswith("[") and "permission" in name.lower():
            name = "?"
        apps.append(
            {
                "gpu_uuid": cells[0],
                "pid": _to_int(cells[1]),
                "process_name": name,
                "used_memory_mb": _to_int(cells[3]),
            }
        )
    return apps


def proc_cmdline(pid: int | None) -> str:
    """读 ``/proc/<pid>/cmdline``(NUL 分隔)拼成一行。读不到就返回空串。"""
    if not pid:
        return ""
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return ""
    return raw.replace(b"\x00", b" ").decode("utf-8", errors="replace").strip()


def enrich(apps: list[dict[str, object]], read_cmdline=None) -> list[dict[str, object]]:
    """给每条进程记录补上 ``cmdline`` —— 认人靠它, 不靠 process_name。"""
    read = read_cmdline or proc_cmdline
    return [{**app, "cmdline": read(app.get("pid"))} for app in apps]


def denied_holders(
    card_apps: list[dict[str, object]], significant_hold_mb: int = SIGNIFICANT_HOLD_MB
) -> list[str]:
    """这张卡上「占得够多、且认得出是竞争进程」的那些进程, 返回 ``模式(占用 MiB)``。"""
    found: list[str] = []
    for app in card_apps:
        held = int(app.get("used_memory_mb") or 0)  # type: ignore[arg-type]
        if held < significant_hold_mb:
            continue
        # process_name 只当补充证据: 实测它常常只是裸的 `python`, 认人靠 cmdline。
        text = f"{app.get('process_name') or ''} {app.get('cmdline') or ''}".lower()
        for pattern in DENY_PROCESS_PATTERNS:
            if pattern in text:
                found.append(f"{pattern}({held} MiB)")
                break
    return found


def evaluate(
    gpus: list[dict[str, object]],
    apps: list[dict[str, object]],
    reserved: dict[int, str] | None = None,
    min_free_mb: int = MIN_FREE_MB,
    significant_hold_mb: int = SIGNIFICANT_HOLD_MB,
) -> list[GpuInfo]:
    """把原始读数变成带判断的 :class:`GpuInfo` 列表。

    不合格的卡照返回, 只是 ``eligible=False`` 并把原因写进 ``reason`` —— 界面上要能
    回答「为什么 GPU1 不能选」, 而不是让它凭空消失。
    """
    reserved = reserved or {}
    by_uuid: dict[str, list[dict[str, object]]] = {}
    for app in apps:
        by_uuid.setdefault(str(app["gpu_uuid"]), []).append(app)

    infos: list[GpuInfo] = []
    for gpu in gpus:
        index = int(gpu["index"])  # type: ignore[arg-type]
        card_apps = by_uuid.get(str(gpu["uuid"]), [])
        names = sorted({str(app["process_name"]) for app in card_apps})
        free = gpu["memory_free_mb"]
        free_mb = int(free) if free is not None else 0
        holder = reserved.get(index)

        blockers: list[str] = []
        if holder:
            blockers.append(f"已被平台训练任务 {holder} 占用")
        if free is None or free_mb < min_free_mb:
            blockers.append(f"空闲显存 {free_mb} MiB 低于门槛 {min_free_mb} MiB")
        for denied in denied_holders(card_apps, significant_hold_mb):
            blockers.append(f"卡上有 {denied}")

        infos.append(
            GpuInfo(
                index=index,
                uuid=str(gpu["uuid"]),
                name=str(gpu["name"]),
                memory_total_mb=int(gpu["memory_total_mb"] or 0),  # type: ignore[arg-type]
                memory_used_mb=int(gpu["memory_used_mb"] or 0),  # type: ignore[arg-type]
                memory_free_mb=free_mb,
                utilization=int(gpu["utilization"]) if gpu["utilization"] is not None else None,  # type: ignore[arg-type]
                processes=names,
                reserved_by=holder,
                eligible=not blockers,
                reason="；".join(blockers) if blockers else None,
            )
        )
    return infos


def select(gpus: list[GpuInfo], count: int) -> list[int]:
    """挑前 *count* 张合格卡的 index。不够就抛 :class:`ValueError` —— 由 API 变 409。"""
    if count < 1:
        raise ValueError("gpu_count must be at least 1")
    picks = [gpu.index for gpu in gpus if gpu.eligible][:count]
    if len(picks) < count:
        available = ", ".join(str(gpu.index) for gpu in gpus if gpu.eligible) or "无"
        raise ValueError(f"需要 {count} 张可用 GPU, 实际只有 {available}")
    return picks


def _default_runner(args: list[str]) -> str:
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=NVIDIA_SMI_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as error:
        raise GpuUnavailableError(f"{args[0]} 跑不起来: {error}") from error
    if result.returncode != 0:
        raise GpuUnavailableError(
            f"{args[0]} exited {result.returncode}: {result.stderr.strip() or 'no stderr'}"
        )
    return result.stdout


def inventory(
    reserved: dict[int, str] | None = None,
    runner=None,
    min_free_mb: int = MIN_FREE_MB,
    read_cmdline=None,
) -> list[GpuInfo]:
    """真的去问一次 nvidia-smi。*runner* / *read_cmdline* 只为测试注入。"""
    run = runner or _default_runner
    gpus = parse_gpus(
        run(
            [
                "nvidia-smi",
                "--query-gpu=" + ",".join(GPU_QUERY_FIELDS),
                "--format=csv,noheader,nounits",
            ]
        )
    )
    try:
        apps = enrich(
            parse_apps(
                run(
                    [
                        "nvidia-smi",
                        "--query-compute-apps=" + ",".join(APPS_QUERY_FIELDS),
                        "--format=csv,noheader,nounits",
                    ]
                )
            ),
            read_cmdline,
        )
    except Exception:
        # 进程表拿不到不算致命: 显存读数仍然能挡住大多数误选, 而且是保守方向。
        apps = []
    return evaluate(gpus, apps, reserved=reserved, min_free_mb=min_free_mb)
