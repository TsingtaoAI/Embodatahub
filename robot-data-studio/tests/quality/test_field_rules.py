from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from robot_data_studio.projects.service import ProjectService
from robot_data_studio.quality.field_rules import FieldRuleProfile
from robot_data_studio.quality.filter_models import (
    FilterConfig,
    FilterConfigPatch,
    FilterRun,
    FilterSummary,
)


def valid_profile(**overrides: object) -> FieldRuleProfile:
    document = {
        "profile_id": "dictionary-v1",
        "version": "1",
        "cameras": {
            "primary_camera": "observation.images.left",
            "cameras": {
                "observation.images.left": {"reference_frame": 0},
                "observation.images.right": {"semantic_anchor": "right-arm"},
            },
            "similarity_threshold": 0.8,
            "ambiguity_margin": 0.05,
        },
        "timing": {
            "reference_timebase": "state_action_timestamps",
            "speed_ratio_tolerance": 0.05,
            "dropped_frame_gap_multiple": 2.0,
        },
        "signals": [
            {
                "path": "observation.state",
                "indices": [0, 1, 2],
                "semantics": "pose",
                "step_threshold": 0.5,
            },
            {
                "path": "observation.state",
                "indices": [6],
                "semantics": "gripper",
                "position_tolerance": 0.01,
                "freeze_duration_seconds": 1.0,
                "command_path": "action",
                "command_indices": [6],
                "command_delta": 0.1,
            },
            {
                "path": "action",
                "indices": [6],
                "semantics": "gripper_command",
            },
        ],
        "metadata": [
            {
                "path": "observation.state",
                "indices": [0],
                "camera": "observation.images.left",
                "expected_unit": "m",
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
                },
                {
                    "id": "place",
                    "language": "en",
                    "task_type": "place",
                    "forms": ["place the cup"],
                },
            ],
            "incompatible_pairs": [["pick", "place"]],
        },
    }
    document.update(overrides)
    return FieldRuleProfile.model_validate(document)


def test_profile_digest_is_stable_and_content_sensitive() -> None:
    profile = valid_profile()
    assert profile.content_digest() == valid_profile().content_digest()
    changed = valid_profile(version="2")
    assert changed.content_digest() != profile.content_digest()


def test_absent_sections_only_disable_dependent_checks() -> None:
    camera_only = valid_profile(
        timing=None,
        signals=None,
        metadata=None,
        instructions=None,
    )
    assert camera_only.configured_checks() == ("camera_stream",)

    timing_only = valid_profile(
        cameras=None,
        signals=None,
        metadata=None,
        instructions=None,
    )
    assert timing_only.configured_checks() == ("video_timing",)


def test_filter_config_round_trips_the_profile() -> None:
    config = FilterConfig(field_rules=valid_profile())
    restored = FilterConfig.model_validate_json(config.model_dump_json())
    assert restored.field_rules is not None
    assert restored.field_rules.profile_id == "dictionary-v1"
    assert restored.field_rules.content_digest() == valid_profile().content_digest()


def test_patch_replaces_the_profile() -> None:
    patch = FilterConfigPatch(field_rules=valid_profile(version="3"))
    assert patch.field_rules is not None
    assert patch.field_rules.version == "3"


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"signals": [{"path": "  ", "semantics": "pose", "step_threshold": 1.0}]}, "path"),
        ({"timing": {"reference_timebase": "episode_duration", "speed_ratio_tolerance": float("inf")}}, "speed_ratio_tolerance"),
        ({"metadata": [{"path": "observation.state", "range": {"min": 2.0, "max": 1.0}}]}, "range.min"),
        ({"metadata": [{"path": "observation.state", "camera": "observation.images.top", "expected_unit": "m"}]}, "camera"),
        ({"signals": [
            {"path": "observation.state", "indices": [0], "semantics": "pose", "step_threshold": 1.0},
            {"path": "observation.state", "indices": [0, 1], "semantics": "pose", "step_threshold": 1.0},
        ]}, "overlapping"),
        ({"instructions": {"rules": [{"id": "pick", "task_type": "pick", "forms": ["pick up"]}]}}, "language"),
        ({"instructions": {"rules": [{"id": "pick", "language": "en", "forms": ["pick up"]}]}}, "task_type"),
        ({"signals": [{"path": "observation.state", "semantics": "gripper", "position_tolerance": 0.1, "freeze_duration_seconds": 1.0}]}, "command_path"),
    ],
)
def test_invalid_profiles_are_rejected(overrides: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        valid_profile(**overrides)


def test_profile_requires_at_least_one_section() -> None:
    with pytest.raises(ValueError, match="at least one check section"):
        FieldRuleProfile(profile_id="empty", version="1")


def test_empty_indices_are_rejected() -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        valid_profile(
            signals=[
                {
                    "path": "observation.state",
                    "indices": [],
                    "semantics": "pose",
                    "step_threshold": 0.5,
                }
            ]
        )


def test_documented_profile_examples_validate() -> None:
    document = Path(__file__).resolve().parents[2] / "docs" / "DETERMINISTIC_CHECKS.md"
    blocks = re.findall(r"```json\n(.*?)```", document.read_text(), re.DOTALL)

    assert blocks, "the deterministic checks document must contain a JSON example"
    for block in blocks:
        FieldRuleProfile.model_validate(json.loads(block))


def test_update_filter_config_applies_the_profile(tmp_path: Path) -> None:
    service = ProjectService(tmp_path / "artifacts")
    service.project = lambda project_id: object()  # type: ignore[method-assign]
    service.filter_config = lambda project_id: FilterConfig()  # type: ignore[method-assign]
    service._save_filter_config = lambda project_id, config: None  # type: ignore[method-assign]
    service._remember_filter_config = lambda project_id, config: None  # type: ignore[method-assign]

    updated = service.update_filter_config(
        "project-1", FilterConfigPatch(field_rules=valid_profile())
    )

    assert updated.field_rules is not None
    assert updated.field_rules.profile_id == "dictionary-v1"


def test_completed_run_keeps_its_profile_after_config_edit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = ProjectService(tmp_path / "artifacts")
    service.project = lambda project_id: object()  # type: ignore[method-assign]
    service.reader = lambda project_id: object()  # type: ignore[method-assign]
    applied = FilterConfig(field_rules=valid_profile())

    class FakeFilterService:
        def __init__(
            self,
            reader: object,
            config: FilterConfig,
            **kwargs: object,
        ) -> None:
            self.config = config
            self.check_events: tuple[dict[str, object], ...] = ()

        def run(self, on_progress: object = None, episode_indexes: object = None) -> FilterRun:
            return FilterRun(
                run_id="run-001",
                status="succeeded",
                summary=FilterSummary(
                    dataset_path="dataset",
                    total_episodes=0,
                    total_frames=0,
                    stages=[],
                    episodes=[],
                ),
            )

    monkeypatch.setattr(
        "robot_data_studio.projects.service.DatasetFilterService", FakeFilterService
    )
    service.filter_config = lambda project_id: applied  # type: ignore[method-assign]
    (tmp_path / "artifacts" / "projects" / "project-1").mkdir(parents=True)

    run = service.run_filters("project-1")
    snapshot = service.field_rules_snapshot("project-1", run.run_id)

    assert snapshot is not None
    assert snapshot["profile_id"] == "dictionary-v1"
    assert snapshot["digest"] == valid_profile().content_digest()

    service.filter_config = lambda project_id: FilterConfig(  # type: ignore[method-assign]
        field_rules=valid_profile(version="2")
    )
    assert service.field_rules_snapshot("project-1", run.run_id) == snapshot
