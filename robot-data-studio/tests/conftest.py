"""测试全局打桩: 鉴权收口之后, 端点不再能匿名调用了。

生产侧没有、也不该有「关掉鉴权」的开关 —— 那种开关迟早会在线上被打开。所以这里只在**测试
进程内**把严格身份判定换成固定操作人, 被测的授权/路径逻辑照原样跑。

- ``require_actor`` 被换掉: 那些测试本来就不带 cookie, 不换的话全是 401。
  默认给一个 ADMIN, 让既有用例(训练任务启停、导出)保持原语义; 要验非管理员/匿名的用例
  自己用 ``as_actor`` / ``as_anonymous`` 覆盖。
- ``RDS_FS_ROOTS`` 指到本测试的 tmp_path + 仓库 data/samples: 收路径的端点会过白名单,
  而现有用例两处都用(临时造的数据集在 tmp_path, 内置样例在 data/samples)。
  用例里自己 ``monkeypatch.setenv`` 的会盖掉这一条 —— 边界用例(拒绝白名单外的路径)靠这个
  仍然成立。
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from robot_data_studio import identity
from robot_data_studio.identity import Actor, Unauthenticated

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLES_DIR = REPO_ROOT / "data" / "samples"

ADMIN_ACTOR = Actor(
    uuid="test-admin-uuid",
    name="测试管理员",
    email="admin@test.local",
    role="ADMIN",
    anonymous=False,
)
MEMBER_ACTOR = Actor(
    uuid="test-member-uuid",
    name="测试成员",
    email="member@test.local",
    role="USER",
    anonymous=False,
)


def _patch_actor(monkeypatch: pytest.MonkeyPatch, actor: Actor) -> None:
    monkeypatch.setattr(identity, "require_actor", lambda cookies: actor)


@pytest.fixture(autouse=True)
def rds_test_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    roots = [str(tmp_path)]
    if SAMPLES_DIR.is_dir():
        roots.append(str(SAMPLES_DIR))
    monkeypatch.setenv("RDS_FS_ROOTS", os.pathsep.join(roots))
    # 归属登记表落在 artifact_root 下, 测试里就是各自的 tmp_path —— 天然隔离, 不用清。
    _patch_actor(monkeypatch, ADMIN_ACTOR)


@pytest.fixture
def as_actor(monkeypatch: pytest.MonkeyPatch):
    """把一个用例切成指定身份: ``as_actor(MEMBER_ACTOR)``。"""

    def _switch(actor: Actor) -> Actor:
        _patch_actor(monkeypatch, actor)
        return actor

    return _switch


@pytest.fixture
def as_anonymous(monkeypatch: pytest.MonkeyPatch) -> None:
    """模拟「没带 cookie」: 严格判定必须抛 Unauthenticated(端点侧反映为 401)。"""

    def _raise(cookies: object) -> Actor:
        raise Unauthenticated("缺少 authtoken cookie")

    monkeypatch.setattr(identity, "require_actor", _raise)
