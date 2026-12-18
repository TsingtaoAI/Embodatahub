"""Evidence reference resolution and export path collection."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

ArtifactCheck = Callable[[str], bool]


@dataclass(frozen=True)
class EvidenceResolution:
    resolved: bool
    reasons: tuple[str, ...] = ()

    def apply(self, item: dict[str, Any], semantic_key: str | None = None) -> dict[str, Any]:
        """Return a copy with resolution state and, if needed, an indeterminate semantic field."""
        updated = dict(item)
        evidence = dict(updated.get("evidence") or {})
        evidence["resolved"] = self.resolved
        evidence["unresolved_references"] = list(self.reasons)
        updated["evidence"] = evidence
        if not self.resolved:
            updated["confidence"] = None
            if semantic_key and semantic_key in updated:
                updated[semantic_key] = "indeterminate"
            limitation = str(updated.get("limitation") or "").rstrip()
            detail = "; ".join(self.reasons)
            updated["limitation"] = f"{limitation}; {detail}".strip("; ") if limitation else detail
        return updated


def resolve_evidence(
    item: Mapping[str, Any],
    *,
    artifact_exists: ArtifactCheck,
    frame_count: int | None = None,
) -> EvidenceResolution:
    """Resolve an annotation item's evidence using caller-supplied external facts."""
    reasons: list[str] = []
    evidence = item.get("evidence")
    if not isinstance(evidence, Mapping):
        return EvidenceResolution(False, ("evidence reference is missing",))
    for key in ("frame", "start_frame", "end_frame"):
        value = evidence.get(key)
        if isinstance(value, int) and value < 0:
            reasons.append(f"{key} is negative")
        if frame_count is not None and isinstance(value, int) and value >= frame_count:
            reasons.append(f"{key} is outside the episode's {frame_count} frames")
    start_frame = evidence.get("start_frame")
    end_frame = evidence.get("end_frame")
    if isinstance(start_frame, int) and isinstance(end_frame, int) and start_frame > end_frame:
        reasons.append("start_frame exceeds end_frame")
    start_seconds = evidence.get("start_seconds")
    end_seconds = evidence.get("end_seconds")
    if (
        isinstance(start_seconds, (int, float))
        and isinstance(end_seconds, (int, float))
        and start_seconds > end_seconds
    ):
        reasons.append("start_seconds exceeds end_seconds")
    artifact_ref = evidence.get("artifact_ref")
    if isinstance(artifact_ref, str) and artifact_ref and not artifact_exists(artifact_ref):
        reasons.append(f"artifact reference does not resolve: {artifact_ref}")
    return EvidenceResolution(not reasons, tuple(reasons))


def collect_evidence_paths(timeline: Mapping[str, Any]) -> tuple[str, ...]:
    """Return the content-addressed evidence paths included in an exported package."""
    paths: list[str] = []

    def add(item: Any) -> None:
        if not isinstance(item, Mapping):
            return
        evidence = item.get("evidence")
        if isinstance(evidence, Mapping):
            ref = evidence.get("artifact_ref")
            if isinstance(ref, str) and ref and ref not in paths:
                paths.append(ref)
        if isinstance(evidence, Mapping) and "interval" in evidence:
            add(evidence["interval"])
        for key in (
            "recovery",
            "stages",
            "subgoals",
            "mistakes",
            "instruction_verifications",
            "outcome",
            "object_states",
            "transitions",
            "target_frames",
            "multimodal_evidence",
        ):
            nested = item.get(key)
            if isinstance(nested, list):
                for child in nested:
                    add(child)
            elif isinstance(nested, Mapping):
                add(nested)

    add(timeline)
    return tuple(paths)
