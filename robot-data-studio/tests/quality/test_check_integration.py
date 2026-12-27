"""Compose the deterministic checks with the filter service and stored runs."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from robot_data_studio.audit import events
from robot_data_studio.lerobot.models import DatasetMetadata, EpisodeFrame, EpisodeSummary
from robot_data_studio.projects.service import ProjectService
from robot_data_studio.quality.audit_adapter import EventContext
from robot_data_studio.quality.check_runner import run_deterministic_checks
from robot_data_studio.quality.declaration_snapshot import DeclarationSnapshotStore
from robot_data_studio.quality.field_dictionary import FieldDictionaryStore
from robot_data_studio.quality.field_rules import FieldRuleProfile
from robot_data_studio.quality.filter_models import (
    ALL_FILTER_CHECK_IDS,
    ALL_FILTER_STAGE_IDS,
    FilterCheckResult,
    FilterConfig,
    FilterRun,
    FilterSummary,
)
from robot_data_studio.quality.filter_service import DatasetFilterService

CONTRACT = (
    Path(__file__).resolve().parents[3] / "contracts/audit-provenance/v1/audit-event.schema.json"
)
VALIDATOR = Draft202012Validator(json.loads(CONTRACT.read_text()))

_SUMMARY_FIELDS = {
    "dataset_path",
    "total_episodes",
    "total_frames",
    "stages",
    "episodes",
    "checks",
    "consistency",
}
_STAGE_FIELDS = {
    "id", "label", "count", "status", "skipped_reason", "limitation_reason",
    "status_counts", "reasons",
}
_CHECK_FIELDS = {
    "check_id",
    "status",
    "scope",
    "profile_id",
    "profile_version",
    "profile_digest",
    "dictionary_id",
    "dictionary_version",
    "dictionary_digest",
    "primary_camera",
    "primary_camera_source",
    "evaluated",
    "total",
    "samples",
    "sampling_rate",
    "reason",
    "limitations",
    "event_ids",
    "motion_evidence",
}


class JumpReader:
    """One episode whose pose jumps and whose gripper ignores a command."""

    root = Path("/tmp/check-integration-dataset")

    def metadata(self) -> DatasetMetadata:
        return DatasetMetadata(
            path=str(self.root),
            format="lerobot",
            version="v3.0",
            robot_type="test",
            total_episodes=1,
            total_frames=101,
            fps=50,
            video_keys=[],
            scalar_keys=["observation.state", "action"],
            features={},
        )

    def list_episodes(self, limit: int | None = None) -> list[EpisodeSummary]:
        episodes = [self.episode(0)]
        return episodes[:limit] if limit is not None else episodes

    def episode(self, episode_index: int) -> EpisodeSummary:
        return EpisodeSummary(
            episode_index=episode_index,
            length=101,
            duration_seconds=2.02,
            tasks=["test spike"],
            data_file="data.parquet",
            video_files={},
            video_start_seconds={},
            video_end_seconds={},
        )

    def read_episode_frames(self, episode_index: int) -> list[EpisodeFrame]:
        frames = []
        for index in range(101):
            frames.append(
                EpisodeFrame(
                    frame_index=index,
                    timestamp=index / 50,
                    observation_state=[10.0 if index == 50 else 0.0, 0.0],
                    action=[0.0, 1.0 if index >= 50 else 0.0],
                )
            )
        return frames


class DeclaredJumpReader(JumpReader):
    """Same signal data, but with observed declarations on the dataset."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def metadata(self) -> DatasetMetadata:
        return DatasetMetadata(
            path=str(self.root),
            format="lerobot",
            version="v3.0",
            robot_type="test",
            total_episodes=1,
            total_frames=101,
            fps=50,
            video_keys=[],
            scalar_keys=["observation.state", "action"],
            features={
                "observation.state": {
                    "dtype": "float32",
                    "shape": [2],
                    "unit": "rad",
                    "axis": "joint",
                },
                "action": {
                    "dtype": "float32",
                    "shape": [2],
                    "unit": "rad",
                    "axis": "joint",
                },
            },
        )

    def episode(self, episode_index: int) -> EpisodeSummary:
        return EpisodeSummary(
            episode_index=episode_index,
            length=101,
            duration_seconds=2.02,
            tasks=["pick up the cup"],
            data_file="data.parquet",
            video_files={},
            video_start_seconds={},
            video_end_seconds={},
        )


