"""Arbitration, manual review queue and sampling reports for reviews.

All records are additive. Arbitration and sampling never mutate audit events,
evidence snapshots, timelines, model outputs or gate decisions; a pending
arbitration is reported as such instead of a final approval.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ARBITRATION_SLOT = "arbitration"
ARBITRATION_STATUSES = ("unrecorded", "pending", "recorded")
QUEUE_STATUSES = ("pending", "in_review", "completed", "returned")
CONCLUSIONS = ("approve", "reject")


class ReviewArbitrationError(ValueError):
    """Base error for review arbitration violations."""


class InvalidReviewError(ReviewArbitrationError):
    """A review snapshot or conclusion is incomplete or incoherent."""


class ArbitrationStateError(ReviewArbitrationError):
    """An arbitration transition is not allowed from the current state."""


class QueueStateError(ReviewArbitrationError):
    """A review-queue transition is not allowed from the current state."""


class SamplingConfigError(ReviewArbitrationError):
    """Sampling configuration is missing, invalid or cannot be rolled back."""


class SamplingConfigConflictError(SamplingConfigError):
    """A sampling configuration version already exists or is not retained."""


def _nonempty_text(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ReviewArbitrationError(f"{label} must be a non-empty string")
    return value.strip()


def _canonical_json(payload: Mapping[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


@dataclass(frozen=True)
class ReviewSnapshot:
    reviewer: str
    conclusion: str
    basis_event_ids: tuple[str, ...]
    at: str
    note: str = ""

    def __post_init__(self) -> None:
        _nonempty_text(self.reviewer, "reviewer")
        if self.conclusion not in CONCLUSIONS:
            raise InvalidReviewError(f"conclusion must be one of {CONCLUSIONS}")
        if isinstance(self.basis_event_ids, str) or not isinstance(
            self.basis_event_ids, tuple
        ):
            raise InvalidReviewError("basis_event_ids must be a tuple of strings")
        if not all(isinstance(item, str) and item for item in self.basis_event_ids):
            raise InvalidReviewError("basis_event_ids must contain non-empty strings")
        _nonempty_text(self.at, "at")

    def as_dict(self) -> dict[str, Any]:
        return {
            "reviewer": self.reviewer,
            "conclusion": self.conclusion,
            "basis_event_ids": list(self.basis_event_ids),
            "at": self.at,
            "note": self.note,
        }


@dataclass(frozen=True)
class ArbitrationRecord:
    status: str
    episode_id: str
    reviews: tuple[ReviewSnapshot, ...] = ()
    arbitrator: str | None = None
    arbitrated_at: str | None = None
    final_conclusion: str | None = None
    reason: str | None = None

    def __post_init__(self) -> None:
        if self.status not in ARBITRATION_STATUSES:
            raise InvalidReviewError(f"unknown arbitration status {self.status!r}")
        if self.status != "unrecorded":
            _nonempty_text(self.episode_id, "episode_id")
        if self.status == "pending" and len(self.reviews) != 2:
            raise InvalidReviewError("pending arbitration requires two review snapshots")
        if self.status == "recorded":
            if not self.reason or not self.reason.strip():
                raise InvalidReviewError("a recorded arbitration requires a reason")
            if self.final_conclusion not in CONCLUSIONS:
                raise InvalidReviewError("a recorded arbitration requires a conclusion")
            _nonempty_text(self.arbitrator or "", "arbitrator")
            _nonempty_text(self.arbitrated_at or "", "arbitrated_at")

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "episode_id": self.episode_id,
            "reviews": [review.as_dict() for review in self.reviews],
            "arbitrator": self.arbitrator,
            "arbitrated_at": self.arbitrated_at,
            "final_conclusion": self.final_conclusion,
            "reason": self.reason,
        }


def open_arbitration(
    episode_id: str,
    reviews: Sequence[ReviewSnapshot],
) -> ArbitrationRecord:
    """Open arbitration only when two reviews genuinely conflict."""
    pair = tuple(reviews)
    if len(pair) != 2:
        raise InvalidReviewError("arbitration requires exactly two review snapshots")
    if pair[0].reviewer == pair[1].reviewer:
        raise InvalidReviewError("the two reviews must have distinct reviewers")
    if pair[0].conclusion == pair[1].conclusion:
        raise InvalidReviewError("arbitration requires conflicting conclusions")
    return ArbitrationRecord(
        status="pending",
        episode_id=_nonempty_text(episode_id, "episode_id"),
        reviews=pair,
    )


def conclude_arbitration(
    pending: ArbitrationRecord,
    *,
    arbitrator: str,
    arbitrated_at: str,
    final_conclusion: str,
    reason: str,
) -> ArbitrationRecord:
    """Append a final conclusion with arbitrator, time and reason."""
    if pending.status != "pending":
        raise ArbitrationStateError("only a pending arbitration can be concluded")
    if final_conclusion not in CONCLUSIONS:
        raise InvalidReviewError(f"final_conclusion must be one of {CONCLUSIONS}")
    return ArbitrationRecord(
        status="recorded",
        episode_id=pending.episode_id,
        reviews=pending.reviews,
        arbitrator=_nonempty_text(arbitrator, "arbitrator"),
        arbitrated_at=_nonempty_text(arbitrated_at, "arbitrated_at"),
        final_conclusion=final_conclusion,
        reason=_nonempty_text(reason, "reason"),
    )


def arbitration_slot(record: ArbitrationRecord | None) -> dict[str, Any]:
    """Serialize the dedicated arbitration slot for DTOs and main-site sync."""
    return record.as_dict() if record is not None else {"status": "unrecorded"}


def read_arbitration_slot(document: Mapping[str, Any]) -> ArbitrationRecord:
    """Read legacy documents without an arbitration slot as ``unrecorded``."""
    if not isinstance(document, Mapping):
        raise InvalidReviewError("review document must be an object")
    raw = document.get(ARBITRATION_SLOT)
    if raw is None:
        return ArbitrationRecord(status="unrecorded", episode_id="")
    if not isinstance(raw, Mapping):
        raise InvalidReviewError("arbitration slot must be an object")
    status = raw.get("status")
    if status == "unrecorded":
        return ArbitrationRecord(status="unrecorded", episode_id="")
    if status not in ARBITRATION_STATUSES:
        raise InvalidReviewError(f"unknown arbitration status {status!r}")
    reviews = tuple(
        ReviewSnapshot(
            reviewer=str(item["reviewer"]),
            conclusion=str(item["conclusion"]),
            basis_event_ids=tuple(str(value) for value in item.get("basis_event_ids", [])),
            at=str(item["at"]),
            note=str(item.get("note", "")),
        )
        for item in raw.get("reviews", [])
        if isinstance(item, Mapping)
    )
    return ArbitrationRecord(
        status=status,
        episode_id=str(raw.get("episode_id", "")),
        reviews=reviews,
        arbitrator=raw.get("arbitrator"),
        arbitrated_at=raw.get("arbitrated_at"),
        final_conclusion=raw.get("final_conclusion"),
        reason=raw.get("reason"),
    )


def final_review_state(record: ArbitrationRecord, stored_conclusion: str) -> str:
    """A pending arbitration is never exposed as a final pass or exclusion."""
    if record.status == "pending":
        return "arbitrating"
    if record.status == "recorded":
        return str(record.final_conclusion)
    return stored_conclusion


@dataclass(frozen=True)
class SyncResult:
    status: str
    slot: dict[str, Any]
    reason: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"status": self.status, "slot": self.slot, "reason": self.reason}


def sync_arbitration(
    record: ArbitrationRecord,
    *,
    write: Any,
) -> SyncResult:
    """Write back the arbitration slot; a failure keeps the local record intact."""
    if not callable(write):
        raise ReviewArbitrationError("write must be callable")
    slot = arbitration_slot(record)
    try:
        write(slot)
    except Exception as error:  # noqa: BLE001 - sync boundary must report any failure
        return SyncResult("failed", slot, f"main-site sync failed: {error}")
    return SyncResult("synced", slot)


@dataclass(frozen=True)
class QueueTransition:
    actor: str
    at: str
    status: str
    reason: str


@dataclass(frozen=True)
class ReviewQueueItem:
    item_id: str
    episode_id: str
    selection_reason: str
    assignee: str
    status: str
    sampling_ref: str | None = None
    conclusion: str | None = None
    transitions: tuple[QueueTransition, ...] = ()

    def __post_init__(self) -> None:
        if self.status not in QUEUE_STATUSES:
            raise QueueStateError(f"unknown queue status {self.status!r}")
        _nonempty_text(self.item_id, "item_id")
        _nonempty_text(self.episode_id, "episode_id")
        _nonempty_text(self.selection_reason, "selection_reason")
        _nonempty_text(self.assignee, "assignee")

    def as_dict(self) -> dict[str, Any]:
        return {
            "item_id": self.item_id,
            "episode_id": self.episode_id,
            "selection_reason": self.selection_reason,
            "assignee": self.assignee,
            "status": self.status,
            "sampling_ref": self.sampling_ref,
            "conclusion": self.conclusion,
            "transitions": [
                {
                    "actor": item.actor,
                    "at": item.at,
                    "status": item.status,
                    "reason": item.reason,
                }
                for item in self.transitions
            ],
        }


def create_queue_item(
    *,
    item_id: str,
    episode_id: str,
    selection_reason: str,
    assignee: str,
    sampling_ref: str | None = None,
    actor: str,
    at: str,
) -> ReviewQueueItem:
    transition = QueueTransition(
        actor=_nonempty_text(actor, "actor"),
        at=_nonempty_text(at, "at"),
        status="pending",
        reason=selection_reason,
    )
    return ReviewQueueItem(
        item_id=item_id,
        episode_id=episode_id,
        selection_reason=selection_reason,
        assignee=assignee,
        status="pending",
        sampling_ref=sampling_ref,
        transitions=(transition,),
    )


def transition_queue_item(
    item: ReviewQueueItem,
    *,
    status: str,
    actor: str,
    at: str,
    reason: str,
    conclusion: str | None = None,
    assignee: str | None = None,
) -> ReviewQueueItem:
    """Advance a queue item while preserving the full transition history."""
    if status not in QUEUE_STATUSES:
        raise QueueStateError(f"unknown queue status {status!r}")
    allowed = {
        "pending": {"in_review", "returned"},
        "in_review": {"completed", "returned"},
        "returned": {"in_review"},
        "completed": set(),
    }
    if status not in allowed[item.status] and status != item.status:
        raise QueueStateError(
            f"cannot move queue item from {item.status!r} to {status!r}"
        )
    if status == "completed":
        if conclusion not in CONCLUSIONS:
            raise InvalidReviewError("completing a queue item requires a conclusion")
    elif conclusion is not None:
        raise InvalidReviewError("only a completed queue item can carry a conclusion")
    transition = QueueTransition(
        actor=_nonempty_text(actor, "actor"),
        at=_nonempty_text(at, "at"),
        status=status,
        reason=_nonempty_text(reason, "reason"),
    )
    return ReviewQueueItem(
        item_id=item.item_id,
        episode_id=item.episode_id,
        selection_reason=item.selection_reason,
        assignee=assignee if assignee is not None else item.assignee,
        status=status,
        sampling_ref=item.sampling_ref,
        conclusion=conclusion,
        transitions=(*item.transitions, transition),
    )


@dataclass(frozen=True)
class SamplingConfig:
    version: str
    ratio: float
    minimum_sample: int
    month_boundary_day: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "ratio": self.ratio,
            "minimum_sample": self.minimum_sample,
            "month_boundary_day": self.month_boundary_day,
        }


class SamplingConfigStore:
    """Versioned sampling configuration with append-only audit history."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()

    def _path(self, project_id: str) -> Path:
        name = _nonempty_text(project_id, "project_id")
        if not all(char.isalnum() or char in "._-" for char in name):
            raise SamplingConfigError("project_id contains unsupported characters")
        return self.root / "sampling-configs" / f"{name}.json"

    @staticmethod
    def _parse(raw: Mapping[str, Any]) -> SamplingConfig:
        version = _nonempty_text(raw.get("version"), "version")
        ratio = raw.get("ratio")
        if (
            isinstance(ratio, bool)
            or not isinstance(ratio, (int, float))
            or not 0 < float(ratio) <= 1
        ):
            raise SamplingConfigError("ratio must be within (0, 1]")
        minimum = raw.get("minimum_sample")
        if isinstance(minimum, bool) or not isinstance(minimum, int) or minimum < 1:
            raise SamplingConfigError("minimum_sample must be a positive integer")
        day = raw.get("month_boundary_day")
        if isinstance(day, bool) or not isinstance(day, int) or not 1 <= day <= 28:
            raise SamplingConfigError("month_boundary_day must be between 1 and 28")
        return SamplingConfig(version, float(ratio), minimum, day)

    def create(
        self,
        project_id: str,
        *,
        config: SamplingConfig,
        actor: str,
        at: str,
        reason: str,
    ) -> SamplingConfig:
        path = self._path(project_id)
        if path.exists():
            raise SamplingConfigError(f"sampling config for {project_id} already exists")
        payload = {
            "current": config.as_dict(),
            "history": [config.as_dict()],
            "audits": [
                {
                    "version": config.version,
                    "action": "create",
                    "actor": _nonempty_text(actor, "actor"),
                    "at": _nonempty_text(at, "at"),
                    "reason": _nonempty_text(reason, "reason"),
                    "before": None,
                    "after": config.as_dict(),
                }
            ],
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_canonical_json(payload) + "\n", encoding="utf-8")
        return config

    def current(self, project_id: str) -> SamplingConfig:
        return self._parse(self._read(project_id)["current"])

    def state(self, project_id: str) -> dict[str, Any] | None:
        """Return the recorded config, history and audits, or None when absent."""
        path = self._path(project_id)
        if not path.exists():
            return None
        payload = self._read(project_id)
        current = self._parse(payload.get("current"))
        history = payload.get("history")
        audits = payload.get("audits")
        if not isinstance(history, list) or not isinstance(audits, list):
            raise SamplingConfigError("sampling config history is corrupt")
        parsed_history = [
            self._parse(entry).as_dict() for entry in history if isinstance(entry, Mapping)
        ]
        if payload.get("current") is not None and not parsed_history:
            raise SamplingConfigError("sampling config history is empty")
        return {
            "current": current.as_dict(),
            "history": parsed_history,
            "audits": [dict(entry) for entry in audits if isinstance(entry, Mapping)],
        }

    def append_version(
        self,
        project_id: str,
        *,
        config: SamplingConfig,
        actor: str,
        at: str,
        reason: str,
    ) -> SamplingConfig:
        """Append a new version without overwriting retained history or audits."""
        path = self._path(project_id)
        if not path.exists():
            return self.create(
                project_id, config=config, actor=actor, at=at, reason=reason
            )
        payload = self._read(project_id)
        history = payload.get("history")
        audits = payload.get("audits")
        if not isinstance(history, list) or not isinstance(audits, list):
            raise SamplingConfigError("sampling config history is corrupt")
        if any(
            isinstance(entry, Mapping) and entry.get("version") == config.version
            for entry in history
        ):
            raise SamplingConfigConflictError(
                f"sampling config version {config.version} already exists"
            )
        previous = self._parse(payload.get("current"))
        updated = {
            "current": config.as_dict(),
            "history": [*history, config.as_dict()],
            "audits": [
                *audits,
                {
                    "version": config.version,
                    "action": "version",
                    "actor": _nonempty_text(actor, "actor"),
                    "at": _nonempty_text(at, "at"),
                    "reason": _nonempty_text(reason, "reason"),
                    "before": previous.as_dict(),
                    "after": config.as_dict(),
                },
            ],
        }
        self._path(project_id).write_text(
            _canonical_json(updated) + "\n", encoding="utf-8"
        )
        return config

    def rollback(
        self,
        project_id: str,
        *,
        version: str,
        actor: str,
        at: str,
        reason: str,
    ) -> SamplingConfig:
        payload = self._read(project_id)
        history = payload.get("history")
        audits = payload.get("audits")
        if not isinstance(history, list) or not isinstance(audits, list):
            raise SamplingConfigError("sampling config history is corrupt")
        target = next(
            (
                entry
                for entry in history
                if isinstance(entry, Mapping) and entry.get("version") == version
            ),
            None,
        )
        if target is None:
            raise SamplingConfigConflictError(
                f"sampling config version {version} is not retained"
            )
        previous = payload.get("current")
        config = self._parse(target)
        updated = {
            "current": config.as_dict(),
            "history": list(history),
            "audits": [
                *audits,
                {
                    "version": config.version,
                    "action": "rollback",
                    "actor": _nonempty_text(actor, "actor"),
                    "at": _nonempty_text(at, "at"),
                    "reason": _nonempty_text(reason, "reason"),
                    "before": self._parse(previous).as_dict()
                    if isinstance(previous, Mapping)
                    else None,
                    "after": config.as_dict(),
                },
            ],
        }
        self._path(project_id).write_text(
            _canonical_json(updated) + "\n", encoding="utf-8"
        )
        return config

    def _read(self, project_id: str) -> dict[str, Any]:
        path = self._path(project_id)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except OSError as error:
            raise SamplingConfigError(
                f"sampling config for {project_id} could not be read: {error}"
            ) from error
        except json.JSONDecodeError as error:
            raise SamplingConfigError(
                f"sampling config for {project_id} is not valid JSON: {error}"
            ) from error
        if not isinstance(raw, Mapping):
            raise SamplingConfigError("sampling config file must contain an object")
        return dict(raw)


