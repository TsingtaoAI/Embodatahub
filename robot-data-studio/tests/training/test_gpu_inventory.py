"""GPU 盘点的纯函数测试 —— 不需要真卡, 也不需要 nvidia-smi。"""

import os

import pytest

from robot_data_studio.training.gpu import (
    MIN_FREE_MB,
    enrich,
    evaluate,
    inventory,
    parse_apps,
    parse_gpus,
    proc_cmdline,
    select,
)


def by_index(infos):
    return {info.index: info for info in infos}


# 取自 5090 的真实形态: GPU0 被 isaacsim+veyforge 占着(空闲 22.4 GB),
# GPU1/2 在跑竞赛训练, GPU3 空着但只剩 22 GB。
GPU_CSV = """\
0, GPU-aaaa, NVIDIA GeForce RTX 5090, 32607, 9600, 23007, 3
1, GPU-bbbb, NVIDIA GeForce RTX 5090, 32607, 23144, 9463, 87
2, GPU-cccc, NVIDIA GeForce RTX 5090, 32607, 23144, 9463, 88
3, GPU-dddd, NVIDIA GeForce RTX 5090, 32607, 10200, 22407, 0
"""

APPS_CSV = """\
GPU-aaaa, 846959, isaacsim, 3072
GPU-aaaa, 1238619, veyforge, 6400
GPU-bbbb, 1241215, train_lingbotvla.py, 22600
GPU-cccc, 1241216, train_lingbotvla.py, 22600
"""


def test_parse_gpus_reads_all_fields() -> None:
    gpus = parse_gpus(GPU_CSV)

    assert [gpu["index"] for gpu in gpus] == [0, 1, 2, 3]
    assert gpus[0]["uuid"] == "GPU-aaaa"
    assert gpus[0]["name"] == "NVIDIA GeForce RTX 5090"
    assert gpus[0]["memory_total_mb"] == 32607
    assert gpus[0]["memory_free_mb"] == 23007
    assert gpus[0]["utilization"] == 3


def test_parse_gpus_tolerates_unsupported_fields() -> None:
    text = "0, GPU-aaaa, RTX 5090, 32607, 100, 32507, [N/A]\n"

    gpus = parse_gpus(text)

    assert gpus[0]["utilization"] is None


def test_parse_gpus_skips_short_or_dirty_lines() -> None:
    text = "0, GPU-aaaa, RTX 5090, 32607, 100\n\n1, GPU-bbbb, RTX 5090, 32607, 100, 32507, 0\n"

    gpus = parse_gpus(text)

    assert [gpu["index"] for gpu in gpus] == [1]


def test_parse_apps_reads_process_rows() -> None:
    apps = parse_apps(APPS_CSV)

    assert apps[0]["gpu_uuid"] == "GPU-aaaa"
    assert apps[0]["pid"] == 846959
    assert apps[0]["process_name"] == "isaacsim"
    assert apps[0]["used_memory_mb"] == 3072


def test_evaluate_returns_every_card_even_when_unusable() -> None:
    """不合格的卡也要出现在列表里, 否则界面没法回答「GPU1 去哪了」。"""

    infos = evaluate(parse_gpus(GPU_CSV), parse_apps(APPS_CSV))

    assert [info.index for info in infos] == [0, 1, 2, 3]


def test_evaluate_flags_card_held_by_a_denied_process() -> None:
    infos = evaluate(parse_gpus(GPU_CSV), parse_apps(APPS_CSV))
    by_index = {info.index: info for info in infos}

    assert by_index[0].eligible is False
    assert "veyforge(6400 MiB)" in by_index[0].reason
    assert by_index[0].processes == ["isaacsim", "veyforge"]


def test_evaluate_flags_low_free_memory() -> None:
    infos = evaluate(parse_gpus(GPU_CSV), parse_apps(APPS_CSV))
    by_index = {info.index: info for info in infos}

    # GPU3 没进程, 但只剩 22407 MiB < 24000 —— 不该被选。
    assert by_index[3].processes == []
    assert by_index[3].eligible is False
    assert str(MIN_FREE_MB) in by_index[3].reason


