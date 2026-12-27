"""Project-scoped model governance runs, diffs, lifecycle, gates and configs."""

from __future__ import annotations

import math
import hashlib
from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import ConfigDict

from robot_data_studio.quality.golden_corpus import (
    GoldenCorpusError,
    GoldenCorpusStore,
)
from robot_data_studio.quality.model_governance import (
    BatchMismatchError,
    GateConfigStore,
    GateConfigurationError,
    InvalidVersionBindingError,
    ModelGovernanceError,
    ModelLifecycle,
    ModelResult,
    VersionBinding,
    VersionRegistry,
    bind_versions,
    build_rerun_plan,
    compare_models_on_batch,
    diff_annotation_versions,
    evaluate_regression_gate,
    resolve_review_type_selectors,
)

from .common import (
    GovernanceConflictError,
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

MODEL_DIR = "governance/model-governance"


class RerunBody(GovernanceWritePayload):
    model_config = ConfigDict(extra="ignore")

    source_run_id: Any = None
    source_run: Any = None
    from_run: Any = None
    run_id: Any = None
    package_id: Any = None
    new_package_id: Any = None
    new_run_id: Any = None


class MultiModelBody(GovernanceWritePayload):
    model_config = ConfigDict(extra="ignore")

    source_run_ids: Any = None


class RegisterModelBody(GovernanceWritePayload):
    model_config = ConfigDict(extra="ignore")

    model: Any = None
    model_id: Any = None
    version: Any = None


class DeprecateModelBody(GovernanceWritePayload):
    model_config = ConfigDict(extra="ignore")


class RollbackModelBody(GovernanceWritePayload):
    model_config = ConfigDict(extra="ignore")

    version: Any = None


class GateBody(GovernanceWritePayload):
    model_config = ConfigDict(extra="ignore")

    baseline_run_id: Any = None
    candidate_run_id: Any = None
    baseline_version: Any = None
    candidate_version: Any = None
    baseline_metrics: Any = None
    candidate_metrics: Any = None
    corpus_id: Any = None
    version: Any = None
    thresholds: Any = None


class GateConfigVersionBody(GovernanceWritePayload):
    model_config = ConfigDict(extra="ignore")

    version: Any = None
    thresholds: Any = None
    review_types: Any = None


class GateConfigRollbackBody(GovernanceWritePayload):
    model_config = ConfigDict(extra="ignore")

    version: Any = None


def _text(value: Any, field: str, *, optional: bool = False) -> str | None:
    if value is None and optional:
        return None
    if not isinstance(value, str) or not value.strip():
        raise GovernanceValidationError(f"{field} must be a non-empty string", field=field)
    return value.strip()


def _mapping(value: Any, field: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise GovernanceValidationError(f"{field} must be an object", field=field)
    return dict(value)


def _items_mapping(raw: Any, field: str = "items") -> dict[str, dict[str, Any]]:
    if raw is None:
        return {}
    if isinstance(raw, Mapping):
        items: dict[str, dict[str, Any]] = {}
        for key, value in raw.items():
            if not isinstance(key, str) or not key.strip():
                raise GovernanceValidationError(
                    f"{field} item ids must be non-empty strings", field=field
                )
            if not isinstance(value, Mapping):
                raise GovernanceValidationError(
                    f"{field}[{key!r}] must be an object", field=field
                )
            items[key.strip()] = deepcopy(dict(value))
        return items
    if isinstance(raw, list):
        items = {}
        for index, value in enumerate(raw):
            if not isinstance(value, Mapping):
                raise GovernanceValidationError(
                    f"{field}[{index}] must be an object", field=field
                )
            item = deepcopy(dict(value))
            identity = (
                item.get("annotation_id")
                or item.get("id")
                or item.get("name")
                or item.get("type")
            )
            key = str(identity).strip() if identity is not None else f"item-{index}"
            if not key:
                key = f"item-{index}"
            if key in items:
                key = f"{key}#{index}"
            items[key] = item
        return items
    raise GovernanceValidationError(f"{field} must be an object or array", field=field)


def _binding_from_run(run: Mapping[str, Any]) -> VersionBinding:
    raw = run.get("binding")
    if raw is None:
        raw = run.get("version_binding")
    if raw is None:
        raw = run.get("versions")
    if raw is None:
        raw = run.get("producer_versions")
    if raw is None:
        raw = run.get("producer")
    if raw is None:
        raw = run
    if not isinstance(raw, Mapping):
        raise InvalidVersionBindingError("run version binding must be an object")
    declaration = dict(raw)
    provenance = declaration.get("provenance")
    if isinstance(provenance, Mapping):
        merged = dict(provenance)
        merged.update(
            {key: value for key, value in declaration.items() if key != "provenance"}
        )
        declaration = merged
    if "kind" not in declaration:
        declaration["kind"] = "model" if declaration.get("model") else "deterministic"
    return bind_versions(declaration)


def _normalize_run(run_id: str, raw: Mapping[str, Any]) -> dict[str, Any]:
    record = deepcopy(dict(raw))
    record["run_id"] = _text(record.get("run_id") or run_id, "run_id")
    episode_ids_raw = record.get("episode_ids")
    if episode_ids_raw is None:
        episode_ids_raw = record.get("episodes")
    if not isinstance(episode_ids_raw, list) or not episode_ids_raw:
        raise GovernanceValidationError(
            "episode_ids must be a non-empty array", field="episode_ids"
        )
    episode_ids = [_text(item, "episode_ids") for item in episode_ids_raw]
    assert all(item is not None for item in episode_ids)
    cleaned_episodes = [str(item) for item in episode_ids]
    if len(set(cleaned_episodes)) != len(cleaned_episodes):
        raise GovernanceValidationError(
            "episode_ids must not contain duplicates", field="episode_ids"
        )
    record["episode_ids"] = cleaned_episodes
    binding = _binding_from_run(record)
    record["binding"] = binding.as_dict()
    cost = record.get("cost", 0.0)
    if isinstance(cost, bool) or not isinstance(cost, (int, float)) or float(cost) < 0:
        raise GovernanceValidationError(
            "cost must be a non-negative number", field="cost"
        )
    record["cost"] = float(cost)
    record["items"] = _items_mapping(record.get("items"))
    package_id = record.get("package_id") or record["run_id"]
    record["package_id"] = _text(package_id, "package_id")
    metrics = record.get("metrics")
    if metrics is not None:
        if not isinstance(metrics, Mapping):
            raise GovernanceValidationError(
                "metrics must be an object", field="metrics"
            )
        cleaned_metrics: dict[str, float] = {}
        for name, value in metrics.items():
            if not isinstance(name, str) or not name.strip():
                raise GovernanceValidationError(
                    "metric names must be non-empty strings", field="metrics"
                )
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise GovernanceValidationError(
                    f"metric {name!r} must be numeric", field="metrics"
                )
            cleaned_metrics[name.strip()] = float(value)
        record["metrics"] = cleaned_metrics
    return record


class ModelGovernanceService:
    def __init__(self, projects: Any) -> None:
        self.projects = projects

    # ── paths, stores and targets ───────────────────────────────────────
    def _project_dir(self, project_id: str) -> Path:
        return self.projects.project_artifact_dir(project_id)

    def _store(self, project_id: str, relative: str) -> GovernanceJsonStore:
        return GovernanceJsonStore(self._project_dir(project_id), f"{MODEL_DIR}/{relative}")

    def _runs_store(self, project_id: str) -> GovernanceJsonStore:
        return self._store(project_id, "runs.json")

    def _lifecycle_store(self, project_id: str) -> GovernanceJsonStore:
        return self._store(project_id, "lifecycle.json")

    def _gates_store(self, project_id: str) -> GovernanceJsonStore:
        return self._store(project_id, "gates.json")

    @staticmethod
    def runs_target(project_id: str) -> str:
        return f"{project_id}/model-governance/runs"

    @staticmethod
    def reruns_target(project_id: str) -> str:
        return f"{project_id}/model-governance/reruns"

    @staticmethod
    def models_target(project_id: str) -> str:
        return f"{project_id}/model-governance/models"

    @staticmethod
    def model_target(project_id: str, model_id: str) -> str:
        return f"{project_id}/model-governance/models/{model_id}"

    @staticmethod
    def model_version_target(project_id: str, model_id: str, version: str) -> str:
        return f"{project_id}/model-governance/models/{model_id}/versions/{version}"

    @staticmethod
    def gate_target(project_id: str) -> str:
        return f"{project_id}/model-governance/gate"

    @staticmethod
    def gate_config_target(project_id: str) -> str:
        return f"{project_id}/model-governance/gate-config"

    def _actor_label(self, actor: Any) -> str:
        return str(
            getattr(actor, "name", None)
            or getattr(actor, "email", None)
            or getattr(actor, "uuid", None)
            or "authenticated-user"
        )

    # ── run registry loading/saving ─────────────────────────────────────
    def _load_runs(self, project_id: str) -> tuple[dict[str, dict[str, Any]], str | None, str | None]:
        """Return (runs, status, reason)."""
        store = self._runs_store(project_id)
        result = store.read()
        if result.status == "unavailable":
            return {}, "unavailable", result.reason or "model governance runs are unavailable"
        if result.status != "recorded":
            return {}, "not_recorded", "no model governance runs are recorded"
        raw = result.data.get("runs", [])
        runs: dict[str, dict[str, Any]] = {}
        entries: list[tuple[str, Any]] = []
        if isinstance(raw, Mapping):
            entries = [(str(key), value) for key, value in raw.items()]
        elif isinstance(raw, list):
            for index, value in enumerate(raw):
                if not isinstance(value, Mapping):
                    return {}, "unavailable", f"recorded run {index} must be an object"
                key = str(value.get("run_id") or value.get("package_id") or f"run-{index}")
                entries.append((key, value))
        else:
            return {}, "unavailable", "recorded runs must be an object or array"
        for key, value in entries:
            if not isinstance(value, Mapping):
                return {}, "unavailable", f"recorded run {key!r} must be an object"
            try:
                run = _normalize_run(key, value)
            except (InvalidVersionBindingError, GovernanceValidationError, ValueError) as error:
                return {}, "unavailable", f"recorded run {key!r} is invalid: {error}"
            if run["run_id"] in runs:
                return {}, "unavailable", f"duplicate recorded run id {run['run_id']!r}"
            runs[run["run_id"]] = run
        return runs, "recorded", None

    def _write_runs(self, project_id: str, runs: Mapping[str, dict[str, Any]]) -> None:
        self._runs_store(project_id).write({"runs": {key: deepcopy(value) for key, value in runs.items()}})

    def _save_run(self, project_id: str, run: Mapping[str, Any]) -> dict[str, Any]:
        existing = self._runs_store(project_id).read()
        if existing.status == "unavailable":
            raise GovernanceUnavailableError(
                f"model governance runs are unavailable: {existing.reason}"
            )
        runs, _status, reason = self._load_runs(project_id)
        if reason is not None and _status == "unavailable":
            raise GovernanceUnavailableError(reason)
        runs = dict(runs)
        runs[str(run["run_id"])] = deepcopy(dict(run))
        self._write_runs(project_id, runs)
        return runs[str(run["run_id"])]

    def _find_run(
        self, runs: Mapping[str, dict[str, Any]], identifier: str
    ) -> dict[str, Any] | None:
        if identifier in runs:
            return runs[identifier]
        for run in runs.values():
            if run.get("package_id") == identifier:
                return run
        return None

    # ── lifecycle persistence ───────────────────────────────────────────
    @staticmethod
    def _lifecycle_from_document(document: Mapping[str, Any] | None) -> ModelLifecycle:
        if document is None:
            return ModelLifecycle.empty()
        if "models" not in document:
            return ModelLifecycle.empty()
        models_raw = document.get("models")
        if not isinstance(models_raw, Mapping):
            raise GovernanceUnavailableError("model lifecycle snapshot is corrupt")
        versions: dict[str, tuple[str, ...]] = {}
        deprecated: set[tuple[str, str]] = set()
        active: dict[str, str] = {}
        for name, entry in models_raw.items():
            if not isinstance(name, str) or not name.strip() or not isinstance(entry, Mapping):
                raise GovernanceUnavailableError("model lifecycle model entry is corrupt")
            all_versions = entry.get("all_versions", entry.get("versions", []))
            if not isinstance(all_versions, list) or not all(
                isinstance(item, str) and item for item in all_versions
            ):
                raise GovernanceUnavailableError(
                    f"model lifecycle versions for {name!r} are corrupt"
                )
            versions[name] = tuple(all_versions)
            deprecated_raw = entry.get(
                "deprecated_versions", entry.get("deprecated", [])
            )
            if not isinstance(deprecated_raw, list) or not all(
                isinstance(item, str) and item for item in deprecated_raw
            ):
                raise GovernanceUnavailableError(
                    f"model lifecycle deprecations for {name!r} are corrupt"
                )
            for version in deprecated_raw:
                if version not in versions[name]:
                    raise GovernanceUnavailableError(
                        "model lifecycle snapshot deprecates an unregistered version"
                    )
                deprecated.add((name, version))
            active_version = entry.get("active_version")
            if active_version is not None:
                if not isinstance(active_version, str) or active_version not in versions[name]:
                    raise GovernanceUnavailableError(
                        f"model lifecycle active version for {name!r} is corrupt"
                    )
                active[name] = active_version
        return ModelLifecycle(
            _versions=versions,
            _deprecated=frozenset(deprecated),
            _active=active,
        )

    def _load_lifecycle(
        self, project_id: str
    ) -> tuple[ModelLifecycle, list[dict[str, Any]], str | None]:
        result = self._lifecycle_store(project_id).read()
        if result.status == "unavailable":
            return (
                ModelLifecycle.empty(),
                [],
                result.reason or "model lifecycle is unavailable",
            )
        if result.status != "recorded":
            return ModelLifecycle.empty(), [], None
        audits = result.data.get("audits", [])
        if not isinstance(audits, list):
            return ModelLifecycle.empty(), [], "model lifecycle audits are corrupt"
        try:
            lifecycle = self._lifecycle_from_document(result.data)
        except GovernanceUnavailableError as error:
            return ModelLifecycle.empty(), [], str(error)
        return lifecycle, [dict(entry) for entry in audits if isinstance(entry, Mapping)], None

    def _save_lifecycle(
        self,
        project_id: str,
        lifecycle: ModelLifecycle,
        audit: Mapping[str, Any],
    ) -> list[dict[str, Any]]:
        store = self._lifecycle_store(project_id)
        saved_audits: list[dict[str, Any]] = []

        def update(current: dict[str, Any] | None) -> tuple[dict[str, Any], None]:
            existing = list((current or {}).get("audits", []))
            if not isinstance(existing, list):
                raise GovernanceUnavailableError("model lifecycle audits are corrupt")
            for entry in existing:
                if isinstance(entry, Mapping):
                    saved_audits.append(dict(entry))
            saved_audits.append(dict(audit))
            models: dict[str, Any] = {}
            for model in sorted(lifecycle._versions):
                models[model] = {
                    "versions": list(lifecycle.retained_versions(model)),
                    "all_versions": list(lifecycle._versions.get(model, ())),
                    "deprecated": sorted(
                        version
                        for name, version in lifecycle._deprecated
                        if name == model
                    ),
                    "active_version": lifecycle.active_version(model),
                }
            return {"models": models, "audits": saved_audits}, None

        store.mutate(update)
        return saved_audits

    @staticmethod
    def _models_snapshot(lifecycle: ModelLifecycle) -> dict[str, Any]:
        models: dict[str, Any] = {}
        all_names: set[str] = set(lifecycle._versions)
        for model in sorted(all_names):
            models[model] = {
                "model": model,
                "versions": list(lifecycle.retained_versions(model)),
                "all_versions": list(lifecycle._versions.get(model, ())),
                "deprecated_versions": sorted(
                    version
                    for name, version in lifecycle._deprecated
                    if name == model
                ),
                "active_version": lifecycle.active_version(model),
            }
        return models

    # ── run listing/comparison ─────────────────────────────────────────
    def _lifecycle_status(
        self, lifecycle: ModelLifecycle, binding: Mapping[str, Any]
    ) -> str:
        if binding.get("kind") == "deterministic":
            return "not_applicable"
        model = str(binding.get("model", ""))
        version = str(binding.get("model_version", ""))
        known = lifecycle._versions.get(model, ())
        if not known:
            return "unrecorded"
        if version not in known:
            return "unavailable"
        if (model, version) in lifecycle._deprecated:
            return "deprecated"
        return "active" if lifecycle.active_version(model) == version else "available"

    def _latest_gate_for_run(
        self, project_id: str, run_id: str
    ) -> dict[str, Any] | None:
        result = self._gates_store(project_id).read()
        if result.status != "recorded":
            return None
        gates = result.data.get("gates", [])
        if not isinstance(gates, list):
            return None
        matching = [
            entry
            for entry in gates
            if isinstance(entry, Mapping)
            and (
                entry.get("candidate_run_id") == run_id
                or entry.get("candidate_version") == run_id
            )
        ]
        return dict(matching[-1]) if matching else None

    def require_gate_verdict(self, project_id: str, candidate_version: str) -> dict[str, Any]:
        """Require a passing verdict for this version on an available frozen golden set."""
        result = self._gates_store(project_id).read()
        gates = result.data.get("gates", []) if result.status == "recorded" else []
        matching = [
            entry
            for entry in gates
            if isinstance(entry, Mapping)
            and entry.get("candidate_version") == candidate_version
        ]
        gate = dict(matching[-1]) if matching else None
        if gate is None:
            raise GovernanceConflictError(
                f"activation of version {candidate_version!r} requires a passing frozen golden gate; no verdict is recorded",
                conflicts=(candidate_version,),
            )
        if gate.get("status") != "passed" or gate.get("corpus_status") != "available":
            raise GovernanceConflictError(
                f"activation of version {candidate_version!r} is blocked by gate {gate.get('gate_id')}: {gate.get('reason') or gate.get('corpus_reason') or gate.get('status')}",
                conflicts=(candidate_version,),
            )
        return gate

    def list_runs(self, project_id: str) -> dict[str, Any]:
        runs, status, reason = self._load_runs(project_id)
        lifecycle, lifecycle_audits, lifecycle_error = self._load_lifecycle(project_id)
        if status == "unavailable":
            return {
                "status": "unavailable",
                "reason": reason,
                "runs": [],
                "count": 0,
            }
        if lifecycle_error is not None:
            return {
                "status": "unavailable",
                "reason": lifecycle_error,
                "runs": [],
                "count": 0,
            }
        entries: list[dict[str, Any]] = []
        for run in sorted(runs.values(), key=lambda item: item["run_id"]):
            binding = run["binding"]
            gate = self._latest_gate_for_run(project_id, run["run_id"])
            entries.append(
                {
                    "run_id": run["run_id"],
                    "package_id": run["package_id"],
                    "binding": binding,
                    "version_binding": binding,
                    "version_fingerprint": _binding_from_run(run).version_fingerprint(),
                    "batch_version": binding.get("batch_version"),
                    "episode_ids": list(run["episode_ids"]),
                    "cost": run["cost"],
                    "items_count": len(run.get("items", {})),
                    "lifecycle_status": self._lifecycle_status(lifecycle, binding),
                    "gate_status": gate.get("status") if gate else "not_recorded",
                    "gate_config_version": (
                        gate.get("config_version") if gate else None
                    ),
                    "parent_run_id": run.get("parent_run_id"),
                    "source_run_id": run.get("source_run_id"),
                    "recorded_at": run.get("recorded_at"),
                }
            )
        payload: dict[str, Any] = {
            "status": status,
            "runs": entries,
            "count": len(entries),
            "lifecycle": {
                "models": self._models_snapshot(lifecycle),
                "audits": lifecycle_audits,
            },
        }
        if reason is not None:
            payload["reason"] = reason
        return payload

    def _parse_run_ids(self, raw: str | None, field: str = "run_ids") -> list[str]:
        if raw is None or not raw.strip():
            raise GovernanceValidationError(
                "run_ids must contain at least two comma-separated run ids",
                field=field,
            )
        identifiers = [part.strip() for part in raw.split(",") if part.strip()]
        if len(identifiers) < 2:
            raise GovernanceValidationError(
                "comparison requires at least two run ids", field=field
            )
        if len(set(identifiers)) != len(identifiers):
            raise GovernanceValidationError(
                "run_ids must not contain duplicates", field=field
            )
        return identifiers

    def compare_runs(self, project_id: str, run_ids: str | None) -> dict[str, Any]:
        identifiers = self._parse_run_ids(run_ids)
        runs, status, reason = self._load_runs(project_id)
        if status == "unavailable":
            return {
                "status": "unavailable",
                "reason": reason,
                "run_ids": identifiers,
                "differences": [],
            }
        resolved: list[dict[str, Any]] = []
        missing: list[str] = []
        for identifier in identifiers:
            run = self._find_run(runs, identifier)
            if run is None:
                missing.append(identifier)
            else:
                resolved.append(run)
        if missing:
            raise GovernanceNotFoundError(
                "requested result versions are not recorded",
                missing=missing,
            )
        results = [
            ModelResult(
                binding=_binding_from_run(run),
                episode_ids=tuple(run["episode_ids"]),
                items=run["items"],
                cost=run["cost"],
            )
            for run in resolved
        ]
        try:
            report = compare_models_on_batch(results)
        except BatchMismatchError as error:
            raise GovernanceConflictError(
                str(error), conflicts=("episode_ids",)
            ) from error
        except ModelGovernanceError as error:
            raise GovernanceValidationError(str(error)) from error
        payload = {
            "status": "recorded",
            "run_ids": [run["run_id"] for run in resolved],
            "package_ids": [run["package_id"] for run in resolved],
            **report.as_dict(),
            "difference_count": len(report.differences),
        }
        return payload

    def diff_runs(
        self,
        project_id: str,
        *,
        from_run: str | None,
        to_run: str | None,
    ) -> dict[str, Any]:
        source_id = _text(from_run, "from_run")
        target_id = _text(to_run, "to_run")
        if source_id == target_id:
            raise GovernanceValidationError(
                "from_run and to_run must identify different result versions",
                field="to_run",
            )
        runs, status, reason = self._load_runs(project_id)
        if status == "unavailable":
            return {
                "status": "unavailable",
                "reason": reason,
                "from_run": source_id,
                "to_run": target_id,
                "added": [],
                "removed": [],
                "changed": [],
                "unchanged": [],
                "unmatched": [],
            }
        missing: list[str] = []
        source = self._find_run(runs, str(source_id))
        target = self._find_run(runs, str(target_id))
        if source is None:
            missing.append(str(source_id))
        if target is None:
            missing.append(str(target_id))
        if missing:
            raise GovernanceNotFoundError(
                "requested result version is not recorded", missing=missing
            )
        assert source is not None and target is not None
        before_binding = _binding_from_run(source)
        after_binding = _binding_from_run(target)
        diff = diff_annotation_versions(
            source["items"],
            target["items"],
            before_binding=before_binding,
            after_binding=after_binding,
        )
        diff_payload = diff.as_dict()
        return {
            "status": "recorded",
            "from_run": source["run_id"],
            "to_run": target["run_id"],
            "from_package_id": source["package_id"],
            "to_package_id": target["package_id"],
            "before_binding": before_binding.as_dict(),
            "after_binding": after_binding.as_dict(),
            "version_sources": {
                "from": {
                    "run_id": source["run_id"],
                    "package_id": source["package_id"],
                    "binding": before_binding.as_dict(),
                },
                "to": {
                    "run_id": target["run_id"],
                    "package_id": target["package_id"],
                    "binding": after_binding.as_dict(),
                },
            },
            **diff_payload,
            "diff": diff_payload,
        }

    # ── lifecycle writes ───────────────────────────────────────────────
    def _append_audit(
        self,
        project_id: str,
        event: Mapping[str, Any],
        *,
        store_name: str,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        store = self._store(project_id, store_name)
        saved: list[dict[str, Any]] = []

        def update(current: dict[str, Any] | None) -> tuple[dict[str, Any], None]:
            existing = list((current or {}).get("audits", []))
            if not isinstance(existing, list):
                raise GovernanceUnavailableError("governance audits are corrupt")
            for entry in existing:
                if isinstance(entry, Mapping):
                    saved.append(dict(entry))
            saved.append(dict(event))
            return {"audits": saved}, None

        store.mutate(update)
        return saved, dict(event)

    def register_model_version(
        self, project_id: str, payload: object, actor: Any
    ) -> dict[str, Any]:
        body = parse_model_payload(RegisterModelBody, payload)
        target = self.models_target(project_id)
        decision = validate_confirmation(
            body,
            allowed_actions=(
                "register_model_version",
                "register_model",
                "create_model_version",
            ),
            allowed_targets=(target,),
            canonical_action="register_model_version",
            require_reason=True,
        )
        model = _text(body.model if body.model is not None else body.model_id, "model")
        version = _text(body.version, "version")
        assert model is not None and version is not None
        self.require_gate_verdict(project_id, version)
        lifecycle, audits, error = self._load_lifecycle(project_id)
        if error is not None:
            raise GovernanceUnavailableError(error)
        before = next(
            (
                entry
                for entry in self._models_snapshot(lifecycle).values()
                if entry["model"] == model
            ),
            None,
        )
        at = utc_now()
        try:
            updated = lifecycle.register(
                model,
                version,
                actor=self._actor_label(actor),
                at=at,
                reason=decision.reason,
            )
        except ModelGovernanceError as exc:
            raise GovernanceConflictError(str(exc), conflicts=(f"{model}@{version}",)) from exc
        audit = build_audit_event(
            action="register_model_version",
            confirmation_action=decision.action,
            target=target,
            actor=actor,
            at=at,
            reason=decision.reason,
            before=before,
            after=updated.audits[-1].as_dict(),
            details={"model": model, "version": version},
        ).as_dict()
        self._save_lifecycle(project_id, updated, audit)
        lifecycle, audits, _ = self._load_lifecycle(project_id)
        return {
            "status": "recorded",
            "model": model,
            "version": version,
            "models": self._models_snapshot(updated),
            "lifecycle": {
                "models": self._models_snapshot(updated),
                "audits": audits,
            },
            "audits": audits,
            "audit": audit,
            "confirmation_target": target,
        }

    def list_models(self, project_id: str) -> dict[str, Any]:
        lifecycle, audits, error = self._load_lifecycle(project_id)
        if error is not None:
            return {
                "status": "unavailable",
                "reason": error,
                "models": {},
                "audits": [],
            }
        models = self._models_snapshot(lifecycle)
        if not audits:
            return {
                "status": "not_recorded",
                "reason": "no model lifecycle versions are recorded for this project",
                "models": {},
                "audits": [],
            }
        return {"status": "recorded", "models": models, "audits": audits}

    def deprecate_model_version(
        self,
        project_id: str,
        model_id: str,
        version: str,
        payload: object,
        actor: Any,
    ) -> dict[str, Any]:
        model = _text(model_id, "model_id")
        ver = _text(version, "version")
        assert model is not None and ver is not None
        body = parse_model_payload(DeprecateModelBody, payload)
        target = self.model_version_target(project_id, model, ver)
        decision = validate_confirmation(
            body,
            allowed_actions=(
                "deprecate_model_version",
                "deprecate_model",
            ),
            allowed_targets=(target,),
            canonical_action="deprecate_model_version",
            require_reason=True,
        )
        lifecycle, _audits, error = self._load_lifecycle(project_id)
        if error is not None:
            raise GovernanceUnavailableError(error)
        before = self._models_snapshot(lifecycle).get(model)
        at = utc_now()
        try:
            updated = lifecycle.deprecate(
                model,
                ver,
                actor=self._actor_label(actor),
                at=at,
                reason=decision.reason,
            )
        except ModelGovernanceError as exc:
            raise GovernanceConflictError(str(exc), conflicts=(f"{model}@{ver}",)) from exc
        activated_version = updated.active_version(model)
        if (
            activated_version is not None
            and activated_version != lifecycle.active_version(model)
        ):
            self.require_gate_verdict(project_id, activated_version)
        audit = build_audit_event(
            action="deprecate_model_version",
            confirmation_action=decision.action,
            target=target,
            actor=actor,
            at=at,
            reason=decision.reason,
            before=before,
            after=self._models_snapshot(updated).get(model),
            details={"model": model, "version": ver},
        ).as_dict()
        self._save_lifecycle(project_id, updated, audit)
        lifecycle, audits, _ = self._load_lifecycle(project_id)
        return {
            "status": "deprecated",
            "model": model,
            "version": ver,
            "models": self._models_snapshot(updated),
            "lifecycle": {
                "models": self._models_snapshot(updated),
                "audits": audits,
            },
            "audits": audits,
            "audit": audit,
            "confirmation_target": target,
        }

    def rollback_model(
        self,
        project_id: str,
        model_id: str,
        payload: object,
        actor: Any,
    ) -> dict[str, Any]:
        model = _text(model_id, "model_id")
        assert model is not None
        body = parse_model_payload(RollbackModelBody, payload)
        target = self.model_target(project_id, model)
        decision = validate_confirmation(
            body,
            allowed_actions=(
                "rollback_model_version",
                "rollback_model",
            ),
            allowed_targets=(target,),
            canonical_action="rollback_model_version",
            require_reason=True,
        )
        lifecycle, _audits, error = self._load_lifecycle(project_id)
        if error is not None:
            raise GovernanceUnavailableError(error)
        before = self._models_snapshot(lifecycle).get(model)
        if before is None:
            raise GovernanceConflictError(
                f"model {model!r} is not registered", conflicts=(model,)
            )
        at = utc_now()
        try:
            if body.version is not None:
                requested = _text(body.version, "version")
                assert requested is not None
                updated, activated = lifecycle.rollback_to(
                    model,
                    requested,
                    actor=self._actor_label(actor),
                    at=at,
                    reason=decision.reason,
                )
            else:
                updated, activated = lifecycle.rollback(
                    model,
                    actor=self._actor_label(actor),
                    at=at,
                    reason=decision.reason,
                )
        except ModelGovernanceError as exc:
            raise GovernanceConflictError(str(exc), conflicts=(model,)) from exc
        self.require_gate_verdict(project_id, activated)
        audit = build_audit_event(
            action="rollback_model_version",
            confirmation_action=decision.action,
            target=target,
            actor=actor,
            at=at,
            reason=decision.reason,
            before=before,
            after=self._models_snapshot(updated).get(model),
            details={"model": model, "activated_version": activated},
        ).as_dict()
        self._save_lifecycle(project_id, updated, audit)
        lifecycle, audits, _ = self._load_lifecycle(project_id)
        return {
            "status": "recorded",
            "model": model,
            "activated_version": activated,
            "active_version": updated.active_version(model),
            "models": self._models_snapshot(updated),
            "lifecycle": {
                "models": self._models_snapshot(updated),
                "audits": audits,
            },
            "audits": audits,
            "audit": audit,
            "confirmation_target": target,
        }

    # ── reruns ──────────────────────────────────────────────────────────
    def _version_registry(
        self,
        lifecycle: ModelLifecycle,
        runs: Mapping[str, Mapping[str, Any]],
        binding: VersionBinding,
    ) -> VersionRegistry:
        model_versions: dict[str, frozenset[str]] = {}
        for model in lifecycle._versions:
            retained = set(lifecycle.retained_versions(model))
            if (model, binding.model_version) not in lifecycle._deprecated:
                retained.add(binding.model_version)
            model_versions[model] = frozenset(retained)
        if binding.kind == "model" and binding.model not in model_versions:
            model_versions[binding.model] = frozenset({binding.model_version})
        prompt_versions = {binding.prompt_version}
        taxonomy_versions = {binding.taxonomy_version}
        batch_versions = {binding.batch_version}
        for run in runs.values():
            other = _binding_from_run(run)
            prompt_versions.add(other.prompt_version)
            taxonomy_versions.add(other.taxonomy_version)
            batch_versions.add(other.batch_version)
        return VersionRegistry(
            model_versions=model_versions,
            prompt_versions=frozenset(prompt_versions),
            taxonomy_versions=frozenset(taxonomy_versions),
            batch_versions=frozenset(batch_versions),
        )

    def _check_recorded_versions(
        self, lifecycle: ModelLifecycle, binding: VersionBinding
    ) -> tuple[bool, tuple[str, ...]]:
        if binding.kind == "deterministic":
            return True, ()
        known = lifecycle._versions.get(binding.model)
        if known is None:
            # Lifecycle has no record for this model yet; the recorded run remains
            # the authoritative prior binding.
            return True, ()
        retained = set(lifecycle.retained_versions(binding.model))
        if binding.model_version not in retained:
            return False, (f"model {binding.model}@{binding.model_version}",)
        return True, ()

    @staticmethod
    def _episode_index(episode_id: str) -> int | None:
        tail = episode_id.rsplit("/", 1)[-1]
        if tail.startswith("ep-"):
            tail = tail[3:]
        if not tail.isdecimal():
            return None
        return int(tail)

    def rerun(
        self, project_id: str, payload: object, actor: Any
    ) -> dict[str, Any]:
        body = parse_model_payload(RerunBody, payload)
        target = self.reruns_target(project_id)
        decision = validate_confirmation(
            body,
            allowed_actions=(
                "rerun_model_version",
                "rerun_model_governance",
                "rerun",
            ),
            allowed_targets=(target,),
            canonical_action="rerun_model_version",
            require_reason=True,
        )
        source_identifier = (
            body.source_run_id
            or body.source_run
            or body.from_run
            or body.run_id
        )
        if source_identifier is None and body.package_id is not None:
            runs_probe, status_probe, _ = self._load_runs(project_id)
            if status_probe == "recorded" and body.package_id in runs_probe:
                source_identifier = body.package_id
        source_id = _text(source_identifier, "source_run_id")
        assert source_id is not None
        runs, status, reason = self._load_runs(project_id)
        if status == "unavailable":
            raise GovernanceUnavailableError(reason or "model governance runs are unavailable")
        source = self._find_run(runs, source_id)
        if source is None:
            raise GovernanceNotFoundError(
                f"source result version {source_id!r} is not recorded",
                missing=(source_id,),
            )
        binding = _binding_from_run(source)
        gate = self._latest_gate_for_run(project_id, source["run_id"])
        if gate is None or gate.get("status") != "passed" or gate.get("corpus_status") != "available":
            raise GovernanceConflictError(
                f"recorded gate verdict for source run {source['run_id']!r} is missing or not passing on a frozen golden set",
                conflicts=(source["run_id"],),
            )
        producer_versions = source.get("producer_versions")
        operator = producer_versions.get("operator") if isinstance(producer_versions, Mapping) else None
        if not isinstance(operator, Mapping) or not isinstance(operator.get("manifest_version"), str):
            raise GovernanceConflictError(
                f"recorded operator version for source run {source['run_id']!r} is unavailable",
                conflicts=(source["run_id"],),
            )
        lifecycle, _audits, lifecycle_error = self._load_lifecycle(project_id)
        if lifecycle_error is not None:
            raise GovernanceUnavailableError(lifecycle_error)
        available, unavailable = self._check_recorded_versions(lifecycle, binding)
        candidate_package = (
            body.new_package_id
            or (body.package_id if body.package_id != source["package_id"] else None)
            or f"{source['package_id']}-rerun-{uuid4().hex[:8]}"
        )
        package_id = _text(candidate_package, "package_id")
        assert package_id is not None
        plan = build_rerun_plan(
            binding,
            registry=self._version_registry(lifecycle, runs, binding),
            package_id=package_id,
        )
        if not available or not plan.available:
            missing = list(plan.unavailable_versions or unavailable)
            raise GovernanceConflictError(
                "recorded version set is unavailable for rerun: " + ", ".join(missing),
                missing=missing,
                reasons=missing,
            )
        at = utc_now()
        new_run_id = _text(
            body.new_run_id or f"run-{uuid4().hex[:12]}", "new_run_id"
        )
        assert new_run_id is not None
        while new_run_id in runs:
            new_run_id = f"run-{uuid4().hex[:12]}"
        episode_results: dict[str, dict[str, Any]] = {}
        execution_errors: list[dict[str, str]] = []
        execution_binding = dict(binding.as_dict())
        execution_binding["operator_version"] = operator["manifest_version"]
        for episode_id in source["episode_ids"]:
            episode_index = self._episode_index(episode_id)
            if episode_index is None:
                execution_errors.append(
                    {"episode_id": episode_id, "stage": "resolve_input", "error": "episode id does not identify a project episode"}
                )
                continue
            try:
                production = self.projects.produce_label_timeline(
                    project_id,
                    episode_index,
                    execution_binding=execution_binding,
                    publish_current=False,
                )
                timeline = production.timeline
                outcome = timeline.get("outcome")
                cost_entry = production.cost_entry
                episode_results[episode_id] = {
                    "status": "success",
                    "timeline_ref": production.reference,
                    "label_version": production.label_version,
                    "outcome": outcome,
                    "subgoals": timeline.get("subgoals", []),
                    "producer_versions": production.artifact.get("producer_versions"),
                    "cost": cost_entry,
                }
            except (KeyError, OSError, RuntimeError, ValueError) as error:
                execution_errors.append(
                    {"episode_id": episode_id, "stage": "labeling", "error": str(error)}
                )
        completed = len(episode_results)
        total = len(source["episode_ids"])
        episode_costs: dict[str, Any] = {}
        total_cost = 0.0
        for episode_id, episode_result in episode_results.items():
            cost_entry = episode_result.get("cost")
            if isinstance(cost_entry, Mapping):
                episode_costs[episode_id] = dict(cost_entry)
                cost = cost_entry.get("cost")
                if isinstance(cost, (int, float)) and not isinstance(cost, bool):
                    total_cost += float(cost)
        execution_status = (
            "completed" if completed == total else "partial" if completed else "failed"
        )
        new_run = {
            "run_id": new_run_id,
            "package_id": package_id,
            "parent_run_id": source["run_id"],
            "source_run_id": source["run_id"],
            "rerun_of": source["run_id"],
            "binding": binding.as_dict(),
            "episode_ids": list(source["episode_ids"]),
            "items": episode_results,
            "metrics": {
                "completed_episode_rate": completed / total if total else 0.0,
                "completed_episode_count": float(completed),
            },
            "cost": round(total_cost, 8),
            "cost_basis": "episode labeling cost entries" if episode_costs else "cost unavailable",
            "episode_costs": episode_costs,
            "executor_mode": "production",
            "recorded_at": at,
            "rerun": {
                "status": execution_status,
                "reused_versions": binding.as_dict(),
                "operator_version": execution_binding.get("operator_version"),
                "gate_id": gate.get("gate_id") if gate else None,
                "gate_config_version": gate.get("config_version") if gate else None,
                "gate_evidence": gate,
                "input_episode_ids": list(source["episode_ids"]),
                "source_package_id": source["package_id"],
                "package_id": package_id,
                "errors": execution_errors,
            },
        }
        self._save_run(project_id, new_run)
        audit = build_audit_event(
            action="rerun_model_version",
            confirmation_action=decision.action,
            target=target,
            actor=actor,
            at=at,
            reason=decision.reason,
            before={
                "run_id": source["run_id"],
                "package_id": source["package_id"],
                "binding": binding.as_dict(),
            },
            after={
                "run_id": new_run_id,
                "package_id": package_id,
                "binding": binding.as_dict(),
            },
            details={
                "source_run_id": source["run_id"],
                "run_id": new_run_id,
                "execution_status": execution_status,
                "completed_episodes": completed,
                "failed_episodes": len(execution_errors),
            },
        ).as_dict()
        audits, _ = self._append_audit(
            project_id, audit, store_name="rerun-audits.json"
        )
        return {
            "status": "recorded",
            "run": new_run,
            "run_id": new_run_id,
            "package_id": package_id,
            "binding": binding.as_dict(),
            "plan": plan.as_dict(),
            "source_run_id": source["run_id"],
            "source_package_id": source["package_id"],
            "audit": audit,
            "audits": audits,
            "confirmation_target": target,
        }

    def run_multi_model_batch(
        self, project_id: str, payload: object, actor: Any
    ) -> dict[str, Any]:
        body = parse_model_payload(MultiModelBody, payload)
        target = f"{project_id}/model-governance/multi-model-runs"
        decision = validate_confirmation(
            body,
            allowed_actions=("run_multi_model_batch",),
            allowed_targets=(target,),
            canonical_action="run_multi_model_batch",
            require_reason=True,
        )
        if not isinstance(body.source_run_ids, list) or len(body.source_run_ids) < 2:
            raise GovernanceValidationError(
                "source_run_ids must contain at least two recorded run ids",
                field="source_run_ids",
            )
        identifiers = [_text(value, "source_run_ids") for value in body.source_run_ids]
        source_ids = [value for value in identifiers if value is not None]
        if len(set(source_ids)) != len(source_ids):
            raise GovernanceValidationError(
                "source_run_ids must not contain duplicates", field="source_run_ids"
            )
        runs, status, reason = self._load_runs(project_id)
        if status == "unavailable":
            raise GovernanceUnavailableError(reason or "model governance runs are unavailable")
        sources = [self._find_run(runs, identifier) for identifier in source_ids]
        missing = [identifier for identifier, source in zip(source_ids, sources) if source is None]
        if missing:
            raise GovernanceNotFoundError(
                "one or more model results are not recorded", missing=missing
            )
        resolved = [source for source in sources if source is not None]
        snapshot = list(resolved[0]["episode_ids"])
        if any(list(source["episode_ids"]) != snapshot for source in resolved[1:]):
            raise GovernanceConflictError(
                "multi-model execution requires one shared episode input snapshot",
                conflicts=("episode_ids",),
            )
        bindings = [_binding_from_run(source) for source in resolved]
        labels = [
            f"{binding.model}@{binding.model_version}"
            for binding in bindings
            if binding.kind == "model"
        ]
        if len(labels) != len(resolved) or len(set(labels)) != len(labels):
            raise GovernanceValidationError(
                "multi-model execution requires distinct model version bindings",
                field="source_run_ids",
            )
        snapshot_id = hashlib.sha256(
            "\n".join(snapshot).encode("utf-8")
        ).hexdigest()
        model_results: list[dict[str, Any]] = []
        for source in resolved:
            rerun_body = {
                "confirmation": {
                    "action": "rerun_model_version",
                    "target": self.reruns_target(project_id),
                    "acknowledged": True,
                },
                "reason": decision.reason,
                "source_run_id": source["run_id"],
                "new_package_id": f"{source['package_id']}-multi-{uuid4().hex[:8]}",
            }
            try:
                result = self.rerun(project_id, rerun_body, actor)
                run = result["run"]
                model_results.append(
                    {
                        "source_run_id": source["run_id"],
                        "run_id": run["run_id"],
                        "binding": run["binding"],
                        "status": run["rerun"]["status"],
                        "metrics": run["metrics"],
                        "cost": run["cost"],
                        "cost_basis": run["cost_basis"],
                        "errors": run["rerun"]["errors"],
                    }
                )
            except (GovernanceConflictError, GovernanceNotFoundError, GovernanceUnavailableError, GovernanceValidationError) as error:
                model_results.append(
                    {
                        "source_run_id": source["run_id"],
                        "binding": source["binding"],
                        "status": "failed",
                        "metrics": {},
                        "cost": 0.0,
                        "cost_basis": "no execution cost",
                        "errors": [{"stage": "preflight", "error": str(error)}],
                    }
                )
        completed_runs = [result["run_id"] for result in model_results if result.get("run_id")]
        comparison: dict[str, Any] = {"status": "unavailable", "reason": "no model rerun completed"}
        if len(completed_runs) >= 2:
            comparison = self.compare_runs(project_id, ",".join(completed_runs))
        return {
            "status": "recorded",
            "input_snapshot": {"snapshot_id": snapshot_id, "episode_ids": snapshot},
            "model_results": model_results,
            "comparison": comparison,
            "confirmation_target": target,
        }

    # ── gate configuration ─────────────────────────────────────────────
    def _gate_config_store(self, project_id: str) -> GateConfigStore:
        return GateConfigStore(self._project_dir(project_id))

    def _fallback_gate_store(self, project_id: str) -> GateConfigStore:
        return GateConfigStore(self.projects.artifact_root)

    def get_gate_config(self, project_id: str) -> dict[str, Any]:
        target = self.gate_config_target(project_id)
        store = self._gate_config_store(project_id)
        try:
            state = store.state(project_id)
        except GateConfigurationError as error:
            return {
                "status": "unavailable",
                "reason": str(error),
                "current": None,
                "history": [],
                "audits": [],
                "confirmation_target": target,
            }
        if state is None:
            try:
                fallback = self._fallback_gate_store(project_id).state(project_id)
            except GateConfigurationError as error:
                return {
                    "status": "unavailable",
                    "reason": str(error),
                    "current": None,
                    "history": [],
                    "audits": [],
                    "confirmation_target": target,
                }
            if fallback is None:
                return {
                    "status": "not_recorded",
                    "reason": "no gate configuration version is recorded for this project",
                    "current": None,
                    "history": [],
                    "audits": [],
                    "confirmation_target": target,
                }
            state = fallback
        return {
            "status": "recorded",
            "current": state["current"],
            "version": state["current"]["version"],
            "thresholds": state["current"]["thresholds"],
            "review_types": state["current"]["review_types"],
            "history": state["history"],
            "audits": state["audits"],
            "confirmation_target": target,
        }

    def _parse_thresholds(self, raw: Any) -> dict[str, float]:
        if not isinstance(raw, Mapping) or not raw:
            raise GovernanceValidationError(
                "thresholds must be a non-empty object of numeric values",
                field="thresholds",
            )
        thresholds: dict[str, float] = {}
        for key, value in raw.items():
            if not isinstance(key, str) or not key.strip():
                raise GovernanceValidationError(
                    "threshold names must be non-empty strings", field="thresholds"
                )
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise GovernanceValidationError(
                    f"threshold {key!r} must be numeric", field=f"thresholds.{key}"
                )
            number = float(value)
            if not math.isfinite(number):
                raise GovernanceValidationError(
                    f"threshold {key!r} must be finite", field=f"thresholds.{key}"
                )
            if number < 0 or number > 1:
                raise GovernanceValidationError(
                    f"threshold {key!r} must be between 0 and 1",
                    field=f"thresholds.{key}",
                )
            thresholds[key.strip()] = number
        return thresholds

    def _parse_review_types(self, raw: Any) -> tuple[str, ...]:
        try:
            selectors = resolve_review_type_selectors(raw)
        except GateConfigurationError as error:
            raise GovernanceValidationError(str(error), field="review_types") from error
        return tuple(selector["selector"] for selector in selectors)

    def create_gate_config_version(
        self, project_id: str, payload: object, actor: Any
    ) -> dict[str, Any]:
        body = parse_model_payload(GateConfigVersionBody, payload)
        target = self.gate_config_target(project_id)
        decision = validate_confirmation(
            body,
            allowed_actions=(
                "gate_config_update",
                "create_gate_config_version",
                "update_gate_config_version",
            ),
            allowed_targets=(target,),
            canonical_action="gate_config_update",
            require_reason=True,
        )
        version = _text(body.version, "version")
        assert version is not None
        thresholds = self._parse_thresholds(body.thresholds)
        review_types = self._parse_review_types(body.review_types)
        store = self._gate_config_store(project_id)
        try:
            before_state = store.state(project_id)
        except GateConfigurationError as error:
            raise GovernanceUnavailableError(str(error)) from error
        if before_state is None:
            try:
                fallback_state = self._fallback_gate_store(project_id).state(project_id)
            except GateConfigurationError as error:
                raise GovernanceUnavailableError(str(error)) from error
            before_state = fallback_state
        before = before_state["current"] if before_state else None
        at = utc_now()
        actor_label = self._actor_label(actor)
        try:
            if store.state(project_id) is None:
                created = store.create(
                    project_id,
                    version=version,
                    thresholds=thresholds,
                    review_types=review_types,
                    actor=actor_label,
                    at=at,
                    reason=decision.reason,
                )
                config = created
            else:
                config = store.update(
                    project_id,
                    version=version,
                    thresholds=thresholds,
                    review_types=review_types,
                    actor=actor_label,
                    at=at,
                    reason=decision.reason,
                )
            state = store.state(project_id) or {"current": config.as_dict(), "history": [], "audits": []}
        except GateConfigurationError as error:
            raise GovernanceConflictError(str(error), conflicts=("version",)) from error
        audit = build_audit_event(
            action="gate_config_update",
            confirmation_action=decision.action,
            target=target,
            actor=actor,
            at=at,
            reason=decision.reason,
            before=before,
            after=config.as_dict(),
            details={"version": version},
        ).as_dict()
        return {
            "status": "recorded",
            "current": state["current"],
            "version": state["current"]["version"],
            "thresholds": state["current"]["thresholds"],
            "review_types": state["current"]["review_types"],
            "history": state["history"],
            "audits": state["audits"],
            "before": before,
            "after": config.as_dict(),
            "audit": audit,
            "confirmation_target": target,
        }

    def rollback_gate_config(
        self, project_id: str, payload: object, actor: Any
    ) -> dict[str, Any]:
        body = parse_model_payload(GateConfigRollbackBody, payload)
        target = self.gate_config_target(project_id)
        decision = validate_confirmation(
            body,
            allowed_actions=("gate_config_rollback", "rollback_gate_config"),
            allowed_targets=(target,),
            canonical_action="gate_config_rollback",
            require_reason=True,
        )
        version = _text(body.version, "version")
        assert version is not None
        store = self._gate_config_store(project_id)
        try:
            before_state = store.state(project_id)
        except GateConfigurationError as error:
            raise GovernanceUnavailableError(str(error)) from error
        if before_state is None:
            raise GovernanceConflictError(
                "no gate configuration version is recorded; nothing to roll back",
                conflicts=("gate-config",),
            )
        before = before_state["current"]
        at = utc_now()
        try:
            restored = store.rollback(
                project_id,
                version=version,
                actor=self._actor_label(actor),
                at=at,
                reason=decision.reason,
            )
            state = store.state(project_id) or {"current": restored.as_dict(), "history": [], "audits": []}
        except GateConfigurationError as error:
            raise GovernanceConflictError(str(error), conflicts=(version,)) from error
        audit = build_audit_event(
            action="gate_config_rollback",
            confirmation_action=decision.action,
            target=target,
            actor=actor,
            at=at,
            reason=decision.reason,
            before=before,
            after=restored.as_dict(),
            details={"version": version},
        ).as_dict()
        return {
            "status": "recorded",
            "current": state["current"],
            "version": state["current"]["version"],
            "thresholds": state["current"]["thresholds"],
            "review_types": state["current"]["review_types"],
            "history": state["history"],
            "audits": state["audits"],
            "before": before,
            "after": restored.as_dict(),
            "audit": audit,
            "confirmation_target": target,
        }

    # ── regression gate ────────────────────────────────────────────────
    def _golden_corpus_for_gate(
        self, project_id: str, corpus_id: str | None, version: str | None
    ) -> tuple[dict[str, Any] | None, dict[str, Any]]:
        from .storage import ProjectBindingResolver

        artifact_root = getattr(
            self.projects, "artifact_root", self._project_dir(project_id)
        )
        binding_resolver = ProjectBindingResolver(
            self._project_dir(project_id), artifact_root
        )
        info: dict[str, Any] = {
            "status": "unavailable",
            "corpus_id": corpus_id,
            "version": version,
        }
        if corpus_id is None or version is None:
            binding = binding_resolver.resolve("golden")
            if binding.status == "unavailable":
                info["reason"] = binding.reason
                return None, info
            if binding.status == "recorded":
                bound = binding.data
                resolved_id = corpus_id or bound.get("corpus_id")
                resolved_version = (
                    version
                    or bound.get("version")
                    or bound.get("corpus_version")
                )
                if isinstance(resolved_id, str) and isinstance(resolved_version, str):
                    corpus_id = resolved_id
                    version = resolved_version
                    info["source"] = "binding"
        if not isinstance(corpus_id, str) or not corpus_id.strip() or not isinstance(
            version, str
        ) or not version.strip():
            info["reason"] = "no golden corpus binding or explicit corpus_id/version was supplied"
            return None, info
        info["corpus_id"] = corpus_id
        info["version"] = version
        stores = [GoldenCorpusStore(self._project_dir(project_id))]
        if Path(artifact_root) != self._project_dir(project_id):
            stores.append(GoldenCorpusStore(artifact_root))
        last_error: str | None = None
        for store in stores:
            try:
                corpus = store.get_version(corpus_id, version)
            except GoldenCorpusError as error:
                last_error = str(error)
                continue
            info.update(
                {
                    "status": "available" if corpus.frozen else "unfrozen",
                    "frozen": corpus.frozen,
                    "purpose": corpus.purpose,
                    "sample_size": len(corpus.episodes),
                }
            )
            if not corpus.frozen:
                info["reason"] = "golden corpus version is not frozen"
            return corpus.as_dict(), info
        info["reason"] = last_error or "golden corpus version is unavailable"
        return None, info

    def evaluate_gate(
        self, project_id: str, payload: object, actor: Any
    ) -> dict[str, Any]:
        body = parse_model_payload(GateBody, payload)
        target = self.gate_target(project_id)
        decision = validate_confirmation(
            body,
            allowed_actions=(
                "evaluate_regression_gate",
                "evaluate_gate",
                "model_gate",
            ),
            allowed_targets=(target,),
            canonical_action="evaluate_regression_gate",
            require_reason=True,
        )
        runs, _runs_status, _runs_reason = self._load_runs(project_id)

        def resolve_metrics(
            explicit: Any,
            run_identifier: Any,
            explicit_version: Any,
            label: str,
        ) -> tuple[dict[str, float] | None, str | None, str | None]:
            if explicit is not None:
                if not isinstance(explicit, Mapping):
                    raise GovernanceValidationError(
                        f"{label}_metrics must be an object", field=f"{label}_metrics"
                    )
                metrics = {
                    str(key): float(value)
                    for key, value in explicit.items()
                    if isinstance(value, (int, float)) and not isinstance(value, bool)
                }
                if len(metrics) != len(explicit):
                    raise GovernanceValidationError(
                        f"{label}_metrics values must be numeric",
                        field=f"{label}_metrics",
                    )
                version = _text(
                    explicit_version
                    or (
                        run_identifier
                        if isinstance(run_identifier, str)
                        else None
                    ),
                    f"{label}_version",
                    optional=True,
                )
                return metrics, version, run_identifier if isinstance(run_identifier, str) else None
            if run_identifier is not None:
                identifier = _text(run_identifier, f"{label}_run_id")
                assert identifier is not None
                run = self._find_run(runs, identifier)
                if run is None:
                    raise GovernanceNotFoundError(
                        f"{label} result version {identifier!r} is not recorded",
                        missing=(identifier,),
                    )
                metrics_raw = run.get("metrics")
                version = _text(
                    explicit_version or run["run_id"], f"{label}_version"
                )
                return (
                    dict(metrics_raw) if isinstance(metrics_raw, Mapping) else None,
                    version,
                    run["run_id"],
                )
            version = _text(explicit_version, f"{label}_version", optional=True)
            return None, version, None

        baseline_metrics, baseline_version, baseline_run_id = resolve_metrics(
            body.baseline_metrics, body.baseline_run_id, body.baseline_version, "baseline"
        )
        candidate_metrics, candidate_version, candidate_run_id = resolve_metrics(
            body.candidate_metrics, body.candidate_run_id, body.candidate_version, "candidate"
        )
        corpus_id = _text(body.corpus_id, "corpus_id", optional=True)
        corpus_version = _text(body.version, "version", optional=True)
        corpus_document, corpus_info = self._golden_corpus_for_gate(
            project_id, corpus_id, corpus_version
        )
        config_state: dict[str, Any] | None = None
        config_unavailable_reason: str | None = None
        try:
            config_state = self._gate_config_store(project_id).state(project_id)
            if config_state is None:
                config_state = self._fallback_gate_store(project_id).state(project_id)
        except GateConfigurationError as error:
            config_unavailable_reason = str(error)
        thresholds: Mapping[str, float] | None = None
        config_version: str | None = None
        if config_state is not None:
            thresholds = config_state["current"]["thresholds"]
            config_version = config_state["current"]["version"]
        elif body.thresholds is not None:
            thresholds = self._parse_thresholds(body.thresholds)
        at = utc_now()
        result = evaluate_regression_gate(
            corpus=corpus_document,
            baseline=baseline_metrics,
            candidate=candidate_metrics,
            thresholds=thresholds,
            baseline_version=baseline_version,
            candidate_version=candidate_version,
        )
        result_payload = result.as_dict()
        gate_record = {
            "gate_id": f"gate-{uuid4().hex[:12]}",
            "status": result.status,
            "baseline_version": baseline_version,
            "candidate_version": candidate_version,
            "baseline_run_id": baseline_run_id,
            "candidate_run_id": candidate_run_id,
            "corpus_ref": result.corpus_ref,
            "corpus_id": corpus_info.get("corpus_id"),
            "corpus_version": corpus_info.get("version"),
            "corpus_status": corpus_info.get("status"),
            "corpus_reason": corpus_info.get("reason"),
            "degraded_metrics": list(result.degraded_metrics),
            "reason": result.reason,
            "metrics": result_payload["metrics"],
            "config_version": config_version,
            "thresholds": dict(thresholds) if thresholds is not None else None,
            "evaluated_at": at,
            "actor": self._actor_label(actor),
            "confirmation_action": decision.action,
            "reason_text": decision.reason,
        }
        if config_unavailable_reason is not None:
            gate_record["config_reason"] = config_unavailable_reason
        store = self._gates_store(project_id)
        saved_gates: list[dict[str, Any]] = []
        saved_audits: list[dict[str, Any]] = []

        def update(current: dict[str, Any] | None) -> tuple[dict[str, Any], None]:
            existing_gates = list((current or {}).get("gates", []))
            existing_audits = list((current or {}).get("audits", []))
            if not isinstance(existing_gates, list) or not isinstance(existing_audits, list):
                raise GovernanceUnavailableError("gate records are corrupt")
            saved_gates.extend(dict(entry) for entry in existing_gates if isinstance(entry, Mapping))
            saved_audits.extend(dict(entry) for entry in existing_audits if isinstance(entry, Mapping))
            saved_gates.append(gate_record)
            audit = build_audit_event(
                action="evaluate_regression_gate",
                confirmation_action=decision.action,
                target=target,
                actor=actor,
                at=at,
                reason=decision.reason,
                before=None,
                after={
                    "gate_id": gate_record["gate_id"],
                    "status": result.status,
                    "config_version": config_version,
                    "corpus_ref": result.corpus_ref,
                },
                details={"gate_id": gate_record["gate_id"]},
            ).as_dict()
            saved_audits.append(audit)
            return {"gates": saved_gates, "audits": saved_audits}, None

        store.mutate(update)
        audit = saved_audits[-1] if saved_audits else None
        return {
            **result_payload,
            "status": result.status,
            "gate_status": result.status,
            "gate_id": gate_record["gate_id"],
            "evaluated_at": at,
            "config_version": config_version,
            "thresholds": dict(thresholds) if thresholds is not None else None,
            "golden_corpus": corpus_info,
            "baseline_run_id": baseline_run_id,
            "candidate_run_id": candidate_run_id,
            "audit": audit,
            "audits": saved_audits,
            "confirmation_target": target,
        }


__all__ = ["ModelGovernanceService"]
