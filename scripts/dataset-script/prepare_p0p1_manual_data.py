#!/usr/bin/env python3
"""Stage small, local datasets for the P0/P1 manual acceptance walkthrough.

No network access is used. The script copies repository fixtures and an existing
video/ROS bag into the RDS sample directory mounted by Docker at /data/samples.
Existing source data is never modified. The destination must not already exist.

Run from the repository root:
    python3 scripts/dataset-script/prepare_p0p1_manual_data.py

To omit the local ROS 2 bag:
    python3 scripts/dataset-script/prepare_p0p1_manual_data.py --without-rosbag
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import sys
import zipfile
from pathlib import Path
from urllib.parse import quote

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT = Path.home() / "rslstudio-data" / "datasets" / "p0p1-manual"
VIDEO_SAMPLE = REPO_ROOT / "local" / "video-quality-samples" / "demo.mp4"
ROBODOJO_HDF5_FIXTURE = (
    REPO_ROOT / "robot-data-studio" / "tests" / "formats" / "fixtures" / "robodojo_hdf5"
)
ROBODOJO_DEMO_FIXTURE = (
    REPO_ROOT / "robot-data-studio" / "tests" / "formats" / "fixtures" / "robodojo_demo"
)
DROID_DEMO_FIXTURE = (
    REPO_ROOT / "robot-data-studio" / "tests" / "formats" / "fixtures" / "droid_demo"
)
ROS_BAG_DIR = (
    REPO_ROOT / "local" / "rosbag2-samples" / "racecar-ros2" / "rosbags"
    / "20261111_221343_drive_tnitgv0b"
)
ROS_BAG = ROS_BAG_DIR / "20261111_221343_drive_tnitgv0b_0.db3"
ROS_METADATA = ROS_BAG_DIR / "metadata.yaml"


def _copy_tree(source: Path, destination: Path) -> bool:
    if not source.is_dir():
        print(f"跳过，没找到目录：{source}", file=sys.stderr)
        return False
    shutil.copytree(source, destination)
    return True


def _copy_file(source: Path, destination: Path, *, required: bool = True) -> bool:
    if not source.is_file():
        message = f"没找到文件：{source}"
        if required:
            raise FileNotFoundError(message)
        print(f"跳过，{message}", file=sys.stderr)
        return False
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)
    return True


def _verify_rosbag2_db3(path: Path) -> None:
    """拒绝只有 SQLite 文件头、内容却截断/损坏的 .db3。"""
    uri = f"file:{quote(str(path.resolve()), safe='/')}?mode=ro"
    try:
        with sqlite3.connect(uri, uri=True) as connection:
            check = connection.execute("PRAGMA quick_check(1)").fetchone()
            tables = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
    except sqlite3.Error as error:
        raise ValueError(f"SQLite 文件不可读：{path}（{error}）") from error
    if check is None or str(check[0]) != "ok":
        raise ValueError(f"SQLite 文件损坏或不完整：{path}（{check}）")
    if not {"topics", "messages"} <= tables:
        raise ValueError(f"不是 rosbag2 SQLite 数据库：{path}")


def _write_json(path: Path, document: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _write_sidecar_examples(root: Path) -> None:
    (root / "notes").mkdir(parents=True, exist_ok=True)
    _write_json(
        root / "notes.json",
        {
            "text": "P0/P1 人工测试用数据集说明；这是合成测试备注，不是真实采集 provenance。",
            "operator": "manual-qa",
            "instruction_language": "en",
            "instruction_task_type": "pick_and_place",
            "signals": {
                "observation.state": {"unit": "rad", "axis": "joint"},
                "action": {"unit": "rad", "axis": "joint"},
            },
            "cameras": {"cam_high": {"reference_frame": 0}},
        },
    )
    (root / "notes.jsonl").write_text(
        '{"text":"JSONL 数据集级备注","operator":"manual-qa"}\n'
        '{"text":"第二条备注","camera":"cam_high"}\n',
        encoding="utf-8",
    )
    (root / "notes.csv").write_text(
        "text,start_seconds,end_seconds,camera,operator\n"
        "CSV episode note,0.0,0.5,cam_high,manual-qa\n",
        encoding="utf-8",
    )
    (root / "notes.tsv").write_text(
        "text\tstart_seconds\toperator\nTSV episode note\t0.5\tmanual-qa\n",
        encoding="utf-8",
    )
    (root / "notes.md").write_text(
        "# 人工测试备注\n\n这份 Markdown 只用于 sidecar 显示与导出检查。\n",
        encoding="utf-8",
    )
    (root / "notes" / "episode_000000.csv").write_text(
        "text,start_seconds,camera,operator\n"
        "episode 0 note,0.0,cam_high,manual-qa\n",
        encoding="utf-8",
    )


def _write_invalid_sidecar_examples(root: Path) -> None:
    (root / "notes").mkdir(parents=True, exist_ok=True)
    (root / "notes.json").write_text("{this is intentionally invalid JSON\n", encoding="utf-8")
    (root / "notes" / "episode_000000.json").write_text(
        '{"text": "broken episode note",}\n',
        encoding="utf-8",
    )


def _write_provenance_examples(root: Path) -> None:
    examples = {
        "real-example.json": {
            "source": "real",
            "note": "示例声明，不证明任何本地文件是真机数据。",
        },
        "synthetic-example.json": {
            "source": "synthetic",
            "generator": "manual-qa-fixture",
            "generator_version": "1",
        },
        "mixed-example.json": {
            "source": "mixed",
            "note": "仅用于检查 mixed 的确认和审计流程。",
        },
        "invalid-example.json": {"source": "not-a-supported-value"},
        "missing-source-example.json": {"note": "故意缺少 source 字段。"},
    }
    for filename, document in examples.items():
        _write_json(root / filename, document)


def _write_zip_slip_archive(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("safe/keep.txt", "This member must not be extracted on rejection.\n")
        archive.writestr(
            "../../P0P1_ZIP_SLIP_ESCAPE_SENTINEL.txt",
            "This member is a harmless text sentinel for path traversal rejection.\n",
        )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_readme(output: Path, include_rosbag: bool) -> None:
    rosbag_note = (
        "- ROS 2 bag：`/data/samples/p0p1-manual/07-ros2-bag-racecar`（1 集、11 帧、7 个 topic，"
        "含 `metadata.yaml`；不是机械臂操作数据，只适合先验 rosbag2 扫描/导入/质检链路；来源和许可未确认）。\n"
        if include_rosbag
        else "- ROS 2 bag：本次未复制。需要时重跑脚本（目标目录需换一个新名字），或单独复制 "
        "`local/rosbag2-samples/racecar-ros2/rosbags/20261111_221343_drive_tnitgv0b/`。\n"
    )
    text = f"""# P0/P1 人工测试样本（本机）

