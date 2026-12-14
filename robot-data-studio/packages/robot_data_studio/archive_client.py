"""把质检通过的 episode 归档进主站对象存储。

链路三步, 缺一不可:

1. ``POST /files/temporaryAccess`` —— ``file_entity`` 行就是在这一步诞生的
   (``state=UPLOADING``), 同时换来一组限定到该 key 的 STS 临时凭证。
   复用它而不是自己 INSERT, 是为了白拿主站的审计、权限与清理。
2. boto3 PUT 字节。**S3 object key 必须等于返回的 ``fileUUID``**(无扩展名)——
   STS 策略把权限收在 ``<bucket>/<uuid>*`` 上, key 写错直接 403。
3. ``POST /files/upload/confirm`` —— 置 ``state=OK``、记 md5、入队做 ingestion。

**S3 端点不在第 1 步的返回里**, 只能自己从环境变量拼(见 :func:`resolve_s3_endpoint`)。

与 ``identity.py`` 的「永不抛」相反: 本模块把失败原样抛给调用方, 由 ``ProjectService``
转成 per-episode 的 failed 记录显示给用户 —— 归档是用户主动发起、结果要看的操作,
静默吞掉等于骗人。凭证一律不进日志、不进异常消息。
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.parse import quote

from robot_data_studio.identity import nestjs_request

logger = logging.getLogger(__name__)

DEFAULT_S3_ENDPOINT = "http://127.0.0.1:9000"
DEFAULT_S3_PORT = "9000"
DEFAULT_S3_REGION = "us-east-1"

# 主站文件名上限(见 packages/validation/src/filename.validation.ts)。
MAX_FILENAME_LENGTH = 50
# 同一处正则还要求点号前至少 3 个字符。
MIN_FILENAME_STEM = 3
# 主站文件名正则只认 [\w\-.()] 且 \w 是 ASCII —— 中文一律换成下划线。
_UNSAFE_FILENAME_CHARS = re.compile(r"[^A-Za-z0-9_\-.()]")
_HAS_ALNUM = re.compile(r"[A-Za-z0-9]")


class ArchiveTransportError(RuntimeError):
    """归档链路中任何一步失败。消息里绝不含凭证。"""


@dataclass(frozen=True)
class TemporaryAccess:
    bucket: str
    file_name: str
    file_uuid: str
    access_key: str
    secret_key: str
    session_token: str | None


def resolve_s3_endpoint() -> str:
    """RDS 自己得知道 S3 端点该连哪。

    ``S3_ENDPOINT`` 是发给浏览器的地址(公网/内网), 服务端不能用; 这里只认内部端点。
    宿主机运行时用 localhost; Docker 容器内改用 SeaweedFS 服务名。
    """
    raw = (
        os.environ.get("RDS_S3_ENDPOINT")
        or os.environ.get("S3_ENDPOINT_INTERNAL")
        or ""
    ).strip()
    if not raw:
        raw = (
            "http://seaweedfs:9000"
            if Path("/.dockerenv").exists()
            else DEFAULT_S3_ENDPOINT
        )
    scheme, separator, rest = raw.partition("://")
    if not separator:
        scheme, rest = "http", raw
    host, slash, tail = rest.partition("/")
    if ":" not in host:
        host = f"{host}:{DEFAULT_S3_PORT}"
    return f"{scheme}://{host}{slash}{tail}"


def resolve_s3_region() -> str:
    return (
        os.environ.get("RDS_S3_REGION")
        or os.environ.get("S3_REGION")
        or DEFAULT_S3_REGION
    )


def make_filename(dataset_name: str, episode_index: int) -> str:
    """``<数据集名>_ep000017.hdf5``。

    刻意用数据集名而不是 RDS 的 project_id: 后者是每次导入随机生成的
    (``Project(id=uuid4().hex[:12])``), 换个名字就等于在数据表里堆重复行。
    数据集名稳定 ⇒ 重新导入后重传是**覆盖同一行**, 幂等。
    """
    suffix = f"_ep{episode_index:06d}.hdf5"
    stem = _filename_stem(dataset_name)
    budget = MAX_FILENAME_LENGTH - len(suffix)
    if len(stem) > budget:
        digest = hashlib.sha256(stem.encode("utf-8")).hexdigest()[:6]
        stem = f"{stem[: budget - 7]}_{digest}"
    return f"{stem}{suffix}"


def _filename_stem(dataset_name: str) -> str:
    cleaned = _UNSAFE_FILENAME_CHARS.sub("_", dataset_name.strip()).strip("_-.")
    if len(cleaned) >= MIN_FILENAME_STEM and _HAS_ALNUM.search(cleaned):
        return cleaned
    # 名字太短或整段被过滤掉(比如纯中文): 退化成原名的稳定哈希, 仍可跨导入复用。
    return f"ds_{hashlib.sha256(dataset_name.encode('utf-8')).hexdigest()[:8]}"


def file_md5_base64(path: Path) -> str:
    """主站 confirm 收的是 md5 的 base64 —— 和 CLI / 前端的约定一致。"""
    digest = hashlib.md5()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return base64.b64encode(digest.digest()).decode("ascii")


def list_missions(project_uuid: str, token: str) -> list[dict[str, str]]:
    """某个项目下的 mission 列表(``{uuid, name}``)。"""
    payload = nestjs_request(
        "GET",
        f"/mission/filteredMinimal?uuid={quote(project_uuid)}&take=200&skip=0",
        token=token,
    )
    if not isinstance(payload, dict):
        return []
    data = payload.get("data")
    if not isinstance(data, list):
        return []
    return [
        {"uuid": str(item["uuid"]), "name": str(item.get("name") or "")}
        for item in data
        if isinstance(item, dict) and item.get("uuid")
    ]


def list_projects(token: str, *, take: int = 200) -> list[dict[str, str]]:
    """Projects visible to the authenticated user for destination selection."""
    payload = nestjs_request("GET", f"/projects?take={max(1, min(take, 500))}&skip=0", token=token)
    if not isinstance(payload, dict):
        return []
    data = payload.get("data")
    if not isinstance(data, list):
        return []
    return [
        {"uuid": str(item["uuid"]), "name": str(item.get("name") or "")}
        for item in data
        if isinstance(item, dict) and item.get("uuid")
    ]


def request_temporary_access(
    filenames: list[str],
    mission_uuid: str,
    token: str,
    *,
    source: str = "RDS",
) -> dict[str, TemporaryAccess | str]:
    """为每个文件名换一组临时上传凭证。

    返回 ``{filename: TemporaryAccess}``; 失败的文件映射到**错误字符串**。

    失败是逐项的: 服务端对不合法的名字不回错误码, 而是在该项上带 ``error``
    且 ``accessCredentials`` 为 null。整体 409(同名文件已存在)也在这里摊平成
    逐项错误, 调用方只需面对一种形状。
    """
    if not filenames:
        return {}
    try:
        payload = nestjs_request(
            "POST",
            "/files/temporaryAccess",
            token=token,
            body={
                "filenames": filenames,
                "missionUUID": mission_uuid,
                "source": source,
            },
        )
    except HTTPError as error:
        return _spread_error(filenames, error)

    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list):
        return {name: "temporaryAccess 返回体里没有 data 列表" for name in filenames}

    by_name: dict[str, dict] = {
        str(item.get("fileName")): item
        for item in data
        if isinstance(item, dict) and item.get("fileName")
    }
    results: dict[str, TemporaryAccess | str] = {}
    for name in filenames:
        item = by_name.get(name)
        if item is None:
            results[name] = "服务端未返回该文件的结果"
            continue
        credentials = item.get("accessCredentials")
        if (
            item.get("error")
            or not isinstance(credentials, dict)
            or not item.get("fileUUID")
            or not item.get("bucket")
        ):
            results[name] = str(item.get("error") or "temporaryAccess 未返回可用凭证")
            continue
        session_token = credentials.get("sessionToken")
        results[name] = TemporaryAccess(
            bucket=str(item["bucket"]),
            file_name=name,
            file_uuid=str(item["fileUUID"]),
            access_key=str(credentials.get("accessKey") or ""),
            secret_key=str(credentials.get("secretKey") or ""),
            session_token=str(session_token) if session_token else None,
        )
    return results


def _spread_error(filenames: list[str], error: HTTPError) -> dict[str, str]:
    """把一次整体失败摊成逐项错误。409 会在 body 的 errors[] 里逐项给原因。"""
    detail = f"HTTP {error.code}"
    per_file: dict[str, str] = {}
    try:
        raw = error.read().decode("utf-8", errors="replace")
    except OSError:
        raw = ""
    body: object = None
    if raw:
        try:
            body = json.loads(raw)
        except ValueError:
            body = None
    if isinstance(body, dict):
        message = body.get("message")
        if isinstance(message, list):
            message = "; ".join(str(entry) for entry in message)
        if message:
            detail = f"HTTP {error.code}: {message}"
        errors = body.get("errors")
        if isinstance(errors, list):
            for entry in errors:
                if isinstance(entry, dict) and entry.get("filename"):
                    per_file[str(entry["filename"])] = str(entry.get("error") or detail)
    return {name: per_file.get(name, detail) for name in filenames}


def put_object(local_path: Path, access: TemporaryAccess) -> str:
    """PUT 到 SeaweedFS, 返回 md5(base64)。key 就是 ``fileUUID``, 无扩展名。"""
    try:
        import boto3
        from botocore.config import Config
    except ImportError as error:  # 归档依赖 boto3, 但它不是本包的声明依赖
        raise ArchiveTransportError(f"缺少 boto3, 无法上传: {error}") from error

    client = boto3.client(
        "s3",
        endpoint_url=resolve_s3_endpoint(),
        region_name=resolve_s3_region(),
        aws_access_key_id=access.access_key,
        aws_secret_access_key=access.secret_key,
        aws_session_token=access.session_token,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            # SeaweedFS 不认新版 boto3 默认的全量 CRC 校验, 关掉免得上传被拒。
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
            retries={"max_attempts": 3},
        ),
    )
    md5 = file_md5_base64(local_path)
    try:
        client.upload_file(str(local_path), access.bucket, access.file_uuid)
    except Exception as error:  # boto3 的异常谱系很宽, 一律转成本模块的错误类型
        raise ArchiveTransportError(f"上传对象失败: {error}") from error
    return md5


def confirm_upload(
    file_uuid: str,
    md5: str,
    token: str,
    *,
    source: str = "RDS",
    metadata: Mapping[str, Any] | None = None,
) -> None:
    """Confirm an upload, optionally attaching provenance metadata.

    The existing ``uuid``/``md5``/``source`` fields are always sent; provenance
    fields are additive so older consumers keep working.
    """
    body: dict[str, Any] = {"uuid": file_uuid, "md5": md5, "source": source}
    if metadata:
        body.update(metadata)
    nestjs_request("POST", "/files/upload/confirm", token=token, body=body)


def find_file_uuid(mission_uuid: str, filename: str, token: str) -> str | None:
    """按 (mission, 文件名) 找现有文件。404 当作「没有」。"""
    try:
        payload = nestjs_request(
            "GET",
            f"/files/oneByName?uuid={quote(mission_uuid)}&filename={quote(filename)}",
            token=token,
        )
    except HTTPError as error:
        if error.code == 404:
            return None
        raise
    if isinstance(payload, dict) and payload.get("uuid"):
        return str(payload["uuid"])
    return None


def delete_files(uuids: list[str], mission_uuid: str, token: str) -> None:
    """软删(释放 ``(filename, missionUuid)`` 唯一索引), 重传前用来清掉旧行。"""
    if not uuids:
        return
    nestjs_request(
        "POST",
        "/files/deleteMultiple",
        token=token,
        body={"uuids": uuids, "missionUUID": mission_uuid},
    )


def cancel_upload(uuids: list[str], mission_uuid: str, token: str) -> None:
    """收拾 PUT 失败留下的 ``UPLOADING`` 孤儿行。"""
    if not uuids:
        return
    nestjs_request(
        "POST",
        "/files/cancelUpload",
        token=token,
        body={"uuids": uuids, "missionUuid": mission_uuid},
    )
