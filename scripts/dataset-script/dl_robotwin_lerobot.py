#!/usr/bin/env python3
"""下载 RoboTwin clean_50 任务到 RSL Studio 数据目录。

示例:
  python dl_robotwin_lerobot.py  # 交互式选择任务和 latents
  python dl_robotwin_lerobot.py --list
  python dl_robotwin_lerobot.py click_bell --dry-run
  python dl_robotwin_lerobot.py click_bell --output ~/rslstudio-data/datasets
  python dl_robotwin_lerobot.py click_bell --include-latents

目标目录依次采用 --output、DL_ROOT、RDS_SAMPLES_DIR、~/rslstudio-data/datasets。
DL_WORKERS、DL_RETRIES 和 HF_ENDPOINT 可通过环境变量配置。
"""
import argparse
import email.utils
import json
import os
from pathlib import Path
import sys
import time
import threading
import urllib.parse
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

REPO = "robbyant/robotwin-clean-and-aug-lerobot"
SUBTREE = "lerobot_robotwin_eef_clean_50"
ENDPOINT = os.environ.get("HF_ENDPOINT", "https://hf-mirror.com").rstrip("/")
API = f"{ENDPOINT}/api/datasets/{REPO}/tree/main"
RESOLVE = f"{ENDPOINT}/datasets/{REPO}/resolve/main"


def retry_delay(exc, attempt):
    if isinstance(exc, urllib.error.HTTPError) and exc.code == 429:
        value = exc.headers.get("Retry-After", "").strip()
        if value.isdigit():
            return max(1, int(value))
        if value:
            try:
                return max(1, email.utils.parsedate_to_datetime(value).timestamp() - time.time())
            except (TypeError, ValueError, OverflowError):
                pass
        return min(30 * 2 ** (attempt - 1), 300)
    return min(2 ** attempt, 15)


def list_tree(path, recursive=False):
    url = f"{API}/{urllib.parse.quote(path)}"
    if recursive:
        url += "?recursive=true"
    entries = []
    while url:
        req = urllib.request.Request(url, headers={"User-Agent": "robotwin-downloader"})
        retries = max(1, int(os.environ.get("DL_RETRIES", "4")))
        for attempt in range(1, retries + 1):
            try:
                with urllib.request.urlopen(req, timeout=120) as response:
                    page = json.load(response)
                    links = response.headers.get("Link", "")
                entries.extend(page)
                break
            except (OSError, ValueError) as exc:
                if attempt == retries:
                    raise
                delay = retry_delay(exc, attempt)
                print(f"列举目录失败 ({exc})，{delay:.0f} 秒后重试 {attempt}/{retries - 1}: {url}", file=sys.stderr, flush=True)
                time.sleep(delay)
        url = None
        for link in links.split(","):
            if 'rel="next"' in link:
                url = urllib.parse.urljoin(ENDPOINT, link.split("<", 1)[1].split(">", 1)[0])
                break
    return entries


def fetch(item, root, retries, active=None, active_lock=None):
    path, expected = item
    # 去掉仓库子树，只保留任务目录及其内部结构。
    relative = Path(path).relative_to(SUBTREE)
    dst = root / relative
    if expected >= 0 and dst.is_file() and dst.stat().st_size == expected:
        return "skipped"
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".part")
    url = f"{RESOLVE}/{urllib.parse.quote(path)}"
    if active is not None:
        with active_lock:
            active[path] = (url, str(dst))
    try:
        return download_file(tmp, dst, url, expected, retries)
    finally:
        if active is not None:
            with active_lock:
                active.pop(path, None)