def integration_profile(**overrides: object) -> FieldRuleProfile:
    document: dict[str, object] = {
        "profile_id": "check-integration",
        "version": "1",
        "signals": [
            {
                "path": "observation.state",
                "indices": [0],
                "semantics": "pose",
                "step_threshold": 0.5,
            },
            {
                "path": "observation.state",
                "indices": [1],
                "semantics": "gripper",
                "position_tolerance": 0.01,
                "freeze_duration_seconds": 0.5,
                "command_path": "action",
                "command_indices": [1],
                "command_delta": 0.5,
            },
            {"path": "action", "indices": [1], "semantics": "gripper_command"},
        ],
        "metadata": [
            {
                "path": "observation.state",
                "indices": [0],
                "range": {"min": -1.0, "max": 1.0},
                "required_declarations": ["unit"],
            }
        ],
        "instructions": {
            "rules": [
                {
                    "id": "pick",
                    "language": "en",
                    "task_type": "pick",
                    "forms": ["pick up the cup"],
                }
            ],
        },
    }
    document.update(overrides)
    return FieldRuleProfile.model_validate(document)


def test_without_a_profile_every_check_is_unconfigured() -> None:
    summary = DatasetFilterService(JumpReader(), FilterConfig()).summary()

    assert [check.check_id for check in summary.checks] == list(ALL_FILTER_CHECK_IDS)
    assert {check.status for check in summary.checks} == {"unconfigured"}
    assert all(check.profile_id is None for check in summary.checks)
    assert all(check.profile_digest is None for check in summary.checks)
    assert all(check.event_ids == [] for check in summary.checks)


def test_legacy_summary_fields_and_response_shape_are_preserved() -> None:
    summary = DatasetFilterService(JumpReader(), FilterConfig()).summary()
    document = json.loads(summary.model_dump_json())

    assert set(document) == _SUMMARY_FIELDS
    assert [stage.id for stage in summary.stages] == list(ALL_FILTER_STAGE_IDS)
    assert set(document["stages"][0]) == _STAGE_FIELDS
    assert set(document["episodes"][0]["stage_status"]) <= set(ALL_FILTER_STAGE_IDS)
    assert {
        "visual_quality",
        "sudden_change",
        "state_action_alignment",
        "extreme_value",
        "kinematic_consistency",
        "orientation_alignment",
        "metadata_completeness",
    } <= set(document["episodes"][0]["stage_status"])
    assert set(document["checks"][0]) == _CHECK_FIELDS
    assert document["episodes"][0]["critical_findings"] == []

    run = FilterRun(run_id="run-1", status="succeeded", summary=summary)
    run_document = json.loads(run.model_dump_json())
    assert set(run_document["summary"]) == _SUMMARY_FIELDS
    assert run_document["summary"]["checks"] == document["checks"]


def test_run_reports_mixed_check_statuses(tmp_path: Path) -> None:
    context = EventContext(
        project_id="project-1",
        run_id="",
        dataset_id="dataset-1",
        stage_id="visual_quality",
    )
    service = DatasetFilterService(
        JumpReader(),
        FilterConfig(field_rules=integration_profile()),
        event_context=context,
        check_store_root=tmp_path / "runs",
    )

    run = service.run()
    statuses = {check.check_id: check.status for check in run.summary.checks}

    assert statuses == {
        "camera_stream": "unconfigured",
        "video_timing": "unconfigured",
        "signal_integrity": "unconfigured",
        "field_metadata": "finding",
        "instruction_consistency": "indeterminate",
    }
    assert run.summary.episodes[0].stage_status["sudden_change"].count >= 1


