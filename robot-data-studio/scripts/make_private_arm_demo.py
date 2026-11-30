"""生成私有格式演示数据集 private_arm_demo。

存在的意义只有一个: 平台内置 adapter 认得出 ACT / LeRobot, 所以默认样例子目录里
永远不会出现「看得见但打不开」的条目 —— 而配字段映射恰恰是私有格式接入的入口。
这份数据用一套和任何内置 adapter 都不同的 schema(actions/cmd + robot/*),
且刻意**不写** fieldmap.json, 走一遍 扫描 -> 配映射 -> 导入 才完整。

幂等: 重复执行会整目录重建。
"""

import os
from pathlib import Path

import h5py
import numpy as np

EPISODES = 3
FPS = 25.0
JOINTS = 7


def write_episode(path: Path, index: int, frames: int) -> None:
    t = np.arange(frames) / FPS
    phase = index * 0.7
    # 正弦轨迹而不是常数填充: 导入后画出来的曲线得看得出是"动过"的。
    cmd = np.stack(
        [0.3 * np.sin(2 * np.pi * 0.5 * t + phase + j * 0.2) for j in range(JOINTS)],
        axis=1,
    ).astype(np.float32)
    with h5py.File(path, "w") as file:
        file.attrs["robot_model"] = "private_arm_v1"
        file.attrs["recorded_by"] = "teleop_demo"
        file.create_dataset("robot/timestamps", data=t)
        file.create_dataset("robot/joint_position", data=np.cumsum(cmd, axis=0))
        file.create_dataset("actions/cmd", data=cmd)


def main() -> None:
    samples = Path(os.environ.get("RDS_SAMPLES_DIR", "~/rslstudio-data.bak/datasets")).expanduser()
    root = samples / "private_arm_demo"
    if root.exists():
        for child in sorted(root.rglob("*"), reverse=True):
            child.unlink() if child.is_file() else child.rmdir()
    root.mkdir(parents=True, exist_ok=True)

    for index in range(EPISODES):
        # 帧数不等, 导入后能看出"每集长度不同"而不是被摊平成一个数。
        write_episode(root / f"traj_{index:03d}.hdf5", index, frames=40 + index * 15)

    for path in sorted(root.iterdir()):
        print(f"{path.name}\t{path.stat().st_size} bytes")


if __name__ == "__main__":
    main()