def test_evaluate_respects_reservations() -> None:
    text = "7, GPU-zzzz, RTX 5090, 32607, 0, 32607, 0\n"

    infos = evaluate(parse_gpus(text), [], reserved={7: "job-abc123"})

    assert infos[0].eligible is False
    assert infos[0].reserved_by == "job-abc123"
    assert "job-abc123" in infos[0].reason


def test_evaluate_marks_a_clean_card_eligible() -> None:
    text = "7, GPU-zzzz, RTX 5090, 32607, 100, 32507, 0\n"

    infos = evaluate(parse_gpus(text), [])

    assert infos[0].eligible is True
    assert infos[0].reason is None


def test_select_skips_ineligible_cards() -> None:
    text = (
        "0, GPU-aaaa, RTX 5090, 32607, 9600, 23007, 3\n"
        "1, GPU-bbbb, RTX 5090, 32607, 0, 32607, 0\n"
        "2, GPU-cccc, RTX 5090, 32607, 0, 32607, 0\n"
    )
    infos = evaluate(parse_gpus(text), [])

    assert select(infos, 2) == [1, 2]


def test_select_raises_when_not_enough_cards() -> None:
    # 现状: 四张卡一张都不能用 —— 这正是 P2 要等 10/16 停机的原因。
    infos = evaluate(parse_gpus(GPU_CSV), parse_apps(APPS_CSV))

    with pytest.raises(ValueError, match="需要 2 张可用 GPU"):
        select(infos, 2)


def test_select_rejects_non_positive_count() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        select([], 0)


def test_inventory_uses_the_injected_runner() -> None:
    calls: list[list[str]] = []

    def fake_runner(args: list[str]) -> str:
        calls.append(args)
        return APPS_CSV if "compute-apps" in args[1] else GPU_CSV

    infos = inventory(runner=fake_runner)

    assert len(calls) == 2
    assert [info.index for info in infos] == [0, 1, 2, 3]
    assert all(info.eligible is False for info in infos)


def test_inventory_survives_a_broken_process_query() -> None:
    """进程表拿不到时降级成「按显存判断」, 而不是整个 /gpus 500。"""

    def fake_runner(args: list[str]) -> str:
        if "compute-apps" in args[1]:
            raise RuntimeError("nvidia-smi exited 6")
        return GPU_CSV

    infos = inventory(runner=fake_runner)

    assert by_index(infos)[1].processes == []


# ── 认人靠 cmdline, 不靠 process_name ────────────────────────────────
#
# 下面这四组 cmdline 逐字取自 5090 的 /proc/<pid>/cmdline。nvidia-smi 的 process_name
# 只给 `/data/isaac-env/bin/python3` 或裸 `python`, 四个拒绝模式一个都匹配不上。

REAL_CMDLINES = {
    "isaacsim": "/data/isaac-env/bin/python3 /data/isaac-env/bin/isaacsim",
    "veyforge": "python -u veyforge_app.py",
    "train_lingbotvla": (
        "/data/mashideng/miniconda3/envs/lingbotvla/bin/python -u "
        "tasks/vla/train_lingbotvla.py configs/vla/robotwin/robotwin_local_lora50.yaml"
    ),
    "run_web_sim": "/isaac-sim/kit/python/bin/python3 -u run_web_sim.py",
}


@pytest.mark.parametrize("pattern", sorted(REAL_CMDLINES))
def test_deny_pattern_is_found_in_the_cmdline_not_the_process_name(pattern: str) -> None:
    free_card = "0, GPU-aaaa, RTX 5090, 32607, 0, 32607, 0\n"
    row = "GPU-aaaa, 4242, /data/isaac-env/bin/python3, 22608\n"
    cmdline = REAL_CMDLINES[pattern]

    missed = evaluate(parse_gpus(free_card), parse_apps(row))
    caught = evaluate(parse_gpus(free_card), enrich(parse_apps(row), lambda pid: cmdline))

    assert missed[0].eligible is True
    assert caught[0].eligible is False
    assert f"{pattern}(22608 MiB)" in caught[0].reason


