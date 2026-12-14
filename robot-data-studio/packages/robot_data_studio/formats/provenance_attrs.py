"""Pure HDF5 attribute decisions for provenance-bearing exports.

Kept free of ``h5py``/``numpy`` imports so callers can decide attributes (and
tests can exercise the decision) without the optional HDF5 dependencies.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
import json
from typing import Any

__all__ = ["hdf5_dataset_provenance_attrs", "hdf5_provenance_attrs"]

_KNOWN_ORIGINS = frozenset({"real", "synthetic", "mixed", "unclassified"})


def hdf5_provenance_attrs(
    provenance: Mapping[str, object] | None,
    require_boolean_sim: bool = False,
) -> dict[str, Any]:
    """Return the root attributes contributed by a provenance record.

    ``None`` means a legacy/unclassified export: no origin, provenance or
    ``sim`` attribute is emitted. Legacy data remains unclassified; no origin
    is invented for it.

    With a record, ``asset_source`` mirrors ``origin`` and the reference/hash
    are carried through when present. ``sim`` is only defined for ``real``
    (false) and ``synthetic`` (true). ``mixed`` and ``unclassified`` omit it,
    and a caller that requires a boolean ``sim`` gets a ``ValueError`` rather
    than a guessed origin.
    """
    if provenance is None:
        return {}

    origin = provenance.get("origin", "unclassified")
    if not isinstance(origin, str) or origin not in _KNOWN_ORIGINS:
        # Unexpected declarations fail closed instead of being labelled real.
        origin = "unclassified"

    attrs: dict[str, Any] = {"asset_source": origin}
    for key in ("provenance_ref", "provenance_sha256"):
        value = provenance.get(key)
        if value is not None:
            attrs[key] = value

    document = provenance.get("provenance_document")
    if isinstance(document, Mapping):
        attrs["provenance_json"] = json.dumps(
            document, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        attrs["provenance_ref"] = "#/attrs/provenance_json"

    if origin in {"mixed", "unclassified"}:
        if require_boolean_sim:
            raise ValueError(
                f"HDF5 export requires boolean sim but origin is {origin!r}; "
                "refusing to guess an origin"
            )
    elif origin == "real":
        attrs["sim"] = False
    else:
        attrs["sim"] = True
    return attrs


def hdf5_dataset_provenance_attrs(
    records: Iterable[Mapping[str, object] | None],
    require_boolean_sim: bool = False,
) -> dict[str, Any]:
    """Return dataset-level attributes for a merged multi-episode export.

    A merged file has no single episode provenance, so the dataset origin is the
    aggregate of the selected episodes: one shared origin stays itself, while
    differing origins make the dataset ``mixed`` (the v1 contract requires that).
    Reference and hash are only carried when *every* record points at the same
    artifact; otherwise the merged file has no single resolvable reference and
    the per-episode attributes carry the exact lineage instead.
    """
    entries = list(records)
    # 一个来源都没有(直接调 registry、完全未声明)时保持旧的空属性;
    # 只要有一个已声明的集, 其余缺失的集就是 legacy unclassified, 不能当作没看见。
    if not any(isinstance(record, Mapping) for record in entries):
        return {}

    origins = {
        record.get("origin")
        if isinstance(record, Mapping) and record.get("origin") in _KNOWN_ORIGINS
        else "unclassified"
        for record in entries
    }
    origin = next(iter(origins)) if len(origins) == 1 else "mixed"

    attrs: dict[str, Any] = {"asset_source": origin}
    if all(isinstance(record, Mapping) for record in entries):
        pairs = {
            (record.get("provenance_ref"), record.get("provenance_sha256"))
            for record in entries
        }
        if len(pairs) == 1:
            ref, sha256 = next(iter(pairs))
            if sha256 is not None:
                attrs["provenance_sha256"] = sha256
            documents = [record.get("provenance_document") for record in entries]
            if documents[0] is not None and all(item == documents[0] for item in documents):
                attrs["provenance_json"] = json.dumps(
                    documents[0], sort_keys=True, separators=(",", ":"), ensure_ascii=False
                )
                attrs["provenance_ref"] = "#/attrs/provenance_json"
            elif ref is not None:
                attrs["provenance_ref"] = ref

    if origin in {"mixed", "unclassified"}:
        if require_boolean_sim:
            raise ValueError(
                f"HDF5 export requires boolean sim but merged origin is {origin!r}; "
                "refusing to guess an origin"
            )
    elif origin == "real":
        attrs["sim"] = False
    else:
        attrs["sim"] = True
    return attrs