这个目录由 `scripts/dataset-script/prepare_p0p1_manual_data.py` 整理。它没有从网络下载数据，也没有改动原始样本。RDS 后端把宿主机的 `~/rslstudio-data/datasets` 映射成容器内 `/data/samples`，所以在 RDS 页面/API 填下面的 `/data/samples/...` 路径。

## 可以先用的样本

- RoboDojo HDF5：`/data/samples/p0p1-manual/01-robodojo-hdf5`（两集、很小、合成 adapter fixture；适合导入、episode 浏览、备注和导出基本链路）。
- RoboDojo JSON demo：`/data/samples/p0p1-manual/02-robodojo-demo`（两集 adapter fixture）。
- DROID JSON demo：`/data/samples/p0p1-manual/03-droid-demo`（两集 adapter fixture）。
- 仅视频目录：`/data/samples/p0p1-manual/04-video-only`（约 8 MB，本地视频样本；无机器人状态/动作信号，适合验证 video-directory 导入与视觉-only 的 skipped/unavailable 状态）。
- 双 camera 重复视频：`/data/samples/p0p1-manual/05-video-duplicate-cameras`（同一段视频复制成 front/rear，适合验证重复流测试入口；请按测试计划配置相机声明）。
- Sidecar 正常/坏格式：`/data/samples/p0p1-manual/06-sidecar-valid` 和 `.../06-sidecar-invalid`。两个目录都包含 HDF5 fixture；前者有 JSON/JSONL/CSV/TSV/Markdown，后者的 notes JSON 故意损坏。
- Zip-slip 拒绝包：`/data/samples/p0p1-manual/09-zip-slip-test.zip`。仅含两个文本成员，其中一个路径尝试越出解压目录；预期上传直接拒绝，不会解压文件。
{rosbag_note}