def test_a_small_hold_does_not_block_a_roomy_card() -> None:
    """P2 的关键用例: 训练停了之后 GPU1/2 只剩 isaacsim 那 ~3 GB 的尾巴, 必须能选。"""

    free_card = "1, GPU-bbbb, RTX 5090, 32607, 3012, 29595, 0\n"
    row = "GPU-bbbb, 846959, /data/isaac-env/bin/python3, 3012\n"

    infos = evaluate(parse_gpus(free_card), enrich(parse_apps(row), lambda pid: REAL_CMDLINES["isaacsim"]))

    assert infos[0].eligible is True
    assert infos[0].reason is None


def test_the_threshold_is_what_makes_the_difference() -> None:
    free_card = "1, GPU-bbbb, RTX 5090, 32607, 5000, 27607, 0\n"
    row = "GPU-bbbb, 846959, /data/isaac-env/bin/python3, 5000\n"
    apps = enrich(parse_apps(row), lambda pid: REAL_CMDLINES["isaacsim"])

    assert evaluate(parse_gpus(free_card), apps)[0].eligible is False
    assert evaluate(parse_gpus(free_card), apps, significant_hold_mb=8192)[0].eligible is True


def test_enrich_attaches_a_cmdline_per_pid() -> None:
    row = "GPU-aaaa, 1238619, python, 6378\n"

    apps = enrich(parse_apps(row), lambda pid: REAL_CMDLINES["veyforge"])

    assert apps[0]["cmdline"] == "python -u veyforge_app.py"


def test_enrich_tolerates_a_process_that_vanished() -> None:
    apps = enrich(parse_apps("GPU-aaaa, 999999, python, 10\n"), lambda pid: "")

    assert apps[0]["cmdline"] == ""


def test_proc_cmdline_is_empty_for_missing_pid() -> None:
    assert proc_cmdline(None) == ""
    assert proc_cmdline(2**22) == ""


def test_proc_cmdline_reads_our_own_process() -> None:
    assert proc_cmdline(os.getpid()) != ""


def test_inventory_enriches_apps_before_judging() -> None:
    apps_csv = "GPU-bbbb, 1241215, /data/mashideng/miniconda3/envs/lingbotvla/bin/python, 22608\n"

    def fake_runner(args: list[str]) -> str:
        return apps_csv if "compute-apps" in args[1] else GPU_CSV

    infos = by_index(
        inventory(runner=fake_runner, read_cmdline=lambda pid: REAL_CMDLINES["train_lingbotvla"])
    )

    assert "train_lingbotvla(22608 MiB)" in infos[1].reason


def test_real_world_snapshot_blocks_every_card_but_for_the_right_reasons() -> None:
    """整机快照(2026-09-26): 四张卡都选不了, 但要能说清各自为什么。"""

    apps_csv = (
        "GPU-aaaa, 846959, /data/isaac-env/bin/python3, 3012\n"
        "GPU-aaaa, 1238619, python, 6378\n"
        "GPU-bbbb, 1241215, /data/mashideng/miniconda3/envs/lingbotvla/bin/python, 22608\n"
        "GPU-dddd, 12977, python, 6066\n"
        "GPU-dddd, 15443, /isaac-sim/kit/python/bin/python3, 2075\n"
    )
    cmdlines = {
        846959: REAL_CMDLINES["isaacsim"],
        1238619: REAL_CMDLINES["veyforge"],
        1241215: REAL_CMDLINES["train_lingbotvla"],
        12977: "python app.py",
        15443: REAL_CMDLINES["run_web_sim"],
    }

    infos = by_index(
        evaluate(parse_gpus(GPU_CSV), enrich(parse_apps(apps_csv), lambda pid: cmdlines.get(pid, "")))
    )

    assert all(info.eligible is False for info in infos.values())
    # GPU0: 显存 + veyforge 的 6.4 GB
    assert "veyforge(6378 MiB)" in infos[0].reason
    # GPU1/2: 竞赛训练占着 22.6 GB
    assert "train_lingbotvla(22608 MiB)" in infos[1].reason
    # GPU3: 只有显存 —— app.py 不在拒绝列表里, run_web_sim 那 2 GB 也不算「有人在用」
    assert "空闲显存" in infos[3].reason
    assert "卡上有" not in infos[3].reason
