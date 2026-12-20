"""Trust-boundary adapters for dataset provenance and export confirmation.

This module is deliberately stdlib-only apart from the isolated audit domain. It
validates external declarations before persistence and turns export selections
into a policy-backed, re-verifiable decision. Storage/API modules own their own
inputs; no policy rule is duplicated here.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from ..audit import policy, provenance

__all__ = [
    "ExportDecision",
    "ProvenanceBinding",
    "build_export_decision",
    "load_provenance_binding",
    "persist_provenance_binding",
    "validate_upload_declaration",
]

# Legacy rows have no artifact and therefore no real content hash. Digest input
# still needs a stable value; this marker is never written back as provenance.
LEGACY_PROVENANCE_HASH = "0" * 64
_AUDIT_ID_PATTERN = re.compile(r"[A-Za-z0-9._-]+")


@dataclass(frozen=True)
class ProvenanceBinding:
    origin: str
    provenanceRef: str
    provenanceSha256: str
    document: dict[str, Any]


@dataclass(frozen=True)
class ExportDecision:
    allowed: bool
    reasons: tuple[str, ...]
    requires_confirmation: bool
    audit: dict[str, Any] | None = None
    audit_ref: str | None = None
    selection_digest: str | None = None

    @property
    def digest(self) -> str | None:
        return self.selection_digest

    @property
    def audit_id(self) -> str | None:
        return self.audit["audit_id"] if self.audit else None


def _unique(values: Iterable[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return tuple(result)


def _canonical_bytes(document: Mapping[str, Any]) -> bytes:
    return json.dumps(
        document, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def _document_digest(document: Mapping[str, Any]) -> str:
    return hashlib.sha256(_canonical_bytes(document)).hexdigest()


def _is_sha256(value: object) -> bool:
    return isinstance(value, str) and provenance.DIGEST_PATTERN.fullmatch(value) is not None


def _artifact_dir(artifact_dir: Path | str | None) -> Path:
    raw = artifact_dir
    if raw is None:
        raw = os.environ.get("RDS_PROVENANCE_ARTIFACT_DIR", ".rds-provenance")
    return Path(raw).expanduser().resolve()


def _persist_json(path: Path, document: Mapping[str, Any]) -> Path:
    """Write a content-addressed artifact once; never overwrite validated bytes."""
    payload = _canonical_bytes(document)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as handle:
            handle.write(payload)
    except FileExistsError:
        if path.read_bytes() != payload:
            raise ValueError(f"provenance artifact is immutable: {path}") from None
    return path


def _profile_rejection_dir(artifact_dir: Path | str | None) -> Path:
    return _artifact_dir(artifact_dir) / "profile-rejections"


def _persist_profile_rejection(
    raw_document: Mapping[str, Any],
    artifact_dir: Path | str | None,
    document_ref: str,
    unsupported: provenance.UnsupportedProvenanceProfile,
) -> Path:
    if not isinstance(document_ref, str) or not document_ref.strip():
        raise ValueError("document_ref: must be a non-empty string")
    rejected_at = datetime.now(UTC)
    record = {
        "record_type": provenance.PROFILE_REJECTION_RECORD_TYPE,
        "record_id": uuid4().hex,
        "document_ref": document_ref,
        "content_sha256": _document_digest(raw_document),
        "profile": unsupported.profile,
        "declaration": dict(unsupported.declaration),
        "reason": str(provenance.UnsupportedProvenanceProfileError(unsupported)),
        "rejected_at": rejected_at.isoformat(timespec="seconds"),
    }
    typed = provenance.validate_provenance_profile_rejection(record)
    payload = _canonical_bytes(asdict(typed))
    filename = f"{rejected_at.strftime('%Y%m%dT%H%M%S%fZ')}-{typed.record_id}.json"
    path = _profile_rejection_dir(artifact_dir) / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as handle:
        handle.write(payload)
    return path


def _reject_unsupported_profile(
    raw_document: Mapping[str, Any],
    artifact_dir: Path | str | None,
    document_ref: str,
) -> None:
    unsupported = provenance.detect_unsupported_provenance_profile(raw_document)
    if unsupported is None:
        return
    _persist_profile_rejection(raw_document, artifact_dir, document_ref, unsupported)
    raise provenance.UnsupportedProvenanceProfileError(unsupported)


def _parse_object(value: object, field: str, reasons: list[str]) -> dict[str, Any] | None:
    if value is None:
        return None
    raw: object = value
    if isinstance(value, str):
        try:
            raw = json.loads(value)
        except json.JSONDecodeError as error:
            reasons.append(f"{field}: invalid JSON ({error.msg} at column {error.colno})")
            return None
    if not isinstance(raw, Mapping):
        reasons.append(f"{field}: must be a JSON object")
        return None
    return dict(raw)


def _parse_signals(
    value: object, field: str, reasons: list[str]
) -> dict[str, str]:
    raw = _parse_object(value, field, reasons)
    if raw is None:
        return {}
    declarations: dict[str, str] = {}
    for signal, derivation in raw.items():
        path = f"{field}.{signal}"
        if not isinstance(signal, str) or not signal:
            reasons.append(f"{path}: signal path must be a non-empty string")
            continue
        if not isinstance(derivation, str) or derivation not in provenance.DERIVATIONS:
            reasons.append(
                f"{path}: must be one of {', '.join(provenance.DERIVATIONS)}"
            )
            continue
        declarations[signal] = derivation
    return declarations


def _typed_asset(
    raw: Mapping[str, Any], field: str, reasons: list[str]
) -> provenance.AssetProvenance | None:
    try:
        typed = policy.validate_provenance_document(dict(raw))
    except ValueError as error:
        reasons.append(f"{field}: {error}")
        return None
    if not isinstance(typed, provenance.AssetProvenance):
        reasons.append(f"{field}: must be an AssetProvenance document")
        return None
    return typed


def _asset_payload(typed: provenance.AssetProvenance) -> dict[str, Any]:
    document: dict[str, Any] = {
        "schema_version": typed.schema_version,
        "asset_type": typed.asset_type,
        "asset_id": typed.asset_id,
        "source": typed.source.value,
    }
    if typed.profile == "v2":
        document["profile"] = provenance.V2_PROFILE_ID
    if typed.source.value in provenance.SYNTHETIC_ORIGINS:
        document["generators"] = [
            {
                "name": generator.name,
                "version": generator.version,
                "asset_refs": list(generator.asset_refs),
            }
            for generator in typed.generators
        ]
    signals: list[dict[str, Any]] = []
    for signal in typed.signals:
        entry: dict[str, Any] = {
            "signal": signal.signal,
            "derivation": signal.derivation.value,
        }
        if signal.derivation is provenance.SignalDerivation.DISTILLED:
            if signal.producer is not None:
                entry["producer"] = asdict(signal.producer)
            entry["teacher_dataset_refs"] = list(signal.teacher_dataset_refs)
            entry["calibration_refs"] = list(signal.calibration_refs)
            if signal.human_review_status is not None:
                entry["human_review_status"] = signal.human_review_status.value
        signals.append(entry)
    document["signals"] = signals
    return document


def _inline_real_document(
    asset_id: str, declarations: Mapping[str, str]
) -> dict[str, Any]:
    return {
        "schema_version": provenance.SCHEMA_VERSION,
        "asset_type": "dataset",
        "asset_id": asset_id,
        "source": provenance.AssetOrigin.REAL.value,
        "signals": [
            {"signal": signal, "derivation": derivation}
            for signal, derivation in sorted(declarations.items())
        ],
    }


def validate_upload_declaration(
    origin: str,
    provenance_json: str | Mapping[str, Any] | None = None,
    signals_json: str | Mapping[str, Any] | None = None,
    asset_id: str = "dataset",
    *,
    artifact_dir: Path | str | None = None,
    document_ref: str = "provenance_json",
) -> ProvenanceBinding:
    """Validate an external ingestion declaration and persist its provenance.

    Synthetic/mixed declarations must bring a valid document. A real asset may
    declare only recorded signals inline; the service creates the versioned
    artifact from that explicit declaration. `unclassified` is read-only and
    cannot be declared here.
    """
    reasons: list[str] = []
    if not isinstance(asset_id, str) or not asset_id:
        reasons.append("asset_id: must be a non-empty string")
        asset_id = "dataset"

    raw_document = _parse_object(provenance_json, "provenance_json", reasons)
    if raw_document is not None:
        _reject_unsupported_profile(raw_document, artifact_dir, document_ref)
    declarations = _parse_signals(signals_json, "signals_json", reasons)

    typed: provenance.AssetProvenance | None = None
    if raw_document is not None:
        typed = _typed_asset(raw_document, "provenance_json", reasons)
        if typed is not None:
            if typed.asset_type != "dataset":
                # 上传的东西就是一个数据集: 声明若自称 episode, 它的 asset_id 又会
                # 和集索引对不上, 认领到项目后就永远查不到 —— 在边界上说清楚。
                reasons.append(
                    "provenance_json.asset_type: must be 'dataset' for a dataset upload"
                )
            if typed.asset_id != asset_id:
                reasons.append(
                    f"provenance_json.asset_id: must match asset_id {asset_id!r}"
                )
            if typed.source.value != origin:
                reasons.append(
                    f"provenance_json.source: must match declared origin {origin!r}"
                )

    if origin == provenance.AssetOrigin.UNCLASSIFIED.value:
        reasons.append(
            "origin: 'unclassified' is a legacy read value and cannot be declared"
        )
    elif origin not in provenance.NEW_ORIGINS:
        reasons.append(
            f"origin: must be one of {', '.join(provenance.NEW_ORIGINS)}"
        )

    if origin in provenance.SYNTHETIC_ORIGINS and raw_document is None:
        reasons.append(
            "provenance_json: required for synthetic/mixed declarations "
            "with generator identity, version and covered assets"
        )
    if origin == provenance.AssetOrigin.REAL.value and raw_document is None:
        if not declarations:
            reasons.append(
                "signals_json: required for real declarations without a provenance "
                "document; signal derivation is not inferred from origin"
            )
        for signal, derivation in declarations.items():
            if derivation != policy.RECORDED:
                reasons.append(
                    f"signals_json.{signal}: real inline declarations must be "
                    "'recorded'; supply provenance_json for other derivations"
                )

    document_for_policy = raw_document
    if document_for_policy is None and origin == provenance.AssetOrigin.REAL.value:
        document_for_policy = _inline_real_document(asset_id, declarations)
    if document_for_policy is not None:
        checked = policy.validate_ingestion_declaration(
            origin,
            [{"episode_id": asset_id, "origin": origin}],
            provenance_document=document_for_policy,
            signal_declarations=declarations or None,
        )
        reasons.extend(checked.reasons)

    if reasons:
        raise ValueError("; ".join(_unique(reasons)))
    if typed is None and origin != provenance.AssetOrigin.REAL.value:
        raise ValueError("origin: provenance document is required for this declaration")

    document = _asset_payload(typed) if typed is not None else document_for_policy
    if not isinstance(document, dict):
        raise ValueError("provenance_document: no validated document is available")  # noqa: TRY004 - v1 validation contract
    final_typed = policy.validate_provenance_document(document)
    if not isinstance(final_typed, provenance.AssetProvenance):
        raise ValueError("provenance_document: must be an AssetProvenance document")  # noqa: TRY004 - v1 validation contract
    document = _asset_payload(final_typed)

    digest = _document_digest(document)
    path = _persist_json(_artifact_dir(artifact_dir) / f"{digest}.json", document)
    return ProvenanceBinding(
        origin=final_typed.source.value,
        provenanceRef=str(path),
        provenanceSha256=digest,
        document=document,
    )


def persist_provenance_binding(
    document: Mapping[str, Any],
    artifact_dir: Path | str,
    *,
    document_ref: str = "provenance_document",
) -> ProvenanceBinding:
    """Persist an already validated document as a content-addressed artifact.

    Used when a validated declaration is adopted into another scope (for example
    the project created from an uploaded dataset). The document is revalidated
    here; its digest is the filename, so ``provenance_index`` can resolve it.
    """
    if isinstance(document, Mapping):
        _reject_unsupported_profile(dict(document), artifact_dir, document_ref)
    typed = policy.validate_provenance_document(dict(document))
    if not isinstance(typed, provenance.AssetProvenance):
        raise ValueError("provenance_document: must be an AssetProvenance document")  # noqa: TRY004 - v1 validation contract
    payload = _asset_payload(typed)
    digest = _document_digest(payload)
    path = _persist_json(_artifact_dir(artifact_dir) / f"{digest}.json", payload)
    return ProvenanceBinding(
        origin=typed.source.value,
        provenanceRef=str(path),
        provenanceSha256=digest,
        document=payload,
    )


def load_provenance_binding(
    ref: Path | str, sha256: str
) -> ProvenanceBinding | None:
    """Load a provenance artifact only when its content still matches the hash."""
    if not _is_sha256(sha256):
        return None
    try:
        path = Path(ref)
        raw = path.read_bytes()
    except (OSError, TypeError, ValueError):
        return None
    try:
        document = json.loads(raw.decode("utf-8"))
        typed = policy.validate_provenance_document(document)
    except (UnicodeDecodeError, ValueError, TypeError):
        return None
    if not isinstance(typed, provenance.AssetProvenance) or not isinstance(document, dict):
        return None
    if not hmac.compare_digest(_document_digest(document), sha256):
        return None
    return ProvenanceBinding(
        origin=typed.source.value,
        provenanceRef=str(path),
        provenanceSha256=sha256,
        document=document,
    )


def _selection_and_digest(
    episodes: Sequence[Mapping[str, Any]], destination: str, reasons: list[str]
) -> tuple[list[dict[str, str]], str | None]:
    entries: list[dict[str, str]] = []
    for index, episode in enumerate(episodes):
        path = f"episodes[{index}]"
        if not isinstance(episode, Mapping):
            reasons.append(f"{path}: must be a mapping")
            continue
        episode_id = episode.get("episode_id")
        origin = episode.get("origin")
        provenance_hash = episode.get("provenance_sha256")
        valid = True
        if not isinstance(episode_id, str) or not episode_id:
            reasons.append(f"{path}.episode_id: must be a non-empty string")
            valid = False
        if origin not in provenance.READ_ORIGINS:
            reasons.append(
                f"{path}.origin: must be one of {', '.join(provenance.READ_ORIGINS)}"
            )
            valid = False
        if provenance_hash is None:
            provenance_hash = LEGACY_PROVENANCE_HASH
        if not _is_sha256(provenance_hash):
            reasons.append(f"{path}.provenance_sha256: must be a SHA-256 hex string or null")
            valid = False
        if valid:
            entries.append(
                {
                    "episode_id": episode_id,
                    "origin": origin,
                    "provenance_sha256": provenance_hash,
                }
            )
    if not entries:
        reasons.append("episodes: no valid selected episode for export confirmation")
        return entries, None

    digest = provenance.selection_digest(
        episode_ids=[item["episode_id"] for item in entries],
        origins=[item["origin"] for item in entries],
        provenance_hashes=[item["provenance_sha256"] for item in entries],
        destination=destination,
    )
    verified = policy.verify_selection_digest(
        {"episodes": entries, "destination": destination}, digest
    )
    if not verified.allowed:
        reasons.extend(verified.reasons)
        return entries, None
    return entries, digest


def _audit_dir(artifact_root: Path | str) -> Path:
    return Path(artifact_root).expanduser().resolve() / "provenance" / "export-audits"


def _audit_file(audit_dir: Path, audit_id: str) -> Path:
    return audit_dir / f"{audit_id}.json"


def _load_audit(audit_dir: Path, audit_id: str) -> tuple[dict[str, Any], Path] | None:
    path = _audit_file(audit_dir, audit_id)
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        typed = policy.validate_provenance_document(document)
    except (OSError, UnicodeDecodeError, ValueError, TypeError):
        return None
    if not isinstance(typed, provenance.MixedExportAudit) or not isinstance(document, dict):
        return None
    return document, path


def build_export_decision(
    episodes: Iterable[Mapping[str, Any]],
    required_signals: Iterable[str],
    *,
    confirm_non_real: bool,
    actor_id: str | None,
    destination: str,
    artifact_root: Path | str,
    audit_id: str | None = None,
) -> ExportDecision:
    """Decide whether a selection may be exported and bind any confirmation."""
    reasons: list[str] = []
    try:
        episode_list = list(episodes)
    except TypeError:
        reasons.append("episodes: must be an iterable of mappings")
        episode_list = []
    if not episode_list:
        reasons.append("episodes: must contain at least one selected episode")

    destination_value = destination.strip() if isinstance(destination, str) else ""
    if not destination_value:
        reasons.append("destination: must be a non-empty string")

    non_real = policy.is_non_real_export(episode_list, required_signals)
    if not non_real:
        return ExportDecision(
            allowed=not reasons,
            reasons=tuple(_unique(reasons)),
            requires_confirmation=False,
        )

    gate = policy.check_real_only_selection(
        episode_list, required_signals, operation="export"
    )
    confirmation_reasons: list[str] = []
    if not confirm_non_real:
        confirmation_reasons.append(
            "confirmation: non-real export requires confirm_non_real_export=true"
        )
    actor = actor_id.strip() if isinstance(actor_id, str) else ""
    if not actor:
        confirmation_reasons.append(
            "confirmation: actor_id is required for a non-real export"
        )
    if reasons or confirmation_reasons:
        return ExportDecision(
            False,
            tuple(_unique([*reasons, *confirmation_reasons, *gate.reasons])),
            True,
        )

    try:
        root = Path(artifact_root).expanduser().resolve()
    except (TypeError, ValueError):
        return ExportDecision(
            False, ("artifact_root: must be a filesystem path",), True
        )
    audit_dir = _audit_dir(root)
    if audit_id is not None and (
        not isinstance(audit_id, str) or _AUDIT_ID_PATTERN.fullmatch(audit_id) is None
    ):
        return ExportDecision(
            False,
            ("audit_id: must contain only letters, digits, '.', '_' or '-'",),
            True,
        )

    entries, digest = _selection_and_digest(
        episode_list, destination_value, reasons
    )
    if not digest:
        return ExportDecision(False, tuple(_unique(reasons)), True)

    selection = {"episodes": entries, "destination": destination_value}
    if audit_id:
        existing = _load_audit(audit_dir, audit_id)
        if existing is not None:
            stored, path = existing
            verified = policy.verify_selection_digest(
                selection, stored["selection_digest"]
            )
            if not verified.allowed:
                return ExportDecision(
                    False,
                    tuple(
                        _unique(
                            [
                                *verified.reasons,
                                (
                                    "confirmation: selection changed after confirmation; "
                                    "a new confirmation is required"
                                ),
                            ]
                        )
                    ),
                    True,
                )
            return ExportDecision(
                True,
                (),
                True,
                audit=stored,
                audit_ref=str(path),
                selection_digest=stored["selection_digest"],
            )

    counts, proportions = policy.build_origin_counts(episode_list)
    record_id = audit_id or uuid4().hex[:12]
    audit: dict[str, Any] = {
        "audit_id": record_id,
        "export_id": f"export-{record_id}",
        "actor_id": actor,
        "confirmed_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "destination": destination_value,
        "total_episodes": sum(counts.values()),
        "origin_counts": counts,
        "selection_digest": digest,
        "origin_proportions": proportions,
    }
    typed_audit = policy.validate_provenance_document(audit)
    if not isinstance(typed_audit, provenance.MixedExportAudit):
        raise ValueError("export audit: policy returned an unexpected document type")  # noqa: TRY004 - v1 validation contract
    canonical_audit = asdict(typed_audit)
    path = _persist_json(_audit_file(audit_dir, record_id), canonical_audit)
    stored_record = _load_audit(audit_dir, record_id)
    if stored_record is None:
        raise ValueError("export audit: persisted record failed validation")
    return ExportDecision(
        True,
        (),
        True,
        audit=stored_record[0],
        audit_ref=str(stored_record[1]),
        selection_digest=stored_record[0]["selection_digest"],
    )
