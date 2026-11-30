"""命令行入口: 下载 Hugging Face 数据集到 data/samples。

扫描/下载实现已抽到 ``robot_data_studio.hf_download``, 后端 API 复用同一套逻辑。
这里保留原有模块路径与函数名, 已有脚本和测试无需改动导入。
"""

from __future__ import annotations

import argparse
from pathlib import Path

from robot_data_studio.hf_download import (  # noqa: F401  (re-export)
    DEFAULT_ENDPOINT,
    DEFAULT_REPO,
    DEFAULT_REVISION,
    RepoFile,
    destination_for_repo,
    download_dataset,
    download_file,
    download_file_or_episode_archive,
    episode_member_filter,
    extract_episode_archive,
    fetch_tree,
    files_from_tree,
    prune_episode_metadata,
    resolve_url,
    select_repo_files,
    tree_url,
    urlopen,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Download a Hugging Face dataset repo into data/samples.")
    parser.add_argument("--repo", default=DEFAULT_REPO, help=f"Dataset repo id. Default: {DEFAULT_REPO}")
    parser.add_argument("--revision", default=DEFAULT_REVISION, help="Dataset revision. Default: main")
    parser.add_argument(
        "--endpoint",
        default=DEFAULT_ENDPOINT,
        help=f"Hub endpoint. Default: {DEFAULT_ENDPOINT} (国内可用 https://hf-mirror.com)",
    )
    parser.add_argument("--destination", type=Path, help="Output directory. Default: data/samples/<repo-name>")
    parser.add_argument("--episode-index", type=int, help="Keep only one episode when downloading archive-based datasets.")
    parser.add_argument(
        "--source-prefix",
        help="Only download this repository subdirectory and strip it from local paths.",
    )
    parser.add_argument(
        "--data-only",
        action="store_true",
        help="Skip video and image assets while keeping metadata, labels, and numeric data.",
    )
    parser.add_argument("--force", action="store_true", help="Re-download files even if they already exist.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    destination = args.destination or destination_for_repo(args.repo)
    output = download_dataset(
        args.repo,
        destination,
        args.revision,
        args.force,
        args.episode_index,
        args.source_prefix,
        args.data_only,
        endpoint=args.endpoint,
    )
    print(f"Dataset ready: {output.resolve()}")


if __name__ == "__main__":
    main()
