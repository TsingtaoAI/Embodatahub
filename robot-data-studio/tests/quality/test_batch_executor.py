from __future__ import annotations

from types import SimpleNamespace

from robot_data_studio.governance.batch_executor import ProjectBatchExecutor
from robot_data_studio.quality.batch_orchestration import (
    BatchState,
    MockExecutor,
    MockOutcome,
    create_batch_job,
    resume_batch,
)
from robot_data_studio.quality.models import CleaningConfig


class _Projects:
    def __init__(self) -> None:
        self.cleaning_calls: list[tuple[str, list[int]]] = []
        self.labeling_calls: list[tuple[str, int]] = []
        self.config_resolutions: list[tuple[str, str]] = []
        self.registered_config = CleaningConfig(pass_threshold=0.95, review_threshold=0.7)
        self.registered_configs = {"config-v1": self.registered_config}

    def cleaning_config(self, project_id: str, config_version: str) -> CleaningConfig:
        self.config_resolutions.append((project_id, config_version))
        if config_version not in self.registered_configs:
            raise KeyError(f"cleaning config version {config_version!r} is not registered")
        return self.registered_configs[config_version]

    def run_cleaning(
        self, project_id: str, config: object, *, episode_indexes: list[int]
    ):
        self.cleaning_calls.append((project_id, episode_indexes))
        assert isinstance(config, CleaningConfig)
        assert config is self.registered_config
        if episode_indexes == [1]:
            raise RuntimeError("reader failed")
        return SimpleNamespace(
            run_id=f"clean-run-{episode_indexes[0]}",
            summary=SimpleNamespace(
                results=[
                    SimpleNamespace(
                        episode_index=episode_indexes[0],
                        result_version=f"clean-v{episode_indexes[0]}",
                        cost=SimpleNamespace(
                            model_dump=lambda mode: {
                                "cost": 0.2,
                                "episode_index": episode_indexes[0],
                            }
                        ),
                    )
                ]
            ),
        )

    def episode_cost_entry(self, project_id: str, episode_index: int):
        return {"cost": 0.2, "episode_index": episode_index}

    def produce_label_timeline(self, project_id: str, episode_index: int):
        self.labeling_calls.append((project_id, episode_index))
        return SimpleNamespace(label_version=f"label-v{episode_index}")


def _state(target: str) -> BatchState:
    return BatchState(
        job=create_batch_job(
            job_id="batch-1",
            project_id="project-1",
            episode_ids=("ep-0", "ep-1"),
            config_version="config-v1",
            execution_target=target,
            target_version="target-v2",
            priority=50,
            concurrency_limit=2,
        )
    )


def test_real_cleaning_executor_runs_each_episode_and_isolates_failure() -> None:
    projects = _Projects()
    result = resume_batch(
        _state("cleaning"),
        executor=ProjectBatchExecutor(projects),
    )

    assert projects.cleaning_calls == [("project-1", [0]), ("project-1", [1])]
    assert projects.config_resolutions == [
        ("project-1", "config-v1"),
        ("project-1", "config-v1"),
    ]
    first, second = result.state.records
    assert (first.status, first.result_version) == ("completed", "clean-v0")
    assert first.cost_entry == {"cost": 0.2, "episode_index": 0}
    assert first.executor_mode == "production"
    assert first.target_version == "target-v2"
    assert second.status == "failed"
    assert second.failure_stage == "cleaning"
    assert second.error == "reader failed"
    assert second.error_context == {
        "error_type": "RuntimeError",
        "execution_target": "cleaning",
        "target_version": "target-v2",
        "config_version": "config-v1",
    }
    assert result.state.production_completed() == frozenset({"ep-0"})


def test_missing_cleaning_config_version_fails_before_execution() -> None:
    projects = _Projects()
    state = BatchState(
        job=create_batch_job(
            job_id="batch-missing-config",
            project_id="project-1",
            episode_ids=("ep-0",),
            config_version="missing-config",
            execution_target="cleaning",
            target_version="target-v2",
            priority=50,
            concurrency_limit=2,
        )
    )

    result = resume_batch(state, executor=ProjectBatchExecutor(projects))

    assert projects.cleaning_calls == []
    assert projects.config_resolutions == [("project-1", "missing-config")]
    record = result.state.records[0]
    assert record.status == "failed"
    assert record.failure_stage == "configuration"
    assert record.error is not None
    assert "missing-config" in record.error
    assert record.error_context == {
        "execution_target": "cleaning",
        "target_version": "target-v2",
        "config_version": "missing-config",
        "reason": record.error,
    }
    assert result.state.production_completed() == frozenset()


def test_real_labeling_executor_records_the_published_label_version() -> None:
    projects = _Projects()
    result = resume_batch(
        _state("labeling"),
        executor=ProjectBatchExecutor(projects),
    )

    assert projects.labeling_calls == [("project-1", 0), ("project-1", 1)]
    assert projects.config_resolutions == []
    assert [record.result_version for record in result.state.records] == [
        "label-v0",
        "label-v1",
    ]
    assert all(record.executor_mode == "production" for record in result.state.records)
    assert [record.cost_entry for record in result.state.records] == [
        {"cost": 0.2, "episode_index": 0},
        {"cost": 0.2, "episode_index": 1},
    ]


def test_mock_executor_is_explicit_and_never_marks_production_completion() -> None:
    state = _state("cleaning")
    result = resume_batch(
        state,
        executor=MockExecutor(
            {
                "ep-0": MockOutcome("ep-0", "completed", result_version="mock-v1"),
            }
        ),
    )

    record = result.state.records[0]
    assert record.executor_mode == "mock"
    assert record.as_dict()["production"] is False
    assert result.state.production_completed() == frozenset()
