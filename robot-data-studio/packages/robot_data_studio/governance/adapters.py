"""Read-only dataset adapter catalog and demonstration fixture status."""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from robot_data_studio.formats.contract import DatasetAdapterContract
from robot_data_studio.formats.registry import FormatRegistry

from .common import GovernanceNotFoundError

_DEMO_FORMATS = ("robodojo_demo", "droid_demo")


class AdapterNotFoundError(GovernanceNotFoundError):
    def __init__(self, format_id: str, registered: Sequence[str]) -> None:
        self.format_id = format_id
        self.registered = tuple(registered)
        super().__init__(
            f"adapter format {format_id!r} is not registered",
            field="format_id",
            missing=(format_id,),
        )

    def detail(self) -> dict[str, Any]:
        payload = super().detail()
        payload["format_id"] = self.format_id
        payload["registered_formats"] = list(self.registered)
        payload["available_formats"] = list(self.registered)
        return payload


def _default_fixture_roots() -> list[Path]:
    env = os.environ.get("RDS_ADAPTER_FIXTURES_DIR", "").strip()
    if env:
        return [Path(part) for part in env.split(os.pathsep) if part.strip()]
    roots: list[Path] = []
    repo_fixtures = Path(__file__).resolve().parents[3] / "tests" / "formats" / "fixtures"
    roots.append(repo_fixtures)
    cwd_fixtures = Path.cwd() / "tests" / "formats" / "fixtures"
    if cwd_fixtures not in roots:
        roots.append(cwd_fixtures)
    return roots


def _rule_payload(rule: Any) -> dict[str, Any]:
    if isinstance(rule, str):
        return {"rule_id": rule, "description": None, "severity": "error"}
    return {
        "rule_id": rule.rule_id,
        "description": rule.description,
        "severity": rule.severity,
    }


def _contract_payload(contract: DatasetAdapterContract) -> dict[str, Any]:
    return {
        "format_id": contract.identity.format_id,
        "format_version": contract.identity.format_version,
        "contract_version": contract.identity.contract_version,
        "capabilities": contract.capabilities.as_dict(),
        "can_import": contract.capabilities.can_import,
        "can_export": contract.capabilities.can_export,
        "validation_rules": [
            _rule_payload(rule) for rule in contract.validation_rules
        ],
        "normalized_metadata": {
            "field_sources": dict(contract.normalized_metadata.field_sources)
        },
        "metadata_output": dict(contract.normalized_metadata.field_sources),
        "sidecar_requirements": [
            {
                "name": requirement.name,
                "path": requirement.path,
                "required": requirement.required,
                "description": requirement.description,
                "schema_version": requirement.schema_version,
            }
            for requirement in contract.sidecar_requirements
        ],
    }


