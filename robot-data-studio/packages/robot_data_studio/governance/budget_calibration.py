"""Calibrate budget estimates from completed, profile-matched runtime records."""

from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

PROFILE_FIELDS = ("model_profile", "dataset_profile")
OBSERVATION_FIELDS = (
    "estimated_cost",
    "actual_cost",
    "estimated_duration_seconds",
    "actual_duration_seconds",
)


def _positive_number(value: object) -> float | None:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(float(value))
        or float(value) <= 0
    ):
        return None
    return float(value)


def _profile_key(record: Mapping[str, Any]) -> tuple[str, str] | None:
    model = record.get("model_profile")
    dataset = record.get("dataset_profile")
    if not all(isinstance(value, str) and value.strip() for value in (model, dataset)):
        return None
    return model.strip(), dataset.strip()


def _component(
    observations: Sequence[Mapping[str, Any]], estimated: str, actual: str
) -> dict[str, Any]:
    valid = [
        (_positive_number(item.get(estimated)), _positive_number(item.get(actual)))
        for item in observations
    ]
    if not valid or any(left is None or right is None for left, right in valid):
        return {
            "status": "uncalibrated",
            "sample_count": 0,
            "multiplier": None,
            "error_margin": None,
            "reason": f"{estimated}/{actual} observations must be positive finite numbers",
        }
    estimate_total = sum(left for left, _ in valid if left is not None)
    actual_total = sum(right for _, right in valid if right is not None)
    multiplier = actual_total / estimate_total
    errors = [
        abs(left * multiplier - right) / right
        for left, right in valid
        if left is not None and right is not None
    ]
    return {
        "status": "calibrated",
        "sample_count": len(valid),
        "multiplier": multiplier,
        "error_margin": max(errors),
        "error_margin_method": "maximum absolute relative error after calibration",
    }


def calibrate_budget(completed_runs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Build per-profile cost and duration calibration; never use incomplete runs."""
    observations: dict[tuple[str, str], list[Mapping[str, Any]]] = defaultdict(list)
    excluded: list[dict[str, str]] = []
    used: list[dict[str, str]] = []

    for position, run in enumerate(completed_runs):
        if run.get("status") != "completed":
            continue
        key = _profile_key(run)
        missing = [
            field for field in OBSERVATION_FIELDS if _positive_number(run.get(field)) is None
        ]
        if key is None or missing:
            excluded.append(
                {
                    "run_id": str(run.get("run_id") or f"record-{position}"),
                    "reason": "missing profile"
                    if key is None
                    else "invalid observations: " + ", ".join(missing),
                }
            )
            continue
        observations[key].append(run)
        used.append(
            {
                "run_id": str(run.get("run_id") or f"record-{position}"),
                "model_profile": key[0],
                "dataset_profile": key[1],
                **{
                    field: float(run[field])
                    for field in OBSERVATION_FIELDS
                    if _positive_number(run.get(field)) is not None
                },
            }
        )

    profile_results = []
    calibrated_observations: list[dict[str, Any]] = []
    for (model, dataset), entries in sorted(observations.items()):
        cost = _component(entries, "estimated_cost", "actual_cost")
        duration = _component(entries, "estimated_duration_seconds", "actual_duration_seconds")
        profile_results.append(
            {
                "model_profile": model,
                "dataset_profile": dataset,
                "sample_count": len(entries),
                "cost": cost,
                "duration": duration,
            }
        )
        cost_multiplier = cost["multiplier"]
        duration_multiplier = duration["multiplier"]
        if cost_multiplier is not None and duration_multiplier is not None:
            calibrated_observations.extend(
                {
                    "run_id": str(entry.get("run_id") or ""),
                    "model_profile": model,
                    "dataset_profile": dataset,
                    "predicted_cost": float(entry["estimated_cost"]) * cost_multiplier,
                    "actual_cost": float(entry["actual_cost"]),
                    "predicted_duration_seconds": (
                        float(entry["estimated_duration_seconds"]) * duration_multiplier
                    ),
                    "actual_duration_seconds": float(entry["actual_duration_seconds"]),
                }
                for entry in entries
            )

    canonical = json.dumps(used, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    version = "budget-calibration-v1-" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
    margins = [
        float(profile["cost"]["error_margin"])
        for profile in profile_results
        if profile["cost"].get("error_margin") is not None
    ]
    return {
        "status": "calibrated" if profile_results else "uncalibrated",
        "calibration_version": version if profile_results else None,
        "error_margin": max(margins) if margins else None,
        "profile_count": len(profile_results),
        "profiles": profile_results,
        "observations_used": used,
        "observations": calibrated_observations,
        "excluded": excluded,
        "reason": None
        if profile_results
        else "no completed runs have valid profile and cost/duration observations",
    }


def calibrate_acceptance_records(
    records: Sequence[Mapping[str, Any]],
    *,
    project_id: str | None = None,
) -> dict[str, Any]:
    """Extract eligible observations from immutable formal-run record envelopes."""
    completed: list[dict[str, Any]] = []
    refs: list[str] = []
    for record in records:
        if record.get("record_type") != "formal-run":
            continue
        payload = record.get("payload")
        if not isinstance(payload, Mapping):
            continue
        if project_id is not None and payload.get("project_id") != project_id:
            continue
        completed.append(
            {**dict(payload), "run_id": payload.get("run_id") or record.get("version")}
        )
        refs.append(f"formal-run/v{record.get('version')}")
    result = calibrate_budget(completed)
    result["source_refs"] = refs
    if project_id is not None:
        result["project_id"] = project_id
    return result
