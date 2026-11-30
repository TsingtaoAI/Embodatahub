"""训练配置白名单。

用户的 ``config_id`` 会变成训练仓里的一个路径, 所以它**不能是任意字符串** ——
只在训练仓 ``configs/vla/robotwin/`` 里真实存在的 yaml 文件才算数, 其余一律 KeyError。
这是白名单而不是转义: 转义总有漏掉的写法, 白名单没有。
"""

from __future__ import annotations

import os
from pathlib import Path

from .models import ConfigInfo


DEFAULT_CONFIG_ROOT = "/data/mashideng/lingbot-vla-v2-main/configs/vla/robotwin"

# run_name 由它拼出输出目录名, 所以必须自己就能当路径片段用。
RUN_NAME_ALLOWED = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_")


def config_root() -> Path:
    return Path(os.environ.get("RDS_TRAINING_CONFIG_ROOT") or DEFAULT_CONFIG_ROOT)


def list_configs(root: Path | None = None) -> list[ConfigInfo]:
    directory = root or config_root()
    if not directory.is_dir():
        return []
    # 只认 .yaml —— 训练仓里躺着 .bak / .gbs32 / .full 一堆变体, 那些不该出现在下拉框里。
    #
    # 另外剔掉 `bench*`: 那些是吞吐基准的探针配置, 不是能拿来训的配方 ——
    # `bench_noshard_m4.yaml` 关掉 ZeRO-3 之后每卡要放完整 6B 基座, 双卡必 OOM。
    # 把它们摆在「配置」下拉框里, 等于在这台共享机上给用户准备了一个按一下就炸的按钮。
    return [
        ConfigInfo(config_id=path.stem, path=str(path))
        for path in sorted(directory.glob("*.yaml"))
        if not path.stem.startswith("bench")
    ]


def resolve_config_path(config_id: str, root: Path | None = None) -> Path:
    """校验 *config_id* 在白名单内, 返回它真实的路径。

    launcher 需要路径(要抄一份进 run_dir), service 只需要规范化的名字, 所以两者共用一个
    查找函数 —— 白名单只有一份, 不会两边慢慢长歪。
    """
    wanted = config_id.strip()
    known = {item.config_id: Path(item.path) for item in list_configs(root)}
    if wanted not in known:
        raise KeyError(f"Training config {wanted!r} not found")
    return known[wanted]


def resolve_config_id(config_id: str, root: Path | None = None) -> str:
    """校验 *config_id* 在白名单内, 返回规范化后的名字。"""
    if not config_id.strip():
        raise ValueError("config_id is required")
    return resolve_config_path(config_id, root).stem


def validate_run_name(run_name: str) -> str:
    """run_name 会进输出目录名与日志名, 所以只放行安全字符集。"""
    name = run_name.strip()
    if not name:
        raise ValueError("run_name is required")
    if len(name) > 64:
        raise ValueError("run_name must be at most 64 characters")
    bad = sorted(set(name) - RUN_NAME_ALLOWED)
    if bad:
        raise ValueError(f"run_name contains unsupported characters: {''.join(bad)}")
    if name.startswith("-"):
        raise ValueError("run_name must not start with '-'")
    return name
