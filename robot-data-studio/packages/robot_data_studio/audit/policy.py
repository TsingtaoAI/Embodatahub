"""Pure provenance policy checks for ingestion and selection boundaries.

This module depends only on the standard library and the v1 validators in
``robot_data_studio.audit.provenance``. Adapters resolve their own inputs and
present these results; no storage, API, training, export, or UI code is used.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from . import provenance


RECORDED = provenance.SignalDerivation.RECORDED.value
ESTIMATED = provenance.SignalDerivation.ESTIMATED.value
DISTILLED = provenance.SignalDerivation.DISTILLED.value
REAL = provenance.AssetOrigin.REAL.value

__all__ = [
    "PolicyResult",
    "validate_provenance_document",
    "validate_ingestion_declaration",
    "check_real_only_selection",
    "check_passed_status",
    "check_automatic_archive",
    "is_non_real_export",
    "build_origin_counts",
    "verify_selection_digest",
]


def _unique(values: Iterable[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return tuple(result)


@dataclass(frozen=True)
class PolicyResult:
    """Allow/deny result with actionable field paths for each denial."""

    allowed: bool
    reasons: tuple[str, ...]

    @classmethod
    def ok(cls) -> PolicyResult:
        return cls(True, ())

    @classmethod
    def deny(cls, *reasons: str) -> PolicyResult:
        if not reasons:
            return cls(False, ("policy check denied",))
        return cls(False, _unique(reasons))


def validate_provenance_document(
    document: object,
) -> provenance.AssetProvenance | provenance.MixedExportAudit:
    """Validate a v1 provenance document with the shared provenance parser."""
    return provenance.parse_provenance_document(document)


def _materialize(items: Iterable[Any], path: str, reasons: list[str]) -> list[Any]:
    try:
        return list(items)
    except TypeError:
        reasons.append(f"{path}: must be an iterable")
        return []


def _signal_paths(
    signals: Iterable[Any], path: str, reasons: list[str]
) -> tuple[str, ...]:
    values = _materialize(signals, path, reasons)
    result: list[str] = []
    for index, value in enumerate(values):
        if not isinstance(value, str) or not value:
            reasons.append(f"{path}[{index}]: must be a non-empty signal path")
        else:
            result.append(value)
    return tuple(result)


def _expected_dataset_origin(origins: Sequence[str]) -> str:
    for candidate in provenance.NEW_ORIGINS:
        if provenance.origin_consistent(candidate, origins):
            return candidate
    return provenance.AssetOrigin.MIXED.value


def _read_signal_declarations(
    signal_declarations: object, reasons: list[str]
) -> dict[str, str]:
    if signal_declarations is None:
        return {}
    if not isinstance(signal_declarations, Mapping):
        reasons.append("signal_declarations: must be a mapping of signal paths to derivations")
        return {}
    declarations: dict[str, str] = {}
    for signal, derivation in signal_declarations.items():
        if not isinstance(signal, str) or not signal:
            reasons.append(f"signal_declarations: {signal!r} is not a non-empty signal path")
            continue
        if not isinstance(derivation, str) or derivation not in provenance.DERIVATIONS:
            reasons.append(
                f"signal_declarations.{signal}: must be one of {', '.join(provenance.DERIVATIONS)}"
            )
            continue
        declarations[signal] = derivation
    return declarations


def _validate_asset_document(
    document: object, reasons: list[str]
) -> provenance.AssetProvenance | None:
    try:
        return provenance.validate_asset_provenance(document)
    except ValueError as error:
        reasons.append(f"provenance_document: {error}")
        return None


def _check_declared_signals(
    typed_document: provenance.AssetProvenance,
    declarations: Mapping[str, str],
    reasons: list[str],
) -> None:
    documented = {signal.signal: signal for signal in typed_document.signals}
    for signal, derivation in declarations.items():
        if derivation == RECORDED:
            continue
        evidence = documented.get(signal)
        if evidence is None:
            reasons.append(f"provenance_document.signals: missing declaration for {signal!r}")
        elif evidence.derivation.value != derivation:
            reasons.append(
                f"provenance_document.signals.{signal}.derivation: "
                f"must be {derivation!r}"
            )


def validate_ingestion_declaration(
    dataset_origin: object,
    episodes: Iterable[Mapping[str, Any]],
    provenance_document: object = None,
    signal_declarations: Mapping[str, str] | None = None,
) -> PolicyResult:
    """Validate an explicit dataset declaration and its episode declarations."""
    reasons: list[str] = []
    episode_list = _materialize(episodes, "episodes", reasons)

    declared_origin: str | None
    if dataset_origin == provenance.AssetOrigin.UNCLASSIFIED.value:
        reasons.append(
            "dataset_origin: 'unclassified' is a legacy read value and cannot be declared"
        )
        declared_origin = None
    elif dataset_origin not in provenance.NEW_ORIGINS:
        reasons.append(
            f"dataset_origin: must be one of {', '.join(provenance.NEW_ORIGINS)}"
        )
        declared_origin = None
    else:
        declared_origin = dataset_origin

    origins: list[str] = []
    for index, episode in enumerate(episode_list):
        if not isinstance(episode, Mapping):
            reasons.append(f"episodes[{index}]: must be a mapping with episode_id and origin")
            continue
        episode_id = episode.get("episode_id")
        if not isinstance(episode_id, str) or not episode_id:
            reasons.append(f"episodes[{index}].episode_id: must be a non-empty string")
        origin = episode.get("origin")
        if origin == provenance.AssetOrigin.UNCLASSIFIED.value:
            reasons.append(
                f"episodes[{index}].origin: 'unclassified' is a legacy read value "
                "and cannot be declared"
            )
        elif origin not in provenance.NEW_ORIGINS:
            reasons.append(
                f"episodes[{index}].origin: must be one of {', '.join(provenance.NEW_ORIGINS)}"
            )
        else:
            origins.append(origin)

    if not episode_list:
        reasons.append("episodes: must contain at least one episode")

    if declared_origin is not None and origins and len(origins) == len(episode_list):
        expected = _expected_dataset_origin(origins)
        if not provenance.origin_consistent(declared_origin, origins):
            reasons.append(
                f"dataset_origin: must be {expected!r} for the declared episode origins"
            )
            for index, episode in enumerate(episode_list):
                origin = episode.get("origin")
                if origin in provenance.NEW_ORIGINS and origin != declared_origin:
                    reasons.append(
                        f"episodes[{index}].origin: {origin!r} conflicts with "
                        f"dataset_origin {declared_origin!r}"
                    )

    declarations = _read_signal_declarations(signal_declarations, reasons)
    non_recorded = {
        signal: derivation
        for signal, derivation in declarations.items()
        if derivation != RECORDED
    }
    synthetic_asset = (
        declared_origin in provenance.SYNTHETIC_ORIGINS
        or any(origin in provenance.SYNTHETIC_ORIGINS for origin in origins)
    )
    needs_provenance = synthetic_asset or bool(non_recorded)
    if needs_provenance and provenance_document is None:
        reasons.append(
            "provenance_document: required for synthetic/mixed assets or non-recorded signals"
        )

    if provenance_document is not None:
        typed_document = _validate_asset_document(provenance_document, reasons)
        if typed_document is not None:
            if (
                synthetic_asset
                and typed_document.source.value not in provenance.SYNTHETIC_ORIGINS
            ):
                reasons.append(
                    "provenance_document.source: synthetic/mixed assets require "
                    "a synthetic or mixed source"
                )
            _check_declared_signals(typed_document, declarations, reasons)

    if reasons:
        return PolicyResult.deny(*reasons)
    return PolicyResult.ok()


def check_real_only_selection(
    episodes: Iterable[Mapping[str, Any]],
    required_signals: Iterable[str],
    *,
    operation: str = "export",
) -> PolicyResult:
    """Reject any episode or signal that is not explicitly real and recorded."""
    reasons: list[str] = []
    if operation not in ("export", "training"):
        reasons.append("operation: must be 'export' or 'training'")

    required = _signal_paths(required_signals, "required_signals", reasons)
    episode_list = _materialize(episodes, "episodes", reasons)
    if not episode_list:
        reasons.append(
            f"episodes: real-only {operation} requires at least one resolved input"
        )

    for index, episode in enumerate(episode_list):
        if not isinstance(episode, Mapping):
            reasons.append(
                f"episodes[{index}]: must be a mapping with origin and signal_derivations"
            )
            continue

        origin = episode.get("origin")
        if origin != REAL:
            episode_id = episode.get("episode_id")
            suffix = (
                f" (episode_id={episode_id!r})"
                if isinstance(episode_id, str) and episode_id
                else ""
            )
            if origin == provenance.AssetOrigin.UNCLASSIFIED.value:
                detail = "legacy unclassified origin is not real"
            elif origin in provenance.SYNTHETIC_ORIGINS:
                detail = f"origin {origin!r} is not real"
            elif origin is None:
                detail = "origin is missing and unknown is not treated as real"
            else:
                detail = f"unknown origin {origin!r} is not treated as real"
            reasons.append(
                f"episodes[{index}].origin: {detail}{suffix}; "
                f"real-only {operation} requires origin=real"
            )
            provenance_hash = episode.get("provenance_sha256")
            if not isinstance(provenance_hash, str) or not provenance_hash:
                reasons.append(
                    f"episodes[{index}].provenance_sha256: required for non-real origin"
                )

        derivations = episode.get("signal_derivations")
        if derivations is None:
            derivations = {}
        if not isinstance(derivations, Mapping):
            reasons.append(f"episodes[{index}].signal_derivations: must be a mapping")
            continue

        for signal, derivation in derivations.items():
            if not isinstance(signal, str) or not signal:
                reasons.append(
                    f"episodes[{index}].signal_derivations: "
                    f"{signal!r} is not a non-empty signal path"
                )
                continue
            path = f"episodes[{index}].signal_derivations.{signal}"
            if derivation in (ESTIMATED, DISTILLED):
                reasons.append(
                    f"{path}: {derivation!r} is not allowed in real-only {operation}"
                )
            elif not isinstance(derivation, str) or derivation not in provenance.DERIVATIONS:
                reasons.append(
                    f"{path}: unknown derivation {derivation!r} is not treated as recorded"
                )

        for signal in required:
            if signal not in derivations:
                reasons.append(
                    f"episodes[{index}].signal_derivations.{signal}: "
                    "required signal derivation is unknown"
                )
                continue
            derivation = derivations[signal]
            if derivation == RECORDED:
                continue
            if derivation in (ESTIMATED, DISTILLED) or derivation not in provenance.DERIVATIONS:
                continue
            reasons.append(
                f"episodes[{index}].signal_derivations.{signal}: "
                f"required signal must be recorded, got {derivation!r}"
            )

    if reasons:
        return PolicyResult.deny(*reasons)
    return PolicyResult.ok()


def _check_single_episode(
    episode: Mapping[str, Any],
    relevant_signals: Iterable[str],
    *,
    gate: str,
) -> PolicyResult:
    reasons: list[str] = []
    signals = _signal_paths(relevant_signals, "relevant_signals", reasons)

    if not isinstance(episode, Mapping):
        reasons.append("episode: must be a mapping with origin and signal_derivations")
        return PolicyResult.deny(*reasons)

    origin = episode.get("origin")
    if origin != REAL:
        reasons.append(f"episode.origin: {gate} requires origin=real")

    derivations = episode.get("signal_derivations")
    if derivations is None:
        derivations = {}
    if not isinstance(derivations, Mapping):
        reasons.append("episode.signal_derivations: must be a mapping")
        return PolicyResult.deny(*reasons)

    for signal in signals:
        path = f"episode.signal_derivations.{signal}"
        if signal not in derivations:
            reasons.append(f"{path}: relevant signal derivation is unknown")
            continue
        derivation = derivations[signal]
        if derivation == RECORDED:
            continue
        if derivation not in provenance.DERIVATIONS:
            reasons.append(f"{path}: unknown derivation {derivation!r} is not treated as recorded")
        else:
            reasons.append(f"{path}: {derivation!r} is not recorded")

    if reasons:
        return PolicyResult.deny(*reasons)
    return PolicyResult.ok()


def check_passed_status(
    episode: Mapping[str, Any], *, relevant_signals: Iterable[str]
) -> PolicyResult:
    """Deny real-data passed status for non-real or non-recorded relevant signals."""
    return _check_single_episode(episode, relevant_signals, gate="passed status")


def check_automatic_archive(
    episode: Mapping[str, Any], *, relevant_signals: Iterable[str]
) -> PolicyResult:
    """Recheck origin and recorded relevant signals before automatic archive."""
    return _check_single_episode(episode, relevant_signals, gate="automatic archive")


def is_non_real_export(
    episodes: Iterable[Mapping[str, Any]], required_signals: Iterable[str]
) -> bool:
    """Apply the frozen non-real export trigger without inferring recorded signals."""
    try:
        required_values = list(required_signals)
    except TypeError:
        return True
    if any(not isinstance(signal, str) or not signal for signal in required_values):
        return True

    try:
        episode_list = list(episodes)
    except TypeError:
        return True

    for episode in episode_list:
        if not isinstance(episode, Mapping):
            return True
        if episode.get("origin") != REAL:
            return True
        derivations = episode.get("signal_derivations")
        if not isinstance(derivations, Mapping):
            return True
        for signal in required_values:
            if derivations.get(signal) != RECORDED:
                return True
    return False


def build_origin_counts(
    episodes: Iterable[Mapping[str, Any]],
) -> tuple[dict[str, int], dict[str, float]]:
    """Count selected episodes once by declared origin and compute proportions."""
    counts = {origin: 0 for origin in provenance.ORIGIN_KEYS}
    for episode in _materialize(episodes, "episodes", []):
        origin = episode.get("origin") if isinstance(episode, Mapping) else None
        if origin not in counts:
            origin = provenance.AssetOrigin.UNCLASSIFIED.value
        counts[origin] += 1

    total = sum(counts.values())
    proportions = {
        origin: counts[origin] / total if total else 0.0
        for origin in provenance.ORIGIN_KEYS
    }
    return counts, proportions


def verify_selection_digest(
    selection: Mapping[str, Any], expected_digest: str
) -> PolicyResult:
    """Recompute the canonical export digest and compare it with confirmation."""
    if not isinstance(selection, Mapping):
        return PolicyResult.deny("selection: must be a mapping with episodes and destination")

    reasons: list[str] = []
    entries = _materialize(selection.get("episodes"), "selection.episodes", reasons)
    destination = selection.get("destination")
    if not isinstance(destination, str) or not destination:
        reasons.append("selection.destination: must be a non-empty string")

    normalized: list[dict[str, str]] = []
    for index, entry in enumerate(entries):
        path = f"selection.episodes[{index}]"
        if not isinstance(entry, Mapping):
            reasons.append(f"{path}: must be a mapping")
            continue
        episode_id = entry.get("episode_id")
        origin = entry.get("origin")
        provenance_hash = entry.get("provenance_sha256")
        valid = True
        if not isinstance(episode_id, str) or not episode_id:
            reasons.append(f"{path}.episode_id: must be a non-empty string")
            valid = False
        if origin not in provenance.READ_ORIGINS:
            reasons.append(
                f"{path}.origin: must be one of {', '.join(provenance.READ_ORIGINS)}"
            )
            valid = False
        if not isinstance(provenance_hash, str) or not provenance_hash:
            reasons.append(f"{path}.provenance_sha256: must be a non-empty string")
            valid = False
        if valid:
            normalized.append(
                {
                    "episode_id": episode_id,
                    "origin": origin,
                    "provenance_sha256": provenance_hash,
                }
            )

    if not isinstance(expected_digest, str) or not provenance.DIGEST_PATTERN.fullmatch(
        expected_digest
    ):
        reasons.append("expected_digest: must be a lowercase SHA-256 hex string")

    if reasons:
        return PolicyResult.deny(*reasons)

    normalized.sort(key=lambda item: item["episode_id"])
    actual = provenance.selection_digest(
        episode_ids=[item["episode_id"] for item in normalized],
        origins=[item["origin"] for item in normalized],
        provenance_hashes=[item["provenance_sha256"] for item in normalized],
        destination=destination,
    )
    if actual != expected_digest:
        return PolicyResult.deny(
            "selection_digest: selection.episodes[].episode_id/origin/provenance_sha256 "
            "or selection.destination does not match expected_digest"
        )
    return PolicyResult.ok()
