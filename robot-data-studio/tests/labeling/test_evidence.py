from __future__ import annotations

from typing import Any

from robot_data_studio.labeling.evidence import collect_evidence_paths, resolve_evidence


def _item(artifact_ref: str | None = "artifacts/label-timeline/thumb.png") -> dict[str, Any]:
    return {
        "name": "approach",
        "confidence": 0.8,
        "limitation": "constructed fixture",
        "evidence": {
            "frame": 2,
            "start_frame": 0,
            "end_frame": 4,
            "start_seconds": 0.0,
            "end_seconds": 0.4,
            "artifact_ref": artifact_ref,
            "resolved": False,
            "unresolved_references": [],
        },
    }


def test_resolvable_evidence_is_marked_resolved() -> None:
    result = resolve_evidence(
        _item(), artifact_exists=lambda ref: ref.endswith("thumb.png"), frame_count=10
    )
    assert result.resolved
    updated = result.apply(_item(), "name")
    assert updated["evidence"]["resolved"]
    assert updated["name"] == "approach"


def test_unresolved_evidence_makes_item_indeterminate() -> None:
    result = resolve_evidence(_item(), artifact_exists=lambda _ref: False, frame_count=10)
    assert not result.resolved
    assert any("does not resolve" in reason for reason in result.reasons)
    updated = result.apply(_item(), "name")
    assert updated["name"] == "indeterminate"
    assert updated["evidence"]["unresolved_references"] == list(result.reasons)
    assert "does not resolve" in updated["limitation"]


def test_out_of_range_frame_is_unresolved() -> None:
    item = _item(None)
    result = resolve_evidence(item, artifact_exists=lambda _ref: True, frame_count=3)
    assert not result.resolved
    assert any("outside the episode" in reason for reason in result.reasons)


def test_export_collects_content_addressed_paths() -> None:
    timeline = {
        "stages": [_item()],
        "subgoals": [],
        "mistakes": [
            {
                "type": "slip",
                "evidence": {
                    "artifact_ref": "artifacts/label-timeline/clip.json",
                    "resolved": True,
                    "unresolved_references": [],
                },
                "recovery": {
                    "evidence": {
                        "artifact_ref": "artifacts/label-timeline/recovery.json",
                        "resolved": True,
                        "unresolved_references": [],
                    }
                },
            }
        ],
    }
    paths = collect_evidence_paths(timeline)
    assert paths == (
        "artifacts/label-timeline/thumb.png",
        "artifacts/label-timeline/clip.json",
        "artifacts/label-timeline/recovery.json",
    )
