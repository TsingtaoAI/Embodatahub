"""Hugging Face dataset repo 扫描与下载 —— API 与 CLI 共用。

从 scripts/download_hf_dataset.py 抽出, 以便 RDS 后端直接调用。
所有 URL 都带 endpoint 参数: 默认官方站, 国内可传 https://hf-mirror.com。
"""
from __future__ import annotations

import http.client
import json
import re
import shutil
import tarfile
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.error import URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


DEFAULT_REPO = "lerobot/aloha_static_coffee"
DEFAULT_REVISION = "main"
DEFAULT_ENDPOINT = "https://huggingface.co"
HUB_USER_AGENT = "huggingface_hub/0.26.2; python"

# 国内镜像的 TLS 握手偶发长时间无响应: 单次超时 + 重试比一次等到底更稳。
OPEN_ATTEMPTS = 4
OPEN_BACKOFF_SECONDS = 2.0


NETWORK_ERRORS = (URLError, TimeoutError, OSError, http.client.HTTPException)


def _open_once(url: str, timeout: float):
    request = Request(url, headers={"User-Agent": HUB_USER_AGENT})
    return urlopen(request, timeout=timeout)


def _with_retries(action):
    """握手/读取都可能在中途卡死, 所以重试包住整个「连接 + 读取」。"""
    last_error: Exception | None = None
    for attempt in range(OPEN_ATTEMPTS):
        try:
            return action()
        except NETWORK_ERRORS as error:
            last_error = error
            if attempt + 1 < OPEN_ATTEMPTS:
                print(f"retry {attempt + 1}/{OPEN_ATTEMPTS - 1}: {error}")
                time.sleep(OPEN_BACKOFF_SECONDS * (attempt + 1))
    raise last_error  # type: ignore[misc]


