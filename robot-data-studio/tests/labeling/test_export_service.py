from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from robot_data_studio.labeling.store import TimelinePackageError, TimelinePackageStore
from robot_data_studio.projects.labeling_service import LabelingBoundaryService

ARTIFACT_REF = "artifacts/label-timeline/evidence/thumb.jpg"
VALID_VERSIONS = {
    "kind": "deterministic",
    "taxonomy_version": "label-timeline-v1",
    "version": "deterministic/deterministic-stage/label-timeline-v1",
}


def _producer(name: str = "deterministic-stage") -> dict[str, Any]:
    return {
        "name": name,
        "kind": "deterministic",
        "inputs": ["observation.state", "frame"],
        "output": "annotation",
        "confidence_semantics": "gripper and displacement anchors",
        "provenance": {
            "source": "tests",
            "model": None,
            "model_version": None,
            "prompt_version": None,
            "taxonomy_version": "label-timeline-v1",
        },
    }


def _evidence(
    *,
    artifact_ref: str | None = ARTIFACT_REF,
    resolved: bool = True,
    unresolved_references: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "frame": 1,
        "start_frame": 0,
        "end_frame": 2,
        "start_seconds": 0.0,
        "end_seconds": 0.2,
        "artifact_ref": artifact_ref,
        "resolved": resolved,
        "unresolved_references": unresolved_references or [],
    }


def _timeline(
    *,
    episode_id: str = "proj/ep-0",
    artifact_ref: str | None = ARTIFACT_REF,
) -> dict[str, Any]:
    evidence = _evidence(artifact_ref=artifact_ref)
    return {
        "view": "v1",
        "episode_id": episode_id,
        "label_version": "0" * 64,
        "artifact_ref": "artifacts/label-timeline/placeholder.json",
        "producer_identity": "deterministic-stage",
        "canonical_inputs": [f"dataset://{episode_id}/frames"],
        "stages": [
            {
                "name": "approach",
                "confidence": 0.9,
                "limitation": "deterministic anchor",
                "producer": _producer(),
                "evidence": evidence,
                "start_frame": 0,
                "end_frame": 2,
                "start_seconds": 0.0,
                "end_seconds": 0.2,
            }
        ],
        "subgoals": [
            {
                "name": "reach",
                "status": "achieved",
                "confidence": 0.8,
                "limitation": "derived from stage",
                "producer": _producer(),
                "evidence": evidence,
                "start_frame": 0,
                "end_frame": 2,
                "start_seconds": 0.0,
                "end_seconds": 0.2,
            }
        ],
        "mistakes": [
            {
                "type": "slip",
                "confidence": 0.7,
                "limitation": "model reported slip",
                "producer": _producer("test-vlm"),
                "evidence": evidence,
                "start_frame": 1,
                "end_frame": 2,
                "start_seconds": 0.1,
                "end_seconds": 0.2,
                "recovery": {
                    "start_frame": 2,
                    "end_frame": 3,
                    "start_seconds": 0.2,
                    "end_seconds": 0.3,
                    "evidence": evidence,
                },
            }
        ],
        "outcome": {
            "status": "success",
            "progress": 1.0,
            "confidence": 0.8,
            "limitation": "derived from subgoals",
            "producer": _producer(),
            "evidence": _evidence(artifact_ref=None),
        },
        "execution_score": {
            "value": 0.85,
            "producer_name": "deterministic-stage",
            "limitation": "computed from supported subgoals",
        },
        "linked_event_ids": [],
        "instruction_verifications": [
            {
                "reference": "task-0",
                "verdict": "match",
                "reason": "visible cup placement",
                "declared_language": "zh",
                "declared_task_type": "pick_place",
                "confidence": 0.85,
                "limitation": "instruction evidence",
                "producer": _producer("test-vlm"),
                "evidence": _evidence(artifact_ref=None),
            }
        ],
    }


class _Episode:
    def __init__(self) -> None:
        self.length = 100
        self.subtasks = [{"prompt": "legacy", "start_frame": 0, "end_frame": 2, "start_seconds": 0.0, "end_seconds": 0.2}]


class _Reader:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.episode_summary = _Episode()

    def episode(self, episode_index: int) -> _Episode:
        if episode_index < 0:
            raise KeyError(f"episode {episode_index} does not exist")
        if episode_index > 0:
            raise KeyError(f"episode {episode_index} does not exist")
        return self.episode_summary


class _ProjectService:
    def __init__(self, root: Path) -> None:
        self.reader_instance = _Reader(root)

    def project(self, project_id: str) -> object:
        if project_id != "proj":
            raise KeyError(f"unknown project {project_id}")
        return object()

    def reader(self, project_id: str) -> _Reader:
        self.project(project_id)
        return self.reader_instance

    def filter_summary_normalized(self, project_id: str) -> list[object]:
        self.project(project_id)
        return []


