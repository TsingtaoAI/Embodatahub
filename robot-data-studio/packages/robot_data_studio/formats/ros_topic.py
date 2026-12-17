"""Shared ROS 2 topic signals and resampling helpers.

Used by read-only bag adapters (MCAP and rosbag2): maps numeric state/action topics
onto a uniform frame grid. Images are intentionally never decoded here.
"""

from __future__ import annotations

import bisect
import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from robot_data_studio.formats.hdf5 import _as_float_list

DEFAULT_FPS = 30.0
MIN_FPS = 1.0
MAX_FPS = 240.0
DEFAULT_MAX_FRAMES = 200_000


def short_schema_name(schema_name: str) -> str:
    """``sensor_msgs/msg/JointState`` 与 ``sensor_msgs/JointState`` 都归到 ``JointState``。"""
    return schema_name.rsplit("/", 1)[-1]


def joint_state_vector(message: Any) -> list[float]:
    # position 优先, 其次是 velocity/effort —— 三者取第一个非空的, 而不是拼在一起,
    # 否则同一条话题在不同录包里会得出不同维度。
    for attribute in ("position", "velocity", "effort"):
        values = _as_float_list(getattr(message, attribute, None) or [])
        if values:
            return values
    return []


def joint_trajectory_vector(message: Any) -> list[float]:
    points = getattr(message, "points", None) or []
    if not points:
        return []
    # 一条消息是一整段轨迹, 马上要执行的是首个路点 —— 取终点等于把未来也当成当前指令。
    return _as_float_list(getattr(points[0], "positions", None) or [])


def twist_vector(message: Any) -> list[float]:
    linear = getattr(message, "linear", None)
    angular = getattr(message, "angular", None)
    if linear is None or angular is None:
        return []
    return _as_float_list([linear.x, linear.y, linear.z, angular.x, angular.y, angular.z])


def float_multi_array_vector(message: Any) -> list[float]:
    return _as_float_list(getattr(message, "data", None) or [])


# 键是 schema 短名。只收这一组「本身就是定长向量」的消息类型: 别的类型要么需要专门的
# 语义解读(轨迹、位姿), 要么根本没有动作含义, 硬套只会产出垃圾帧。
VECTOR_EXTRACTORS: dict[str, Callable[[Any], list[float]]] = {
    "JointState": joint_state_vector,
    "JointTrajectory": joint_trajectory_vector,
    "Twist": twist_vector,
    "Float64MultiArray": float_multi_array_vector,
    "Float32MultiArray": float_multi_array_vector,
}

IMAGE_SCHEMAS = frozenset({"Image", "CompressedImage"})

STATE_TOPIC_HINTS = re.compile(r"joint_state|/state|observation|proprio|feedback", re.IGNORECASE)
ACTION_TOPIC_HINTS = re.compile(r"cmd|command|action|target|traj|jog|setpoint", re.IGNORECASE)


def frame_count(span_seconds: float, fps: float, max_frames: int) -> int:
    if span_seconds <= 0:
        return 1
    return max(1, min(math.floor(span_seconds * fps) + 1, max_frames))


def hold(times: list[int], values: list[list[float]], at: float) -> list[float]:
    """取 ``at`` 时刻正在生效的那一条。

    保持(而非插值)更贴近机器人实际行为: 两条指令之间机器人执行的确实是前一条。
    """
    position = bisect.bisect_right(times, at) - 1
    return values[max(position, 0)]


def estimate_fps(count: int, span_seconds: float) -> float:
    if span_seconds > 0 and count > 1:
        # N 个采样点之间只有 N-1 个间隔, 用 N/span 会把频率系统性高估 —— 短录包里
        # 能差出百分之十几, 采样网格随之整体错位。
        estimate = (count - 1) / span_seconds
        if MIN_FPS <= estimate <= MAX_FPS:
            return round(estimate, 3)
    return DEFAULT_FPS


@dataclass(frozen=True)
class EpisodeTimeline:
    """一集的规范采样网格: 元数据帧数与实际取帧共用同一份边界、fps 和帧数。"""

    start_ns: int
    end_ns: int
    fps: float
    length: int

    @property
    def span_seconds(self) -> float:
        return max(0.0, (self.end_ns - self.start_ns) / 1e9)


def episode_bounds(
    state_bounds: tuple[int, int],
    action_bounds: tuple[int, int],
) -> tuple[int, int]:
    """state 与 action 的重叠区间; 完全错开时退回并集, 总比空集强。"""
    start_ns = max(state_bounds[0], action_bounds[0])
    end_ns = min(state_bounds[1], action_bounds[1])
    if end_ns <= start_ns:
        return (
            min(state_bounds[0], action_bounds[0]),
            max(state_bounds[1], action_bounds[1]),
        )
    return start_ns, end_ns


def build_episode_timeline(
    start_ns: int,
    end_ns: int,
    state_count: int,
    action_count: int,
    *,
    fps: float | None,
    max_frames: int,
) -> EpisodeTimeline:
    """由规范区间内的消息数反推 fps, 并让元数据帧数等于实际输出帧数。"""
    span_seconds = max(0.0, (end_ns - start_ns) / 1e9)
    resolved_fps = (
        float(fps) if fps is not None else estimate_fps(
            min(state_count, action_count), span_seconds
        )
    )
    return EpisodeTimeline(
        start_ns=start_ns,
        end_ns=end_ns,
        fps=resolved_fps,
        length=frame_count(span_seconds, resolved_fps, max_frames),
    )
