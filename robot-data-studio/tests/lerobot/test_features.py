from __future__ import annotations

import pytest

from robot_data_studio.lerobot.features import feature_dim_names


@pytest.mark.parametrize(
    ("names", "expected"),
    [
        # LeRobot v3 实际写的形状:整张名单套一层。本仓库的 RoboTwin 数据集全是这个,
        # 以前只有 viewer 那一处认得出,别处把整张名单当成"一个名字"。
        ([["left_x", "left_gripper", "right_x", "right_gripper"]], [
            "left_x",
            "left_gripper",
            "right_x",
            "right_gripper",
        ]),
        # 一个维度一个单元组
        ([["left_x"], ["left_y"]], ["left_x", "left_y"]),
        # 平铺
        (["joint", "main_gripper"], ["joint", "main_gripper"]),
        # 按部位分组
        ({"motors": ["left_x", "right_x"]}, ["left_x", "right_x"]),
        # 分组 dict 里没有 motors:把所有组按顺序摊平
        ({"left": ["left_x", "left_y"], "right": ["right_x"]}, ["left_x", "left_y", "right_x"]),
    ],
)
def test_reads_the_known_names_shapes(names: object, expected: list[str]) -> None:
    assert feature_dim_names({"observation.state": {"names": names}}, "observation.state") == expected


@pytest.mark.parametrize(
    "features",
    [
        {},
        {"observation.state": {}},
        {"observation.state": {"names": None}},
        {"observation.state": {"names": []}},
        {"observation.state": {"names": 7}},
        {"observation.state": {"names": "left_x"}},
        {"observation.state": {"names": [{"joint": "left_x"}]}},
    ],
)
def test_returns_no_names_for_missing_or_unknown_shapes(features: dict) -> None:
    assert feature_dim_names(features, "observation.state") == []


def test_keeps_only_the_requested_feature() -> None:
    features = {
        "observation.state": {"names": [["left_x"]]},
        "action": {"names": [["left_q1"]]},
    }

    assert feature_dim_names(features, "action") == ["left_q1"]
    assert feature_dim_names(features, "timestamp") == []


def test_drops_blank_names() -> None:
    """空名字剔掉后条数就对不上维度了,调用方据此整条丢弃 —— 这正是想要的结果。"""
    assert feature_dim_names(
        {"action": {"names": [["left_x", "  ", "right_gripper"]]}},
        "action",
    ) == ["left_x", "right_gripper"]


def test_nested_single_inner_list_is_one_flat_vector() -> None:
    """`[[a, b]]` 是"一个向量两个维度",不是"两个维度各有一个名字"。"""
    assert feature_dim_names({"action": {"names": [["a", "b"]]}}, "action") == ["a", "b"]
