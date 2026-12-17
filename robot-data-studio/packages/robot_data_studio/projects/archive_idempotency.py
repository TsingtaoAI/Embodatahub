"""Pure idempotency decision for archive handoff.

No pydantic/service imports: the decision works on plain mappings so it can be
tested and reused without pulling in persistence dependencies.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

__all__ = ["archive_idempotent"]


def archive_idempotent(
    previous: Mapping[str, Any] | None,
    current: Mapping[str, Any],
) -> bool:
    """Return True when ``previous`` already covers the current archive state.

    Besides the quality-result timestamp, the scorer version, the provenance
    content hash and the evidence bundle digest must match. A null on either
    side is never equivalent to a non-null value: legacy entries without
    provenance/quality version/bundle digest must be re-archived once evidence
    becomes available. When both sides are null there is no new evidence and
    the entry may still be skipped.
    """
    if previous is None:
        return False
    if previous.get("status") != "archived":
        return False
    if previous.get("mission_uuid") != current.get("mission_uuid"):
        return False
    if previous.get("source_updated_at") != current.get("source_updated_at"):
        return False
    for key in ("provenanceSha256", "qualityVersion", "bundle_sha256"):
        old = previous.get(key)
        new = current.get(key)
        if old is None or new is None:
            if old is not None or new is not None:
                return False
        elif old != new:
            return False
    return True
