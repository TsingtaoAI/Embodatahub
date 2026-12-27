from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from robot_data_studio.lerobot.models import EpisodeSummary

from .artifact_reader import read_cleaning_state
from .audit_adapter import ConvertedFinding
from .models import (
    SCORER_VERSION,
    BudgetContinuation,
    CleaningConfig,
    CleaningSummary,
    CostSettings,
    EpisodeQualityResult,
    VlmSettings,
    utc_now,
)
from .filter_models import aggregate_stage_statuses


class CleaningStateStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> CleaningSummary | None:
        if not self.path.is_file():
            return None
        return CleaningSummary.model_validate_json(self.path.read_text())

    def load_normalized(
        self, *, project_id: str, run_id: str, dataset_id: str
    ) -> list[ConvertedFinding] | None:
        if not self.path.is_file():
            return None
        payload = json.loads(self.path.read_text())
        if not isinstance(payload, dict):
            return None
        return read_cleaning_state(
            payload,
            project_id=project_id,
            run_id=run_id,
            dataset_id=dataset_id,
            scorer_version=payload.get("scorer_version"),
        )

    def save(self, summary: CleaningSummary) -> CleaningSummary:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(summary.model_dump(mode="json"), indent=2))
        return summary


class VlmSettingsStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> VlmSettings:
        if not self.path.is_file():
            return VlmSettings()
        return VlmSettings.model_validate_json(self.path.read_text())

    def save(self, settings: VlmSettings) -> VlmSettings:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(settings.__dict__, indent=2))
        return settings


class CostSettingsStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> CostSettings:
        if not self.path.is_file():
            return CostSettings()
        return CostSettings.model_validate_json(self.path.read_text())

    def save(self, settings: CostSettings) -> CostSettings:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(settings.model_dump(mode="json"), indent=2))
        return settings


class BudgetContinuationStore:
    """Persist one-shot budget continuations with an OS-level lock."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock_path = path.with_name(f"{path.name}.lock")

    @contextmanager
    def locked(self) -> Iterator[None]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock_path.open("a+") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    def load(self) -> BudgetContinuation | None:
        """Return the current unconsumed continuation, if any."""
        with self.locked():
            return self._load_unlocked()

    def save(self, record: BudgetContinuation) -> BudgetContinuation:
        """Atomically replace the active continuation for this project."""
        with self.locked():
            temporary = self.path.with_name(f".{self.path.name}.{uuid4().hex}.tmp")
            temporary.write_text(
                record.model_dump_json(indent=2),
                encoding="utf-8",
            )
            os.replace(temporary, self.path)
        return record

    def consume(self) -> BudgetContinuation | None:
        """Atomically claim and retire the active continuation."""
        with self.locked():
            record = self._load_unlocked()
            return self._consume_unlocked(record) if record is not None else None

    def consume_if_accepts(self, estimate: float) -> BudgetContinuation | None:
        """Atomically consume a continuation only when it covers *estimate*."""
        with self.locked():
            record = self._load_unlocked()
            if record is None or not math.isfinite(estimate) or record.estimate < estimate:
                return None
            return self._consume_unlocked(record)

    def _consume_unlocked(self, record: BudgetContinuation) -> BudgetContinuation:
        """Rename the active file before writing ``consumed_at``.

        A crash between the two steps still leaves the acceptance consumed, because
        the active file is already gone.
        """
        consumed_path = self.path.with_name(
            f"{self.path.stem}.consumed-{uuid4().hex}.json"
        )
        os.replace(self.path, consumed_path)
        consumed = record.model_copy(update={"consumed_at": utc_now()})
        consumed_path.write_text(consumed.model_dump_json(indent=2), encoding="utf-8")
        return consumed

    def _load_unlocked(self) -> BudgetContinuation | None:
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        try:
            return BudgetContinuation.model_validate_json(raw)
        except ValueError:
            # A corrupt acceptance must never silently authorize spending.
            return None


class CleaningConfigConflictError(ValueError):
    """A cleaning configuration version already exists with different content."""


class CleaningConfigVersionStore:
    """Write-once versioned cleaning configurations resolved by batch jobs."""

    def __init__(self, root: Path) -> None:
        self.root = root

    @staticmethod
    def _version(version: str) -> str:
        value = version.strip() if isinstance(version, str) else ""
        if not value or not all(char.isalnum() or char in "._-" for char in value):
            raise ValueError("config_version contains unsupported characters")
        return value

    def _path(self, version: str) -> Path:
        return self.root / f"{self._version(version)}.json"

    def save(self, version: str, config: CleaningConfig) -> CleaningConfig:
        path = self._path(version)
        if path.is_file():
            existing = CleaningConfig.model_validate_json(path.read_text(encoding="utf-8"))
            if existing == config:
                return existing
            raise CleaningConfigConflictError(
                f"cleaning config version {version!r} already exists with different content"
            )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            config.model_dump_json(indent=2, exclude_unset=True),
            encoding="utf-8",
        )
        return config

    def load(self, version: str) -> CleaningConfig:
        path = self._path(version)
        if not path.is_file():
            raise KeyError(f"cleaning config version {version!r} is not registered")
        return CleaningConfig.model_validate_json(path.read_text(encoding="utf-8"))


def continuation_filename(project_id: str) -> str:
    """Map a project id to a filesystem-safe continuation filename."""
    digest = hashlib.sha256(project_id.encode("utf-8")).hexdigest()[:32]
    return f"{digest}.json"


def build_summary(
    episodes: list[EpisodeSummary],
    results: list[EpisodeQualityResult],
    config: CleaningConfig,
    scorer_version: str = SCORER_VERSION,
) -> CleaningSummary:
    by_index = {result.episode_index: result for result in results}
    complete_results = []
    for episode in episodes:
        result = by_index.get(episode.episode_index)
        if result is None:
            result = EpisodeQualityResult(
                episode_index=episode.episode_index,
                score=None,
                status="unscored",
                source="auto",
                per_attribute_scores={},
                findings=[],
                updated_at=utc_now(),
            )
        complete_results.append(result)
    complete_results.sort(key=lambda item: item.episode_index)
    stage_ids = dict.fromkeys(
        stage_id
        for result in complete_results
        for stage_id in result.filter_stage_status
    )
    stage_statuses: dict[str, dict[str, object]] = {}
    for stage_id in stage_ids:
        episode_statuses = [
            result.filter_stage_status[stage_id]
            for result in complete_results
            if stage_id in result.filter_stage_status
        ]
        status, counts, reasons = aggregate_stage_statuses(episode_statuses)
        stage_statuses[stage_id] = {
            "status": status,
            "episode_count": len(episode_statuses),
            "status_counts": counts,
            "reasons": reasons,
        }
    return CleaningSummary(
        total=len(complete_results),
        passed_count=sum(1 for result in complete_results if result.status == "passed"),
        review_count=sum(1 for result in complete_results if result.status == "review"),
        excluded_count=sum(1 for result in complete_results if result.status == "excluded"),
        unscored_count=sum(1 for result in complete_results if result.status == "unscored"),
        results=complete_results,
        config=config,
        scorer_version=scorer_version,
        total_cost=round(sum(result.cost.cost for result in complete_results if result.cost), 8),
        stage_statuses=stage_statuses,
    )