def test_service_path_uses_metadata_and_sidecar_declarations(tmp_path: Path) -> None:
    reader = DeclaredJumpReader(tmp_path)
    (tmp_path / "notes.json").write_text(
        json.dumps(
            {
                "instruction_language": "en",
                "instruction_task_type": "pick",
                "signals": {
                    "observation.state": {"unit": "rad", "axis": "joint"}
                },
                "cameras": {"cam_high": {"reference_frame": 3}},
            }
        ),
        encoding="utf-8",
    )
    service = DatasetFilterService(
        reader,
        FilterConfig(field_rules=integration_profile()),
        check_store_root=tmp_path / "runs",
    )

    run = service.run()
    statuses = {check.check_id: check.status for check in run.summary.checks}
    codes = [document["code"] for document in service.check_events]

    assert statuses["instruction_consistency"] == "passed"
    assert "field_metadata_missing" not in codes
    assert service._dataset_declarations().signals["observation.state"].unit == "rad"
    assert service._dataset_declarations().instruction_language == "en"
    assert service._dataset_declarations().cameras["cam_high"].reference_frame == 3


def test_invalid_sidecar_declaration_does_not_fall_back_to_metadata(tmp_path: Path) -> None:
    reader = DeclaredJumpReader(tmp_path)
    (tmp_path / "notes.json").write_text(
        json.dumps(
            {
                "instruction_language": 42,
                "signals": {"observation.state": {"unit": 42}},
            }
        ),
        encoding="utf-8",
    )
    service = DatasetFilterService(reader, FilterConfig())

    declarations = service._dataset_declarations()

    assert declarations.instruction_language is None
    assert declarations.signals["observation.state"].unit is None
    assert declarations.signals["action"].unit == "rad"


def test_findings_publish_valid_stage_mapped_events(tmp_path: Path) -> None:
    dictionary_store = FieldDictionaryStore(tmp_path / "field-dictionaries")
    dictionary = dictionary_store.register(integration_dictionary_document())
    profile = integration_profile(
        dictionary_id=dictionary.dictionary_id,
        dictionary_version=dictionary.version,
        dictionary_digest=dictionary.content_digest(),
    )
    context = EventContext(
        project_id="project-1",
        run_id="",
        dataset_id="dataset-1",
        stage_id="visual_quality",
    )
    service = DatasetFilterService(
        JumpReader(),
        FilterConfig(field_rules=profile),
        event_context=context,
        check_store_root=tmp_path / "runs",
        field_dictionary_store=dictionary_store,
    )

    run = service.run()
    signal = next(
        check for check in run.summary.checks if check.check_id == "signal_integrity"
    )
    metadata = next(
        check for check in run.summary.checks if check.check_id == "field_metadata"
    )

    assert signal.profile_id == "check-integration"
    assert signal.profile_version == "1"
    assert signal.profile_digest == profile.content_digest()
    assert signal.dictionary_id == dictionary.dictionary_id
    assert signal.dictionary_version == dictionary.version
    assert signal.dictionary_digest == dictionary.content_digest()
    assert signal.evaluated == signal.total
    assert signal.total >= 1
    assert signal.event_ids
    assert metadata.event_ids
    assert service.check_events
    assert {document["event_id"] for document in service.check_events} == (
        set(signal.event_ids) | set(metadata.event_ids)
    )
    stages: dict[str, str] = {}
    for document in service.check_events:
        VALIDATOR.validate(document)
        parsed = events.parse_event_document(document)
        assert parsed.detail_target.run_id == run.run_id
        assert document["episode_id"] == "0"
        stages[document["code"]] = parsed.detail_target.stage_id
    assert stages == {
        "action_jump": "sudden_change",
        "gripper_frozen": "sudden_change",
        "field_metadata_missing": "metadata_completeness",
        "extreme_value": "extreme_value",
    }

    snapshot_store = DeclarationSnapshotStore(tmp_path / "runs" / run.run_id)
    artifact_refs = [
        item["artifact_ref"]
        for document in service.check_events
        for item in document["evidence"]
        if item["kind"] == "artifact"
    ]
    assert artifact_refs
    for artifact_ref in artifact_refs:
        snapshot = snapshot_store.resolve(artifact_ref)
        assert snapshot["profile"]["profile_id"] == "check-integration"
        assert snapshot["profile"]["dictionary_id"] == dictionary.dictionary_id
        assert snapshot["check"] == "field_metadata"


