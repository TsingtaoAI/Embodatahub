"""Short-lived, scoped access to original episode camera videos.

The media route is intentionally outside the project router: media elements cannot
be relied on to carry the project guard's auth context. Authorization is moved
into a signed URL that is bound to project, episode, and exact camera key.
"""

from __future__ import annotations

import hashlib
import hmac
import mimetypes
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlencode

from pydantic import BaseModel, Field

from robot_data_studio.fs_browse import FsRoots

MEDIA_URL_TTL_SECONDS = 300
SHARED_FILE_BOUNDARY = (
    "Original video files may be shared by multiple episodes; "
    "byte-level episode isolation is not guaranteed."
)
CHUNK_SIZE = 64 * 1024


class VideoUrlRequest(BaseModel):
    camera: str = Field(min_length=1)


class VideoUrlResponse(BaseModel):
    url: str
    camera: str
    expires_at: int
    boundary: str


@dataclass(frozen=True)
class ResolvedVideo:
    path: Path
    camera: str


@dataclass(frozen=True)
class ByteRange:
    start: int
    end: int

    @property
    def length(self) -> int:
        return self.end - self.start + 1


class _Reader(Protocol):
    root: Path

    def episode(self, episode_index: int) -> Any: ...


def signature(
    secret: bytes,
    project_id: str,
    episode_index: int,
    camera: str,
    expires: int,
) -> str:
    """Return an HMAC bound to every authorization dimension of a media URL."""
    payload = f"episode-media\n{project_id}\n{episode_index}\n{camera}\n{expires}"
    return hmac.new(secret, payload.encode(), hashlib.sha256).hexdigest()


def build_media_url(
    secret: bytes,
    project_id: str,
    episode_index: int,
    camera: str,
    *,
    expires: int | None = None,
) -> tuple[str, int]:
    """Build a short-lived same-origin media URL and its expiry timestamp."""
    expires = int(time.time()) + MEDIA_URL_TTL_SECONDS if expires is None else expires
    query = urlencode(
        {
            "project_id": project_id,
            "episode_index": episode_index,
            "camera": camera,
            "exp": expires,
            "sig": signature(secret, project_id, episode_index, camera, expires),
        }
    )
    return f"/api/episode-media?{query}", expires


def verify_signature(
    secret: bytes,
    project_id: str,
    episode_index: int,
    camera: str,
    expires: int,
    supplied: str,
) -> bool:
    """Reject expired or tampered URLs without leaking which check failed."""
    if expires <= int(time.time()) or not supplied:
        return False
    expected = signature(secret, project_id, episode_index, camera, expires)
    return hmac.compare_digest(expected, supplied)


def resolve_video(
    reader: _Reader,
    episode_index: int,
    camera: str,
    fs_roots: FsRoots,
) -> ResolvedVideo:
    """Resolve an exact declared camera key under dataset and filesystem roots.

    Raises KeyError for unknown cameras/episodes, PermissionError for boundary
    escapes, and FileNotFoundError for absent declarations or missing files.
    """
    episode = reader.episode(episode_index)
    video_files = getattr(episode, "video_files", None) or {}
    if not video_files:
        raise FileNotFoundError("Episode declares no camera videos")
    if camera not in video_files:
        raise KeyError(f"Video key {camera!r} not found in episode {episode_index}")

    dataset_root = Path(reader.root).expanduser().resolve()
    candidate = (dataset_root / video_files[camera]).expanduser().resolve()
    if candidate != dataset_root and dataset_root not in candidate.parents:
        raise PermissionError("Camera video resolves outside the dataset root")
    fs_roots.resolve(candidate)
    if not candidate.is_file():
        raise FileNotFoundError(f"Camera video for {camera!r} is missing")
    return ResolvedVideo(path=candidate, camera=camera)


def parse_byte_range(header: str | None, size: int) -> ByteRange | None:
    """Parse a single HTTP byte range; any malformed or unsatisfiable input fails."""
    if header is None:
        return None
    spec = header.strip()
    if not spec.startswith("bytes="):
        raise ValueError("Unsupported range unit")
    values = spec[len("bytes=") :].strip()
    if "," in values:
        raise ValueError("Multiple byte ranges are not supported")
    start_text, separator, end_text = values.partition("-")
    if not separator:
        raise ValueError("Malformed byte range")
    if not start_text:
        suffix = int(end_text)
        if suffix <= 0:
            raise ValueError("Malformed byte range")
        start = max(0, size - suffix)
        end = size - 1
    else:
        start = int(start_text)
        if start < 0:
            raise ValueError("Malformed byte range")
        end = size - 1 if not end_text else int(end_text)
        if end < start:
            raise ValueError("Malformed byte range")
    if size == 0 or start >= size or end >= size:
        raise ValueError("Unsatisfiable byte range")
    return ByteRange(start=start, end=end)


def iter_video_bytes(path: Path, byte_range: ByteRange | None) -> Iterator[bytes]:
    """Stream either the whole file or one bounded byte range."""
    start = 0 if byte_range is None else byte_range.start
    remaining = path.stat().st_size - start if byte_range is None else byte_range.length
    with path.open("rb") as stream:
        stream.seek(start)
        while remaining > 0:
            chunk = stream.read(min(CHUNK_SIZE, remaining))
            if not chunk:
                break
            yield chunk
            remaining -= len(chunk)


def media_type(path: Path) -> str:
    guessed, _ = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream"
