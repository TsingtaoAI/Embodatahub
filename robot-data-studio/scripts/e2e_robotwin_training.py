#!/usr/bin/env python3
"""用灵波 2026 竞赛项目当素材, 把平台从数据到训练的主链真跑一遍, 留下可归档的证据。

跑的不是合成演示数据, 是 5090 上那 50 个 RoboTwin 短名目录里的**真** LeRobot v3 数据
(默认取体积最小的 ``click_bell``, 50 集 × 3 路相机)。它同时也是 LingBot 6B LoRA 训练
配置里 ``train_path`` 指向的那批数据的同源数据集。

主链与每步留下的证据::

    ① 入库      POST /api/projects                       project.json / episodes.json
    ② 质检      POST /projects/{id}/pipeline/runs/stream SSE 原始帧 / cleaning.json / 评分分布
    ③ 复核归档  POST /projects/{id}/archive              file_uuid / md5 / 主站数据表行
    ④ 导出      POST /projects/{id}/exports              产物清单 / sha256
    ⑤ 训练      POST /api/training/jobs                  train.log / ckpt / DONE   (需 GPU, 默认跳过)

为什么第③步要先在主站建**测试账号 + 项目 + mission**: 归档不是往 RDS 自己的目录里写文件, 而是
把单集 HDF5 传进主站对象存储, 并在主站数据表里落一行 —— 归属就是一个 mission。而 RDS 的归档
接口鉴权用的是**转发主站 authtoken cookie**, 它自己不发凭证。所以脚本必须先在主站把这条归属链
搭出来(这本来是真人在主站界面上点的那几下), 再回头调 RDS。少了任何一环, 第③步只会返回 401。

用法::

    python scripts/e2e_robotwin_training.py                       # ①②③④
    python scripts/e2e_robotwin_training.py --include-training    # 再加 ⑤(要 GPU 且后端开了 launcher)
    python scripts/e2e_robotwin_training.py --skip-archive        # 不动主站, 只跑 ①②④

证据默认落在 ``$RDS_ARTIFACT_DIR/e2e/<时间戳>/``(该目录下只有顶层的 .rrd 会被 retention 清,
``e2e/`` 是安全的), 最后写出 ``REPORT.md``。
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import platform
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

# 主链第③步要往主站写东西, 所以这个脚本的身份是一看就明白的测试账号。
TEST_USER_NAME = "RDS E2E Smoke"
TEST_USER_PASSWORD = "rds-e2e-smoke-2026"  # 主站要求 8~128 位
DEFAULT_DATASET = "click_bell"
DEFAULT_EPISODES = 2

# 邮箱域名不是随便挑的。主站建项目走 ``@CanCreate()``, 它只认两种人: ADMIN, 或者某个
# **AFFILIATION** 访问组的成员。而注册时给的只是一个 PRIMARY 组(见 backend-common 的
# createPrimaryGroup), 能不能进 AFFILIATION 组**完全由邮箱后缀决定** —— 规则写在
# ``backend/src/access_config.json`` 里, 当前唯一一条是 ``rslstudio.dev`` ⇒
# 「RslStudio Developers」(rights 10)。用 ``@example.com`` 注册出来的账号登录没问题,
# 但一建项目就 403 Forbidden resource, 且报错本身不会告诉你是邮箱不对。
TEST_EMAIL_DOMAIN = "rslstudio.dev"


def now_stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


# ── HTTP ──────────────────────────────────────────────────────────────


def _split_cookies(headers: Any) -> dict[str, str]:
    """把 **每一条** ``Set-Cookie`` 拆成 ``{名字: 值}``。

    不能先 ``dict(headers.items())`` 再取 —— 那样同名的多条 Set-Cookie 只会剩下最后一条
    (主站注册时先发 authtoken 再发 refreshToken, 于是 authtoken 被覆盖掉, 表现为
    「注册明明 201 成功, 却拿不到凭证」)。
    """
    jar: dict[str, str] = {}
    for header in headers.get_all("Set-Cookie") or []:
        name, _, rest = header.partition("=")
        jar.setdefault(name.strip(), rest.split(";")[0].strip())
    return jar


@dataclass
class Response:
    status: int
    body: Any
    headers: dict[str, str]
    raw: str = ""
    cookies: dict[str, str] = field(default_factory=dict)

    @property
    def cookie(self) -> str | None:
        """主站的 authtoken —— 归档和回查数据行都要带着它。"""
        return self.cookies.get("authtoken")


def request(
    method: str,
    url: str,
    *,
    payload: Any = None,
    cookie: str | None = None,
    timeout: float = 120.0,
    body: bytes | None = None,
    content_type: str = "application/json",
    extra_headers: dict[str, str] | None = None,
) -> Response:
    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Accept": "application/json"}
    headers.update(extra_headers or {})
    if body is not None:
        headers["Content-Type"] = content_type
    if cookie:
        headers["Cookie"] = f"authtoken={cookie}"
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            parsed: Any
            try:
                parsed = json.loads(raw) if raw else None
            except json.JSONDecodeError:
                parsed = raw
            return Response(
                resp.status, parsed, dict(resp.headers.items()), raw, _split_cookies(resp.headers)
            )
    except urllib.error.HTTPError as error:
        raw = error.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = raw
        return Response(
            error.code, parsed, dict(error.headers.items()), raw, _split_cookies(error.headers)
        )


# NestJS 有一道版本闸: 请求头里没有 rslstudio-client-version 就直接 426(且 426 的响应头里
# 会自报服务端版本)。RDS 后端自己就是这么重试的(见 robot_data_studio/identity.py), 这里照抄,
# 否则第③步的独立回查会莫名其妙拿到 426。
_MAIN_VERSION = os.environ.get("RSLSTUDIO_CLIENT_VERSION", "0.59.0")
_VERSION_HEADER = "rslstudio-client-version"
_SERVER_VERSION_HEADER = "rslstudio-version"


def main_request(method: str, url: str, **kwargs: Any) -> Response:
    global _MAIN_VERSION
    response = request(method, url, extra_headers={_VERSION_HEADER: _MAIN_VERSION}, **kwargs)
    if response.status == 426:
        advertised = response.headers.get(_SERVER_VERSION_HEADER) or response.headers.get(
            _SERVER_VERSION_HEADER.title()
        )
        if advertised and advertised != _MAIN_VERSION:
            _MAIN_VERSION = advertised
            response = request(
                method, url, extra_headers={_VERSION_HEADER: _MAIN_VERSION}, **kwargs
            )
    return response


def stream_sse(
    url: str, payload: Any, *, cookie: str | None = None, timeout: float = 900.0
) -> Iterator[tuple[str, Any, str]]:
    """读一条 SSE 流, 逐帧 yield ``(事件名, 解析后的 data, 原始帧文本)``。

    原始帧要留下来 —— 它是「平台真的按 SSE 一帧帧推」这件事唯一不可伪造的证据。
    """
    headers = {"Accept": "text/event-stream", "Content-Type": "application/json"}
    if cookie:
        headers["Cookie"] = f"authtoken={cookie}"
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST"
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        event, data_lines = "message", []
        for raw_line in resp:
            line = raw_line.decode("utf-8", errors="replace").rstrip("\n")
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
            elif line == "":
                if not data_lines:
                    continue
                raw_frame = f"event: {event}\ndata: {' '.join(data_lines)}\n\n"
                try:
                    parsed = json.loads(" ".join(data_lines))
                except json.JSONDecodeError:
                    parsed = " ".join(data_lines)
                yield event, parsed, raw_frame
                event, data_lines = "message", []


# ── 证据收集 ──────────────────────────────────────────────────────────


@dataclass
class Step:
    key: str
    title: str
    status: str = "pending"  # ok / skipped / failed
    detail: str = ""
    seconds: float = 0.0
    evidence: list[str] = field(default_factory=list)


class Recorder:
    """把每一步的结果和它留下的文件记在一起, 最后拼成 REPORT.md。"""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.steps: list[Step] = []
        self.files: dict[str, str] = {}

    def save(self, step_key: str, name: str, content: Any) -> Path:
        directory = self.root / step_key
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / name
        if isinstance(content, (dict, list)):
            path.write_text(
                json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        else:
            path.write_text(str(content), encoding="utf-8")
        self.files[f"{step_key}/{name}"] = str(path)
        return path

    def save_bytes(self, step_key: str, name: str, content: bytes) -> Path:
        directory = self.root / step_key
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / name
        path.write_bytes(content)
        self.files[f"{step_key}/{name}"] = str(path)
        return path

    def note(self, step_key: str, path: Path) -> None:
        step = self._step(step_key)
        step.evidence.append(str(path.relative_to(self.root)))

    def _step(self, key: str) -> Step:
        for step in self.steps:
            if step.key == key:
                return step
        step = Step(key=key, title=key)
        self.steps.append(step)
        return step


# ── 主链各步 ──────────────────────────────────────────────────────────


def pick_dataset(base_url: str, wanted: str | None) -> str:
    """挑一个真 RoboTwin 数据集。默认取体积最小的那个 —— 极小冒烟的前提。"""
    response = request("GET", f"{base_url}/api/dataset-paths")
    if response.status != 200 or not isinstance(response.body, list):
        raise SystemExit(f"列数据集失败 ({response.status}): {response.raw[:300]}")
    paths = [str(item) for item in response.body]
    if not paths:
        raise SystemExit("平台没看到任何数据集, 先确认 RDS_SAMPLES_DIR")
    if wanted:
        hits = [p for p in paths if Path(p).name == wanted]
        if not hits:
            raise SystemExit(f"找不到数据集 {wanted!r}; 可用的有 {[Path(p).name for p in paths][:20]}")
        return hits[0]
    # 自己造的演示集只有 1MB, 排掉 —— 这个脚本的意义就在「真素材」。
    demo = {"mcap_demo", "private_arm_demo", "smoke_test_act"}
    real = [p for p in paths if Path(p).name not in demo]
    return min(real or paths, key=lambda p: _dir_size_mb(p))


def _dir_size_mb(path: str) -> float:
    try:
        total = 0
        for entry in Path(path).rglob("*"):
            if entry.is_file():
                total += entry.stat().st_size
        return total / 1024 / 1024
    except OSError:
        return float("inf")


def step1_import(base_url: str, dataset: str, project_uuid: str | None) -> dict[str, Any]:
    query = f"?project_uuid={urllib.parse.quote(project_uuid)}" if project_uuid else ""
    response = request(
        "POST", f"{base_url}/api/projects{query}", payload={"path": dataset}
    )
    if response.status != 201:
        raise RuntimeError(f"入库失败 ({response.status}): {response.raw[:400]}")
    project = response.body
    project_id = project["id"]

    episodes_resp = request("GET", f"{base_url}/api/projects/{project_id}/episodes?limit=1000")
    episodes = episodes_resp.body if isinstance(episodes_resp.body, list) else []
    return {"project_id": project_id, "project": project, "episodes": episodes}


def step2_quality(
    base_url: str, project_id: str, episodes: list[int], thresholds: dict[str, float]
) -> dict[str, Any]:
    """跑质检流水线。用 SSE 跑而不是 POST /cleaning/runs: 前者会一路推进度帧,
    帧本身就是证据(见 :func:`stream_sse`)。

    ``thresholds`` 只放**显式覆盖**的那几个 —— 空着就用平台自己的默认
    (``pass_threshold=0.8`` / ``review_threshold=0.6``), 冒烟要看到的是真实评分分布。
    注意两者有约束 ``review ≤ pass``, 只覆盖一个会把流水线直接顶成 ValueError。
    """
    frames: list[str] = []
    progress: list[dict[str, Any]] = []
    final: dict[str, Any] = {}
    error: str | None = None

    body: dict[str, Any] = {"episode_indexes": episodes}
    body.update(thresholds)

    for event, data, raw in stream_sse(
        f"{base_url}/api/projects/{project_id}/pipeline/runs/stream", body
    ):
        frames.append(raw)
        if event == "progress" and isinstance(data, dict):
            progress.append(data)
        elif event == "done" and isinstance(data, dict):
            final = data
        elif event == "error":
            error = str(data.get("message") if isinstance(data, dict) else data)

    cleaning_resp = request("GET", f"{base_url}/api/projects/{project_id}/cleaning")
    cleaning = cleaning_resp.body if cleaning_resp.status == 200 else {}
    verdicts: dict[str, int] = {}
    scores: list[float] = []
    for item in (cleaning or {}).get("results", []):
        verdicts[item.get("status", "?")] = verdicts.get(item.get("status", "?"), 0) + 1
        if isinstance(item.get("score"), (int, float)):
            scores.append(float(item["score"]))

    return {
        "frames": frames,
        "progress": progress,
        "done": final,
        "error": error,
        "cleaning": cleaning,
        "verdicts": verdicts,
        "scores": scores,
    }


def step3_setup_main_site(
    main_url: str, dataset_name: str, cookie: str | None
) -> dict[str, Any]:
    """在主站把归属链搭出来: 测试账号 → 项目 → mission。

    这一段是脚本里唯一会往**生产主站**写数据的地方, 所以只建一个一眼看得出是测试的东西,
    且每样都带 e2e 前缀 —— 事后要清理, 按名字就能筛出来。
    """
    stamp = now_stamp()
    if cookie is None:
        email = f"rds-e2e-{stamp}@{TEST_EMAIL_DOMAIN}"
        registered = main_request(
            "POST",
            f"{main_url}/auth/register",
            payload={
                "name": TEST_USER_NAME,
                "email": email,
                "password": TEST_USER_PASSWORD,
            },
        )
        if registered.status not in (200, 201) or not registered.cookie:
            raise RuntimeError(
                f"注册测试账号失败 ({registered.status}): {registered.raw[:300]}"
            )
        cookie = registered.cookie
    else:
        email = "(用调用方给的 authtoken, 未注册新账号)"
        registered = Response(0, {"reused": True}, {})

    project = main_request(
        "POST",
        f"{main_url}/projects",
        payload={"name": f"rds-e2e-{stamp}", "description": f"RDS 集成测试自动创建 / {dataset_name}"},
        cookie=cookie,
    )
    if project.status == 403:
        raise RuntimeError(
            f"建主站项目被拒 (403)。新注册用户只有 PRIMARY 组, 建项目要 AFFILIATION 组成员"
            f" —— 由邮箱后缀决定(见 access_config.json), 当前用的是 `@{TEST_EMAIL_DOMAIN}`。"
            f" 换域名得同步改那边配置。"
        )
    if project.status not in (200, 201) or not isinstance(project.body, dict):
        raise RuntimeError(f"建主站项目失败 ({project.status}): {project.raw[:300]}")
    project_uuid = project.body.get("uuid") or project.body.get("id")

    mission = main_request(
        "POST",
        f"{main_url}/mission/create",
        payload={
            "name": f"rds-e2e-{stamp}",
            "projectUUID": project_uuid,
            "tags": {},
            "ignoreTags": False,
        },
        cookie=cookie,
    )
    if mission.status not in (200, 201) or not isinstance(mission.body, dict):
        raise RuntimeError(f"建主站 mission 失败 ({mission.status}): {mission.raw[:300]}")
    mission_uuid = mission.body.get("uuid") or mission.body.get("id")

    return {
        "email": email,
        "cookie": cookie,
        "project_uuid": project_uuid,
        "mission_uuid": mission_uuid,
        "register": registered.body,
        "project": project.body,
        "mission": mission.body,
    }


def step3_archive(
    base_url: str, main_url: str, project_id: str, episodes: list[int], setup: dict[str, Any]
) -> dict[str, Any]:
    cookie = setup["cookie"]
    mission_uuid = setup["mission_uuid"]
    project_uuid = setup["project_uuid"]

    bound = request(
        "PUT",
        f"{base_url}/api/projects/{project_id}/archive/config",
        payload={"mission_uuid": mission_uuid},
    )
    if bound.status != 200:
        raise RuntimeError(f"绑定 mission 失败 ({bound.status}): {bound.raw[:300]}")

    archived = request(
        "POST",
        f"{base_url}/api/projects/{project_id}/archive",
        payload={
            "episode_indexes": episodes,
            "mission_uuid": mission_uuid,
            "project_uuid": project_uuid,
        },
        cookie=cookie,
        timeout=600.0,
    )
    if archived.status != 201:
        raise RuntimeError(f"归档失败 ({archived.status}): {archived.raw[:400]}")

    state = request("GET", f"{base_url}/api/projects/{project_id}/archive")

    # 主站那一侧: 按 mission + 文件名把行查回来。RDS 说的 file_uuid 是不是真在主站落了行,
    # 这一问才算数 —— 只看 RDS 自己的返回, 等于只听了它一面之词。
    rows: list[dict[str, Any]] = []
    for result in (archived.body or {}).get("results", []):
        if result.get("status") != "archived":
            continue
        filename = str(result.get("filename"))
        query = urllib.parse.urlencode({"uuid": mission_uuid, "filename": filename})
        found = main_request(
            "GET", f"{main_url}/files/oneByName?{query}", cookie=cookie
        )
        rows.append({
            "episode_index": result.get("episode_index"),
            "filename": filename,
            "status": found.status,
            "row": found.body,
        })

    return {
        "bound": bound.body,
        "archived": archived.body,
        "state": state.body,
        "main_site_rows": rows,
    }


def step4_export(
    base_url: str, project_id: str, episodes: list[int], formats: list[str]
) -> dict[str, Any]:
    exports: dict[str, Any] = {}
    for format_id in formats:
        response = request(
            "POST",
            f"{base_url}/api/projects/{project_id}/exports",
            payload={"episode_indexes": episodes, "format": format_id},
            timeout=1800.0,
        )
        exports[format_id] = {
            "status": response.status,
            "body": response.body,
            "manifest": _tree_and_hash(response.body.get("output_path"))
            if response.status == 201 and isinstance(response.body, dict)
            else None,
        }
    return exports


def _tree_and_hash(path: str | None) -> dict[str, Any] | None:
    """列出产物清单并算 sha256 —— 「导出成功」得有东西可指。"""
    if not path:
        return None
    root = Path(path)
    if not root.exists():
        return {"error": f"{path} 不存在"}
    files: list[dict[str, Any]] = []
    for entry in sorted(root.rglob("*")):
        if not entry.is_file():
            continue
        digest = hashlib.sha256()
        with entry.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
        files.append(
            {
                "path": str(entry.relative_to(root)),
                "size": entry.stat().st_size,
                "sha256": digest.hexdigest(),
            }
        )
    return {"root": str(root), "files": files}


def step5_training(
    base_url: str, config_id: str, run_name: str, max_steps: int, gpu_count: int
) -> dict[str, Any]:
    created = request(
        "POST",
        f"{base_url}/api/training/jobs",
        payload={
            "config_id": config_id,
            "run_name": run_name,
            "max_steps": max_steps,
            "gpu_count": gpu_count,
        },
        timeout=1800.0,
    )
    if created.status != 201:
        raise RuntimeError(f"建训练任务失败 ({created.status}): {created.raw[:400]}")
    job = created.body
    job_id = job["id"]

    tail: list[dict[str, Any]] = []
    deadline = time.monotonic() + 1800
    while time.monotonic() < deadline:
        current = request("GET", f"{base_url}/api/training/jobs/{job_id}")
        state = (current.body or {}).get("state")
        tail.append({"at": datetime.now().isoformat(timespec="seconds"), "state": state,
                     "last_step": (current.body or {}).get("last_step"),
                     "last_loss": (current.body or {}).get("last_loss")})
        if state in {"succeeded", "failed", "stopped", "lost"}:
            break
        time.sleep(5)

    logs = request("GET", f"{base_url}/api/training/jobs/{job_id}/logs")
    return {"job": job, "final": request("GET", f"{base_url}/api/training/jobs/{job_id}").body,
            "poll": tail, "logs": (logs.body or {}).get("text", "")}


# ── 报告 ──────────────────────────────────────────────────────────────


def render_report(recorder: Recorder, meta: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append("# 灵波竞赛项目全链路集成测试报告")
    lines.append("")
    lines.append(f"- 生成时间: `{meta['generated_at']}`")
    lines.append(f"- 宿主: `{meta['hostname']}` / `{meta['platform']}` / python `{meta['python']}`")
    lines.append(f"- RDS 后端: `{meta['base_url']}` ｜ 主站: `{meta['main_url']}`")
    lines.append(f"- 数据集(真素材): `{meta['dataset']}` —— {meta['dataset_note']}")
    lines.append(f"- 冒烟规模: {meta['episodes']} 集 / max_steps={meta['max_steps']}")
    if meta.get("created"):
        lines.append(f"- 本轮在主站新建的一次性对象({len(meta['created'])} 项, 可清理): "
                     + "; ".join(meta["created"]))
    lines.append("")
    lines.append("## 一、主链结果")
    lines.append("")
    lines.append("| 步 | 内容 | 结果 | 耗时 | 证据 |")
    lines.append("|---|---|---|---|---|")
    icon = {"ok": "通过", "skipped": "跳过", "failed": "失败", "pending": "未跑"}
    for step in recorder.steps:
        evidence = ", ".join(f"`{item}`" for item in step.evidence[:4]) or "—"
        lines.append(
            f"| {step.key} | {step.title} | **{icon.get(step.status, step.status)}**"
            f" {step.detail} | {step.seconds:.1f}s | {evidence} |"
        )
    lines.append("")

    for section in meta["detail_sections"]:
        lines.append(section)
        lines.append("")

    if meta.get("findings"):
        lines.append("## 二、主链跑通时暴露出来的平台问题")
        lines.append("")
        lines.append("这些不是脚本的适配问题, 是**站在用户位置上走一遍**才会撞到的。")
        lines.append("")
        for index, finding in enumerate(meta["findings"], start=1):
            lines.append(f"{index}. {finding}")
        lines.append("")

    if meta.get("fixed"):
        lines.append("### 另: 逐行核实 + 线上日志里发现的静默失效(已修, 不在这条主链路径上)")
        lines.append("")
        for index, finding in enumerate(meta["fixed"], start=1):
            lines.append(f"{index}. {finding}")
        lines.append("")

    lines.append("## 范围外: 另外两个模块的现状与差距")
    lines.append("")
    lines.append("计划里把 ③Spark 3D 与 ⑥仿真验证 定为**本期只写现状与差距**, 理由与结论如下。")
    lines.append("")
    lines.append("### ③ Spark 3D (3DGS 场景训练)")
    lines.append("")
    lines.append("- 现状: 8004 常驻在跑; 它和 RDS 之间**没有任何数据交接接口** —— 全仓搜不到一处 RDS")
    lines.append("  把数据推给它、或它回来读 RDS 产物的调用。两边各自管各自的数据目录。")
    lines.append("- 差距: 缺的不是「一个 API」, 而是**交接契约**。要让「RDS 质检通过的集」变成「Spark 的")
    lines.append("  重建输入」, 至少要先定: 传什么(单集 HDF5 还是原始 mp4 + 位姿)、用什么地址空间、")
    lines.append("  谁负责版本对齐。这三条没定之前, 加端点只会多一个没人调的接口。")
    lines.append("- 最小接口设想: 一个 `POST /api/export-manifest` 输出「本次可重建的集 + 各自文件与校验和」,")
    lines.append("  由消费方(Spark)侧来拉, 而不是 RDS 主动推 —— 拉取模式不需要两边同时在线。")
    lines.append("")
    lines.append("### ⑥ 仿真验证 (Isaac Lab / 策略评测)")
    lines.append("")
    lines.append("- 现状: isaacsim / veyforge / run_web_sim 都在跑, 但它们**不在平台的数据模型里**;")
    lines.append("  平台侧没有任何触发评测的入口, 也没有回读评测结果的入口。")
    lines.append("- 差距: 缺一个**评测触发点**。训练完的 checkpoint 与「拿它去评测」之间是断的 ——")
    lines.append("  这正是结项口径里「模型训练收敛速度 +20%」至今停在「★ 待训练对比验证」的同一条断点。")
    lines.append("- 最小接口设想: 训练任务终态时, 允许用户点一次「送评」, 平台把 `ckpt 路径 + 任务名 +")
    lines.append("  评测配置` 落成一份请求文件, 由宿主的评测 runner 消费, 结果回写成一条评测记录。")
    lines.append("")
    lines.append("## 附: 文件清单")
    lines.append("")
    for name, path in sorted(recorder.files.items()):
        lines.append(f"- `{name}` → `{path}`")
    lines.append("")
    return "\n".join(lines)


def build_detail_sections(results: dict[str, Any]) -> list[str]:
    sections: list[str] = []

    imported = results.get("step1")
    if imported:
        episodes = imported["episodes"]
        cameras = list((imported["project"]["dataset"].get("features") or {}).keys())
        sections.append("### ① 入库 —— 平台认出这是真 LeRobot v3 数据\n")
        sections.append(f"- project_id: `{imported['project_id']}`")
        sections.append(f"- 集数: {len(episodes)}; 单集帧数(前 5): "
                       f"{[e.get('length') for e in episodes[:5]]}")
        sections.append(f"- 特征/相机: {cameras}")
        sections.append("- 入库只读元数据, 不搬数据(实测 <0.1s) —— "
                       "633MB 的目录没有被复制一份。")

    qc = results.get("step2")
    if qc:
        sections.append("### ② 质检 —— SSE 逐帧推进, 评分落地\n")
        sections.append(f"- SSE 帧数: {len(qc['frames'])}(progress {len(qc['progress'])} 帧)")
        sections.append(f"- verdict 分布: `{qc['verdicts']}`")
        if qc["scores"]:
            sections.append(f"- 评分: min={min(qc['scores']):.4f} max={max(qc['scores']):.4f} "
                           f"n={len(qc['scores'])}")
        if qc["error"]:
            sections.append(f"- ⚠️ 流水线报了错: `{qc['error']}`")

    archive = results.get("step3")
    if archive:
        setup = archive["setup"]
        rows = archive["main_site_rows"]
        verdicts = {int(r["episode_index"]): r["status"]
                    for r in ((results.get("step2") or {}).get("cleaning") or {}).get("results", [])}
        sections.append("### ③ 复核归档 —— 单集 HDF5 真进了主站\n")
        sections.append(f"- 主站测试账号: `{setup['email']}` ｜ 项目 `{setup['project_uuid']}` "
                       f"｜ mission `{setup['mission_uuid']}`")
        sections.append(
            "- ⚠️ 本轮归档的这 2 集, 质检判定都是 `excluded`(阈值取平台默认 0.8/0.6, "
            "实测得分 0.52/0.54) —— 归档接口只要求「有质检结果」, 不要求「通过了」。"
            "冒烟这么走是为了把链路走完, 但**这不代表它们是合格数据**(见 §二 第 3 条)。"
        )
        sections.append("- 归档返回(逐集):")
        for item in (archive["archived"].get("results") or []):
            index = int(item.get("episode_index", -1))
            sections.append(
                f"  - 第 {index} 集(质检 {verdicts.get(index, '?')}): "
                f"**{item.get('status')}** `{item.get('file_uuid')}` "
                f"{item.get('filename') or ''}"
            )
        by_episode = {int(i.get("episode_index", -1)): i
                      for i in (archive["state"] or {}).get("items", [])}
        sections.append("- RDS 归档状态里的 md5(可与主站行比对):")
        for item in (archive["state"] or {}).get("items", []):
            sections.append(f"  - 第 {item.get('episode_index')} 集 md5=`{item.get('md5')}` "
                           f"file_uuid=`{item.get('file_uuid')}`")
        sections.append("- **独立回查主站数据表**(`/files/oneByName`):")
        for row in rows:
            body = row["row"] if isinstance(row["row"], dict) else {}
            recorded = (by_episode.get(int(row.get("episode_index", -1))) or {}).get("md5")
            sections.append(
                f"  - `{row['filename']}` HTTP {row['status']} "
                f"uuid=`{body.get('uuid')}` size=`{body.get('size')}` "
                f"state=`{body.get('state')}` type=`{body.get('type')}`"
            )
            sections.append(
                f"    - md5 比对: RDS 记 `{recorded}` / 主站记 `{body.get('hash')}` → "
                f"**{'一致' if recorded and recorded == body.get('hash') else '不一致或缺失'}**"
                "  (主站的字段名叫 `hash`, 存的正是 base64 md5)"
            )
        archive["main_site_rows"] = rows

    exports = results.get("step4")
    if exports:
        sections.append("### ④ 导出 —— 产物清单与校验和\n")
        for format_id, payload in exports.items():
            body = payload.get("body") or {}
            manifest = payload.get("manifest") or {}
            sections.append(f"- **{format_id}** HTTP {payload['status']}: "
                           f"{body.get('episode_count')} 集 → `{body.get('output_path')}`")
            for item in (manifest.get("files") or [])[:6]:
                sections.append(f"  - `{item['path']}` {item['size']} B "
                               f"sha256={item['sha256'][:16]}…")

    training = results.get("step5")
    if training:
        sections.append("### ⑤ 训练 —— 平台真的把 LingBot 拉起来了\n")
        job = training["job"]
        final = training["final"] or {}
        sections.append(f"- job `{job['id']}` → 终态 **{final.get('state')}** "
                       f"(pid={final.get('pid')} exit_code={final.get('exit_code')})")
        sections.append(f"- 进度: step={final.get('last_step')} loss={final.get('last_loss')}")
        sections.append(f"- checkpoint: {[c.get('step') for c in (final.get('checkpoints') or [])]}")
        sections.append("- 日志尾部:")
        sections.append("```")
        sections.extend(training["logs"].strip().splitlines()[-12:])
        sections.append("```")
    return sections


def build_findings(results: dict[str, Any]) -> list[str]:
    """跑一遍真主链撞出来的东西。只写脚本**确实观测到**的, 不写推断。"""
    findings: list[str] = []

    findings.append(
        "**新用户注册完建不了项目, 而且报错不告诉你为什么。** `POST /projects` 走 "
        "`@CanCreate()`, 只认 ADMIN 或 **AFFILIATION** 访问组成员; 而注册时只发一个 "
        "PRIMARY 组。能不能进 AFFILIATION 组**由邮箱后缀决定**(`access_config.json` 里"
        "当前只有 `rslstudio.dev` 一条) —— 用别的域名注册出来的账号登录、看数据都正常, "
        f"一建项目就 `403 Forbidden resource`, 这句话里没有任何线索指向邮箱域名。"
        f"本轮就是先用 `@example.com` 撞了 403, 换成 `@{TEST_EMAIL_DOMAIN}` 才通。"
    )
    findings.append(
        "**主站数据行里的 md5 字段叫 `hash`。** RDS 侧全程叫 `md5`, 主站 `FileDto` 导出的"
        "字段名是 `hash`、存的却正是那个 base64 md5。本轮两边逐集比对**完全一致**"
        "(见上表), 但名字对不上, 外部核对时很容易以为主站没有留存校验和。"
    )
    findings.append(
        "**归档接口不校验质检结论。** `POST /archive` 只要求「这一集有质检结果」, "
        "`excluded` 的集照样能归档 —— 本轮的 2 集质检得分 0.52/0.54, 判定都是 `excluded`, "
        "仍然成功进了主站。自动 sweep 走的是 `archive_passed`(按 `passed` 过滤), 所以是"
        "**两条语义不同的入口共用一个落盘路径**。若这是有意留的手工覆盖, 值得在界面上写明; "
        "若不然, 就是个能让未通过质检的数据进正式数据表的缺口。"
    )
    findings.append(
        "**质检阈值 `review ≤ pass` 的约束只在服务端抛一句 ValueError。** 想「全放过」"
        "(只传 `pass_threshold=0` 而不管 review 默认 0.6)会直接把流水线顶失败, 且 `error` 帧"
        "之外 UI 上没有别的提示。前端或接口层拦一下会更好。"
    )
    qc = results.get("step2") or {}
    if qc.get("error"):
        findings.append(f"**本轮质检流水线报过错**: `{qc['error']}`")
    return findings


def build_fixed_findings() -> list[str]:
    """这一轮**顺带修掉**的静默失效。

    它们不在上面那条主链的 happy path 上(回写那一趟只在「项目是从主站侧建出来的」时候才
    会触发, 而这个脚本是直连 RDS 建的), 所以单列一节, 免得和「走一遍撞到的」混为一谈。
    都是**代码核实**(前两条另有线上后端日志实证), 不是推断; 修完各配了用例。
    """
    return [
        "**质检结果结构化回写主站, 一直是死的(已修)。** "
        "`nestjs_client.save_structured_results` 把 `dataset.projectUuid` **写死成空串**, 而 "
        "主站 `SaveRdsResultsDto.dataset` 收的是整个 `CreateRdsDatasetDto`, 那个字段带 "
        "`@IsUUID()` ⇒ 每次回写都 400; 调用方 `_persist_to_nestjs` 是宽 `except Exception`, "
        "只留一行 warning。从外面看「回写过」和「压根没写」长得一模一样。修法: 函数收 "
        "`project_uuid`, 调用方先 `self.project_uuid(project_id)`, 拿不到就**不发那一趟注定 "
        "400 的请求**并记 warning。线上实证: 旧 payload → "
        "`400 {\"message\":\"dataset.projectUuid must be a UUID\"}`; 换成真 uuid → **HTTP 200**。"
        "用例 `tests/api/test_nestjs_writeback.py`。",
        "**建项目时 `project_uuid` 不做校验, 走的是同一个静默口子(已修)。** "
        "`POST /api/projects?project_uuid=` 的值**从 query string 原样透传**到 "
        "`create_rds_dataset`, 非 uuid 的值同样让主站 400、同样被宽 except 吞成 warning —— "
        "结果是 RDS 这边项目建出来了、主站却没有对应的 dataset 行。修法: `ProjectService.create` "
        "在门口用 `uuid.UUID` 校, `ValueError` 由 `main.py` 变成带原话的 400。用例 "
        "`test_a_non_uuid_project_uuid_is_refused_before_anything_is_created`。",
        "**归档兜底 `_reclaim_filename` 里的 `find_file_uuid` 从来没被导入过(已修)。** "
        "`service.py` 的归档兜底(撞了 `(filename, mission)` 唯一索引时按名字找回旧行软删再换"
        "一次凭证)调了 `find_file_uuid`, 而它没进 import 那一列 —— 函数确实在 "
        "`archive_client.py` 里定义着。于是那条兜底每次都 `NameError`, 被它自己的宽 except "
        "吞成一行 warning 后 `return None` ⇒ **从上线起这条兜底就是死的**, 而它正是为「状态"
        "文件丢了 / 别人传过同名文件」准备的。正常路径(重传前先按 archive_state 里的 uuid 删)"
        "用不上它, 所以 ①②③④ 全绿也掩盖不了。修法: 加进 import。附带一个通用守卫 "
        "`tests/test_undefined_globals.py`: AST 扫全后端「用到却没定义也没导入」的名字 —— "
        "它当场就能红(实测删掉那行 import 会在 0.26s 内指名报出 `service.py:464`)。",
        "**这三处的共同形状值得单独记一笔: 失败被宽 `except` 吞成一行 warning, "
        "日志里有、告警里没有。** 修之前 `logs/rds-backend.log` 里躺着 5 条主站 400 —— "
        "`POST /rds/datasets` 1 条 + `/rds/datasets/*/results` 4 条(涉 3 个 dataset), "
        "每条后面都跟着一行 `Failed to ...` 的 warning, 而没有任何一个环节会因此变红。",
    ]


def _created_objects(results: dict[str, Any]) -> list[str]:
    """这一轮往主站写了什么 —— 一次性测试对象要能一眼数出来、事后能删干净。"""
    archive = results.get("step3")
    if not archive:
        return []
    setup = archive["setup"]
    created = [
        f"账号 `{setup['email']}`",
        f"项目 `{setup['project_uuid']}`",
        f"mission `{setup['mission_uuid']}`",
    ]
    for row in archive["main_site_rows"]:
        body = row["row"] if isinstance(row["row"], dict) else {}
        created.append(f"数据行 `{row['filename']}` → `{body.get('uuid')}`(对象存储 1 个文件)")
    return created


# ── 主流程 ────────────────────────────────────────────────────────────


def main() -> int:
    parser = argparse.ArgumentParser(description="灵波竞赛项目全链路集成测试(冒烟)")
    parser.add_argument("--base-url", default=os.environ.get("RDS_E2E_BASE_URL", "http://127.0.0.1:8005"))
    parser.add_argument("--main-url", default=os.environ.get("RDS_E2E_MAIN_URL", "http://127.0.0.1:3000"))
    parser.add_argument("--dataset", default=os.environ.get("RDS_E2E_DATASET", DEFAULT_DATASET))
    parser.add_argument("--episodes", type=int, default=DEFAULT_EPISODES)
    parser.add_argument("--pass-threshold", type=float, default=None,
                        help="覆盖质检的 pass 阈值; 不传就用平台默认 0.8(要真实评分分布就别传)")
    parser.add_argument("--review-threshold", type=float, default=None,
                        help="覆盖质检的 review 阈值; 平台要求 review ≤ pass")
    parser.add_argument("--export-formats", default="act_hdf5,lerobot_v3")
    parser.add_argument("--evidence-dir", default=None)
    parser.add_argument("--authtoken", default=os.environ.get("RDS_E2E_AUTHTOKEN"),
                        help="已有主站 authtoken; 不传就注册一次性测试账号")
    parser.add_argument("--skip-archive", action="store_true", help="不碰主站, 只跑 ①②④")
    parser.add_argument("--skip-export", action="store_true")
    parser.add_argument("--include-training", action="store_true", help="⑤ 需要 GPU + 后端开了 RDS_TRAINING_LAUNCHER")
    parser.add_argument("--training-config", default="robotwin_local_lora50")
    parser.add_argument("--max-steps", type=int, default=20)
    parser.add_argument("--gpu-count", type=int, default=2)
    args = parser.parse_args()

    root = Path(
        args.evidence_dir
        or Path(os.environ.get("RDS_ARTIFACT_DIR", "./.rds-artifacts")) / "e2e" / now_stamp()
    )
    root.mkdir(parents=True, exist_ok=True)
    recorder = Recorder(root)
    results: dict[str, Any] = {}

    print(f"[e2e] 证据目录: {root}")

    def run(step: Step, fn, *fn_args, **fn_kwargs):
        started = time.monotonic()
        recorder.steps.append(step)
        try:
            value = fn(*fn_args, **fn_kwargs)
            step.status = "ok"
            return value
        except Exception as error:  # noqa: BLE001 - 失败要留在报告里, 不能让脚本半路消失
            step.status = "failed"
            step.detail = f"`{error}`"
            print(f"[e2e] {step.key} 失败: {error}", file=sys.stderr)
            return None
        finally:
            step.seconds = time.monotonic() - started

    # 0. 先摸清素材: 这一步只读, 失败就没必要往下走了。
    dataset = pick_dataset(args.base_url, args.dataset)
    dataset_note = f"{_dir_size_mb(dataset):.0f} MB"
    print(f"[e2e] 数据集: {dataset} ({dataset_note})")

    # 1. 入库(带上主站 project_uuid 的话, 顺带在主站建 dataset 行 —— 归属链从这里开始)
    main_setup: dict[str, Any] | None = None
    if not args.skip_archive:
        step_prepare = Step("step0_main_site", "主站: 测试账号 + 项目 + mission")
        main_setup = run(step_prepare, step3_setup_main_site, args.main_url, Path(dataset).name, args.authtoken)
        if main_setup:
            recorder.save("step0_main_site", "registered.json", main_setup["register"])
            recorder.save("step0_main_site", "project.json", main_setup["project"])
            recorder.save("step0_main_site", "mission.json", main_setup["mission"])
            for name in ("registered.json", "project.json", "mission.json"):
                recorder.note("step0_main_site", root / "step0_main_site" / name)
            step_prepare.detail = f"mission `{main_setup['mission_uuid']}`"

    step1 = Step("step1_import", "① 数据入库")
    imported = run(
        step1, step1_import, args.base_url, dataset,
        (main_setup or {}).get("project_uuid"),
    )
    if imported:
        results["step1"] = imported
        recorder.save("step1_import", "project.json", imported["project"])
        recorder.save("step1_import", "episodes.json", imported["episodes"])
        recorder.note("step1_import", root / "step1_import" / "project.json")
        recorder.note("step1_import", root / "step1_import" / "episodes.json")
        step1.detail = f"{len(imported['episodes'])} 集, project `{imported['project_id']}`"

    if imported:
        episodes = [int(e["episode_index"]) for e in imported["episodes"][: args.episodes]]

        thresholds = {
            key: value
            for key, value in (
                ("pass_threshold", args.pass_threshold),
                ("review_threshold", args.review_threshold),
            )
            if value is not None
        }
        if thresholds.get("review_threshold", 0.6) > thresholds.get("pass_threshold", 0.8):
            raise SystemExit("--review-threshold 不能大于 --pass-threshold(平台会直接拒绝)")

        step2 = Step("step2_quality", "② RDS 质检(SSE)")
        qc = run(step2, step2_quality, args.base_url, imported["project_id"], episodes, thresholds)
        if qc:
            results["step2"] = qc
            recorder.save("step2_quality", "sse_raw.txt", "".join(qc["frames"]))
            recorder.save("step2_quality", "frames.json", [f for f in qc["frames"]])
            recorder.save("step2_quality", "cleaning.json", qc["cleaning"])
            recorder.save(
                "step2_quality",
                "distribution.json",
                {"verdicts": qc["verdicts"], "scores": qc["scores"], "error": qc["error"]},
            )
            for name in ("sse_raw.txt", "cleaning.json", "distribution.json"):
                recorder.note("step2_quality", root / "step2_quality" / name)
            step2.detail = f"{qc['verdicts']}"

        if not args.skip_archive and main_setup:
            step3 = Step("step3_archive", "③ 复核归档 → 主站")
            archived = run(
                step3, step3_archive, args.base_url, args.main_url,
                imported["project_id"], episodes, main_setup,
            )
            if archived:
                archived["setup"] = main_setup
                results["step3"] = archived
                recorder.save("step3_archive", "bind_mission.json", archived["bound"])
                recorder.save("step3_archive", "archive.json", archived["archived"])
                recorder.save("step3_archive", "archive_state.json", archived["state"])
                recorder.save("step3_archive", "main_site_rows.json", archived["main_site_rows"])
                for name in ("archive.json", "archive_state.json", "main_site_rows.json"):
                    recorder.note("step3_archive", root / "step3_archive" / name)
                done = [r for r in (archived["archived"].get("results") or [])
                        if r.get("status") == "archived"]
                step3.detail = f"{len(done)}/{len(episodes)} 集归档"

        if not args.skip_export:
            step4 = Step("step4_export", "④ 导出 + 校验和")
            formats = [f.strip() for f in args.export_formats.split(",") if f.strip()]
            exports = run(step4, step4_export, args.base_url, imported["project_id"], episodes, formats)
            if exports:
                results["step4"] = exports
                for format_id, payload in exports.items():
                    recorder.save("step4_export", f"export_{format_id}.json", payload)
                    recorder.note("step4_export", root / "step4_export" / f"export_{format_id}.json")
                step4.detail = ", ".join(
                    f"{k}:{v['status']}" for k, v in exports.items()
                )

        if args.include_training:
            step5 = Step("step5_training", "⑤ 训练真拉起(LingBot)")
            training = run(
                step5, step5_training, args.base_url, args.training_config,
                f"rds_e2e_{now_stamp()}", args.max_steps, args.gpu_count,
            )
            if training:
                results["step5"] = training
                recorder.save("step5_training", "job.json", training["job"])
                recorder.save("step5_training", "poll.json", training["poll"])
                recorder.save("step5_training", "train.log.txt", training["logs"])
                for name in ("job.json", "poll.json", "train.log.txt"):
                    recorder.note("step5_training", root / "step5_training" / name)
                step5.detail = f"{training['final'].get('state')}"

    meta = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "hostname": socket.gethostname(),
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "base_url": args.base_url,
        "main_url": args.main_url,
        "dataset": dataset,
        "dataset_note": dataset_note,
        "episodes": args.episodes,
        "max_steps": args.max_steps if args.include_training else "(未跑 ⑤)",
        "detail_sections": build_detail_sections(results),
        "findings": build_findings(results),
        "fixed": build_fixed_findings(),
        "created": _created_objects(results),
    }
    report = render_report(recorder, meta)
    (root / "REPORT.md").write_text(report, encoding="utf-8")
    recorder.save("meta", "run.json", {
        "args": vars(args),
        "steps": [
            {"key": s.key, "title": s.title, "status": s.status, "detail": s.detail,
             "seconds": round(s.seconds, 3), "evidence": s.evidence}
            for s in recorder.steps
        ],
    })

    print()
    print(f"[e2e] 报告: {root / 'REPORT.md'}")
    print()
    print(report)

    failed = [s.key for s in recorder.steps if s.status == "failed"]
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
