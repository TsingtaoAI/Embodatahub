#!/usr/bin/env python3
"""下载 ego2lerobot 的小型视频质检样例。

用法:
  python scripts/dataset-script/dl_ego2lerobot_qc_sample.py
  python scripts/dataset-script/dl_ego2lerobot_qc_sample.py --dry-run
  python scripts/dataset-script/dl_ego2lerobot_qc_sample.py --all-videos --dry-run
  python scripts/dataset-script/dl_ego2lerobot_qc_sample.py --all-videos
  python scripts/dataset-script/dl_ego2lerobot_qc_sample.py --output /tmp/demo.mp4
  HF_ENDPOINT=https://hf-mirror.com python scripts/dataset-script/dl_ego2lerobot_qc_sample.py

默认保存到仓库的 local/video-quality-samples/demo.mp4。该视频约 7.9 MB，
脚本固定 Hugging Face 数据集版本，并校验文件大小和 SHA-256。
"""

import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


DATASET = "arete-robotics/egocentric-10k-actions-sample"
REVISION = "8c6f27c2c91c2f0cbf97f229a19013c7a38f87cc"
FILE_PATH = "assets/demo.mp4"
EXPECTED_SIZE = 7_895_576
EXPECTED_SHA256 = "fcb4a96e91feb237a1921bf426534c001269f725c063cdcc4392c39182959685"
RETRIES = 3
CHUNK_SIZE = 1024 * 1024
USER_AGENT = "Embodatahub-dataset-sample-downloader"


@dataclass(frozen=True)
class RemoteVideo:
    path: str
    size: int
    sha256: str


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def dataset_tree_url(endpoint: str) -> str:
    dataset_path = urllib.parse.quote(DATASET, safe="/")
    revision = urllib.parse.quote(REVISION, safe="")
    return f"{endpoint}/api/datasets/{dataset_path}/tree/{revision}?recursive=true&expand=true"


def list_dataset_videos(endpoint: str) -> list[RemoteVideo]:
    url = dataset_tree_url(endpoint)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})

    for attempt in range(1, RETRIES + 1):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                entries = json.load(response)
            break
        except (OSError, urllib.error.URLError, ValueError) as error:
            if attempt == RETRIES:
                raise RuntimeError(f"无法获取 Hugging Face 视频文件清单: {error}") from error
            delay = min(2**attempt, 15)
            print(f"获取文件清单失败 ({error})，{delay} 秒后重试。", file=sys.stderr)
            time.sleep(delay)

    videos = []
    for entry in entries:
        if entry.get("type") != "file":
            continue
        path = entry.get("path", "")
        if Path(path).suffix.lower() != ".mp4":
            continue
        size = entry.get("size")
        sha256 = entry.get("lfs", {}).get("oid")
        if not isinstance(size, int) or not isinstance(sha256, str):
            raise ValueError(f"视频缺少大小或 SHA-256 信息: {path}")
        relative_path = Path(path)
        if relative_path.is_absolute() or ".." in relative_path.parts:
            raise ValueError(f"数据集返回了不安全的视频路径: {path}")
        videos.append(RemoteVideo(path=path, size=size, sha256=sha256))

    return sorted(videos, key=lambda video: video.path)


