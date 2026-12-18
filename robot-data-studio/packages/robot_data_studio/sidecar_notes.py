"""Read-only discovery and normalization of dataset and episode note sidecars."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, Literal

SIDECAR_FORMATS: Final = ("json", "jsonl", "csv", "tsv", "md")
MAX_SIDECAR_BYTES: Final = 2 * 1024 * 1024
MAX_SIDECAR_RECORDS: Final = 10_000
COMPANION_SCHEMA_VERSION: Final = "dataset-sidecar-notes/v1"
CANONICAL_FIELDS: Final = frozenset(
    {"text", "frame", "start_seconds", "end_seconds", "camera"}
)
_OPTIONAL_FIELDS: Final = ("frame", "start_seconds", "end_seconds", "camera")

SidecarScope = Literal["dataset", "episode"]


@dataclass(frozen=True)
class NoteRecord:
    source_path: str
    source_sha256: str
    scope: SidecarScope
    episode_index: int | None
    format: str
    text: str
    frame: Any | None = None
    start_seconds: Any | None = None
    end_seconds: Any | None = None
    camera: Any | None = None
    extra_fields: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "source_path": self.source_path,
            "source_sha256": self.source_sha256,
            "scope": self.scope,
            "episode_index": self.episode_index,
            "format": self.format,
            "text": self.text,
            "frame": self.frame,
            "start_seconds": self.start_seconds,
            "end_seconds": self.end_seconds,
            "camera": self.camera,
            "extra_fields": dict(self.extra_fields),
        }


@dataclass(frozen=True)
class NoteIssue:
    source_path: str
    reason: str
    line: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "source_path": self.source_path,
            "reason": self.reason,
            "line": self.line,
        }


@dataclass(frozen=True)
class NotesResult:
    notes: tuple[NoteRecord, ...] = ()
    issues: tuple[NoteIssue, ...] = ()


class _PathRejected(ValueError):
    pass


class _ContentError(ValueError):
    pass


@dataclass(frozen=True)
class _Candidate:
    relative_path: Path
    format: str
    scope: SidecarScope
    episode_index: int | None


def _candidates(episode_index: int | None) -> tuple[_Candidate, ...]:
    if episode_index is None:
        return tuple(
            _Candidate(Path(f"notes.{ext}"), ext, "dataset", None)
            for ext in SIDECAR_FORMATS
        )
    return tuple(
        _Candidate(
            Path("notes") / f"episode_{episode_index:06d}.{ext}",
            ext,
            "episode",
            episode_index,
        )
        for ext in SIDECAR_FORMATS
    )


def _validate_candidate(root: Path, relative_path: Path) -> Path:
    if relative_path.is_absolute() or not relative_path.parts:
        raise _PathRejected("sidecar path must be relative")
    if any(part in ("", ".", "..") for part in relative_path.parts):
        raise _PathRejected("sidecar path contains a traversal component")

    current = root
    for part in relative_path.parts:
        current = current / part
        if current.is_symlink():
            raise _PathRejected("sidecar path contains a symlink")

    resolved = current.resolve()
    if resolved != root and root not in resolved.parents:
        raise _PathRejected("sidecar path escapes the dataset root")
    return resolved


def _read_bytes(path: Path) -> tuple[bytes | None, str | None]:
    try:
        metadata = path.stat()
    except OSError as exc:
        return None, f"cannot stat sidecar: {exc}"
    if not stat.S_ISREG(metadata.st_mode):
        return None, "sidecar is not a regular file"
    if metadata.st_size > MAX_SIDECAR_BYTES:
        return None, f"sidecar exceeds {MAX_SIDECAR_BYTES} byte limit"
    try:
        with path.open("rb") as handle:
            data = handle.read(MAX_SIDECAR_BYTES + 1)
    except OSError as exc:
        return None, f"cannot read sidecar: {exc}"
    if len(data) > MAX_SIDECAR_BYTES:
        return None, f"sidecar exceeds {MAX_SIDECAR_BYTES} byte limit"
    return data, None


def _decode_utf8(data: bytes) -> tuple[str | None, str | None]:
    try:
        return data.decode("utf-8"), None
    except UnicodeDecodeError as exc:
        return None, f"invalid UTF-8 at byte {exc.start}"


def _ensure_finite(value: Any, location: str = "$") -> None:
    if isinstance(value, float) and not math.isfinite(value):
        raise _ContentError(f"non-finite number at {location}")
    if isinstance(value, dict):
        for key, item in value.items():
            _ensure_finite(item, f"{location}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _ensure_finite(item, f"{location}[{index}]")


def _reject_json_constant(value: str) -> Any:
    raise _ContentError(f"non-finite number {value}")


def _record_from_mapping(
    mapping: dict[str, Any],
    *,
    source_path: str,
    source_sha256: str,
    scope: SidecarScope,
    episode_index: int | None,
    format_name: str,
    include_all_in_extra: bool,
) -> NoteRecord:
    text_value = mapping.get("text")
    if text_value is not None and not isinstance(text_value, str):
        raise _ContentError("text must be a string")

    optional: dict[str, Any] = {}
    for key in _OPTIONAL_FIELDS:
        if key in mapping and mapping[key] is not None:
            optional[key] = mapping[key]

    if include_all_in_extra:
        extra_fields = {
            str(key): value for key, value in mapping.items() if isinstance(key, str)
        }
    else:
        extra_fields = {
            key: value for key, value in mapping.items() if key not in CANONICAL_FIELDS
        }

    return NoteRecord(
        source_path=source_path,
        source_sha256=source_sha256,
        scope=scope,
        episode_index=episode_index,
        format=format_name,
        text=text_value if isinstance(text_value, str) else "",
        frame=optional.get("frame"),
        start_seconds=optional.get("start_seconds"),
        end_seconds=optional.get("end_seconds"),
        camera=optional.get("camera"),
        extra_fields=extra_fields,
    )


def _parse_json_documents(
    text: str,
    *,
    source_path: str,
    source_sha256: str,
    scope: SidecarScope,
    episode_index: int | None,
    format_name: str,
) -> tuple[list[NoteRecord], list[NoteIssue]]:
    try:
        payload = json.loads(text, parse_constant=_reject_json_constant)
        _ensure_finite(payload)
    except json.JSONDecodeError as exc:
        return [], [
            NoteIssue(source_path, f"invalid JSON: {exc.msg}", line=exc.lineno)
        ]
    except _ContentError as exc:
        return [], [NoteIssue(source_path, f"invalid JSON: {exc}")]

    if isinstance(payload, dict):
        items: list[Any] = [payload]
    elif isinstance(payload, list):
        items = payload
    else:
        return [], [NoteIssue(source_path, "JSON root must be an object or array")]

    if len(items) > MAX_SIDECAR_RECORDS:
        return [], [
            NoteIssue(
                source_path,
                f"sidecar exceeds {MAX_SIDECAR_RECORDS} record limit",
            )
        ]

    records: list[NoteRecord] = []
    issues: list[NoteIssue] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            issues.append(
                NoteIssue(source_path, f"JSON item {index} must be an object")
            )
            continue
        try:
            records.append(
                _record_from_mapping(
                    item,
                    source_path=source_path,
                    source_sha256=source_sha256,
                    scope=scope,
                    episode_index=episode_index,
                    format_name=format_name,
                    include_all_in_extra=False,
                )
            )
        except _ContentError as exc:
            issues.append(NoteIssue(source_path, f"JSON item {index}: {exc}"))
    if issues:
        return [], issues
    return records, []


def _parse_jsonl(
    text: str,
    *,
    source_path: str,
    source_sha256: str,
    scope: SidecarScope,
    episode_index: int | None,
) -> tuple[list[NoteRecord], list[NoteIssue]]:
    records: list[NoteRecord] = []
    issues: list[NoteIssue] = []
    nonblank_count = 0

    for line_number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        nonblank_count += 1
        if nonblank_count > MAX_SIDECAR_RECORDS:
            return [], [
                NoteIssue(
                    source_path,
                    f"sidecar exceeds {MAX_SIDECAR_RECORDS} record limit",
                )
            ]
        try:
            payload = json.loads(stripped, parse_constant=_reject_json_constant)
            _ensure_finite(payload)
        except json.JSONDecodeError as exc:
            issues.append(
                NoteIssue(source_path, f"invalid JSONL: {exc.msg}", line=line_number)
            )
            continue
        except _ContentError as exc:
            issues.append(
                NoteIssue(source_path, f"invalid JSONL: {exc}", line=line_number)
            )
            continue
        if not isinstance(payload, dict):
            issues.append(
                NoteIssue(source_path, "JSONL line must be an object", line=line_number)
            )
            continue
        try:
            records.append(
                _record_from_mapping(
                    payload,
                    source_path=source_path,
                    source_sha256=source_sha256,
                    scope=scope,
                    episode_index=episode_index,
                    format_name="jsonl",
                    include_all_in_extra=False,
                )
            )
        except _ContentError as exc:
            issues.append(NoteIssue(source_path, f"JSONL: {exc}", line=line_number))

    if issues:
        return [], issues
    return records, []


def _parse_delimited(
    text: str,
    *,
    delimiter: str,
    source_path: str,
    source_sha256: str,
    scope: SidecarScope,
    episode_index: int | None,
    format_name: str,
) -> tuple[list[NoteRecord], list[NoteIssue]]:
    reader = csv.DictReader(
        io.StringIO(text, newline=""),
        delimiter=delimiter,
        strict=True,
    )
    try:
        fieldnames = reader.fieldnames
    except csv.Error as exc:
        return [], [
            NoteIssue(
                source_path,
                f"invalid CSV: {exc}",
                line=reader.line_num or 1,
            )
        ]
    if not fieldnames:
        return [], [NoteIssue(source_path, "CSV header is missing")]
    if any(not isinstance(name, str) or not name.strip() for name in fieldnames):
        return [], [NoteIssue(source_path, "CSV header contains an empty column name")]
    if len(set(fieldnames)) != len(fieldnames):
        return [], [NoteIssue(source_path, "CSV header contains duplicate column names")]

    records: list[NoteRecord] = []
    issues: list[NoteIssue] = []
    try:
        for row in reader:
            line_number = reader.line_num
            if any(key is None for key in row) or any(
                value is None for value in row.values()
            ):
                issues.append(
                    NoteIssue(
                        source_path,
                        "CSV row has a different column count than the header",
                        line=line_number,
                    )
                )
                continue
            if len(records) + len(issues) >= MAX_SIDECAR_RECORDS:
                return [], [
                    NoteIssue(
                        source_path,
                        f"sidecar exceeds {MAX_SIDECAR_RECORDS} record limit",
                    )
                ]
            try:
                records.append(
                    _record_from_mapping(
                        row,
                        source_path=source_path,
                        source_sha256=source_sha256,
                        scope=scope,
                        episode_index=episode_index,
                        format_name=format_name,
                        include_all_in_extra=True,
                    )
                )
            except _ContentError as exc:
                issues.append(NoteIssue(source_path, str(exc), line=line_number))
    except csv.Error as exc:
        return [], [
            NoteIssue(
                source_path,
                f"invalid CSV: {exc}",
                line=reader.line_num + 1,
            )
        ]

    if issues:
        return [], issues
    return records, []


def _parse_candidate(
    candidate: _Candidate,
    data: bytes,
    *,
    source_path: str,
    source_sha256: str,
) -> tuple[list[NoteRecord], list[NoteIssue]]:
    text, decode_issue = _decode_utf8(data)
    if decode_issue is not None or text is None:
        return [], [NoteIssue(source_path, decode_issue or "invalid UTF-8")]

    if candidate.format == "json":
        return _parse_json_documents(
            text,
            source_path=source_path,
            source_sha256=source_sha256,
            scope=candidate.scope,
            episode_index=candidate.episode_index,
            format_name=candidate.format,
        )
    if candidate.format == "jsonl":
        return _parse_jsonl(
            text,
            source_path=source_path,
            source_sha256=source_sha256,
            scope=candidate.scope,
            episode_index=candidate.episode_index,
        )
    if candidate.format in ("csv", "tsv"):
        return _parse_delimited(
            text,
            delimiter="," if candidate.format == "csv" else "\t",
            source_path=source_path,
            source_sha256=source_sha256,
            scope=candidate.scope,
            episode_index=candidate.episode_index,
            format_name=candidate.format,
        )
    return [
        NoteRecord(
            source_path=source_path,
            source_sha256=source_sha256,
            scope=candidate.scope,
            episode_index=candidate.episode_index,
            format="md",
            text=text,
        )
    ], []


def load_sidecar_notes(
    root: Path, *, episode_index: int | None = None
) -> NotesResult:
    """Read one scope of sidecar notes from a dataset root without mutating it."""

    dataset_root = Path(root).expanduser().resolve()
    notes: list[NoteRecord] = []
    issues: list[NoteIssue] = []

    for candidate in _candidates(episode_index):
        relative_path = candidate.relative_path
        source_path = relative_path.as_posix()
        candidate_path = dataset_root / relative_path
        if not (candidate_path.exists() or candidate_path.is_symlink()):
            continue
        try:
            resolved = _validate_candidate(dataset_root, relative_path)
        except _PathRejected as exc:
            issues.append(NoteIssue(source_path, str(exc)))
            continue

        data, read_issue = _read_bytes(resolved)
        if read_issue is not None or data is None:
            issues.append(NoteIssue(source_path, read_issue or "cannot read sidecar"))
            continue

        records, parse_issues = _parse_candidate(
            candidate,
            data,
            source_path=source_path,
            source_sha256=hashlib.sha256(data).hexdigest(),
        )
        if parse_issues:
            issues.extend(parse_issues)
            continue
        notes.extend(records)

    issues.sort(key=lambda issue: (issue.source_path, issue.line or 0, issue.reason))
    return NotesResult(notes=tuple(notes), issues=tuple(issues))


def load_export_sidecar_notes(
    root: Path, *, episode_index: int
) -> NotesResult:
    """Combine dataset-scope and current-episode notes for an episode export."""

    dataset = load_sidecar_notes(root)
    episode = load_sidecar_notes(root, episode_index=episode_index)
    return NotesResult(
        notes=dataset.notes + episode.notes,
        issues=dataset.issues + episode.issues,
    )


def build_companion_payload(result: NotesResult) -> dict[str, Any]:
    return {
        "schema_version": COMPANION_SCHEMA_VERSION,
        "notes": [note.as_dict() for note in result.notes],
        "issues": [issue.as_dict() for issue in result.issues],
    }
