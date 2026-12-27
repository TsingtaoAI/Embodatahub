"""Validate requirement decisions and expose unresolved sign-off blockers."""

from __future__ import annotations

from datetime import date
import re
from typing import Any, Literal

DecisionStatus = Literal["confirmed", "pending"]

REQUIRED_DECISION_ITEMS: dict[str, str] = {
    "R1.1-F9.1": "未分类来源的处理口径，以及来源未分类时是否 fail-closed。",
    "F4.4": "数据访问与交付权限按客户级还是项目级隔离。",
    "R3.1-R4.2-R4.3": "训练器职责边界、支持的训练器以及数据/模型交接边界。",
    "F2.3": "训练或评估算法的选择口径及其适用范围。",
    "F9.4": "MotionCore 生产证据的范围、有效性和验收依据。",
}


class DecisionRegisterError(ValueError):
    """A decision register is incomplete or internally inconsistent."""


def decision_register_template() -> dict[str, Any]:
    """Return the required decision inventory without inventing decisions."""
    return {
        "register_version": "1",
        "items": [
            {
                "item_id": item_id,
                "question": question,
                "status": "pending",
                "disposition": None,
                "confirmer": None,
                "confirmed_at": None,
                "evidence_refs": [],
                "pending_reason": "需求方口径尚未确认",
            }
            for item_id, question in REQUIRED_DECISION_ITEMS.items()
        ],
    }


def validate_decision_register(raw: object) -> dict[str, Any]:
    if not isinstance(raw, dict) or raw.get("register_version") != "1":
        raise DecisionRegisterError("decision register must be an object with register_version 1")
    items = raw.get("items")
    if not isinstance(items, list):
        raise DecisionRegisterError("items must be an array")

    by_id: dict[str, dict[str, Any]] = {}
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise DecisionRegisterError(f"items[{index}] must be an object")
        item_id = item.get("item_id")
        if not isinstance(item_id, str) or item_id not in REQUIRED_DECISION_ITEMS:
            raise DecisionRegisterError(f"items[{index}] has unknown item_id {item_id!r}")
        if item_id in by_id:
            raise DecisionRegisterError(f"duplicate decision item {item_id}")
        question = item.get("question")
        if not isinstance(question, str) or not question.strip():
            raise DecisionRegisterError(f"{item_id}.question must be non-empty")
        status = item.get("status")
        if not isinstance(status, str) or status not in {"confirmed", "pending"}:
            raise DecisionRegisterError(f"{item_id}.status must be confirmed or pending")
        evidence_refs = item.get("evidence_refs")
        if not isinstance(evidence_refs, list) or not all(
            isinstance(reference, str) and reference.strip() for reference in evidence_refs
        ):
            raise DecisionRegisterError(f"{item_id}.evidence_refs must be an array of references")
        if status == "confirmed":
            if not isinstance(item.get("disposition"), str) or not item["disposition"].strip():
                raise DecisionRegisterError(f"{item_id}.disposition is required when confirmed")
            if not isinstance(item.get("confirmer"), str) or not item["confirmer"].strip():
                raise DecisionRegisterError(f"{item_id}.confirmer is required when confirmed")
            confirmed_at = item.get("confirmed_at")
            if (
                not isinstance(confirmed_at, str)
                or re.fullmatch(r"\d{4}-\d{2}-\d{2}", confirmed_at) is None
            ):
                raise DecisionRegisterError(f"{item_id}.confirmed_at must use YYYY-MM-DD")
            try:
                date.fromisoformat(confirmed_at)
            except ValueError as error:
                raise DecisionRegisterError(
                    f"{item_id}.confirmed_at must use YYYY-MM-DD"
                ) from error
            if not evidence_refs:
                raise DecisionRegisterError(f"{item_id}.evidence_refs is required when confirmed")
        by_id[item_id] = dict(item)

    missing = sorted(set(REQUIRED_DECISION_ITEMS) - by_id.keys())
    if missing:
        raise DecisionRegisterError("missing required decision items: " + ", ".join(missing))
    return {
        "register_version": "1",
        "items": [by_id[item_id] for item_id in REQUIRED_DECISION_ITEMS],
    }


def pending_decision_blockers(raw: object) -> list[str]:
    register = validate_decision_register(raw)
    return [item["item_id"] for item in register["items"] if item["status"] == "pending"]
