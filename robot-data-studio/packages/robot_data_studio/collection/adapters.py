"""Source specific manifest readers for collection tasks."""

from __future__ import annotations

import hashlib
import os
import stat
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath
import boto3

from robot_data_studio.formats.registry import FormatRegistry, UnsupportedDatasetFormat
from robot_data_studio.open_datasets import OpenDatasetService


@dataclass(frozen=True)
class ManifestFile:
    path: str
    size: int
    sha256: str


def read_manifest(root: str | Path) -> list[dict[str, object]]:
    """Enumerate regular files under root; reject symlinks and unsafe relative paths."""
    base = Path(root).expanduser().resolve(strict=True)
    if not base.is_dir():
        raise ValueError(f"Collection source must be a directory: {base}")
    files: list[dict[str, object]] = []
    for path in sorted(base.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"Symbolic links are not allowed in collection sources: {path}")
        if not path.is_file():
            continue
        relative = path.relative_to(base).as_posix()
        _validate_relative_path(relative)
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        files.append(asdict(ManifestFile(relative, path.stat().st_size, digest.hexdigest())))
    return files


def compare_manifests(
    expected: list[dict[str, object]], actual: list[dict[str, object]]
) -> list[dict[str, object]]:
    """Return file-level manifest differences; duplicate paths are always invalid."""
    def indexed(rows: list[dict[str, object]], side: str) -> tuple[dict[str, dict[str, object]], list[dict[str, object]]]:
        by_path: dict[str, dict[str, object]] = {}
        errors: list[dict[str, object]] = []
        for row in rows:
            raw_path = row.get("path")
            try:
                path = _validate_relative_path(raw_path) if isinstance(raw_path, str) else ""
            except ValueError as error:
                errors.append({"path": str(raw_path), "kind": "invalid_path", "message": str(error)})
                continue
            if not path:
                errors.append({"path": str(raw_path), "kind": "invalid_path"})
            elif path in by_path:
                errors.append({"path": path, "kind": "duplicate_path", "side": side})
            else:
                by_path[path] = row
        return by_path, errors

    expected_by_path, errors = indexed(expected, "expected")
    actual_by_path, actual_errors = indexed(actual, "actual")
    errors.extend(actual_errors)
    for path in sorted(expected_by_path.keys() - actual_by_path.keys()):
        errors.append({"path": path, "kind": "missing"})
    for path in sorted(actual_by_path.keys() - expected_by_path.keys()):
        errors.append({"path": path, "kind": "extra"})
    for path in sorted(expected_by_path.keys() & actual_by_path.keys()):
        expected_row = expected_by_path[path]
        actual_row = actual_by_path[path]
        if expected_row.get("size") != actual_row.get("size"):
            errors.append(
                {
                    "path": path,
                    "kind": "size_mismatch",
                    "expected": expected_row.get("size"),
                    "actual": actual_row.get("size"),
                }
            )
        expected_hash = expected_row.get("sha256")
        actual_hash = actual_row.get("sha256")
        if expected_hash is not None and actual_hash is not None and expected_hash != actual_hash:
            errors.append({"path": path, "kind": "sha256_mismatch"})
    return errors


def safe_extract_zip(archive: str | Path, destination: str | Path) -> list[dict[str, object]]:
    """Extract a zip without traversal, links, or special files, then return its manifest."""
    target = Path(destination).expanduser().resolve()
    target.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as bundle:
        for item in bundle.infolist():
            relative = _validate_relative_path(item.filename)
            mode = item.external_attr >> 16
            if stat.S_ISLNK(mode) or (mode and not (stat.S_ISREG(mode) or stat.S_ISDIR(mode))):
                raise ValueError(f"Unsupported special file in archive: {item.filename}")
            output = (target / Path(*PurePosixPath(relative).parts)).resolve()
            if target != output and target not in output.parents:
                raise ValueError(f"Archive entry escapes destination: {item.filename}")
        bundle.extractall(target)
    return read_manifest(target)


