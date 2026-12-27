"""MotionCore adapter mode selection and shared client boundary."""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

AdapterMode = Literal["mock", "production"]
ModeStatus = Literal["ready", "unavailable"]

DEFAULT_CONFIRMATION_PATH = (
    Path(__file__).resolve().parents[4] / "contracts" / "motioncore" / "v1" / "confirmation.json"
)
CONFIRMATION_FIELDS = (
    "base_url",
    "authentication",
    "state_semantics",
    "artifact_delivery",
    "confirmed_by",
    "confirmed_at",
)


class ProductionMotionCoreAdapter(Protocol):
    """HTTP operations expected from the production provider adapter."""

    mode: AdapterMode

    def submit_task(self, request: Mapping[str, Any]) -> Mapping[str, Any]: ...

    def get_task(self, task_id: str) -> Mapping[str, Any]: ...

    def cancel_task(self, task_id: str, *, actor: str, reason: str) -> Mapping[str, Any]: ...

    def get_artifact(self, task_id: str, artifact_id: str) -> Mapping[str, Any]: ...


@dataclass(frozen=True)
class MotionCoreMode:
    mode: AdapterMode
    status: ModeStatus
    reason: str | None = None

    def as_dict(self) -> dict[str, str | None]:
        return {"mode": self.mode, "status": self.status, "reason": self.reason}


@dataclass(frozen=True)
class MotionCoreConfiguration:
    mode: MotionCoreMode
    endpoint: str | None
    credential: str | None = field(repr=False)
    protocol_confirmed: bool

    def status(self) -> dict[str, object]:
        return {
            **self.mode.as_dict(),
            "endpoint_configured": self.endpoint is not None,
            "credential_configured": self.credential is not None,
            "protocol_confirmed": self.protocol_confirmed,
        }


def resolve_motioncore_mode(
    mode: str,
    *,
    endpoint: str | None,
    credential: str | None,
    protocol_confirmed: bool,
) -> MotionCoreMode:
    if mode == "mock":
        return MotionCoreMode("mock", "ready")
    if mode != "production":
        raise ValueError(f"unknown MotionCore mode: {mode}")
    if not endpoint or not credential:
        return MotionCoreMode("production", "unavailable", "not_configured")
    if not protocol_confirmed:
        return MotionCoreMode("production", "unavailable", "protocol_unconfirmed")
    return MotionCoreMode("production", "ready")


def read_protocol_confirmation(path: str | Path | None = None) -> dict[str, object] | None:
    target = Path(path) if path is not None else DEFAULT_CONFIRMATION_PATH
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def confirmation_recorded(confirmation: Mapping[str, object] | None) -> bool:
    if not isinstance(confirmation, Mapping):
        return False
    if confirmation.get("status") != "confirmed" or confirmation.get("contract_version") != "v1":
        return False
    return all(
        isinstance(confirmation.get(name), str) and confirmation[name].strip()
        for name in CONFIRMATION_FIELDS
    )


def configured_motioncore_runtime(environ: Mapping[str, str] | None = None) -> MotionCoreConfiguration:
    env = os.environ if environ is None else environ
    mode = (env.get("RDS_MOTIONCORE_MODE") or "production").strip()
    endpoint = (env.get("RDS_MOTIONCORE_ENDPOINT") or "").strip() or None
    credential = env.get("RDS_MOTIONCORE_CREDENTIAL") or None
    confirmation_path = env.get("RDS_MOTIONCORE_CONFIRMATION") or DEFAULT_CONFIRMATION_PATH
    confirmation = read_protocol_confirmation(confirmation_path)
    confirmed = confirmation_recorded(confirmation)
    resolved = resolve_motioncore_mode(
        mode,
        endpoint=endpoint,
        credential=credential,
        protocol_confirmed=confirmed,
    )
    return MotionCoreConfiguration(
        mode=resolved,
        endpoint=endpoint,
        credential=credential,
        protocol_confirmed=confirmed,
    )


class MotionCoreTaskStore:
    def __init__(self, project_artifact_dir: str | Path) -> None:
        self.root = Path(project_artifact_dir) / "motioncore-tasks"

    def save(self, record: Mapping[str, Any]) -> dict[str, Any]:
        payload = dict(record)
        client_task_id = payload.get("client_task_id")
        if not isinstance(client_task_id, str) or not client_task_id:
            raise ValueError("client_task_id is required")
        self.root.mkdir(parents=True, exist_ok=True)
        path = self._path(client_task_id)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return payload

    def get(self, client_task_id: str) -> dict[str, Any] | None:
        path = self._path(client_task_id)
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def list(self) -> list[dict[str, Any]]:
        if not self.root.is_dir():
            return []
        records: list[dict[str, Any]] = []
        for path in sorted(self.root.glob("*.json")):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(payload, dict):
                records.append(payload)
        return records

    def _path(self, client_task_id: str) -> Path:
        digest = hashlib.sha256(client_task_id.encode("utf-8")).hexdigest()
        return self.root / f"{digest}.json"