def integration_dictionary_document() -> dict[str, object]:
    return {
        "schema_version": "1.0",
        "dictionary_id": "rds-canonical-fields",
        "version": "1.0.0",
        "fields": [
            {
                "path": "observation.state",
                "semantics": "pose",
                "unit": "rad",
                "axis": "z",
                "sampling_rate_hz": 50.0,
                "range": {"min": -1.0, "max": 1.0},
                "action_target": False,
            },
            {
                "path": "action",
                "semantics": "gripper_command",
                "unit": "rad",
                "axis": "z",
                "sampling_rate_hz": 50.0,
                "range": {"min": -1.0, "max": 1.0},
                "action_target": True,
            },
        ],
    }


def test_results_carry_dictionary_reference_without_losing_profile_fields(
    tmp_path: Path,
) -> None:
    dictionary_store = FieldDictionaryStore(tmp_path / "field-dictionaries")
    dictionary = dictionary_store.register(integration_dictionary_document())
    profile = integration_profile(
        dictionary_id=dictionary.dictionary_id,
        dictionary_version=dictionary.version,
        dictionary_digest=dictionary.content_digest(),
    )
    context = EventContext(
        project_id="project-1",
        run_id="",
        dataset_id="dataset-1",
        stage_id="visual_quality",
    )
    service = DatasetFilterService(
        JumpReader(),
        FilterConfig(field_rules=profile),
        event_context=context,
        check_store_root=tmp_path / "runs",
        field_dictionary_store=dictionary_store,
    )

    run = service.run()
    signal = next(
        check for check in run.summary.checks if check.check_id == "signal_integrity"
    )
    metadata = next(
        check for check in run.summary.checks if check.check_id == "field_metadata"
    )
    assert signal.profile_id == "check-integration"
    assert signal.profile_version == "1"
    assert signal.profile_digest == profile.content_digest()
    assert signal.dictionary_id == "rds-canonical-fields"
    assert signal.dictionary_version == "1.0.0"
    assert signal.dictionary_digest == dictionary.content_digest()
    assert metadata.status == "finding"

    snapshot_store = DeclarationSnapshotStore(tmp_path / "runs" / run.run_id)
    artifact_refs = [
        item["artifact_ref"]
        for document in service.check_events
        for item in document["evidence"]
        if item["kind"] == "artifact"
    ]
    assert artifact_refs
    snapshot = snapshot_store.resolve(artifact_refs[0])
    assert snapshot["profile"]["dictionary_id"] == "rds-canonical-fields"
    assert snapshot["profile"]["dictionary_version"] == "1.0.0"
    assert snapshot["profile"]["dictionary_digest"] == dictionary.content_digest()
    assert snapshot["expected"]["unit"] == "rad"


def test_signal_paths_follow_dictionary_and_profile_names(tmp_path: Path) -> None:
    document = integration_dictionary_document()
    document["fields"][0]["path"] = "robot.joints"
    document["fields"][1]["path"] = "robot.commands"
    dictionary_store = FieldDictionaryStore(tmp_path / "field-dictionaries")
    dictionary = dictionary_store.register(document)
    profile = integration_profile(
        dictionary_id=dictionary.dictionary_id,
        dictionary_version=dictionary.version,
        dictionary_digest=dictionary.content_digest(),
        signals=[
            {
                "path": "robot.joints",
                "indices": [0],
                "semantics": "pose",
                "step_threshold": 0.5,
            },
            {
                "path": "robot.joints",
                "indices": [1],
                "semantics": "gripper",
                "position_tolerance": 0.01,
                "freeze_duration_seconds": 0.5,
                "command_path": "robot.commands",
                "command_indices": [1],
                "command_delta": 0.5,
            },
            {"path": "robot.commands", "indices": [1], "semantics": "gripper_command"},
        ],
    )
    service = DatasetFilterService(
        JumpReader(),
        FilterConfig(field_rules=profile),
        field_dictionary_store=dictionary_store,
    )

    summary = service.summary()
    signal = next(check for check in summary.checks if check.check_id == "signal_integrity")

    assert signal.status == "finding"
    assert signal.dictionary_id == dictionary.dictionary_id