def download_file(tmp, dst, url, expected, retries):
    for attempt in range(1, retries + 1):
        try:
            start = tmp.stat().st_size if tmp.exists() else 0
            if expected >= 0 and start > expected:
                tmp.unlink()
                start = 0
            if expected >= 0 and start == expected and tmp.exists():
                os.replace(tmp, dst)
                return "downloaded"
            headers = {"User-Agent": "robotwin-downloader"}
            if start:
                headers["Range"] = f"bytes={start}-"
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=180) as response:
                if start and response.status == 206:
                    content_range = response.headers.get("Content-Range", "")
                    if not content_range.startswith(f"bytes {start}-"):
                        raise ValueError(f"续传范围不匹配: {content_range}")
                else:
                    start = 0
                with tmp.open("ab" if start else "wb") as out:
                    while True:
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        out.write(chunk)
            if expected >= 0 and tmp.stat().st_size != expected:
                raise IOError(f"文件大小不匹配: {tmp.stat().st_size}/{expected} 字节")
            os.replace(tmp, dst)
            return "downloaded"
        except Exception as exc:
            if attempt == retries:
                raise
            delay = retry_delay(exc, attempt)
            if isinstance(exc, urllib.error.HTTPError) and exc.code == 429:
                print(f"请求被限流，{delay:.0f} 秒后重试: {url}", file=sys.stderr, flush=True)
            time.sleep(delay)
    raise RuntimeError("下载失败")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("tasks", nargs="*", help="完整任务目录名或唯一任务前缀")
    parser.add_argument("--list", action="store_true", help="列出任务")
    parser.add_argument("--dry-run", action="store_true", help="仅列出文件数量和大小")
    latent_options = parser.add_mutually_exclusive_group()
    latent_options.add_argument("--include-latents", dest="include_latents", action="store_true", help="同时下载 latents")
    latent_options.add_argument("--exclude-latents", dest="include_latents", action="store_false", help="不下载 latents")
    parser.set_defaults(include_latents=None)
    parser.add_argument("--output", help="数据集目录，优先于 DL_ROOT 和 RDS_SAMPLES_DIR")
    args = parser.parse_args()
    interactive = sys.stdin.isatty()
    if not args.tasks and not args.list and not interactive:
        parser.error("非交互环境请指定任务；使用 --list 查看可用任务")
    try:
        workers = int(os.environ.get("DL_WORKERS", "4"))
        retries = int(os.environ.get("DL_RETRIES", "4"))
        if workers < 1 or retries < 1:
            raise ValueError("DL_WORKERS 和 DL_RETRIES 必须大于 0")
        root = Path(args.output or os.environ.get("DL_ROOT") or os.environ.get("RDS_SAMPLES_DIR") or "~/rslstudio-data/datasets").expanduser().resolve()
        names = sorted(e["path"].split("/")[-1] for e in list_tree(SUBTREE) if e.get("type") == "directory")
        if args.list:
            print("\n".join(names))
            if not args.tasks:
                return 0
        if not args.tasks:
            for index, name in enumerate(names, 1):
                print(f"{index:2d}. {name}")
            choice = input("输入任务编号（逗号分隔），或输入 all 选择全部: ").strip()
            if choice.lower() == "all":
                args.tasks = names
            else:
                indices = [part.strip() for part in choice.replace("，", ",").split(",")]
                if not indices or any(not part.isdigit() or not 1 <= int(part) <= len(names) for part in indices):
                    raise ValueError("任务编号无效")
                args.tasks = [names[int(part) - 1] for part in indices]
        if args.include_latents is None:
            if interactive:
                while True:
                    answer = input("是否下载 latents？占用空间较大 [y/N]: ").strip().lower()
                    if answer in ("", "n", "no", "y", "yes"):
                        args.include_latents = answer in ("y", "yes")
                        break
                    print("请输入 y 或 n。")
            else:
                args.include_latents = False
        selected = []
        for requested in args.tasks:
            matches = [name for name in names if name == requested]
            if not matches:
                matches = [name for name in names if name.startswith(requested + "-")]
            if len(matches) != 1:
                raise ValueError(f"任务 {requested!r} 匹配到 {len(matches)} 个目录: {', '.join(matches) or '无'}")
            if matches[0] not in selected:
                selected.append(matches[0])
        planned = []
        for task in selected:
            entries = list_tree(f"{SUBTREE}/{task}", recursive=True)
            files = [(e["path"], e.get("size", -1)) for e in entries if e.get("type") == "file" and (args.include_latents or "latents" not in Path(e["path"]).relative_to(SUBTREE, task).parts)]
            size = sum(size for _, size in files if size >= 0)
            unknown = sum(1 for _, size in files if size < 0)
            print(f"{task}: {len(files)} 个文件，约 {size / 1024**2:.2f} MiB" + (f"（{unknown} 个文件大小未知）" if unknown else "") + f" -> {root / task}", flush=True)
            planned.append((task, files))
        if args.dry_run:
            return 0
        if interactive and input("确认开始下载？[y/N]: ").strip().lower() not in ("y", "yes"):
            print("已取消下载。")
            return 0
        failures = []
        total = sum(len(files) for _, files in planned)
        completed = 0
        for task_index, (task, files) in enumerate(planned, 1):
            print(f"开始任务 {task_index}/{len(planned)}: {task}（{len(files)} 个文件）", flush=True)
            counts = {"downloaded": 0, "skipped": 0, "failed": 0}
            started = time.monotonic()
            stop_progress = threading.Event()
            active = {}
            active_lock = threading.Lock()

            def report_progress():
                while not stop_progress.wait(15):
                    done = sum(counts.values())
                    elapsed = time.monotonic() - started
                    print(f"进度 {task_index}/{len(planned)} {task}: {done}/{len(files)} 文件，"
                          f"总计 {completed}/{total}，耗时 {elapsed:.0f} 秒", flush=True)
                    with active_lock:
                        current = list(active.items())
                    for path, (url, destination) in current:
                        print(f"  正在下载: {path}\n    来源: {url}\n    保存: {destination}", flush=True)

            reporter = threading.Thread(target=report_progress, daemon=True)
            reporter.start()
            with ThreadPoolExecutor(max_workers=workers) as executor:
                futures = {executor.submit(fetch, item, root, retries, active, active_lock): item for item in files}
                for future in as_completed(futures):
                    try:
                        counts[future.result()] += 1
                    except Exception as exc:
                        counts["failed"] += 1
                        failures.append((futures[future], str(exc)))
                        print(f"下载失败 {futures[future][0]}: {exc}", file=sys.stderr, flush=True)
                    completed += 1
            stop_progress.set()
            reporter.join()
            print(f"任务完成: 下载 {counts['downloaded']}，已存在 {counts['skipped']}，"
                  f"本任务失败 {counts['failed']}；总进度 {completed}/{total}", flush=True)
        if failures:
            print(f"\n重新尝试 {len(failures)} 个失败文件...", flush=True)
            remaining = []
            with ThreadPoolExecutor(max_workers=workers) as executor:
                futures = {executor.submit(fetch, item, root, retries): item for item, _ in failures}
                for future in as_completed(futures):
                    try:
                        future.result()
                    except Exception as exc:
                        remaining.append((futures[future], str(exc)))
            failures = remaining
        if failures:
            print(f"\n仍有 {len(failures)} 个文件下载失败：", file=sys.stderr)
            for item, error in failures:
                print(f"  {item[0]}: {error}", file=sys.stderr)
            print("网络恢复后，使用相同目录和任务重新运行即可补下载。", file=sys.stderr)
            return 1
        print(f"\n全部完成：处理 {total} 个文件。", flush=True)
        return 0
    except (OSError, ValueError, KeyError, EOFError) as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
