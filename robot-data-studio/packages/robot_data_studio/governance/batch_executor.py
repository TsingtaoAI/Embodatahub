"""Adapters that execute project batch items through configured pipelines."""

from __future__ import annotations

from typing import Any

from robot_data_studio.quality.batch_orchestration import EpisodeProcessingRecord
from robot_data_studio.quality.models import CleaningConfig


class ProjectBatchExecutor:
    """Run one episode through the project's real cleaning or labeling path."""

    mode = "production"

    def __init__(self, projects: Any) -> None:
        self._projects = projects

    def submit(
        self,
        episode_id: str,
        *,
        attempt: int,
        project_id: str,
        execution_target: str | None,
        target_version: str | None,
        config_version: str | None = None,
    ) -> EpisodeProcessingRecord:
        if execution_target not in {"cleaning", "labeling"} or target_version is None:
            return EpisodeProcessingRecord(
                episode_id=episode_id,
                attempt=attempt,
                status="failed",
                error="batch execution target and target_version are required",
                executor_mode=self.mode,
                target_version=target_version,
                failure_stage="configuration",
                error_context={
                    "execution_target": execution_target,
                    "target_version": target_version,
                    "config_version": config_version,
                },
            )
        cleaning_config: CleaningConfig | None = None
        if execution_target == "cleaning":
            try:
                cleaning_config = self._resolve_cleaning_config(project_id, config_version)
            except (KeyError, ValueError) as error:
                reason = (
                    str(error.args[0])
                    if isinstance(error, KeyError) and error.args
                    else str(error)
                )
                return EpisodeProcessingRecord(
                    episode_id=episode_id,
                    attempt=attempt,
                    status="failed",
                    error=reason,
                    executor_mode=self.mode,
                    target_version=target_version,
                    failure_stage="configuration",
                    error_context={
                        "execution_target": execution_target,
                        "target_version": target_version,
                        "config_version": config_version,
                        "reason": reason,
                    },
                )
        try:
            episode_index = self._episode_index(episode_id)
            if execution_target == "cleaning":
                assert cleaning_config is not None
                run = self._projects.run_cleaning(
                    project_id,
                    cleaning_config,
                    episode_indexes=[episode_index],
                )
                result = next(
                    item
                    for item in run.summary.results
                    if item.episode_index == episode_index
                )
                result_version = result.result_version or run.run_id
                cost_entry = (
                    result.cost.model_dump(mode="json") if result.cost is not None else None
                )
            else:
                production = self._projects.produce_label_timeline(
                    project_id,
                    episode_index,
                )
                result_version = production.label_version
                cost_entry = self._projects.episode_cost_entry(project_id, episode_index)
        except Exception as error:  # isolate an episode failure from the batch
            return EpisodeProcessingRecord(
                episode_id=episode_id,
                attempt=attempt,
                status="failed",
                error=str(error),
                executor_mode=self.mode,
                target_version=target_version,
                failure_stage=execution_target,
                error_context={
                    "error_type": type(error).__name__,
                    "execution_target": execution_target,
                    "target_version": target_version,
                    "config_version": config_version,
                },
            )
        return EpisodeProcessingRecord(
            episode_id=episode_id,
            attempt=attempt,
            status="completed",
            result_version=result_version,
            cost_entry=cost_entry,
            billed=cost_entry is not None,
            executor_mode=self.mode,
            target_version=target_version,
        )

    def _resolve_cleaning_config(
        self,
        project_id: str,
        config_version: str | None,
    ) -> CleaningConfig:
        if not isinstance(config_version, str) or not config_version.strip():
            raise ValueError("cleaning batch requires an explicit config_version")
        resolver = getattr(self._projects, "cleaning_config", None)
        if not callable(resolver):
            raise ValueError(
                "project service cannot resolve versioned cleaning configurations"
            )
        config = resolver(project_id, config_version)
        if not isinstance(config, CleaningConfig):
            raise ValueError(
                f"config_version {config_version!r} did not resolve to a cleaning config"
            )
        return config

    @staticmethod
    def _episode_index(episode_id: str) -> int:
        token = episode_id.rsplit("/", 1)[-1]
        if token.startswith("ep-"):
            token = token[3:]
        index = int(token)
        if index < 0:
            raise ValueError("episode id must contain a non-negative index")
        return index