## 已经在本机，不必再下载

以下路径在同一个 `/data/samples` 根目录下已经存在，可直接选作较完整的 LeRobot 流程数据：

- `/data/samples/hanging_mug-demo_clean_collect_200-50`：50 集，约 116 MB，优先用于较完整导入/质检/报告/时间轴流程。
- `/data/samples/stack_blocks_two-demo_clean_collect_200-50`：50 集，约 87 MB，可做第二个正常对照集。
- `/data/samples/robodojo_official_lerobot`：约 704 MB，metadata 写 3,500 集，但文件盘点不完整；先不要作为正式全量验收数据。
- `/data/samples/droid_100`：约 443 MB，metadata 中 robot_type 为 unknown。
- `/data/samples/robodojo_real_hang_mugs`：一个 HDF5 episode，约 123 MB，但没有 provenance。

这些候选文件的来源、许可或完整性在本地清单中尚未全部确认。可以用于功能试跑；不能只凭目录名把它们签成正式真机验收样本。

## 重要边界

这些样本不能覆盖人工计划中的所有异常注入。代码里的 310 个确定性异常用例目前是自动化测试运行时生成的内存 fixture，没有可直接导入 UI 的逐项数据包。倍速/丢帧、姿态跳变/夹爪冻结、字段单位错误、指令冲突及 50 集黄金集指标需要单独生成/准备数据；不要把正常数据或本地候选伪装成这些真值样本。MotionCore 生产验收还需要服务方协议确认和真实端点。

## 新手操作

1. 浏览器打开 `http://localhost:8003`，进入数据集质检/项目页面。
2. 先选 `01-robodojo-hdf5` 测试导入；如果系统要求格式，选 RoboDojo HDF5。
3. 再按人工计划选 `04-video-only` 测视觉-only，或选已有的 `hanging_mug-demo_clean_collect_200-50` 跑较完整流程。
4. 测完不要覆盖源文件；新建一个项目处理每种坏样本/拒绝路径。

## 文件清单

