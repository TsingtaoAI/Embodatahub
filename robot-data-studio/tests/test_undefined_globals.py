"""整个后端有没有「用了、却没定义也没导入」的名字。

这个仓里到处是 ``except Exception: logger.warning(...)`` —— 一个拼错的名字在里面抛的
``NameError`` 和「没出错」长得一模一样, 只在日志里留一行 warning。``projects/service.py``
的归档兜底 ``_reclaim_filename`` 就踩过: ``find_file_uuid`` 明明在 ``archive_client.py``
里, 却从来没被 import 过, 于是那条「撞唯一索引时按名字回收旧行」的兜底从上线起就是死的。

静态扫一遍全局名字, 比等它在生产里静默要好。
"""

from __future__ import annotations

import ast
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[1]

# 不在 builtins 里、但每个模块天然就有的名字。
MODULE_DUNDERS = {
    "__builtins__", "__cached__", "__debug__", "__doc__", "__file__",
    "__loader__", "__name__", "__package__", "__spec__",
}


def _defined_names(tree: ast.AST) -> set[str]:
    """收集模块里所有「算得上定义」的名字。

    只认名字、不建作用域树 —— 对「拼错/漏 import」这一类足够: 真正漏掉的名字在任何作用域
    里都不会出现。代价是跨作用域的重名会被误判为已定义, 但那方向是漏报, 不会误伤。
    """
    import builtins

    names: set[str] = set(dir(builtins)) | MODULE_DUNDERS
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, ast.arg):
            names.add(node.arg)
        elif isinstance(node, ast.alias):
            names.add((node.asname or node.name).split(".")[0])
        elif isinstance(node, ast.ExceptHandler) and node.name:
            names.add(node.name)
    return names


def _undefined_names(path: Path) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    defined = _defined_names(tree)
    found = {
        (node.lineno, node.id)
        for node in ast.walk(tree)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id not in defined
    }
    return sorted(found)


def test_no_module_uses_a_name_it_never_defines() -> None:
    offenders: list[str] = []
    for path in sorted(PACKAGE_ROOT.glob("packages/**/*.py")) + sorted(
        PACKAGE_ROOT.glob("apps/**/*.py")
    ):
        for lineno, name in _undefined_names(path):
            offenders.append(f"{path.relative_to(PACKAGE_ROOT)}:{lineno}: {name}")

    assert offenders == [], "用到却没定义/导入的名字(运行时会 NameError):\n" + "\n".join(offenders)