def _read_json(url: str, timeout: float = 90) -> tuple[object, str]:
    def action() -> tuple[object, str]:
        with _open_once(url, timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
            return payload, response.headers.get("Link", "")

    return _with_retries(action)


def _download_to(url: str, output: Path, timeout: float = 120) -> None:
    def action() -> None:
        with _open_once(url, timeout) as response, output.open("wb") as handle:
            shutil.copyfileobj(response, handle)

    try:
        _with_retries(action)
    except NETWORK_ERRORS:
        output.unlink(missing_ok=True)
        raise


@dataclass(frozen=True)
class RepoFile:
    path: str
    size: int | None = None
    local_path: str | None = None


def destination_for_repo(repo_id: str) -> Path:
    return Path("data") / "samples" / repo_id.split("/")[-1]


def files_from_tree(tree: list[dict]) -> list[RepoFile]:
    files = []
    for item in tree:
        if item.get("type") != "file":
            continue
        path = item.get("path")
        if not path:
            continue
        files.append(RepoFile(path=path, size=item.get("size")))
    return files


def resolve_url(
    repo_id: str,
    relative_path: str,
    revision: str = DEFAULT_REVISION,
    endpoint: str = DEFAULT_ENDPOINT,
) -> str:
    encoded_path = quote(relative_path, safe="/")
    base = endpoint.rstrip("/")
    return f"{base}/datasets/{repo_id}/resolve/{revision}/{encoded_path}"


def tree_url(
    repo_id: str,
    revision: str = DEFAULT_REVISION,
    endpoint: str = DEFAULT_ENDPOINT,
) -> str:
    base = endpoint.rstrip("/")
    return (
        f"{base}/api/datasets/{repo_id}/tree/{revision}"
        "?recursive=1&expand=1&limit=100"
    )


def fetch_tree(
    repo_id: str,
    revision: str = DEFAULT_REVISION,
    endpoint: str = DEFAULT_ENDPOINT,
) -> list[RepoFile]:
    files: list[RepoFile] = []
    url: str | None = tree_url(repo_id, revision, endpoint)
    while url:
        payload, link = _read_json(url)
        files.extend(files_from_tree(payload))
        match = re.search(r'<([^>]+)>;\s*rel="next"', link)
        url = match.group(1) if match else None
    return files


def select_repo_files(
    files: list[RepoFile],
    source_prefix: str | None = None,
    data_only: bool = False,
) -> list[RepoFile]:
    prefix = (source_prefix or "").strip("/")
    selected: list[RepoFile] = []
    media_suffixes = {
        ".avi",
        ".gif",
        ".jpeg",
        ".jpg",
        ".mov",
        ".mp4",
        ".png",
        ".webm",
    }
    for repo_file in files:
        if prefix:
            marker = f"{prefix}/"
            if not repo_file.path.startswith(marker):
                continue
            local_path = repo_file.path[len(marker) :]
        else:
            local_path = repo_file.path
        path = Path(local_path)
        if data_only and (
            "videos" in path.parts or path.suffix.lower() in media_suffixes
        ):
            continue
        selected.append(
            RepoFile(
                path=repo_file.path,
                size=repo_file.size,
                local_path=local_path,
            )
        )
    return selected


def download_file(
    repo_id: str,
    repo_file: RepoFile,
    destination: Path,
    revision: str,
    force: bool,
    endpoint: str = DEFAULT_ENDPOINT,
) -> None:
    output = destination / (repo_file.local_path or repo_file.path)
    if output.is_file() and not force:
        existing_size = output.stat().st_size
        if repo_file.size is None or existing_size == repo_file.size:
            print(f"exists   {output}")
            return
    output.parent.mkdir(parents=True, exist_ok=True)
    print(f"download {repo_file.path}")
    _download_to(resolve_url(repo_id, repo_file.path, revision, endpoint), output)


def episode_member_filter(episode_index: int):
    marker = f"episode_{episode_index:06d}"

    def keep(member_name: str) -> bool:
        normalized = member_name.lstrip("./")
        if normalized.startswith("meta/"):
            return True
        if marker in Path(normalized).name:
            return True
        return False

    return keep


def extract_episode_archive(archive: Path, destination: Path, episode_index: int) -> None:
    keep = episode_member_filter(episode_index)
    destination.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar.getmembers():
            member_path = Path(member.name)
            if member_path.is_absolute() or ".." in member_path.parts:
                continue
            if keep(member.name):
                if hasattr(tarfile, "data_filter"):
                    tar.extract(member, destination, filter="data")
                else:
                    tar.extract(member, destination)


def prune_episode_metadata(destination: Path, episode_index: int) -> None:
    meta = destination / "meta"
    if not meta.is_dir():
        return
    episode_length: int | None = None
    episodes_path = meta / "episodes.jsonl"
    if episodes_path.is_file():
        rows = [
            json.loads(line)
            for line in episodes_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        rows = [row for row in rows if int(row.get("episode_index", -1)) == episode_index]
        if rows:
            episode_length = int(rows[0].get("length", 0))
        episodes_path.write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
            encoding="utf-8",
        )
    stats_path = meta / "episodes_stats.jsonl"
    if stats_path.is_file():
        rows = [
            json.loads(line)
            for line in stats_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        rows = [row for row in rows if int(row.get("episode_index", -1)) == episode_index]
        stats_path.write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
            encoding="utf-8",
        )
    annotations_path = meta / "annotations.json"
    if annotations_path.is_file():
        payload = json.loads(annotations_path.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            payload = {
                key: value
                for key, value in payload.items()
                if isinstance(value, dict) and int(value.get("episode_index", -1)) == episode_index
            }
            annotations_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    info_path = meta / "info.json"
    if info_path.is_file():
        info = json.loads(info_path.read_text(encoding="utf-8"))
        info["total_episodes"] = 1
        if episode_length is not None:
            info["total_frames"] = episode_length
        info_path.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")


def _is_archive(path: str) -> bool:
    return ".tar.gz" in path or path.endswith((".tgz", ".tar"))


def _file_matches_episode(repo_file: RepoFile, episode_index: int) -> bool:
    path = repo_file.path
    if _is_archive(path):
        return "/meta" in path or "/data" in path or Path(path).name.startswith(("meta", "data"))
    return episode_member_filter(episode_index)(path)


def download_file_or_episode_archive(
    repo_id: str,
    repo_file: RepoFile,
    destination: Path,
    revision: str,
    force: bool,
    episode_index: int | None,
    endpoint: str = DEFAULT_ENDPOINT,
) -> None:
    if episode_index is None or not _is_archive(repo_file.path):
        download_file(repo_id, repo_file, destination, revision, force, endpoint)
        return
    temp = destination / ".archives" / Path(repo_file.path).name
    temp.parent.mkdir(parents=True, exist_ok=True)
    if not temp.is_file() or force:
        print(f"download {repo_file.path}")
        _download_to(resolve_url(repo_id, repo_file.path, revision, endpoint), temp)
    print(f"extract  {repo_file.path} episode {episode_index}")
    extract_episode_archive(temp, destination, episode_index)


def download_dataset(
    repo_id: str,
    destination: Path,
    revision: str = DEFAULT_REVISION,
    force: bool = False,
    episode_index: int | None = None,
    source_prefix: str | None = None,
    data_only: bool = False,
    endpoint: str = DEFAULT_ENDPOINT,
) -> Path:
    files = fetch_tree(repo_id, revision, endpoint)
    if not files:
        raise RuntimeError(f"No files found for dataset repo {repo_id!r}")
    files = select_repo_files(files, source_prefix=source_prefix, data_only=data_only)
    if episode_index is not None:
        files = [repo_file for repo_file in files if _file_matches_episode(repo_file, episode_index)]
        if not files:
            raise RuntimeError(f"No episode {episode_index} files found for dataset repo {repo_id!r}")
    destination.mkdir(parents=True, exist_ok=True)
    for repo_file in files:
        download_file_or_episode_archive(
            repo_id, repo_file, destination, revision, force, episode_index, endpoint
        )
    if episode_index is not None:
        prune_episode_metadata(destination, episode_index)
    return destination
