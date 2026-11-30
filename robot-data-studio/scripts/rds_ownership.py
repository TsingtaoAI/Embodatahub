#!/usr/bin/env python
"""数据集归属登记 CLI。

打标签这条路径现在有两个入口: ADMIN 的 ``/api/ownership`` 和这个脚本。脚本给的是
「不进浏览器就能改」—— 登记表就在产物目录里, 运维/管理员在机器上用一次更顺手。

用法::

    python scripts/rds_ownership.py list
    python scripts/rds_ownership.py set /path/to/dataset --owner someone@example.com --private
    python scripts/rds_ownership.py set /path/to/dataset --owner <uuid> --shared
    python scripts/rds_ownership.py rm /path/to/dataset

``--owner`` 既可以是邮箱也可以是 uuid, 按形状判断(含 ``@`` 当邮箱)。只写邮箱是允许的:
主站 ACL 那边也是「uuid 或 email 命中即算本人」, 而且 email 比 uuid 好认。
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))

from robot_data_studio.ownership import (  # noqa: E402
    PRIVATE,
    SHARED,
    VISIBILITIES,
    OwnershipRegistry,
    default_visibility,
    registry_for,
)


def _registry(args: argparse.Namespace) -> OwnershipRegistry:
    if args.artifact_dir:
        root = Path(args.artifact_dir).expanduser()
    else:
        configured = os.environ.get("RDS_ARTIFACT_DIR")
        if not configured:
            raise SystemExit(
                "没有指定登记表位置: 传 --artifact-dir, 或设 RDS_ARTIFACT_DIR "
                "(登记表就在它的 ownership.json)"
            )
        root = Path(configured).expanduser()
    return registry_for(root)


def _resolve(path: str) -> Path:
    resolved = Path(path).expanduser().resolve()
    if not resolved.is_dir():
        raise SystemExit(f"路径不是一个目录: {resolved}")
    return resolved


def cmd_list(args: argparse.Namespace) -> int:
    registry = _registry(args)
    entries = registry.entries()
    if not entries:
        print(f"(登记表为空; 未登记的数据集按默认可见性处理: {default_visibility()})")
        return 0
    width = max(len(entry.path) for entry in entries)
    for entry in entries:
        print(
            f"{entry.path:<{width}}  {entry.visibility:<8} {entry.label}"
            f"  (更新于 {entry.updated_at or '?'})"
        )
    return 0


def cmd_set(args: argparse.Namespace) -> int:
    registry = _registry(args)
    path = _resolve(args.path)
    owner_email = owner_uuid = None
    if args.owner:
        if "@" in args.owner:
            owner_email = args.owner
        else:
            owner_uuid = args.owner
    visibility = PRIVATE if args.private else SHARED
    entry = registry.assign(
        path, owner_uuid=owner_uuid, owner_email=owner_email, visibility=visibility
    )
    print(f"已登记 {entry.path} → {entry.visibility} / {entry.label}")
    print(f"登记表: {registry.store_path}")
    # 即时生效: API 进程按 mtime 自动重载, 不用重启。
    return 0


def cmd_rm(args: argparse.Namespace) -> int:
    registry = _registry(args)
    released = registry.release(_resolve(args.path))
    if released:
        print(f"已撤销登记: {args.path} (回到默认可见性)")
    else:
        print(f"这条路径本来就没有登记: {args.path}")
    return 0 if released else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="RDS 数据集归属登记表读写",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--artifact-dir",
        help="产物目录(登记表文件所在); 缺省读环境变量 RDS_ARTIFACT_DIR",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="列出所有已登记的数据集").set_defaults(func=cmd_list)

    set_parser = sub.add_parser("set", help="登记/修改一个数据集的归属")
    set_parser.add_argument("path", help="数据集目录(会 resolve 成绝对路径)")
    set_parser.add_argument("--owner", help="归属人的邮箱或 uuid; 省略则只设可见性")
    visibility = set_parser.add_mutually_exclusive_group()
    visibility.add_argument(
        "--private", action="store_true", help=f"只有归属人和管理员可见 (默认 {SHARED})"
    )
    visibility.add_argument(
        "--shared", action="store_true", help="所有人可见(等于撤销私有)"
    )
    set_parser.set_defaults(func=cmd_set)

    rm_parser = sub.add_parser("rm", help="撤销登记(回到默认可见性)")
    rm_parser.add_argument("path")
    rm_parser.set_defaults(func=cmd_rm)

    assert VISIBILITIES == (SHARED, PRIVATE)  # 上面的 --private/--shared 映射依赖这个顺序
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