def test_signal_definition_missing_from_dictionary_is_unconfigured(tmp_path: Path) -> None:
    dictionary_store = FieldDictionaryStore(tmp_path / "field-dictionaries")
    dictionary = dictionary_store.register(integration_dictionary_document())
    profile = integration_profile(
        dictionary_id=dictionary.dictionary_id,
        dictionary_version=dictionary.version,
        dictionary_digest=dictionary.content_digest(),
        signals=[
            {
                "path": "robot.missing_pose",
                "indices": [0],
                "semantics": "pose",
                "step_threshold": 0.5,
            }
        ],
    )
    service = DatasetFilterService(
        JumpReader(),
        FilterConfig(field_rules=profile),
        field_dictionary_store=dictionary_store,
    )

    summary = service.summary()
    signal = next(check for check in summary.checks if check.check_id == "signal_integrity")

    assert signal.status == "unconfigured"
    assert "missing from field dictionary" in signal.reason


def test_bound_profile_with_unresolvable_dictionary_reports_unavailable(
    tmp_path: Path,
) -> None:
    profile = integration_profile(
        dictionary_id="rds-canonical-fields",
        dictionary_version="1.0.0",
        dictionary_digest="b" * 64,
    )
    context = EventContext(
        project_id="project-1",
        run_id="",
        dataset_id="dataset-1",
        stage_id="visual_quality",
    )
    service = DatasetFilterService(
        JumpReader(),
        FilterConfig(field_rules=profile),
        event_context=context,
        check_store_root=tmp_path / "runs",
        field_dictionary_store=FieldDictionaryStore(tmp_path / "field-dictionaries"),
    )

    run = service.run()
    metadata = next(
        check for check in run.summary.checks if check.check_id == "field_metadata"
    )

    assert metadata.status == "unavailable"
    assert "unavailable" in metadata.reason
    assert metadata.dictionary_id == "rds-canonical-fields"
    assert metadata.dictionary_version == "1.0.0"
    assert metadata.dictionary_digest == "b" * 64
    assert metadata.event_ids == []
    metadata_events = [
        document
        for document in service.check_events
        if document["code"] in {
            "field_unit_mismatch",
            "field_axis_mismatch",
            "extrinsic_mismatch",
            "field_metadata_missing",
            "extreme_value",
        }
    ]
    assert metadata_events == []


def test_legacy_check_result_without_dictionary_fields_is_readable() -> None:
    legacy = {
        "check_id": "signal_integrity",
        "status": "passed",
        "scope": "dataset",
        "profile_id": "legacy-profile",
        "profile_version": "1",
        "profile_digest": "a" * 64,
        "evaluated": 1,
        "total": 1,
        "samples": 10,
        "sampling_rate": 30.0,
        "reason": "legacy check passed",
        "limitations": [],
        "event_ids": [],
    }
    result = FilterCheckResult.model_validate(legacy)
    assert result.profile_id == "legacy-profile"
    assert result.profile_version == "1"
    assert result.profile_digest == "a" * 64
    assert result.dictionary_id is None
    assert result.dictionary_version is None
    assert result.dictionary_digest is None
    document = result.model_dump(mode="json")
    assert document["profile_id"] == "legacy-profile"
    assert document["dictionary_id"] is None
    assert document["dictionary_version"] is None
    assert document["dictionary_digest"] is None


def test_preparation_failures_mark_every_check_unavailable() -> None:
    composition = run_deterministic_checks(
        integration_profile(),
        [],
        store=None,
        context=None,
        episode_errors={0: "frames could not be decoded"},
    )

    assert [check.check_id for check in composition.checks] == list(ALL_FILTER_CHECK_IDS)
    assert {check.status for check in composition.checks} == {"unavailable"}
    assert all(
        "frames could not be decoded" in check.reason for check in composition.checks
    )
    assert composition.events == ()


def test_service_reports_unavailable_when_episode_inputs_fail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = DatasetFilterService(JumpReader(), FilterConfig(field_rules=integration_profile()))

    def fail(episode: object, states: object, actions: object, profile: object, dictionary: object) -> None:
        raise RuntimeError("frames unavailable for checks")

    monkeypatch.setattr(service, "_check_episode_data", fail)

    summary = service.summary()

    assert {check.status for check in summary.checks} == {"unavailable"}
    assert all("frames unavailable for checks" in check.reason for check in summary.checks)