运行脚本会在本目录生成 `sample-manifest.json`，记录文件存在情况和本地候选路径。`sha256` 只用于识别文件内容，不证明来源、许可或真实/合成身份。
"""
    (output / "README-先看我.md").write_text(text, encoding="utf-8")


def _manifest(output: Path, include_rosbag: bool) -> dict[str, object]:
    entries = []
    for path in sorted(output.rglob("*")):
        if not path.is_file() or path.name == "sample-manifest.json":
            continue
        entries.append(
            {
                "path": path.relative_to(output).as_posix(),
                "bytes": path.stat().st_size,
                "sha256": _sha256(path),
            }
        )
    return {
        "bundle": "p0p1-manual",
        "network_downloads": False,
        "rosbag_included": include_rosbag,
        "entries": entries,
        "existing_mounted_candidates": [
            "/data/samples/hanging_mug-demo_clean_collect_200-50",
            "/data/samples/stack_blocks_two-demo_clean_collect_200-50",
            "/data/samples/robodojo_official_lerobot",
            "/data/samples/droid_100",
            "/data/samples/robodojo_real_hang_mugs",
        ],
        "source_verification": "Not established by this staging script.",
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"new output directory (default: {DEFAULT_OUTPUT})",
    )
    parser.add_argument(
        "--without-rosbag",
        action="store_true",
        help="skip copying the local candidate ROS 2 bag",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    output = args.output.expanduser().resolve()
    if output.exists():
        manifest_path = output / "sample-manifest.json"
        if output.is_dir() and manifest_path.is_file():
            try:
                existing_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                existing_manifest = {}
            if existing_manifest.get("bundle") == "p0p1-manual":
                zip_slip_archive = output / "09-zip-slip-test.zip"
                if not zip_slip_archive.is_file():
                    _write_zip_slip_archive(zip_slip_archive)
                    _write_readme(
                        output,
                        include_rosbag=bool(existing_manifest.get("rosbag_included")),
                    )
                    _write_json(
                        manifest_path,
                        _manifest(
                            output,
                            include_rosbag=bool(existing_manifest.get("rosbag_included")),
                        ),
                    )
                print(f"测试样本已准备好，没有覆盖文件：{output}")
                print(f"RDS 页面/API 路径：/data/samples/{output.name}")
                print(f"新手说明：{output / 'README-先看我.md'}")
                return 0
        print(
            f"目标目录已存在，未覆盖任何文件：{output}\n"
            "请换一个 --output 目录后重试。",
            file=sys.stderr,
        )
        return 2

    if not VIDEO_SAMPLE.is_file():
        print(f"找不到本地视频样本：{VIDEO_SAMPLE}", file=sys.stderr)
        return 2
    for source in (ROBODOJO_HDF5_FIXTURE, ROBODOJO_DEMO_FIXTURE, DROID_DEMO_FIXTURE):
        if not source.is_dir():
            print(f"找不到仓库测试样本：{source}", file=sys.stderr)
            return 2
    if not args.without_rosbag:
        if not ROS_BAG.is_file() or not ROS_METADATA.is_file():
            print(
                "本地 ROS 2 bag 或 metadata.yaml 不完整。可以用 --without-rosbag "
                "先整理其余样本。",
                file=sys.stderr,
            )
            return 2
        try:
            _verify_rosbag2_db3(ROS_BAG)
        except ValueError as error:
            print(f"{error}。可以用 --without-rosbag 先整理其余样本。", file=sys.stderr)
            return 2

    output.mkdir(parents=True)
    try:
        _copy_tree(ROBODOJO_HDF5_FIXTURE, output / "01-robodojo-hdf5")
        _copy_tree(ROBODOJO_DEMO_FIXTURE, output / "02-robodojo-demo")
        _copy_tree(DROID_DEMO_FIXTURE, output / "03-droid-demo")

        video_only = output / "04-video-only"
        video_only.mkdir()
        _copy_file(VIDEO_SAMPLE, video_only / "clip.mp4")

        duplicate = output / "05-video-duplicate-cameras" / "episode_0000000"
        _copy_file(VIDEO_SAMPLE, duplicate / "front.mp4")
        _copy_file(VIDEO_SAMPLE, duplicate / "rear.mp4")

        _copy_tree(ROBODOJO_HDF5_FIXTURE, output / "06-sidecar-valid")
        _write_sidecar_examples(output / "06-sidecar-valid")
        _copy_tree(ROBODOJO_HDF5_FIXTURE, output / "06-sidecar-invalid")
        _write_invalid_sidecar_examples(output / "06-sidecar-invalid")

        _write_provenance_examples(output / "08-provenance-examples")
        _write_zip_slip_archive(output / "09-zip-slip-test.zip")
        if not args.without_rosbag:
            bag_output = output / "07-ros2-bag-racecar"
            bag_output.mkdir()
            _copy_file(ROS_BAG, bag_output / ROS_BAG.name)
            _copy_file(ROS_METADATA, bag_output / ROS_METADATA.name)

        _write_readme(output, include_rosbag=not args.without_rosbag)
        _write_json(output / "sample-manifest.json", _manifest(output, not args.without_rosbag))
    except Exception:
        shutil.rmtree(output, ignore_errors=True)
        raise

    print(f"测试样本已整理到：{output}")
    print(f"RDS 页面/API 路径：/data/samples/{output.name}")
    print(f"新手说明：{output / 'README-先看我.md'}")
    print("未下载网络数据，未修改原始样本。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
