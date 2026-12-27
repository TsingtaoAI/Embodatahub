from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from robot_data_studio.lerobot.models import DatasetMetadata, EpisodeSummary
from robot_data_studio.projects.labeling_service import (
    LabelingBoundaryService,
    LabelTimelineSemanticResult,
)
from robot_data_studio.projects.service import ProjectService
from robot_data_studio.quality.field_rules import FieldRuleProfile
from robot_data_studio.quality.filter_models import FilterConfig


class _Reader:
    def __init__(self, root: Path) -> None:
        self.root = root

    def metadata(self) -> DatasetMetadata:
        return DatasetMetadata(
            path=str(self.root),
            format="lerobot",
            version="v3.0",
            robot_type="test",
            total_episodes=1,
            total_frames=7,
            fps=10.0,
            video_keys=[],
            scalar_keys=["observation.state", "action"],
            features={},
        )

    def episode(self, episode_index: int) -> EpisodeSummary:
        if episode_index != 0:
            raise KeyError(f"episode {episode_index} does not exist")
        return EpisodeSummary(
            episode_index=0,
            length=7,
            duration_seconds=0.7,
            tasks=["pick up the cup"],
            data_file="data.parquet",
            video_files={},
            video_start_seconds={},
            video_end_seconds={},
        )

    def read_episode_frames(self, episode_index: int) -> list[SimpleNamespace]:
        states = [
            (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0),
            (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0),
            (0.1, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
            (0.2, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
            (0.3, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
            (0.3, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0),
            (0.3, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0),
        ]
        return [
            SimpleNamespace(
                frame_index=index,
                timestamp=index / 10.0,
                observation_state=list(state),
                action=[0.0, 0.0, 0.0],
            )
            for index, state in enumerate(states)
        ]


def _dictionary_document(*, include_state: bool = True) -> dict[str, object]:
    fields: list[dict[str, object]] = [
        {
            "path": "action",
            "semantics": "action",
            "unit": "rad",
            "axis": "z",
            "sampling_rate_hz": 10.0,
            "range": {"min": -1.0, "max": 1.0},
            "action_target": True,
        }
    ]
    if include_state:
        fields.insert(
            0,
            {
                "path": "observation.state",
                "semantics": "pose",
                "unit": "rad",
                "axis": "z",
                "sampling_rate_hz": 10.0,
                "range": {"min": -1.0, "max": 1.0},
                "action_target": False,
            },
        )
    return {
        "schema_version": "1.0",
        "dictionary_id": "rds-canonical-fields",
        "version": "1.0.0",
        "fields": fields,
    }


def _profile(**dictionary: str | None) -> FieldRuleProfile:
    document: dict[str, object] = {
        "profile_id": "annotation-dictionary",
        "version": "1",
        "signals": [
            {
                "path": "observation.state",
                "semantics": "pose",
                "indices": [0, 1, 2],
                "step_threshold": 0.02,
            },
            {
                "path": "observation.state",
                "semantics": "gripper",
                "indices": [6],
                "position_tolerance": 0.01,
                "freeze_duration_seconds": 0.5,
                "command_path": "action",
                "command_indices": [0],
                "command_delta": 0.5,
                "closed_threshold": 0.5,
            },
            {
                "path": "action",
                "indices": [0],
                "semantics": "gripper_command",
            },
        ],
    }
    document.update(dictionary)
    return FieldRuleProfile.model_validate(document)


def _service(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    profile: FieldRuleProfile,
) -> tuple[ProjectService, LabelingBoundaryService]:
    artifacts = tmp_path / "artifacts"
    projects = ProjectService(artifacts)
    reader = _Reader(tmp_path / "dataset")
    projects.project = lambda project_id: object()  # type: ignore[method-assign]
    projects.reader = lambda project_id: reader  # type: ignore[method-assign]
    projects.filter_config = lambda project_id: FilterConfig(field_rules=profile)  # type: ignore[method-assign]
    projects.filter_summary_normalized = lambda project_id: []  # type: ignore[method-assign]
    monkeypatch.setattr(
        LabelingBoundaryService,
        "_semantic_result",
        lambda self, project_id, episode_index, anchors, frames, declarations, dense_scopes=(), execution_binding=None: (
            LabelTimelineSemanticResult(False, "semantic provider unavailable")
        ),
    )
    return projects, LabelingBoundaryService(projects, artifacts)


def test_annotation_production_records_dictionary_version_and_uses_declarations(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    projects = ProjectService(tmp_path / "artifacts")
    projects.project = lambda project_id: object()  # type: ignore[method-assign]
    dictionary = projects.register_field_dictionary(
        "project-1",
        _dictionary_document(),
    )
    profile = _profile(
        dictionary_id=dictionary.dictionary_id,
        dictionary_version=dictionary.version,
        dictionary_digest=dictionary.content_digest(),
    )
    projects, labeling = _service(tmp_path, monkeypatch, profile)

    produced = labeling.produce("project-1", 0, publish_current=False)
    timeline = produced.timeline

    assert timeline["field_dictionary"] == {
        "dictionary_id": "rds-canonical-fields",
        "dictionary_version": "1.0.0",
        "dictionary_digest": dictionary.content_digest(),
        "status": "resolved",
        "limitation": "",
        "declarations": [
            {
                "path": "observation.state",
                "unit": "rad",
                "axis": "z",
                "sampling_rate_hz": 10.0,
                "action_target": False,
            },
            {
                "path": "action",
                "unit": "rad",
                "axis": "z",
                "sampling_rate_hz": 10.0,
                "action_target": True,
            },
        ],
    }
    assert [stage["name"] for stage in timeline["stages"]] == [
        "approach",
        "grasp",
        "transport",
        "release",
        "retreat",
    ]
    assert [subgoal["status"] for subgoal in timeline["subgoals"]] == [
        "achieved",
        "achieved",
        "achieved",
    ]
    assert timeline["outcome"]["status"] == "success"

    exported = labeling.export("project-1", 0, format="json")
    assert exported.manifest["field_dictionary"] == timeline["field_dictionary"]
    csv_text = labeling.export("project-1", 0, format="lerobot").content.decode("utf-8")
    rows = list(csv.DictReader(io.StringIO(csv_text)))
    assert json.loads(rows[0]["field_dictionary_json"]) == timeline["field_dictionary"]


def test_missing_dictionary_declaration_marks_derived_relations_indeterminate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    projects = ProjectService(tmp_path / "artifacts")
    projects.project = lambda project_id: object()  # type: ignore[method-assign]
    dictionary = projects.register_field_dictionary(
        "project-1",
        _dictionary_document(include_state=False),
    )
    profile = _profile(
        dictionary_id=dictionary.dictionary_id,
        dictionary_version=dictionary.version,
        dictionary_digest=dictionary.content_digest(),
    )
    projects, labeling = _service(tmp_path, monkeypatch, profile)

    produced = labeling.produce("project-1", 0, publish_current=False)
    timeline = produced.timeline

    assert timeline["field_dictionary"]["status"] == "resolved"
    assert timeline["field_dictionary"]["dictionary_version"] == "1.0.0"
    assert timeline["field_dictionary"]["limitation"] == ""
    assert [stage["name"] for stage in timeline["stages"]] == ["indeterminate"]
    assert timeline["stages"][0]["confidence"] is None
    assert "missing from the field dictionary" in timeline["stages"][0]["limitation"]
    assert all(subgoal["status"] == "indeterminate" for subgoal in timeline["subgoals"])
    assert all(subgoal["confidence"] is None for subgoal in timeline["subgoals"])
    assert timeline["outcome"]["status"] == "indeterminate"


def test_unresolved_dictionary_reference_records_unavailable_basis(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    profile = _profile(
        dictionary_id="rds-canonical-fields",
        dictionary_version="1.0.0",
        dictionary_digest="b" * 64,
    )
    _, labeling = _service(tmp_path, monkeypatch, profile)

    produced = labeling.produce("project-1", 0, publish_current=False)
    timeline = produced.timeline

    assert timeline["field_dictionary"]["status"] == "unavailable"
    assert timeline["field_dictionary"]["declarations"] == []
    assert timeline["field_dictionary"]["dictionary_id"] == "rds-canonical-fields"
    assert timeline["field_dictionary"]["dictionary_version"] == "1.0.0"
    assert "unavailable" in timeline["field_dictionary"]["limitation"]
    assert [stage["name"] for stage in timeline["stages"]] == ["indeterminate"]
    assert all(subgoal["status"] == "indeterminate" for subgoal in timeline["subgoals"])
    assert timeline["outcome"]["status"] == "indeterminate"


def test_missing_dictionary_configuration_does_not_fabricate_relations(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    profile = _profile()
    _, labeling = _service(tmp_path, monkeypatch, profile)

    produced = labeling.produce("project-1", 0, publish_current=False)
    timeline = produced.timeline

    assert timeline["field_dictionary"] == {
        "dictionary_id": None,
        "dictionary_version": None,
        "dictionary_digest": None,
        "status": "unavailable",
        "limitation": "no field dictionary reference is configured for annotation production",
        "declarations": [],
    }
    assert [stage["name"] for stage in timeline["stages"]] == ["indeterminate"]
    assert timeline["outcome"]["status"] == "indeterminate"