def download(url: str, output: Path, expected_size: int, expected_sha256: str, force: bool) -> None:
    temporary = output.with_name(output.name + ".part")
    output.parent.mkdir(parents=True, exist_ok=True)

    if not force and output.is_file() and output.stat().st_size == expected_size:
        if sha256_file(output) == expected_sha256:
            print(f"样例已存在且校验通过: {output}")
            return
        print(f"已存在文件校验不匹配，将重新下载: {output}", file=sys.stderr)

    for attempt in range(1, RETRIES + 1):
        try:
            if temporary.exists():
                temporary.unlink()

            digest = hashlib.sha256()
            downloaded = 0
            request = urllib.request.Request(
                url,
                headers={"User-Agent": USER_AGENT},
            )
            with urllib.request.urlopen(request, timeout=60) as response:
                with temporary.open("wb") as destination:
                    while chunk := response.read(CHUNK_SIZE):
                        destination.write(chunk)
                        digest.update(chunk)
                        downloaded += len(chunk)
                        percent = min(100, downloaded * 100 / expected_size)
                        print(
                            f"\r下载中: {downloaded:,}/{expected_size:,} 字节 ({percent:.1f}%)",
                            end="",
                            flush=True,
                        )
            print()

            if downloaded != expected_size:
                raise ValueError(
                    f"文件大小不匹配: 收到 {downloaded:,} 字节，预期 {expected_size:,} 字节"
                )
            if digest.hexdigest() != expected_sha256:
                raise ValueError("SHA-256 校验失败，下载文件与样例版本不一致")

            os.replace(temporary, output)
            print(f"下载完成: {output} ({downloaded / 1024**2:.2f} MiB)")
            return
        except (OSError, urllib.error.URLError, ValueError) as error:
            temporary.unlink(missing_ok=True)
            if attempt == RETRIES:
                raise RuntimeError(f"下载失败，已重试 {RETRIES} 次: {error}") from error
            delay = min(2**attempt, 15)
            print(
                f"\n下载失败 ({error})，{delay} 秒后重试 {attempt}/{RETRIES - 1}。",
                file=sys.stderr,
                flush=True,
            )
            time.sleep(delay)


def main() -> int:
    repo_root = Path(__file__).resolve().parents[2]
    default_output = repo_root / "local" / "video-quality-samples" / "demo.mp4"

    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--output",
        type=Path,
        help=f"单个 demo 视频的输出路径（默认: {default_output}）",
    )
    parser.add_argument(
        "--all-videos",
        action="store_true",
        help="下载固定版本数据集中的所有 MP4 视频（包括 demo 和分块视频）",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=repo_root / "local" / "video-quality-samples" / "all",
        help="--all-videos 的输出目录，下载时保留数据集内相对路径",
    )
    parser.add_argument(
        "--endpoint",
        default=os.environ.get("HF_ENDPOINT", "https://huggingface.co"),
        help="Hugging Face endpoint，也可通过 HF_ENDPOINT 环境变量指定",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="只显示下载文件、总大小和输出路径，不下载",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="即使目标文件校验通过，也重新下载",
    )
    args = parser.parse_args()

    if args.all_videos and args.output:
        parser.error("--all-videos 请使用 --output-dir 指定输出位置，不能同时使用 --output")

    endpoint = args.endpoint.rstrip("/")
    dataset_path = urllib.parse.quote(DATASET, safe="/")
    try:
        if args.all_videos:
            videos = list_dataset_videos(endpoint)
            if not videos:
                raise ValueError("数据集中没有找到 MP4 视频")
            output_dir = args.output_dir.expanduser().resolve()
            total_size = sum(video.size for video in videos)
            print(f"找到 {len(videos)} 个视频，共 {total_size / 1024**2:.2f} MiB:")
            for video in videos:
                destination = output_dir / Path(video.path)
                print(f"  {video.path} — {video.size / 1024**2:.2f} MiB -> {destination}")
            if args.dry_run:
                return 0

            for index, video in enumerate(videos, 1):
                relative_path = Path(video.path)
                file_path = urllib.parse.quote(video.path, safe="/")
                url = f"{endpoint}/datasets/{dataset_path}/resolve/{REVISION}/{file_path}?download=true"
                destination = output_dir / relative_path
                print(f"\n下载视频 {index}/{len(videos)}: {video.path}")
                download(url, destination, video.size, video.sha256, args.force)
        else:
            file_path = urllib.parse.quote(FILE_PATH, safe="/")
            url = f"{endpoint}/datasets/{dataset_path}/resolve/{REVISION}/{file_path}?download=true"
            output = (args.output or default_output).expanduser().resolve()
            print(f"视频: {DATASET}/{FILE_PATH}")
            print(f"大小: {EXPECTED_SIZE:,} 字节 ({EXPECTED_SIZE / 1024**2:.2f} MiB)")
            print(f"保存到: {output}")
            if args.dry_run:
                print(f"下载地址: {url}")
                return 0
            download(url, output, EXPECTED_SIZE, EXPECTED_SHA256, args.force)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"错误: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