class AdapterGovernanceService:
    """Expose the default registry's adapter contracts without writing state."""

    def __init__(
        self,
        *,
        registry: FormatRegistry | None = None,
        fixture_roots: Sequence[Path] | None = None,
    ) -> None:
        self.registry = registry or FormatRegistry.default()
        self._fixture_roots = (
            [Path(root) for root in fixture_roots]
            if fixture_roots is not None
            else None
        )

    def _fixture_roots_resolved(self) -> list[Path]:
        if self._fixture_roots is not None:
            return list(self._fixture_roots)
        return _default_fixture_roots()

    def _fixture_status(self, format_id: str) -> dict[str, Any]:
        adapter_cls = None
        for contract in self.registry.list_adapter_contracts():
            if contract.identity.format_id == format_id:
                adapter_cls = self.registry._resolve_contract_adapter(
                    f"{format_id}@{contract.identity.format_version}"
                )
                break
        payload: dict[str, Any] = {
            "fixture_id": format_id,
            "format_id": format_id,
            "status": "unavailable",
            "available": False,
            "path": None,
            "reason": None,
            "production_claim": False,
        }
        if format_id not in _DEMO_FORMATS:
            payload["reason"] = "no demonstration fixture is declared for this adapter"
            return payload
        if adapter_cls is None:
            payload["reason"] = f"adapter {format_id!r} is not registered"
            return payload
        roots = self._fixture_roots_resolved()
        searched: list[str] = []
        for root in roots:
            candidate = root / format_id
            searched.append(str(candidate))
            if not candidate.is_dir():
                continue
            try:
                if not adapter_cls.probe(candidate):
                    payload["reason"] = (
                        f"fixture at {candidate} was not recognized by adapter {format_id}"
                    )
                    payload["path"] = str(candidate)
                    return payload
                adapter_cls(candidate)
            except Exception as error:  # noqa: BLE001 - fixture validation failure
                payload["reason"] = (
                    f"fixture at {candidate} is unavailable or invalid: {error}"
                )
                payload["path"] = str(candidate)
                return payload
            payload.update(
                {
                    "status": "available",
                    "available": True,
                    "path": str(candidate),
                    "reason": None,
                }
            )
            return payload
        payload["reason"] = (
            "demonstration fixture directory was not found; searched "
            + ", ".join(searched)
        )
        return payload

    def _entries(self) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        seen: set[str] = set()
        for contract in self.registry.list_adapter_contracts():
            payload = _contract_payload(contract)
            format_id = payload["format_id"]
            seen.add(format_id)
            payload["label"] = str(
                getattr(self._adapter_class(format_id), "label", format_id)
            )
            payload["profile"] = str(
                getattr(self._adapter_class(format_id), "profile", format_id)
            )
            payload["registered"] = True
            payload["fixture"] = self._fixture_status(format_id)
            entries.append(payload)
        for info in self.registry.list_formats():
            if info.id in seen:
                continue
            seen.add(info.id)
            entries.append(
                {
                    "format_id": info.id,
                    "format_version": info.format_version,
                    "contract_version": info.contract_version,
                    "label": info.label,
                    "profile": info.profile,
                    "can_import": info.can_import,
                    "can_export": info.can_export,
                    "requires_extra": info.requires_extra,
                    "capabilities": dict(info.capabilities)
                    if info.capabilities is not None
                    else None,
                    "validation_rules": [
                        _rule_payload(rule) for rule in info.validation_rules
                    ],
                    "normalized_metadata": None,
                    "metadata_output": None,
                    "sidecar_requirements": [
                        {
                            "name": name,
                            "path": None,
                            "required": True,
                            "description": None,
                            "schema_version": None,
                        }
                        for name in info.sidecar_requirements
                    ],
                    "registered": True,
                    "fixture": self._fixture_status(info.id),
                }
            )
        entries.sort(key=lambda item: item["format_id"])
        return entries

    def _adapter_class(self, format_id: str) -> Any:
        keys = [
            key
            for key in self.registry._contract_order
            if key[0] == format_id
        ]
        if not keys:
            return None
        return self.registry._contract_adapters[keys[0]]

    def list_adapters(self) -> dict[str, Any]:
        entries = self._entries()
        return {
            "status": "recorded",
            "adapters": entries,
            "count": len(entries),
            "registered_formats": [entry["format_id"] for entry in entries],
        }

    def get_adapter(self, format_id: str) -> dict[str, Any]:
        if not isinstance(format_id, str) or not format_id.strip():
            registered = [entry["format_id"] for entry in self._entries()]
            raise AdapterNotFoundError(str(format_id), registered)
        requested = format_id.strip()
        entries = self._entries()
        registered = [entry["format_id"] for entry in entries]
        for entry in entries:
            if entry["format_id"] == requested:
                return {
                    **entry,
                    "status": "recorded",
                    "adapter": entry,
                    "registered_formats": registered,
                }
        raise AdapterNotFoundError(requested, registered)


__all__ = ["AdapterGovernanceService", "AdapterNotFoundError"]
