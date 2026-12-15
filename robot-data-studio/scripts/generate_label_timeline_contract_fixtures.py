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
