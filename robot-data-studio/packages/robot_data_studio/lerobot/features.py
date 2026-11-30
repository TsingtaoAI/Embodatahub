"""从 LeRobot 的 features 里取每个维度的名字。

`features[key]["names"]` 在不同数据集里形状不一样,而质检(filter/report)、项目配置和
Rerun 图例都要用它。解析只留这一份:之前五个地方各写一遍,`[[16 个]]`(本仓库的 RoboTwin
数据集全是这个写法)只在其中一处被认出来,别处把整张名单当成"一个名字" —— 于是夹爪维度
被推成 `[0]`、报表找不到任何命名维度。

见过的形状::

    [["left_x", ..., "right_gripper"]]      LeRobot v3,套一层
    [["left_x"], ["left_y"], ...]           一个维度一个单元组
    ["left_x", "left_y", ...]               平铺
    {"motors": ["left_x", ...]}             按部位分组
"""

from __future__ import annotations


def feature_dim_names(features: dict, key: str) -> list[str]:
    """按维度顺序返回 features[key] 的名字;取不到或形状不认识返回空列表。"""
    feature = features.get(key)
    if not isinstance(feature, dict):
        return []
    names = feature.get("names")
    if isinstance(names, dict):
        names = names.get("motors") or list(names.values())
    while isinstance(names, list) and len(names) == 1 and isinstance(names[0], list):
        names = names[0]
    if not isinstance(names, list):
        return []
    if any(isinstance(item, list) for item in names):
        names = [sub for item in names for sub in (item if isinstance(item, list) else [item])]
    # 摊平后还留着 list/dict 说明这层结构不认识,别把 "{'joint': 'left_x'}" 当成名字贴出去
    return [
        str(name)
        for name in names
        if not isinstance(name, (list, dict)) and str(name).strip()
    ]