def _service(
    tmp_path: Path,
) -> tuple[LabelingBoundaryService, TimelinePackageStore, _ProjectService]:
    artifact_root = tmp_path / "artifacts-root"
    artifact_root.mkdir(parents=True)
    artifact = artifact_root / ARTIFACT_REF
    artifact.parent.mkdir(parents=True, exist_ok=True)
    artifact.write_bytes(b"thumb")
    projects = _ProjectService(artifact_root)
    service = LabelingBoundaryService(projects, artifact_root)
    store = TimelinePackageStore(artifact_root)
    return service, store, projects


def _publish(
    store: TimelinePackageStore,
    timeline: dict[str, Any],
    *,
    versions: dict[str, Any] | None = None,
    set_current: bool = True,
) -> Any:
    return store.publish(
        timeline,
        producer_identity="deterministic-stage",
        producer_versions=versions or VALID_VERSIONS,
        canonical_inputs=tuple(timeline["canonical_inputs"]),
        set_current=set_current,
    )


def test_export_selects_current_and_replay_references_without_mutation(tmp_path: Path) -> None:
    service, store, projects = _service(tmp_path)
    timeline = _timeline()
    current = _publish(store, timeline)
    replay_versions = {
        "kind": "model",
        "taxonomy_version": "label-timeline-v1",
        "model": "vlm-test",
        "model_version": "v1",
        "prompt_version": "p2",
    }
    replay_package = deepcopy(timeline)
    replay = _publish(store, replay_package, versions=replay_versions, set_current=False)
    assert current.reference != replay.reference
    assert store.current_ref("proj/ep-0") == current.reference

    before_legacy = service.legacy_view("proj", 0)
    before_subtasks = deepcopy(projects.reader_instance.episode_summary.subtasks)
    before_current_bytes = (tmp_path / "artifacts-root" / current.reference).read_bytes()
    before_replay_bytes = (tmp_path / "artifacts-root" / replay.reference).read_bytes()
    before_history = store.history("proj/ep-0")

    current_export = service.export("proj", 0, format="json")
    replay_export = service.export("proj", 0, format="json", reference=replay.reference)
    repeat_current = service.export("proj", 0, format="json")
    assert current_export.content == repeat_current.content
    assert current_export.manifest["reference"] == current.reference
    assert replay_export.manifest["reference"] == replay.reference
    assert replay_export.manifest["producer_versions"]["prompt_version"] == "p2"
    assert current_export.manifest["producer_versions"]["kind"] == "deterministic"
    assert current_export.manifest["annotation_count"] == 6
    assert service.export("proj", 0, format="jsonl").format == "jsonl"
    assert service.export("proj", 0, format="lerobot").format == "lerobot"
    assert current_export.filename.startswith("label-timeline-ep-0-")

    assert store.current_ref("proj/ep-0") == current.reference
    assert store.history("proj/ep-0") == before_history
    assert service.legacy_view("proj", 0) == before_legacy
    assert projects.reader_instance.episode_summary.subtasks == before_subtasks
    assert (tmp_path / "artifacts-root" / current.reference).read_bytes() == before_current_bytes
    assert (tmp_path / "artifacts-root" / replay.reference).read_bytes() == before_replay_bytes


def test_export_includes_current_sidecar_notes_without_changing_lerobot_csv(
    tmp_path: Path,
) -> None:
    service, store, projects = _service(tmp_path)
    current = _publish(store, _timeline())
    root = projects.reader_instance.root
    no_sidecar_csv = service.export("proj", 0, format="lerobot").content
    before_package = (tmp_path / "artifacts-root" / current.reference).read_bytes()

    (root / "notes.md").write_text("dataset note", encoding="utf-8")
    (root / "notes").mkdir()
    (root / "notes" / "episode_000000.csv").write_text(
        "text\nepisode note\n", encoding="utf-8"
    )

    json_export = service.export("proj", 0, format="json")
    package = json.loads(json_export.content)
    assert json_export.manifest["reference"] == current.reference
    assert package["sidecar_notes"]["schema_version"] == "dataset-sidecar-notes/v1"
    assert [note["text"] for note in package["sidecar_notes"]["notes"]] == [
        "dataset note",
        "episode note",
    ]
    assert [note["scope"] for note in package["sidecar_notes"]["notes"]] == [
        "dataset",
        "episode",
    ]
    assert package["sidecar_notes"]["issues"] == []

    jsonl_records = [
        json.loads(line)
        for line in service.export("proj", 0, format="jsonl").content.decode("utf-8").splitlines()
    ]
    companion_records = [
        record
        for record in jsonl_records
        if record["record_type"] in {"sidecar_note", "sidecar_issue"}
    ]
    assert [record["record_type"] for record in companion_records] == [
        "sidecar_note",
        "sidecar_note",
    ]

    assert service.export("proj", 0, format="lerobot").content == no_sidecar_csv
    assert store.current_ref("proj/ep-0") == current.reference
    assert (tmp_path / "artifacts-root" / current.reference).read_bytes() == before_package


