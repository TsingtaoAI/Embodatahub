from __future__ import annotations

from typing import Any

import pytest
from robot_data_studio.quality import (
    MOCK_MARKER,
    PIPELINE_STAGES,
    TASK_STATES,
    ArtifactLineage,
    ArtifactLineageError,
    DerivedSignal,
    GpuAdmissionPolicy,
    MockMotionCoreAdapter,
    MotionCoreContractError,
    TaskBinding,
    TaskStateError,
    UnboundTaskError,
    build_augment_package,
    dispose_in_flight_artifact,
    import_augment_package,
    import_derived_artifact,
    is_mock_result,
    require_admitted_gpu,
    transition_task,
)


def _binding(**overrides: Any) -> TaskBinding:
    parameters: dict[str, Any] = {
        "project_id": "project-1",
        "episode_ids": ("ep-1", "ep-2"),
        "operator_version": "op-1",
        "model_version": "model-1",
    }
    parameters.update(overrides)
    return TaskBinding(**parameters)


def test_task_submission_requires_scope_and_versions() -> None:
    adapter = MockMotionCoreAdapter()
    task = adapter.submit(_binding(), task_id="task-1", stages=("slam", "vlm"))
    assert task.state == "queued"
    assert task.marker == MOCK_MARKER
    assert task.as_dict()["mode"] == "mock"
    assert is_mock_result(task.as_dict()) is True
    with pytest.raises(UnboundTaskError, match="explicit, non-empty episode input list"):
        _binding(episode_ids=())
    with pytest.raises(UnboundTaskError, match="unique"):
        _binding(episode_ids=("ep-1", "ep-1"))
    with pytest.raises(MotionCoreContractError) as error:
        adapter.submit(_binding(), task_id="bad", stages=())
    assert "at least one" in str(error.value)


def test_pipeline_processes_one_dataset_with_explicit_unavailable_stage() -> None:
    adapter = MockMotionCoreAdapter(unavailable={"slam": "SLAM not deployed"})
    task, results = adapter.process_dataset(
        dataset_id="dataset-1",
        stages=PIPELINE_STAGES,
        task_id="task-2",
    )
    assert task.state == "queued"
    assert set(results) == set(PIPELINE_STAGES)
    assert results["slam"]["status"] == "unavailable"
    assert results["slam"]["reason"] == "SLAM not deployed"
    assert results["slam"]["artifact"] is None
    assert results["vlm"]["status"] == "completed"
    assert results["vlm"]["artifact"]["dataset_id"] == "dataset-1"
    assert results["vlm"]["artifact"]["mode"] == "mock"


def test_task_state_propagation_and_in_flight_disposition() -> None:
    adapter = MockMotionCoreAdapter()
    task = adapter.submit(_binding(), task_id="task-3", stages=("detection_tracking",))
    running = transition_task(task, state="running")
    failed = transition_task(running, state="failed", reason="bad input format")
    assert failed.state == "failed"
    assert failed.reason == "bad input format"
    with pytest.raises(TaskStateError, match="requires a reason"):
        transition_task(running, state="cancelled")
    cancelled = transition_task(running, state="cancelled", reason="operator stop")
    with pytest.raises(TaskStateError, match="cannot transition"):
        transition_task(cancelled, state="running")

    late = dispose_in_flight_artifact(
        cancelled,
        stage="detection_tracking",
        artifact={"frame": 42},
    )
    assert late.as_dict()["disposition"] == "discarded_after_cancel"
    assert late.arrival_state == "cancelled"
    consumed = dispose_in_flight_artifact(
        running, stage="detection_tracking", artifact={"frame": 42}
    )
    assert consumed.as_dict()["disposition"] == "consumed"
    assert set(TASK_STATES) == {
        "queued", "running", "completed", "failed", "cancelled"
    }


def test_derived_artifact_requires_lineage_for_distilled_signals() -> None:
    lineage = ArtifactLineage(
        provenance_ref="prov-1",
        provenance_hash="a" * 64,
        ood_summary={"rate": 0.01},
        review_status="approved",
    )
    recorded = import_derived_artifact(
        signals=[DerivedSignal("mc.wrench", "recorded")], lineage=lineage
    )
    assert recorded.status == "accepted"
    assert recorded.signals[0].name.startswith("mc.")

    incomplete = import_derived_artifact(
        signals=[
            DerivedSignal("mc.action", "distilled", teacher_ref="teacher-1")
        ],
        lineage=lineage,
    )
    assert incomplete.status == "isolated"
    assert any("calibration reference for mc.action" in reason for reason in incomplete.reasons)

    no_lineage = import_derived_artifact(
        signals=[DerivedSignal("mc.action", "distilled")], lineage=None
    )
    assert no_lineage.status == "rejected"
    assert "provenance reference and hash" in no_lineage.reasons
    with pytest.raises(ArtifactLineageError, match="mc."):
        DerivedSignal("action", "recorded")


def test_augment_round_trip_preserves_mc_provenance_and_ood() -> None:
    lineage = ArtifactLineage(
        provenance_ref="prov-1",
        provenance_hash="b" * 64,
        ood_summary={"rate": 0.02},
        review_status="approved",
    )
    decision = import_derived_artifact(
        signals=[
            DerivedSignal(
                "mc.action",
                "distilled",
                teacher_ref="teacher-1",
                calibration_ref="cal-1",
            )
        ],
        lineage=lineage,
    )
    assert decision.status == "accepted"
    package = build_augment_package(dataset_id="dataset-1", decision=decision)
    raw = package.as_dict()
    restored = import_augment_package(raw)
    assert restored.status == "accepted"
    assert restored.signals[0].name == "mc.action"
    assert restored.lineage is not None
    assert restored.lineage.provenance_hash == "b" * 64
    assert restored.lineage.ood_summary == {"rate": 0.02}
    assert is_mock_result(restored.as_dict()) is True
    assert restored.as_dict()["mode"] == "mock"

    partial = dict(raw)
    partial.pop("ood_summary")
    broken = import_augment_package(partial)
    assert broken.status == "rejected"
    assert "ood_summary" in broken.reasons
    with pytest.raises(ArtifactLineageError, match="incomplete lineage"):
        build_augment_package(dataset_id="dataset-2", decision=broken)



def test_mock_gpu_admission_uses_shared_policy() -> None:
    adapter = MockMotionCoreAdapter()
    task = adapter.submit(_binding(), task_id="task-4", stages=("vlm",))
    policy = GpuAdmissionPolicy(
        allowed_cards={"gpu-a": 16.0}, rejected_cards=("gpu-x",)
    )
    admitted = require_admitted_gpu(
        task,
        policy=policy,
        requested_card=None,
        available_cards={"gpu-a": 32.0},
    )
    assert admitted["status"] == "admitted"
    assert admitted["selected_card"] == "gpu-a"
    with pytest.raises(MotionCoreContractError, match="GPU admission rejected"):
        require_admitted_gpu(
            task,
            policy=policy,
            requested_card="gpu-x",
            available_cards={"gpu-x": 99.0},
        )