def test_project_run_persists_check_results_and_events(tmp_path: Path) -> None:
    service = ProjectService(tmp_path / "artifacts")
    applied = FilterConfig(field_rules=integration_profile())
    service.project = lambda project_id: object()  # type: ignore[method-assign]
    service.reader = lambda project_id: JumpReader()  # type: ignore[method-assign]
    service.filter_config = lambda project_id: applied  # type: ignore[method-assign]

    run = service.run_filters("project-1")
    report = service.filter_check_report("project-1", run.run_id)

    assert report is not None
    assert report.run_id == run.run_id
    assert [check.check_id for check in report.checks] == list(ALL_FILTER_CHECK_IDS)
    assert {check.status for check in report.checks} >= {"finding", "unconfigured"}
    event_ids = {event_id for check in report.checks for event_id in check.event_ids}
    assert event_ids
    assert {document["event_id"] for document in report.events} == event_ids
    for document in report.events:
        VALIDATOR.validate(document)
        events.parse_event_document(document)

    snapshot = service.field_rules_snapshot("project-1", run.run_id)
    assert snapshot is not None
    assert snapshot["digest"] == applied.field_rules.content_digest()  # type: ignore[union-attr]
    assert snapshot["profile_id"] == "check-integration"
    assert snapshot["version"] == "1"
    assert snapshot["dictionary_id"] is None
    assert snapshot["dictionary_version"] is None
    assert snapshot["dictionary_digest"] is None
    assert snapshot["profile"]["profile_id"] == "check-integration"  # type: ignore[index]
    assert service.filter_summary("project-1").checks == report.checks


def test_project_service_registers_dictionary_and_wires_validation(
    tmp_path: Path,
) -> None:
    service = ProjectService(tmp_path / "artifacts")
    service.project = lambda project_id: object()  # type: ignore[method-assign]
    service.reader = lambda project_id: JumpReader()  # type: ignore[method-assign]
    dictionary = service.register_field_dictionary(
        "project-1",
        integration_dictionary_document(),
    )
    applied = FilterConfig(
        field_rules=integration_profile(
            dictionary_id=dictionary.dictionary_id,
            dictionary_version=dictionary.version,
            dictionary_digest=dictionary.content_digest(),
        )
    )
    service.filter_config = lambda project_id: applied  # type: ignore[method-assign]

    run = service.run_filters("project-1", _skip_budget_check=True)
    report = service.filter_check_report("project-1", run.run_id)

    assert report is not None
    metadata = next(
        check for check in report.checks if check.check_id == "field_metadata"
    )
    assert metadata.status == "finding"
    assert metadata.dictionary_id == "rds-canonical-fields"
    assert metadata.dictionary_version == "1.0.0"
    assert metadata.dictionary_digest == dictionary.content_digest()
    snapshot = service.field_rules_snapshot("project-1", run.run_id)
    assert snapshot is not None
    assert snapshot["dictionary_id"] == "rds-canonical-fields"
    assert snapshot["dictionary_version"] == "1.0.0"
    assert snapshot["dictionary_digest"] == dictionary.content_digest()
    snapshot_store = DeclarationSnapshotStore(
        tmp_path / "artifacts" / "projects" / "project-1" / "filters" / "runs" / run.run_id
    )
    artifact_refs = [
        item["artifact_ref"]
        for document in report.events
        for item in document["evidence"]
        if item["kind"] == "artifact"
    ]
    assert artifact_refs
    assert snapshot_store.resolve(artifact_refs[0])["expected"]["unit"] == "rad"


def test_historical_summary_reports_checks_as_not_run(tmp_path: Path) -> None:
    service = ProjectService(tmp_path / "artifacts")
    project_dir = tmp_path / "artifacts" / "projects" / "legacy"
    project_dir.mkdir(parents=True)
    document = FilterSummary(
        dataset_path="dataset",
        total_episodes=0,
        total_frames=0,
        stages=[],
        episodes=[],
    ).model_dump(mode="json")
    document.pop("checks", None)
    store = project_dir / "filter_summary.json"
    store.write_text(json.dumps(document), encoding="utf-8")
    service.project = lambda project_id: object()  # type: ignore[method-assign]

    summary = service.filter_summary("legacy")

    assert [check.check_id for check in summary.checks] == list(ALL_FILTER_CHECK_IDS)
    assert {check.status for check in summary.checks} == {"unavailable"}
    assert all("not run" in check.reason for check in summary.checks)
    assert "checks" not in json.loads(store.read_text(encoding="utf-8"))
