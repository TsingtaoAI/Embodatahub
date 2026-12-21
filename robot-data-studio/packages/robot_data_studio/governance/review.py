"""Project-scoped review arbitration, manual queue and sampling governance."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from typing import Any
from uuid import uuid4

from pydantic import ConfigDict, Field

from robot_data_studio.quality.review_arbitration import (
    CONCLUSIONS,
    QUEUE_STATUSES,
    AgreementReport,
    AgreementSample,
    ArbitrationRecord,
    QueueTransition,
    ReviewArbitrationError,
    ReviewQueueItem,
    ReviewSnapshot,
    SamplingConfig,
    SamplingConfigError,
    SamplingConfigStore,
    arbitration_slot,
    conclude_arbitration,
    create_queue_item,
    final_review_state,
    monthly_agreement_report,
    open_arbitration,
    read_arbitration_slot,
    transition_queue_item,
)

from .common import (
    GovernanceConflictError,
    GovernanceError,
    GovernanceNotFoundError,
    GovernanceUnavailableError,
    GovernanceValidationError,
    GovernanceWritePayload,
    build_audit_event,
    parse_model_payload,
    utc_now,
    validate_confirmation,
)
from .storage import GovernanceJsonStore

_MONTH_PATTERN = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


class _ArbitrationPayload(GovernanceWritePayload):
    model_config = ConfigDict(extra="ignore")


class OpenArbitrationBody(_ArbitrationPayload):
    reviews: Any = Field(default_factory=list)


class ConcludeArbitrationBody(_ArbitrationPayload):
    final_conclusion: Any = None


class CreateQueueItemBody(_ArbitrationPayload):
    item_id: Any = None
    episode_index: Any = None
    selection_reason: Any = None
    assignee: Any = None
    sampling_ref: Any = None


class QueueTransitionBody(_ArbitrationPayload):
    status: Any = None
    conclusion: Any = None
    assignee: Any = None


class SamplingVersionBody(_ArbitrationPayload):
    version: Any = None
    ratio: Any = None
    minimum_sample: Any = None
    month_boundary_day: Any = None


class SamplingRollbackBody(_ArbitrationPayload):
    version: Any = None


def _required_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise GovernanceValidationError(f"{field} must be a non-empty string", field=field)
    text = value.strip()
    if len(text) > 512:
        raise GovernanceValidationError(f"{field} is too long", field=field)
    return text


def _optional_text(value: Any, field: str) -> str | None:
    if value is None:
        return None
    return _required_text(value, field)


def _episode_index(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise GovernanceValidationError(
            "episode_index must be a non-negative integer", field="episode_index"
        )
    return value


class ReviewGovernanceService:
    """Persist review governance artifacts under one project's artifact directory."""

    def __init__(self, projects: Any) -> None:
        self.projects = projects

    # ── shared helpers ───────────────────────────────────────────────────
    def _project_dir(self, project_id: str):
        return self.projects.project_artifact_dir(project_id)

    @staticmethod
    def arbitration_target(project_id: str, episode_index: int) -> str:
        return f"{project_id}/episodes/{episode_index}/arbitration"

    @staticmethod
    def queue_target(project_id: str) -> str:
        return f"{project_id}/review-queue"

    @staticmethod
    def queue_item_target(project_id: str, item_id: str) -> str:
        return f"{project_id}/review-queue/{item_id}"

    @staticmethod
    def sampling_target(project_id: str) -> str:
        return f"{project_id}/review-sampling/config"

    def _arbitration_store(self, project_id: str, episode_index: int) -> GovernanceJsonStore:
        return GovernanceJsonStore(
            self._project_dir(project_id),
            f"governance/arbitration/episode-{episode_index}.json",
        )

    def _queue_store(self, project_id: str) -> GovernanceJsonStore:
        return GovernanceJsonStore(self._project_dir(project_id), "governance/review-queue.json")

    def _sampling_store(self, project_id: str) -> SamplingConfigStore:
        return SamplingConfigStore(self._project_dir(project_id))

    def _samples_store(self, project_id: str) -> GovernanceJsonStore:
        return GovernanceJsonStore(
            self._project_dir(project_id), "governance/review-sampling/samples.json"
        )

    def _report_store(self, project_id: str, month: str) -> GovernanceJsonStore:
        return GovernanceJsonStore(
            self._project_dir(project_id),
            f"governance/review-sampling/reports/{month}.json",
        )

    def _validate_episode(self, project_id: str, episode_index: int) -> None:
        try:
            self.projects.reader(project_id).episode(episode_index)
        except (KeyError, IndexError, ValueError) as error:
            raise GovernanceValidationError(
                f"episode_index {episode_index} does not exist", field="episode_index"
            ) from error

    def _read_store(
        self, store: GovernanceJsonStore, *, missing_as: str = "not_recorded"
    ) -> Mapping[str, Any] | None:
        result = store.read(missing_as=missing_as)
        if result.status == "unavailable":
            raise GovernanceUnavailableError(result.reason or "governance record is unavailable")
        if result.status != "recorded":
            return None
        return result.data

    def _stored_review_state(self, project_id: str, episode_index: int) -> str:
        try:
            summary = self.projects.cleaning_summary(project_id)
        except (KeyError, FileNotFoundError, ValueError):
            return "unrecorded"
        result = next(
            (item for item in summary.results if item.episode_index == episode_index),
            None,
        )
        if result is None:
            return "unrecorded"
        if result.review is not None:
            return result.review.stage
        return str(result.status)

    def _sync_arbitration(
        self, project_id: str, episode_index: int, record: ArbitrationRecord
    ) -> dict[str, Any]:
        slot = arbitration_slot(record)
        try:
            raw = self.projects.sync_arbitration_slot(project_id, episode_index, slot)
        except Exception as error:  # noqa: BLE001 - sync boundary reports failures without rollback
            return {
                "status": "failed",
                "reason": f"main-site sync failed: {error}",
                "error": str(error) or error.__class__.__name__,
            }
        if not isinstance(raw, Mapping):
            return {"status": "failed", "reason": "main-site sync returned an invalid result"}
        status = raw.get("status")
        if status not in {"synced", "skipped", "failed"}:
            return {
                "status": "failed",
                "reason": f"main-site sync returned unknown status {status!r}",
            }
        payload: dict[str, Any] = {"status": status}
        reason = raw.get("reason") or raw.get("error")
        if reason:
            payload["reason"] = str(reason)
        return payload

    def _arbitration_document(
        self,
        project_id: str,
        episode_index: int,
        record: ArbitrationRecord,
        audits: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any]:
        target = self.arbitration_target(project_id, episode_index)
        stored_state = self._stored_review_state(project_id, episode_index)
        effective = final_review_state(record, stored_state)
        return {
            "project_id": project_id,
            "episode_index": episode_index,
            "episode_id": f"{project_id}/ep-{episode_index}",
            "status": record.status,
            "slot": arbitration_slot(record),
            "arbitration": record.as_dict() if record.status != "unrecorded" else None,
            "effective_review_state": effective,
            "effective_status": effective,
            "stored_review_state": stored_state,
            "audits": [dict(entry) for entry in audits],
            "confirmation_target": target,
            "target": target,
        }

    # ── arbitration ──────────────────────────────────────────────────────
    def get_arbitration(self, project_id: str, episode_index: int) -> dict[str, Any]:
        index = _episode_index(episode_index)
        store = self._arbitration_store(project_id, index)
        document = self._read_store(store)
        if document is None:
            record = ArbitrationRecord(status="unrecorded", episode_id="")
            return self._arbitration_document(project_id, index, record, ())
        if document.get("episode_index") not in (None, index):
            raise GovernanceUnavailableError(
                "arbitration record episode_index does not match the requested episode"
            )
        record = read_arbitration_slot({"arbitration": document.get("record")})
        audits = document.get("audits", [])
        if not isinstance(audits, list):
            raise GovernanceUnavailableError("arbitration audits are corrupt")
        return self._arbitration_document(
            project_id,
            index,
            record,
            [entry for entry in audits if isinstance(entry, Mapping)],
        )

    def _parse_reviews(self, raw_reviews: Any) -> list[ReviewSnapshot]:
        if not isinstance(raw_reviews, list):
            raise GovernanceValidationError("reviews must be a list", field="reviews")
        snapshots: list[ReviewSnapshot] = []
        for position, entry in enumerate(raw_reviews):
            prefix = f"reviews[{position}]"
            if not isinstance(entry, Mapping):
                raise GovernanceValidationError(
                    f"{prefix} must be an object", field=prefix
                )
            reviewer = _required_text(entry.get("reviewer"), f"{prefix}.reviewer")
            conclusion = _required_text(entry.get("conclusion"), f"{prefix}.conclusion")
            basis = entry.get("basis_event_ids", [])
            if not isinstance(basis, list) or not all(
                isinstance(item, str) and item for item in basis
            ):
                raise GovernanceValidationError(
                    f"{prefix}.basis_event_ids must be a list of non-empty strings",
                    field=f"{prefix}.basis_event_ids",
                )
            at = _required_text(entry.get("at"), f"{prefix}.at")
            note = entry.get("note")
            if note is not None and not isinstance(note, str):
                raise GovernanceValidationError(
                    f"{prefix}.note must be a string", field=f"{prefix}.note"
                )
            try:
                snapshots.append(
                    ReviewSnapshot(
                        reviewer=reviewer,
                        conclusion=conclusion,
                        basis_event_ids=tuple(basis),
                        at=at,
                        note=note or "",
                    )
                )
            except ReviewArbitrationError as error:
                raise GovernanceValidationError(
                    str(error), field=f"{prefix}.conclusion"
                ) from error
        return snapshots

    def _save_arbitration(
        self,
        project_id: str,
        episode_index: int,
        record: ArbitrationRecord,
        *,
        audit: Mapping[str, Any],
    ) -> list[Mapping[str, Any]]:
        store = self._arbitration_store(project_id, episode_index)
        audits: list[Mapping[str, Any]] = []

        def update(current: dict[str, Any] | None) -> tuple[dict[str, Any], None]:
            base = dict(current or {})
            existing_audits = base.get("audits", [])
            if not isinstance(existing_audits, list):
                raise GovernanceUnavailableError("arbitration audits are corrupt")
            audits.extend(existing_audits)
            audits.append(audit)
            payload = {
                "episode_index": episode_index,
                "record": record.as_dict(),
                "audits": [entry for entry in audits if isinstance(entry, Mapping)],
                "updated_at": audit.get("at"),
            }
            return payload, None

        store.mutate(update)
        return audits

    def open_arbitration(
        self, project_id: str, episode_index: int, payload: object, actor: Any
    ) -> dict[str, Any]:
        body = parse_model_payload(OpenArbitrationBody, payload)
        index = _episode_index(episode_index)
        target = self.arbitration_target(project_id, index)
        decision = validate_confirmation(
            body,
            allowed_actions=("open_arbitration",),
            allowed_targets=(target,),
            canonical_action="open_arbitration",
            require_reason=True,
        )
        self._validate_episode(project_id, index)
        existing_document = self._read_store(self._arbitration_store(project_id, index))
        existing = (
            read_arbitration_slot({"arbitration": existing_document.get("record")})
            if existing_document is not None
            else None
        )
        if existing is not None and existing.status != "unrecorded":
            raise GovernanceConflictError(
                f"arbitration for episode {index} is already {existing.status}",
                conflicts=("arbitration",),
            )
        reviews = self._parse_reviews(body.reviews)
        record = open_arbitration(f"{project_id}/ep-{index}", reviews)
        at = utc_now()
        audit = build_audit_event(
            action="open_arbitration",
            confirmation_action=decision.action,
            target=target,
            actor=actor,
            at=at,
            reason=decision.reason,
            before=existing.as_dict() if existing and existing.status != "unrecorded" else None,
            after=record.as_dict(),
        ).as_dict()
        audits = self._save_arbitration(project_id, index, record, audit=audit)
        response = self._arbitration_document(project_id, index, record, audits)
        response["sync"] = self._sync_arbitration(project_id, index, record)
        response["audit"] = audit
        return response

    def conclude_arbitration(
        self, project_id: str, episode_index: int, payload: object, actor: Any
    ) -> dict[str, Any]:
        body = parse_model_payload(ConcludeArbitrationBody, payload)
        index = _episode_index(episode_index)
        target = self.arbitration_target(project_id, index)
        decision = validate_confirmation(
            body,
            allowed_actions=("conclude_arbitration",),
            allowed_targets=(target,),
            canonical_action="conclude_arbitration",
            require_reason=True,
        )
        self._validate_episode(project_id, index)
        document = self._read_store(self._arbitration_store(project_id, index))
        if document is None:
            raise GovernanceConflictError(
                "no pending arbitration is recorded for this episode",
                conflicts=("arbitration",),
            )
        pending = read_arbitration_slot({"arbitration": document.get("record")})
        if pending.status != "pending":
            raise GovernanceConflictError(
                f"arbitration is {pending.status}, not pending",
                conflicts=(pending.status,),
            )
        final_conclusion = body.final_conclusion
        if not isinstance(final_conclusion, str) or final_conclusion.strip() not in CONCLUSIONS:
            raise GovernanceValidationError(
                f"final_conclusion must be one of {CONCLUSIONS}",
                field="final_conclusion",
            )
        at = utc_now()
        record = conclude_arbitration(
            pending,
            arbitrator=str(
                getattr(actor, "name", None)
                or getattr(actor, "email", None)
                or getattr(actor, "uuid", None)
                or "authenticated-user"
            ),
            arbitrated_at=at,
            final_conclusion=final_conclusion.strip(),
            reason=decision.reason,
        )
        audit = build_audit_event(
            action="conclude_arbitration",
            confirmation_action=decision.action,
            target=target,
            actor=actor,
            at=at,
            reason=decision.reason,
            before=pending.as_dict(),
            after=record.as_dict(),
        ).as_dict()
        audits = self._save_arbitration(project_id, index, record, audit=audit)
        response = self._arbitration_document(project_id, index, record, audits)
        response["sync"] = self._sync_arbitration(project_id, index, record)
        response["audit"] = audit
        return response

    # ── manual review queue ──────────────────────────────────────────────
    def _queue_items(self, document: Mapping[str, Any] | None) -> dict[str, ReviewQueueItem]:
        if document is None:
            return {}
        raw_items = document.get("items", {})
        if not isinstance(raw_items, Mapping):
            raise GovernanceUnavailableError("review queue items are corrupt")
        items: dict[str, ReviewQueueItem] = {}
        for item_id, raw in raw_items.items():
            if not isinstance(raw, Mapping):
                raise GovernanceUnavailableError(f"review queue item {item_id!r} is corrupt")
            transitions = tuple(
                QueueTransition(
                    actor=str(entry["actor"]),
                    at=str(entry["at"]),
                    status=str(entry["status"]),
                    reason=str(entry["reason"]),
                )
                for entry in raw.get("transitions", [])
                if isinstance(entry, Mapping)
            )
            items[str(item_id)] = ReviewQueueItem(
                item_id=str(raw.get("item_id", item_id)),
                episode_id=str(raw.get("episode_id", "")),
                selection_reason=str(raw.get("selection_reason", "")),
                assignee=str(raw.get("assignee", "")),
                status=str(raw.get("status", "")),
                sampling_ref=raw.get("sampling_ref"),
                conclusion=raw.get("conclusion"),
                transitions=transitions,
            )
        return items

    def _queue_audits(self, document: Mapping[str, Any] | None) -> list[Mapping[str, Any]]:
        if document is None:
            return []
        audits = document.get("audits", [])
        if not isinstance(audits, list):
            raise GovernanceUnavailableError("review queue audits are corrupt")
        return [entry for entry in audits if isinstance(entry, Mapping)]

    def get_queue(
        self,
        project_id: str,
        *,
        status: str | None = None,
        assignee: str | None = None,
    ) -> dict[str, Any]:
        if status is not None and status not in QUEUE_STATUSES:
            raise GovernanceValidationError(
                f"status must be one of {QUEUE_STATUSES}", field="status"
            )
        store = self._queue_store(project_id)
        document = self._read_store(store)
        items = self._queue_items(document)
        filtered = [
            item
            for item in items.values()
            if (status is None or item.status == status)
            and (assignee is None or item.assignee == assignee)
        ]
        filtered.sort(key=lambda item: item.item_id)
        payload: dict[str, Any] = {
            "status": "recorded" if document is not None else "not_recorded",
            "items": [item.as_dict() for item in filtered],
            "count": len(filtered),
            "filters": {"status": status, "assignee": assignee},
            "audits": [dict(entry) for entry in self._queue_audits(document)],
            "confirmation_target": self.queue_target(project_id),
        }
        if document is None:
            payload["reason"] = "no review queue items are recorded for this project"
        return payload

    def _save_queue(
        self,
        project_id: str,
        updater: Any,
        *,
        audit: Mapping[str, Any],
    ) -> list[Mapping[str, Any]]:
        store = self._queue_store(project_id)
        audits: list[Mapping[str, Any]] = []

        def update(current: dict[str, Any] | None) -> tuple[dict[str, Any], None]:
            base = dict(current or {})
            existing_audits = base.get("audits", [])
            if not isinstance(existing_audits, list):
                raise GovernanceUnavailableError("review queue audits are corrupt")
            audits.extend(existing_audits)
            audits.append(audit)
            items_map, _ = updater(current)
            return {
                "items": items_map,
                "audits": [entry for entry in audits if isinstance(entry, Mapping)],
                "updated_at": audit.get("at"),
            }, None

        store.mutate(update)
        return audits

    def create_queue_item(
        self, project_id: str, payload: object, actor: Any
    ) -> dict[str, Any]:
        body = parse_model_payload(CreateQueueItemBody, payload)
        target = self.queue_target(project_id)
        decision = validate_confirmation(
            body,
            allowed_actions=("create_review_queue_item",),
            allowed_targets=(target,),
            canonical_action="create_review_queue_item",
            require_reason=True,
        )
        episode_index = _episode_index(body.episode_index)
        self._validate_episode(project_id, episode_index)
        selection_reason = _required_text(body.selection_reason, "selection_reason")
        assignee = _required_text(body.assignee, "assignee")
        sampling_ref = _optional_text(body.sampling_ref, "sampling_ref")
        document = self._read_store(self._queue_store(project_id))
        items = self._queue_items(document)
        if body.item_id is not None:
            item_id = _required_text(body.item_id, "item_id")
            if item_id in items:
                raise GovernanceConflictError(
                    f"review queue item {item_id} already exists", conflicts=(item_id,)
                )
        else:
            item_id = f"q-{uuid4().hex[:12]}"
            while item_id in items:
                item_id = f"q-{uuid4().hex[:12]}"
        at = utc_now()
        item = create_queue_item(
            item_id=item_id,
            episode_id=f"{project_id}/ep-{episode_index}",
            selection_reason=selection_reason,
            assignee=assignee,
            sampling_ref=sampling_ref,
            actor=str(getattr(actor, "name", None) or getattr(actor, "email", None) or "authenticated-user"),
            at=at,
        )
        audit = build_audit_event(
            action="create_review_queue_item",
            confirmation_action=decision.action,
            target=target,
            actor=actor,
            at=at,
            reason=decision.reason,
            before=None,
            after=item.as_dict(),
            details={"item_id": item_id, "episode_index": episode_index},
        ).as_dict()

        def updater(current: dict[str, Any] | None) -> tuple[dict[str, Any], None]:
            existing_items = self._queue_items(current)
            existing_items[item_id] = item
            return {
                str(key): value.as_dict() for key, value in existing_items.items()
            }, None

        audits = self._save_queue(project_id, updater, audit=audit)
        return {
            "status": item.status,
            "item": item.as_dict(),
            "audits": [dict(entry) for entry in audits],
            "confirmation_target": target,
            "confirmation_targets": {"transition": self.queue_item_target(project_id, item_id)},
            "audit": audit,
        }

    def transition_queue_item(
        self,
        project_id: str,
        item_id: str,
        payload: object,
        actor: Any,
    ) -> dict[str, Any]:
        identifier = _required_text(item_id, "item_id")
        body = parse_model_payload(QueueTransitionBody, payload)
        target = self.queue_item_target(project_id, identifier)
        decision = validate_confirmation(
            body,
            allowed_actions=("transition_review_queue_item",),
            allowed_targets=(target,),
            canonical_action="transition_review_queue_item",
            require_reason=True,
        )
        document = self._read_store(self._queue_store(project_id))
        items = self._queue_items(document)
        item = items.get(identifier)
        if item is None:
            raise GovernanceNotFoundError(f"review queue item {identifier} not found")
        status = body.status
        if not isinstance(status, str) or status.strip() not in QUEUE_STATUSES:
            raise GovernanceValidationError(
                f"status must be one of {QUEUE_STATUSES}", field="status"
            )
        conclusion = body.conclusion
        if conclusion is not None and not isinstance(conclusion, str):
            raise GovernanceValidationError(
                "conclusion must be a string", field="conclusion"
            )
        assignee = body.assignee
        if assignee is not None:
            assignee = _required_text(assignee, "assignee")
        at = utc_now()
        updated = transition_queue_item(
            item,
            status=status.strip(),
            actor=str(
                getattr(actor, "name", None)
                or getattr(actor, "email", None)
                or "authenticated-user"
            ),
            at=at,
            reason=decision.reason,
            conclusion=conclusion.strip() if isinstance(conclusion, str) else None,
            assignee=assignee,
        )
        audit = build_audit_event(
            action="transition_review_queue_item",
            confirmation_action=decision.action,
            target=target,
            actor=actor,
            at=at,
            reason=decision.reason,
            before=item.as_dict(),
            after=updated.as_dict(),
            details={"item_id": identifier, "from_status": item.status, "to_status": updated.status},
        ).as_dict()

        def updater(current: dict[str, Any] | None) -> tuple[dict[str, Any], None]:
            existing_items = self._queue_items(current)
            existing_items[identifier] = updated
            return {
                str(key): value.as_dict() for key, value in existing_items.items()
            }, None

        audits = self._save_queue(project_id, updater, audit=audit)
        return {
            "status": updated.status,
            "item": updated.as_dict(),
            "audits": [dict(entry) for entry in audits],
            "confirmation_target": target,
            "audit": audit,
        }

    # ── sampling configuration and reports ───────────────────────────────
    def _sampling_root(self, project_id: str) -> str:
        # SamplingConfigStore creates <root>/sampling-configs/<name>.json.
        return "config"

    def get_sampling_config(self, project_id: str) -> dict[str, Any]:
        target = self.sampling_target(project_id)
        store = self._sampling_store(project_id)
        try:
            state = store.state(self._sampling_root(project_id))
        except SamplingConfigError as error:
            return {
                "status": "unavailable",
                "current": None,
                "history": [],
                "audits": [],
                "reason": str(error),
                "confirmation_target": target,
            }
        if state is None:
            return {
                "status": "not_recorded",
                "current": None,
                "history": [],
                "audits": [],
                "reason": "sampling configuration is not recorded for this project",
                "confirmation_target": target,
            }
        return {
            "status": "recorded",
            "current": state["current"],
            "history": state["history"],
            "audits": state["audits"],
            "confirmation_target": target,
        }

    def _build_sampling_config(self, body: SamplingVersionBody) -> SamplingConfig:
        version = _required_text(body.version, "version")
        ratio = body.ratio
        if (
            isinstance(ratio, bool)
            or not isinstance(ratio, (int, float))
            or not math.isfinite(float(ratio))
            or not 0 < float(ratio) <= 1
        ):
            raise GovernanceValidationError("ratio must be within (0, 1]", field="ratio")
        minimum = body.minimum_sample
        if isinstance(minimum, bool) or not isinstance(minimum, int) or minimum < 1:
            raise GovernanceValidationError(
                "minimum_sample must be a positive integer", field="minimum_sample"
            )
        day = body.month_boundary_day
        if isinstance(day, bool) or not isinstance(day, int) or not 1 <= day <= 28:
            raise GovernanceValidationError(
                "month_boundary_day must be between 1 and 28", field="month_boundary_day"
            )
        return SamplingConfig(
            version=version,
            ratio=float(ratio),
            minimum_sample=minimum,
            month_boundary_day=day,
        )

    def _actor_label(self, actor: Any) -> str:
        return str(
            getattr(actor, "name", None)
            or getattr(actor, "email", None)
            or getattr(actor, "uuid", None)
            or "authenticated-user"
        )

    def create_sampling_version(
        self, project_id: str, payload: object, actor: Any
    ) -> dict[str, Any]:
        body = parse_model_payload(SamplingVersionBody, payload)
        target = self.sampling_target(project_id)
        decision = validate_confirmation(
            body,
            allowed_actions=("create_sampling_version",),
            allowed_targets=(target,),
            canonical_action="create_sampling_version",
            require_reason=True,
        )
        config = self._build_sampling_config(body)
        store = self._sampling_store(project_id)
        previous = None
        try:
            state_before = store.state(self._sampling_root(project_id))
            previous = state_before["current"] if state_before else None
            store.append_version(
                self._sampling_root(project_id),
                config=config,
                actor=self._actor_label(actor),
                at=utc_now(),
                reason=decision.reason,
            )
        except SamplingConfigError as error:
            raise GovernanceConflictError(str(error)) from error
        state = store.state(self._sampling_root(project_id)) or {}
        return {
            "status": "recorded",
            "current": state.get("current"),
            "history": state.get("history", []),
            "audits": state.get("audits", []),
            "before": previous,
            "after": config.as_dict(),
            "confirmation_target": target,
        }

    def rollback_sampling_config(
        self, project_id: str, payload: object, actor: Any
    ) -> dict[str, Any]:
        body = parse_model_payload(SamplingRollbackBody, payload)
        target = self.sampling_target(project_id)
        decision = validate_confirmation(
            body,
            allowed_actions=("rollback_sampling_config",),
            allowed_targets=(target,),
            canonical_action="rollback_sampling_config",
            require_reason=True,
        )
        version = _required_text(body.version, "version")
        store = self._sampling_store(project_id)
        try:
            state_before = store.state(self._sampling_root(project_id))
            if state_before is None:
                raise GovernanceConflictError(
                    "sampling configuration is not recorded; nothing to roll back"
                )
            previous = state_before["current"]
            current = store.rollback(
                self._sampling_root(project_id),
                version=version,
                actor=self._actor_label(actor),
                at=utc_now(),
                reason=decision.reason,
            )
        except SamplingConfigError as error:
            raise GovernanceConflictError(str(error)) from error
        state = store.state(self._sampling_root(project_id)) or {}
        return {
            "status": "recorded",
            "current": state.get("current"),
            "history": state.get("history", []),
            "audits": state.get("audits", []),
            "before": previous,
            "after": current.as_dict(),
            "confirmation_target": target,
        }

    def _recorded_samples(self, project_id: str) -> tuple[list[AgreementSample], str | None]:
        store = self._samples_store(project_id)
        result = store.read()
        if result.status == "unavailable":
            return [], result.reason or "recorded sampling samples are unavailable"
        if result.status != "recorded":
            return [], None
        raw_samples = result.data.get("samples", [])
        if not isinstance(raw_samples, list):
            return [], "recorded sampling samples must be a list"
        samples: list[AgreementSample] = []
        for position, entry in enumerate(raw_samples):
            if not isinstance(entry, Mapping):
                return [], f"sampling sample {position} must be an object"
            month = entry.get("month")
            at = entry.get("at")
            if isinstance(month, str):
                sample_month: str | None = month if _MONTH_PATTERN.match(month) else None
            elif isinstance(at, str) and len(at) >= 7:
                sample_month = at[:7] if _MONTH_PATTERN.match(at[:7]) else None
            else:
                sample_month = None
            if sample_month is None:
                continue
            values = (
                entry.get("episode_id"),
                entry.get("human_conclusion"),
                entry.get("model_conclusion"),
                entry.get("model_version"),
                entry.get("prompt_version"),
            )
            if not all(isinstance(value, str) and value for value in values):
                return (
                    [],
                    f"sampling sample {position} is missing required fields",
                )
            samples.append(
                AgreementSample(
                    episode_id=str(values[0]),
                    human_conclusion=str(values[1]),
                    model_conclusion=str(values[2]),
                    model_version=str(values[3]),
                    prompt_version=str(values[4]),
                    month=sample_month,
                )
            )
        return samples, None

    def sampling_report(self, project_id: str, month: str | None) -> dict[str, Any]:
        if not isinstance(month, str) or not _MONTH_PATTERN.match(month):
            raise GovernanceValidationError(
                "month must use YYYY-MM format", field="month"
            )
        store = self._sampling_store(project_id)
        config: SamplingConfig | None
        unavailable_reason: str | None = None
        try:
            state = store.state(self._sampling_root(project_id))
            config = store.current(self._sampling_root(project_id)) if state else None
        except SamplingConfigError as error:
            config = None
            unavailable_reason = str(error)
        samples, sample_error = self._recorded_samples(project_id)
        if unavailable_reason is not None or sample_error is not None:
            # Return explicit unavailable instead of computing from corrupt inputs.
            state = None
            try:
                state = store.state(self._sampling_root(project_id))
            except SamplingConfigError:
                state = None
            current = state["current"] if state else None
            return {
                "status": "unavailable",
                "month": month,
                "config_version": current.get("version") if current else None,
                "ratio": current.get("ratio") if current else None,
                "sample_count": 0,
                "agreeing_count": 0,
                "agreement": None,
                "disagreements": [],
                "model_versions": [],
                "prompt_versions": [],
                "reason": unavailable_reason or sample_error,
            }
        report_store = self._report_store(project_id, month)
        stored_result = report_store.read()
        if stored_result.status == "unavailable":
            return {
                "status": "unavailable",
                "month": month,
                "config_version": None,
                "ratio": None,
                "sample_count": 0,
                "agreeing_count": 0,
                "agreement": None,
                "disagreements": [],
                "model_versions": [],
                "prompt_versions": [],
                "reason": stored_result.reason or "recorded sampling report is unavailable",
            }
        if stored_result.status == "recorded":
            stored_report = stored_result.data.get("report")
            if isinstance(stored_report, Mapping):
                return dict(stored_report)
            return {
                "status": "unavailable",
                "month": month,
                "config_version": None,
                "ratio": None,
                "sample_count": 0,
                "agreeing_count": 0,
                "agreement": None,
                "disagreements": [],
                "model_versions": [],
                "prompt_versions": [],
                "reason": "recorded sampling report is corrupt",
            }
        filtered = [sample for sample in samples if sample.month == month]
        report: AgreementReport = monthly_agreement_report(
            config=config, month=month, samples=filtered
        )
        payload = report.as_dict()
        if report.status in {"computed", "insufficient"}:
            report_store.write({"month": month, "report": payload})
        return payload


__all__ = [
    "AgreementReport",
    "GovernanceError",
    "GovernanceValidationError",
    "ReviewGovernanceService",
]
