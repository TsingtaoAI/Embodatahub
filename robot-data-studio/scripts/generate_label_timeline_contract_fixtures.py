#!/usr/bin/env python3
"""Generate shared LabelTimeline v1 contract fixtures and their outcome manifest."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = REPO_ROOT / "contracts" / "label-timeline" / "v1" / "fixtures"
KNOWN_EVENT_IDS = ["evt-01", "evt-02"]
AVAILABLE_ARTIFACTS = ["artifacts/label-timeline/thumb.png"]


def producer(kind: str = "deterministic") -> dict[str, Any]:
    model = "vlm-test" if kind == "model" else None
    version = "v1" if kind == "model" else None
    prompt = "prompt-v1" if kind == "model" else None
    return {
        "name": f"{kind}-producer",
        "kind": kind,
        "inputs": ["observation.state", "frame"],
        "output": "annotation",
        "confidence_semantics": "deterministic anchor strength" if kind != "model" else "model confidence",
        "provenance": {
            "source": "contract-fixture",
            "model": model,
            "model_version": version,
            "prompt_version": prompt,
            "taxonomy_version": "label-timeline-v1",
        },
    }


def evidence() -> dict[str, Any]:
    return {
        "frame": 1,
        "start_frame": 0,
        "end_frame": 2,
        "start_seconds": 0.0,
        "end_seconds": 0.2,
        "artifact_ref": "artifacts/label-timeline/thumb.png",
        "resolved": True,
        "unresolved_references": [],
    }


def annotation() -> dict[str, Any]:
    return {
        "confidence": 0.9,
        "limitation": "constructed contract fixture",
        "producer": producer(),
        "evidence": evidence(),
    }


def evidence_at(
    start_frame: int,
    end_frame: int,
    *,
    frame: int | None = None,
    resolved: bool = True,
    artifact_ref: str | None = "default",
    unresolved_references: list[str] | None = None,
) -> dict[str, Any]:
    if artifact_ref == "default":
        artifact_ref = AVAILABLE_ARTIFACTS[0]
    if resolved:
        references: list[str] = []
    else:
        references = list(unresolved_references or ["unresolved evidence reference"])
    return {
        "frame": frame if frame is not None else (start_frame if resolved else None),
        "start_frame": start_frame if resolved else None,
        "end_frame": end_frame if resolved else None,
        "start_seconds": start_frame * 0.1 if resolved else None,
        "end_seconds": end_frame * 0.1 if resolved else None,
        "artifact_ref": artifact_ref,
        "resolved": resolved,
        "unresolved_references": references,
    }


def annotation_at(
    start_frame: int,
    end_frame: int,
    *,
    confidence: float | None = 0.9,
    limitation: str = "constructed contract fixture",
    evidence_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    item = annotation()
    item["confidence"] = confidence
    item["limitation"] = limitation
    item["evidence"] = (
        deepcopy(evidence_override)
        if evidence_override is not None
        else evidence_at(start_frame, end_frame)
    )
    return item


def stage(name: str, start: float, end: float, start_frame: int, end_frame: int) -> dict[str, Any]:
    return {
        **annotation(),
        "name": name,
        "start_frame": start_frame,
        "end_frame": end_frame,
        "start_seconds": start,
        "end_seconds": end,
    }


def timeline() -> dict[str, Any]:
    mistake = {
        **annotation(),
        "type": "slip",
        "start_frame": 4,
        "end_frame": 6,
        "start_seconds": 0.4,
        "end_seconds": 0.6,
        "recovery": {
            "start_frame": 6,
            "end_frame": 8,
            "start_seconds": 0.6,
            "end_seconds": 0.8,
            "evidence": evidence(),
        },
    }
    verification = {
        **annotation(),
        "reference": "instruction-1",
        "verdict": "partial_match",
        "reason": "placed near the target",
        "declared_language": "en",
        "declared_task_type": "pick_and_place",
    }
    return {
        "view": "v1",
        "episode_id": "proj/ep-0",
        "label_version": "c" * 64,
        "artifact_ref": "artifacts/label-timeline/label-cccc.json",
        "producer_identity": "deterministic-v1",
        "canonical_inputs": ["dataset://proj/ep-0/frames", "dataset://proj/ep-0/state"],
        "stages": [stage("approach", 0.0, 0.2, 0, 2), stage("grasp", 0.2, 0.4, 2, 4)],
        "subgoals": [
            {
                **annotation(),
                "name": "grasp_cup",
                "status": "achieved",
                "start_frame": 2,
                "end_frame": 4,
                "start_seconds": 0.2,
                "end_seconds": 0.4,
            }
        ],
        "mistakes": [mistake],
        "outcome": {**annotation(), "status": "partial", "progress": 0.5},
        "execution_score": {"value": None, "producer_name": None, "limitation": "no score producer"},
        "linked_event_ids": ["evt-01"],
        "instruction_verifications": [verification],
    }


def legacy() -> dict[str, Any]:
    return {
        "view": "legacy",
        "episode_id": "proj/ep-0",
        "subtasks": [
            {
                "start_frame": 0,
                "end_frame": 2,
                "start_seconds": 0.0,
                "end_seconds": 0.2,
                "prompt": "reach",
                "skill": "approach",
                "track": "arm",
                "is_mistake": False,
            }
        ],
        "missing_v1_fields": ["confidence", "limitation", "producer", "evidence", "status"],
    }


def context() -> dict[str, Any]:
    return {
        "known_event_ids": KNOWN_EVENT_IDS,
        "available_artifacts": AVAILABLE_ARTIFACTS,
        "frame_count": 100,
    }


def build() -> dict[str, tuple[dict[str, Any], str]]:
    fixtures: dict[str, tuple[dict[str, Any], str]] = {}

    full = timeline()
    full["stages"][0]["producer"] = producer("model")
    fixtures["timeline_valid_full.json"] = (full, "accept")

    deterministic = timeline()
    deterministic["mistakes"] = []
    deterministic["linked_event_ids"] = []
    deterministic["instruction_verifications"] = []
    fixtures["timeline_valid_deterministic.json"] = (deterministic, "accept")

    fixtures["legacy_valid_subtasks.json"] = (legacy(), "accept")

    missing_outcome = timeline()
    del missing_outcome["outcome"]
    fixtures["timeline_invalid_missing_outcome.json"] = (missing_outcome, "reject")

    bad_versions = timeline()
    bad_versions["stages"][0]["producer"] = producer("model")
    bad_versions["stages"][0]["producer"]["provenance"]["model_version"] = None
    fixtures["timeline_invalid_model_producer_versions.json"] = (bad_versions, "reject")

    bad_recovery = timeline()
    bad_recovery["mistakes"][0]["recovery"]["start_seconds"] = 0.9
    fixtures["timeline_invalid_recovery_bounds.json"] = (bad_recovery, "reject")

    bad_evidence = timeline()
    bad_evidence["stages"][0]["evidence"]["artifact_ref"] = "artifacts/label-timeline/missing.png"
    fixtures["timeline_invalid_unresolved_evidence.json"] = (bad_evidence, "reject")

    bad_event = timeline()
    bad_event["linked_event_ids"] = ["evt-unknown"]
    fixtures["timeline_invalid_unresolved_event.json"] = (bad_event, "reject")

    inverted = timeline()
    inverted["stages"][0]["start_seconds"] = 0.5
    fixtures["timeline_invalid_inverted_stage.json"] = (inverted, "reject")

    overlap = timeline()
    second = deepcopy(overlap["stages"][0])
    second["name"] = "grasp"
    second["start_seconds"] = 0.1
    second["end_seconds"] = 0.3
    overlap["stages"].append(second)
    fixtures["timeline_invalid_overlapping_stages.json"] = (overlap, "reject")

    negative = timeline()
    negative["stages"][0]["evidence"]["frame"] = -1
    fixtures["timeline_invalid_negative_frame.json"] = (negative, "reject")

    bad_score = timeline()
    bad_score["execution_score"] = {"value": 8.1, "producer_name": None, "limitation": ""}
    fixtures["timeline_invalid_execution_score.json"] = (bad_score, "reject")

    placeholder = timeline()
    placeholder["stages"][0]["confidence"] = None
    placeholder["stages"][0]["limitation"] = ""
    fixtures["timeline_invalid_placeholder_semantics.json"] = (placeholder, "reject")

    frame_overlap = timeline()
    frame_overlap["stages"][0]["start_frame"] = 0
    frame_overlap["stages"][0]["end_frame"] = 5
    frame_overlap["stages"][0]["start_seconds"] = 0.0
    frame_overlap["stages"][0]["end_seconds"] = 5.0
    frame_overlap["stages"][1]["start_frame"] = 3
    frame_overlap["stages"][1]["end_frame"] = 8
    frame_overlap["stages"][1]["start_seconds"] = 5.0
    frame_overlap["stages"][1]["end_seconds"] = 8.0
    fixtures["timeline_invalid_frame_overlap.json"] = (frame_overlap, "reject")

    score_placeholder = timeline()
    score_placeholder["execution_score"] = {
        "value": None,
        "producer_name": "ghost",
        "limitation": "",
    }
    fixtures["timeline_invalid_missing_score_placeholder.json"] = (score_placeholder, "reject")

    unresolved_without_reason = timeline()
    unresolved_without_reason["stages"][0]["evidence"]["resolved"] = False
    unresolved_without_reason["stages"][0]["evidence"]["unresolved_references"] = []
    fixtures["timeline_invalid_unresolved_without_reason.json"] = (
        unresolved_without_reason,
        "reject",
    )

    bad_legacy = legacy()
    bad_legacy["missing_v1_fields"] = []
    fixtures["legacy_invalid_missing_fields.json"] = (bad_legacy, "reject")

    object_states = timeline()
    object_states["object_states"] = [
        {
            "object_id": "cup-1",
            "category": "grasp_target",
            "transitions": [
                {
                    **annotation_at(2, 3),
                    "status": "confirmed",
                    "from_state": "on_table",
                    "to_state": "grasped",
                    "start_frame": 2,
                    "end_frame": 3,
                    "start_seconds": 0.2,
                    "end_seconds": 0.3,
                },
                {
                    **annotation_at(
                        4,
                        5,
                        confidence=None,
                        limitation="no deterministic evidence supports release",
                    ),
                    "status": "indeterminate",
                    "from_state": "grasped",
                    "to_state": None,
                    "start_frame": 4,
                    "end_frame": 5,
                    "start_seconds": 0.4,
                    "end_seconds": 0.5,
                },
            ],
        },
        {
            "object_id": "mat-1",
            "category": "placement_location",
            "transitions": [
                {
                    **annotation_at(6, 7),
                    "status": "confirmed",
                    "from_state": "empty",
                    "to_state": "occupied",
                    "start_frame": 6,
                    "end_frame": 7,
                    "start_seconds": 0.6,
                    "end_seconds": 0.7,
                }
            ],
        },
        {
            "object_id": "bottle-1",
            "category": "operated_object",
            "transitions": [
                {
                    **annotation_at(8, 9),
                    "status": "confirmed",
                    "from_state": "upright",
                    "to_state": "poured",
                    "start_frame": 8,
                    "end_frame": 9,
                    "start_seconds": 0.8,
                    "end_seconds": 0.9,
                }
            ],
        },
    ]
    fixtures["timeline_valid_object_states.json"] = (object_states, "accept")

    target_frames = timeline()
    target_frames["target_frames"] = [
        {
            **annotation_at(2, 2, limitation="first grasp target frame"),
            "object_id": "cup-1",
            "kind": "first_target",
            "status": "recorded",
            "frame": 2,
        },
        {
            **annotation_at(
                0,
                2,
                confidence=None,
                limitation="final result frame was not captured",
                evidence_override=evidence_at(
                    0,
                    2,
                    resolved=False,
                    artifact_ref=None,
                    unresolved_references=["final result frame unavailable in source video"],
                ),
            ),
            "object_id": "cup-1",
            "kind": "final_result",
            "status": "unavailable",
            "frame": None,
        },
        {
            **annotation_at(8, 8, limitation="final placement frame"),
            "object_id": "mat-1",
            "kind": "final_result",
            "status": "recorded",
            "frame": 8,
        },
    ]
    fixtures["timeline_valid_target_frames.json"] = (target_frames, "accept")

    multimodal = timeline()
    multimodal["multimodal_evidence"] = [
        {
            "evidence_id": "depth-frame-1",
            "modality": "depth",
            "sensor_id": "camera-depth-0",
            "reference_kind": "frame",
            "signal_path": None,
            "evidence": {
                "frame": 3,
                "start_frame": None,
                "end_frame": None,
                "start_seconds": None,
                "end_seconds": None,
                "artifact_ref": AVAILABLE_ARTIFACTS[0],
                "resolved": True,
                "unresolved_references": [],
            },
        },
        {
            "evidence_id": "tactile-clip-1",
            "modality": "tactile",
            "sensor_id": "tactile-left",
            "reference_kind": "time_interval",
            "signal_path": None,
            "evidence": {
                "frame": None,
                "start_frame": 2,
                "end_frame": 4,
                "start_seconds": 0.2,
                "end_seconds": 0.4,
                "artifact_ref": AVAILABLE_ARTIFACTS[0],
                "resolved": True,
                "unresolved_references": [],
            },
        },
        {
            "evidence_id": "wrench-segment-1",
            "modality": "force_torque",
            "sensor_id": "ft-sensor-0",
            "reference_kind": "signal_segment",
            "signal_path": "signals/wrench",
            "evidence": {
                "frame": None,
                "start_frame": 4,
                "end_frame": 6,
                "start_seconds": 0.4,
                "end_seconds": 0.6,
                "artifact_ref": AVAILABLE_ARTIFACTS[0],
                "resolved": True,
                "unresolved_references": [],
            },
        },
    ]
    fixtures["timeline_valid_multimodal_evidence.json"] = (multimodal, "accept")

    bad_object_evidence = timeline()
    bad_object_evidence["object_states"] = [
        {
            "object_id": "cup-1",
            "category": "grasp_target",
            "transitions": [
                {
                    **annotation_at(
                        2,
                        3,
                        evidence_override=evidence_at(
                            2,
                            3,
                            resolved=False,
                            unresolved_references=["frame evidence unresolved"],
                        ),
                    ),
                    "status": "confirmed",
                    "from_state": "on_table",
                    "to_state": "grasped",
                    "start_frame": 2,
                    "end_frame": 3,
                    "start_seconds": 0.2,
                    "end_seconds": 0.3,
                }
            ],
        }
    ]
    fixtures["timeline_invalid_object_state_unresolved_evidence.json"] = (
        bad_object_evidence,
        "reject",
    )

    bad_indeterminate = timeline()
    bad_indeterminate["object_states"] = [
        {
            "object_id": "cup-1",
            "category": "grasp_target",
            "transitions": [
                {
                    **annotation_at(2, 3, confidence=0.4, limitation=""),
                    "status": "indeterminate",
                    "from_state": "on_table",
                    "to_state": "grasped",
                    "start_frame": 2,
                    "end_frame": 3,
                    "start_seconds": 0.2,
                    "end_seconds": 0.3,
                }
            ],
        }
    ]
    fixtures["timeline_invalid_object_state_indeterminate_without_reason.json"] = (
        bad_indeterminate,
        "reject",
    )

    bad_target_frame = timeline()
    bad_target_frame["target_frames"] = [
        {
            **annotation_at(
                2,
                2,
                evidence_override=evidence_at(
                    2,
                    2,
                    resolved=False,
                    unresolved_references=["target frame artifact unresolved"],
                ),
            ),
            "object_id": "cup-1",
            "kind": "first_target",
            "status": "recorded",
            "frame": 2,
        }
    ]
    fixtures["timeline_invalid_target_frame_recorded_unresolved.json"] = (
        bad_target_frame,
        "reject",
    )

    bad_multimodal = timeline()
    bad_multimodal["multimodal_evidence"] = [
        {
            "evidence_id": "tactile-missing-1",
            "modality": "tactile",
            "sensor_id": "tactile-left",
            "reference_kind": "time_interval",
            "signal_path": None,
            "evidence": {
                "frame": None,
                "start_frame": 2,
                "end_frame": 4,
                "start_seconds": 0.2,
                "end_seconds": 0.4,
                "artifact_ref": "artifacts/label-timeline/missing.png",
                "resolved": False,
                "unresolved_references": ["artifacts/label-timeline/missing.png"],
            },
        }
    ]
    fixtures["timeline_invalid_multimodal_evidence_unresolved.json"] = (
        bad_multimodal,
        "reject",
    )

    return fixtures


def main() -> int:
    FIXTURES.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, Any] = {"fixtures": {}}
    for name, (document, expected) in build().items():
        (FIXTURES / name).write_text(
            json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        manifest["fixtures"][name] = {
            "schema": "label-timeline.schema.json",
            "expected": expected,
            **context(),
        }
    (FIXTURES / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"wrote {len(manifest['fixtures'])} LabelTimeline fixtures")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