@dataclass(frozen=True)
class AgreementSample:
    episode_id: str
    human_conclusion: str
    model_conclusion: str
    model_version: str
    prompt_version: str
    month: str | None = None


@dataclass(frozen=True)
class AgreementReport:
    status: str
    month: str
    config_version: str | None
    ratio: float | None
    sample_count: int
    agreeing_count: int
    agreement: float | None
    disagreements: tuple[str, ...]
    model_versions: tuple[str, ...]
    prompt_versions: tuple[str, ...]
    reason: str | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "month": self.month,
            "config_version": self.config_version,
            "ratio": self.ratio,
            "sample_count": self.sample_count,
            "agreeing_count": self.agreeing_count,
            "agreement": self.agreement,
            "disagreements": list(self.disagreements),
            "model_versions": list(self.model_versions),
            "prompt_versions": list(self.prompt_versions),
            "reason": self.reason,
        }


def monthly_agreement_report(
    *,
    config: SamplingConfig | None,
    month: str,
    samples: Sequence[AgreementSample],
) -> AgreementReport:
    """Report human-model agreement with explicit unavailable/insufficient states."""
    label = _nonempty_text(month, "month")
    if config is None:
        return AgreementReport(
            status="unavailable",
            month=label,
            config_version=None,
            ratio=None,
            sample_count=0,
            agreeing_count=0,
            agreement=None,
            disagreements=(),
            model_versions=(),
            prompt_versions=(),
            reason="sampling configuration is missing",
        )
    entries = tuple(samples)
    if len(entries) < config.minimum_sample:
        return AgreementReport(
            status="insufficient",
            month=label,
            config_version=config.version,
            ratio=config.ratio,
            sample_count=len(entries),
            agreeing_count=sum(
                1 for entry in entries if entry.human_conclusion == entry.model_conclusion
            ),
            agreement=None,
            disagreements=tuple(
                entry.episode_id
                for entry in entries
                if entry.human_conclusion != entry.model_conclusion
            ),
            model_versions=tuple(sorted({entry.model_version for entry in entries})),
            prompt_versions=tuple(sorted({entry.prompt_version for entry in entries})),
            reason=(
                f"sample count {len(entries)} is below the configured minimum "
                f"{config.minimum_sample}"
            ),
        )
    agreeing = sum(
        1 for entry in entries if entry.human_conclusion == entry.model_conclusion
    )
    return AgreementReport(
        status="computed",
        month=label,
        config_version=config.version,
        ratio=config.ratio,
        sample_count=len(entries),
        agreeing_count=agreeing,
        agreement=round(agreeing / len(entries), 8),
        disagreements=tuple(
            entry.episode_id
            for entry in entries
            if entry.human_conclusion != entry.model_conclusion
        ),
        model_versions=tuple(sorted({entry.model_version for entry in entries})),
        prompt_versions=tuple(sorted({entry.prompt_version for entry in entries})),
        reason=None,
    )


def evidence_fingerprint(payload: Mapping[str, Any]) -> str:
    import hashlib

    digest = hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()
    return digest


def evidence_unchanged(
    before: Mapping[str, Any], after: Mapping[str, Any]
) -> bool:
    """Arbitration and sampling must leave evidence byte-equivalent."""
    return evidence_fingerprint(before) == evidence_fingerprint(after)