def test_export_rejects_missing_timeline_and_unrecorded_or_foreign_reference(
    tmp_path: Path,
) -> None:
    service, store, _projects = _service(tmp_path)
    with pytest.raises(KeyError, match="no label timeline"):
        service.export("proj", 0)

    current = _publish(store, _timeline())
    unknown = "artifacts/label-timeline/label-" + "b" * 64 + ".json"
    with pytest.raises(KeyError, match="not recorded"):
        service.export("proj", 0, reference=unknown)

    foreign_timeline = _timeline(episode_id="proj/ep-1")
    foreign = _publish(store, foreign_timeline)
    assert foreign.reference != current.reference
    with pytest.raises(KeyError, match="not recorded"):
        service.export("proj", 0, reference=foreign.reference)


def test_export_rejects_episode_id_mismatch_in_recorded_reference(tmp_path: Path) -> None:
    service, store, _projects = _service(tmp_path)
    foreign = _publish(store, _timeline(episode_id="proj/ep-1"))
    index_path = (
        tmp_path
        / "artifacts-root"
        / "label-timeline-index"
        / f"{hashlib.sha256(b'proj/ep-0').hexdigest()}.json"
    )
    index_path.parent.mkdir(parents=True, exist_ok=True)
    index_path.write_text(
        json.dumps(
            {
                "episode_id": "proj/ep-0",
                "current_ref": foreign.reference,
                "refs": [foreign.reference],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="belongs to"):
        service.export("proj", 0)


def test_export_rejects_tampered_package_and_invalid_timeline(tmp_path: Path) -> None:
    service, store, _projects = _service(tmp_path)
    valid = _publish(store, _timeline())
    target = tmp_path / "artifacts-root" / valid.reference
    target.write_text("{}", encoding="utf-8")
    with pytest.raises(TimelinePackageError, match="inconsistent version|digest check"):
        service.export("proj", 0)

    invalid_service, invalid_store, _ = _service(tmp_path / "invalid")
    invalid_timeline = _timeline()
    invalid_timeline["outcome"]["progress"] = 2.0
    invalid = _publish(invalid_store, invalid_timeline)
    with pytest.raises(ValueError, match="validation failed"):
        invalid_service.export("proj", 0)
    assert invalid.reference.startswith("artifacts/label-timeline/label-")


def test_export_rejects_missing_or_unresolved_evidence(tmp_path: Path) -> None:
    service, store, _projects = _service(tmp_path)
    missing_ref = "artifacts/label-timeline/evidence/missing.jpg"
    missing = _publish(store, _timeline(artifact_ref=missing_ref))
    with pytest.raises(ValueError, match="does not resolve"):
        service.export("proj", 0)
    assert missing.reference

    unresolved_service, unresolved_store, _ = _service(tmp_path / "unresolved")
    unresolved_timeline = _timeline()
    unresolved_evidence = _evidence(
        artifact_ref=None,
        resolved=False,
        unresolved_references=["evidence frame was unavailable"],
    )
    unresolved_timeline["stages"][0]["evidence"] = unresolved_evidence
    _publish(unresolved_store, unresolved_timeline)
    with pytest.raises(ValueError, match="unresolved export evidence"):
        unresolved_service.export("proj", 0)


def test_export_rejects_unresolved_object_state_transition(tmp_path: Path) -> None:
    service, store, _projects = _service(tmp_path)
    timeline = _timeline()
    timeline["object_states"] = [
        {
            "object_id": "cup-1",
            "category": "grasp_target",
            "transitions": [
                {
                    "status": "indeterminate",
                    "from_state": "on_table",
                    "to_state": None,
                    "confidence": None,
                    "limitation": "no deterministic evidence supports the transition",
                    "producer": _producer(),
                    "evidence": _evidence(
                        resolved=False,
                        unresolved_references=["transition evidence was unavailable"],
                    ),
                    "start_frame": 0,
                    "end_frame": 2,
                    "start_seconds": 0.0,
                    "end_seconds": 0.2,
                }
            ],
        }
    ]
    _publish(store, timeline)
    with pytest.raises(ValueError, match="unresolved export evidence"):
        service.export("proj", 0)


def test_export_rejects_unsupported_format(tmp_path: Path) -> None:
    service, _store, _projects = _service(tmp_path)
    with pytest.raises(ValueError, match="unsupported export format"):
        service.export("proj", 0, format="xml")