class UploadSourceAdapter:
    source_type = "upload"

    def __init__(self, registry: FormatRegistry | None = None) -> None:
        self.registry = registry or FormatRegistry.default()

    def prepare(self, source_ref: dict[str, object]) -> dict[str, object]:
        root = source_ref.get("path")
        if not isinstance(root, str) or not root:
            raise ValueError("upload source requires a local path")
        manifest = read_manifest(root)
        format_id = self.registry.probe_dataset(root)
        if format_id is None:
            raise UnsupportedDatasetFormat(f"Cannot detect dataset format under {root}")
        return {"manifest": manifest, "format": format_id, "path": str(Path(root).resolve())}

    def materialize(
        self,
        files: list[dict[str, object]],
        *,
        endpoint: str,
        bucket: str,
        region: str,
        destination: str | Path,
    ) -> dict[str, object]:
        """Download uploaded objects with their scoped temporary credentials and inspect them."""
        root = Path(destination).expanduser().resolve()
        root.mkdir(parents=True, exist_ok=True)
        for entry in files:
            relative_path = entry.get("relativePath")
            object_key = entry.get("objectKey")
            expected_size = entry.get("size")
            credentials = entry.get("accessCredentials")
            if not isinstance(relative_path, str) or not isinstance(object_key, str):
                raise ValueError("Uploaded object entry requires relativePath and objectKey")
            normalized = _validate_relative_path(relative_path)
            if not isinstance(expected_size, int) or expected_size < 0:
                raise ValueError(f"Invalid uploaded size for {normalized}")
            if not isinstance(credentials, dict):
                raise ValueError(f"Temporary storage credentials are missing for {normalized}")
            credential_values = (
                credentials.get("accessKey"),
                credentials.get("secretKey"),
                credentials.get("sessionToken"),
            )
            if not all(isinstance(value, str) and value for value in credential_values):
                raise ValueError(f"Temporary storage credentials are invalid for {normalized}")
            client = boto3.client(
                "s3",
                endpoint_url=endpoint,
                region_name=region,
                aws_access_key_id=credentials.get("accessKey"),
                aws_secret_access_key=credentials.get("secretKey"),
                aws_session_token=credentials.get("sessionToken"),
            )
            output = (root / Path(*PurePosixPath(normalized).parts)).resolve()
            if root != output and root not in output.parents:
                raise ValueError(f"Uploaded path escapes staging directory: {relative_path}")
            output.parent.mkdir(parents=True, exist_ok=True)
            with output.open("wb") as stream:
                client.download_fileobj(bucket, object_key, stream)
            actual_size = output.stat().st_size
            if actual_size != expected_size:
                output.unlink(missing_ok=True)
                raise ValueError(
                    f"Uploaded size mismatch for {normalized}: expected {expected_size}, got {actual_size}"
                )

        manifest = read_manifest(root)
        extraction_root = root
        if len(manifest) == 1 and manifest[0]["path"].lower().endswith(".zip"):
            extraction_root = root / "extracted"
            safe_extract_zip(root / str(manifest[0]["path"]), extraction_root)
        format_id = self.registry.probe_dataset(str(extraction_root))
        if format_id is None:
            raise UnsupportedDatasetFormat(
                f"Cannot detect dataset format under {extraction_root}"
            )
        metadata = self.registry.open_dataset(str(extraction_root), format_hint=format_id).metadata()
        return {
            "manifest": manifest,
            "path": str(extraction_root),
            "format": format_id,
            "version": metadata.version,
            "total_episodes": metadata.total_episodes,
            "total_frames": metadata.total_frames,
            "fps": float(metadata.fps or 0),
            "robot_type": metadata.robot_type or "",
        }


class ServerPathSourceAdapter:
    source_type = "server_path"

    def __init__(self, registry: FormatRegistry | None = None) -> None:
        self.registry = registry or FormatRegistry.default()

    def prepare(self, source_ref: dict[str, object]) -> dict[str, object]:
        root = source_ref.get("path")
        if not isinstance(root, str) or not root:
            raise ValueError("server_path source requires a path")
        resolved = Path(root).expanduser().resolve(strict=True)
        if not resolved.is_dir():
            raise ValueError(f"Server path must be a directory: {resolved}")
        format_id = self.registry.probe_dataset(str(resolved))
        if format_id is None:
            raise UnsupportedDatasetFormat(f"Cannot detect dataset format under {resolved}")
        return {"manifest": read_manifest(resolved), "format": format_id, "path": str(resolved)}


class OpenDatasetSourceAdapter:
    source_type = "open_dataset"

    def __init__(
        self,
        jobs: OpenDatasetService,
        registry: FormatRegistry | None = None,
    ) -> None:
        self.jobs = jobs
        self.registry = registry or FormatRegistry.default()

    def prepare(self, source_ref: dict[str, object]) -> dict[str, object]:
        job_id = source_ref.get("job_id") or source_ref.get("jobUuid")
        if not isinstance(job_id, str) or not job_id:
            raise ValueError("open_dataset source requires a completed job id")
        try:
            job = self.jobs.job(job_id)
        except KeyError as error:
            raise ValueError(f"Open dataset job does not exist: {job_id}") from error
        if job.get("status") != "succeeded" or not isinstance(job.get("path"), str):
            raise ValueError(f"Open dataset job is not complete: {job_id}")
        root = Path(str(job["path"])).resolve(strict=True)
        if not root.is_dir():
            raise ValueError(f"Open dataset job output is not a directory: {root}")
        format_id = self.registry.probe_dataset(str(root))
        if format_id is None:
            raise UnsupportedDatasetFormat(f"Cannot detect dataset format under {root}")
        return {"manifest": read_manifest(root), "format": format_id, "path": str(root)}


def _validate_relative_path(value: str) -> str:
    normalized = value.replace("\\", "/")
    path = PurePosixPath(normalized)
    if (
        not normalized
        or path.is_absolute()
        or any(part in {"", ".", ".."} for part in path.parts)
        or (path.parts and path.parts[0].endswith(":"))
    ):
        raise ValueError(f"Unsafe relative path: {value!r}")
    if os.path.splitdrive(normalized)[0]:
        raise ValueError(f"Unsafe relative path: {value!r}")
    return path.as_posix()
