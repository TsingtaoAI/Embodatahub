"""Signal fidelity as an independent dimension with reproducible training runs.

Estimated or distilled signals never participate in consistency or kinematic pass
judgements. Fidelity evidence is either recorded with an explicit basis or reported
as ``unavailable`` / ``unverified`` with the missing evidence named. No claim of
production accuracy is made from fixture runs.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

NOT_APPLICABLE = "not_applicable"
FIDELITY_STATUSES = ("recorded", "unavailable", "unverified")
DERIVATIONS = ("recorded", "estimated", "distilled", "absent")
RELEASE_STATUSES = ("passed", "blocked", "unavailable")


class FidelityError(ValueError):
    """Base error for fidelity governance violations."""


class InvalidFidelityEvidenceError(FidelityError):
    """Fidelity evidence is missing, malformed or inconsistent."""


class TrainingPlanError(FidelityError):
    """A training plan cannot be built reproducibly."""


class FidelityConfigurationError(FidelityError):
    """Fidelity thresholds are missing, invalid or cannot be rolled back."""


def _nonempty_text(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise FidelityError(f"{label} must be a non-empty string")
    return value.strip()


def _canonical_json(payload: Mapping[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _digest(payload: Mapping[str, Any]) -> str:
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class SignalDerivation:
    signal: str
    derivation: str
    source_ref: str | None = None

    def __post_init__(self) -> None:
        _nonempty_text(self.signal, "signal")
        if self.derivation not in DERIVATIONS:
            raise InvalidFidelityEvidenceError(
                f"derivation must be one of {DERIVATIONS}"
            )

    def as_dict(self) -> dict[str, Any]:
        return {
            "signal": self.signal,
            "derivation": self.derivation,
            "source_ref": self.source_ref,
        }


@dataclass(frozen=True)
class FidelityDimension:
    status: str
    basis: str
    unavailable_reasons: tuple[str, ...]
    evidence_digest: str | None = None
    value: float | None = None

    def __post_init__(self) -> None:
        if self.status not in FIDELITY_STATUSES:
            raise InvalidFidelityEvidenceError(f"unknown fidelity status {self.status!r}")
        if self.status == "unavailable" and not self.unavailable_reasons:
            raise InvalidFidelityEvidenceError(
                "an unavailable fidelity dimension must name missing evidence"
            )

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "basis": self.basis,
            "unavailable_reasons": list(self.unavailable_reasons),
            "evidence_digest": self.evidence_digest,
            "value": self.value,
        }


def build_fidelity_dimension(
    signals: Sequence[SignalDerivation],
    *,
    holdout_error: float | None,
    ood_summary: Mapping[str, Any] | None,
) -> FidelityDimension:
    """Recorded signals expose a real basis; derived signals need holdout and OOD."""
    entries = tuple(signals)
    if not entries:
        return FidelityDimension(
            status="unavailable",
            basis="absent",
            unavailable_reasons=("no action signals were declared",),
        )
    missing: list[str] = []
    if any(entry.derivation != "recorded" for entry in entries):
        if holdout_error is None:
            missing.append("holdout error for derived signals")
        if not isinstance(ood_summary, Mapping) or not ood_summary:
            missing.append("OOD evidence for derived signals")
    if missing:
        return FidelityDimension(
            status="unavailable",
            basis="derived_without_complete_evidence",
            unavailable_reasons=tuple(missing),
        )
    payload = {
        "signals": [entry.as_dict() for entry in entries],
        "holdout_error": holdout_error,
        "ood_summary": dict(ood_summary) if ood_summary else None,
    }
    if all(entry.derivation == "recorded" for entry in entries):
        return FidelityDimension(
            status="recorded",
            basis="recorded_signals",
            unavailable_reasons=(),
            evidence_digest=_digest(payload),
        )
    return FidelityDimension(
        status="recorded",
        basis="holdout_and_ood_evidence",
        unavailable_reasons=(),
        evidence_digest=_digest(payload),
        value=float(holdout_error) if holdout_error is not None else None,
    )


@dataclass(frozen=True)
class ScoredFactor:
    name: str
    value: float
    source_signal: str
    reference_only: bool = False
    reason: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "value": self.value,
            "source_signal": self.source_signal,
            "reference_only": self.reference_only,
            "reason": self.reason,
        }


def downgrade_reference_scores(
    factors: Sequence[ScoredFactor],
    signals: Sequence[SignalDerivation],
) -> tuple[ScoredFactor, ...]:
    """Downgrade scores sourced from estimated/distilled signals to reference-only."""
    derivations = {entry.signal: entry.derivation for entry in signals}
    result: list[ScoredFactor] = []
    for factor in factors:
        derivation = derivations.get(factor.source_signal, "absent")
        if derivation in {"estimated", "distilled", "absent"}:
            result.append(
                ScoredFactor(
                    name=factor.name,
                    value=factor.value,
                    source_signal=factor.source_signal,
                    reference_only=True,
                    reason=f"action signal {factor.source_signal} is {derivation}",
                )
            )
        else:
            result.append(factor)
    return tuple(result)


def pass_uses_only_recorded_factors(factors: Sequence[ScoredFactor]) -> bool:
    """Reference-only scores must not participate in a passing decision."""
    return all(not factor.reference_only for factor in factors)


@dataclass(frozen=True)
class TrainingSpec:
    corpus_id: str
    corpus_version: str
    config: Mapping[str, Any]
    seed: int
    split_version: str
    teacher_refs: tuple[str, ...]
    calibration_ref: str
    dependency_versions: Mapping[str, str]

    def as_dict(self) -> dict[str, Any]:
        return {
            "corpus_id": self.corpus_id,
            "corpus_version": self.corpus_version,
            "config": dict(self.config),
            "seed": self.seed,
            "split_version": self.split_version,
            "teacher_refs": list(self.teacher_refs),
            "calibration_ref": self.calibration_ref,
            "dependency_versions": dict(self.dependency_versions),
        }


@dataclass(frozen=True)
class TrainingRun:
    run_id: str
    spec_digest: str
    corpus_digest: str
    input_episode_ids: tuple[str, ...]
    holdout_episode_ids: tuple[str, ...]
    artifacts: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "spec_digest": self.spec_digest,
            "corpus_digest": self.corpus_digest,
            "input_episode_ids": list(self.input_episode_ids),
            "holdout_episode_ids": list(self.holdout_episode_ids),
            "artifacts": list(self.artifacts),
        }


def plan_training_run(
    corpus: Mapping[str, Any],
    spec: TrainingSpec,
    *,
    run_id: str,
    artifacts: Sequence[str] = (),
) -> TrainingRun:
    """Build a reproducible plan; holdout episodes never enter training input."""
    if isinstance(corpus.get("frozen"), bool) and not corpus["frozen"]:
        raise TrainingPlanError("training requires a frozen paired corpus")
    if corpus.get("status") not in {None, "frozen"}:
        raise TrainingPlanError("training requires a frozen paired corpus")
    if corpus.get("purpose") not in {None, "paired_training"}:
        raise TrainingPlanError("training requires a paired_training corpus")
    declared_split = corpus.get("split_version")
    if declared_split is not None and declared_split != spec.split_version:
        raise TrainingPlanError("training split version does not match the corpus")
    if isinstance(spec.seed, bool) or not isinstance(spec.seed, int) or spec.seed < 0:
        raise TrainingPlanError("seed must be a non-negative integer")
    if not spec.teacher_refs:
        raise TrainingPlanError("training requires teacher data references")
    _nonempty_text(spec.calibration_ref, "calibration_ref")
    split = corpus.get("split")
    if not isinstance(split, Mapping):
        raise TrainingPlanError("paired corpus has no recorded train/holdout split")
    train = tuple(str(item) for item in split.get("train", []))
    holdout = tuple(str(item) for item in split.get("holdout", []))
    if not train or not holdout or set(train) & set(holdout):
        raise TrainingPlanError("paired corpus split must be non-empty and disjoint")
    corpus_digest = str(corpus.get("content_digest") or "")
    if not corpus_digest:
        corpus_digest = _digest({"episodes": corpus.get("episodes", []), "split": dict(split)})
    return TrainingRun(
        run_id=_nonempty_text(run_id, "run_id"),
        spec_digest=_digest(spec.as_dict()),
        corpus_digest=corpus_digest,
        input_episode_ids=train,
        holdout_episode_ids=holdout,
        artifacts=tuple(str(item) for item in artifacts),
    )


@dataclass(frozen=True)
class FidelityRoundReport:
    status: str
    run_id: str
    model_version: str
    calibration_ref: str | None
    position_error: float | None
    contact_f1: float | None
    task_buckets: Mapping[str, float]
    ood_summary: Mapping[str, Any]
    unavailable_reasons: tuple[str, ...]

    def __post_init__(self) -> None:
        if self.status not in {"computed", "unavailable"}:
            raise InvalidFidelityEvidenceError(f"unknown report status {self.status!r}")
        if self.status == "unavailable" and not self.unavailable_reasons:
            raise InvalidFidelityEvidenceError(
                "an unavailable report must name missing evidence"
            )

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "run_id": self.run_id,
            "model_version": self.model_version,
            "calibration_ref": self.calibration_ref,
            "position_error": self.position_error,
            "contact_f1": self.contact_f1,
            "task_buckets": dict(self.task_buckets),
            "ood_summary": dict(self.ood_summary),
            "unavailable_reasons": list(self.unavailable_reasons),
        }


def build_fidelity_round_report(
    run: TrainingRun,
    spec: TrainingSpec,
    *,
    position_error: float | None,
    contact_f1: float | None,
    task_buckets: Mapping[str, float] | None,
    ood_summary: Mapping[str, Any] | None,
) -> FidelityRoundReport:
    """A missing calibration reference prevents any pass claim."""
    unavailable: list[str] = []
    if not spec.calibration_ref:
        unavailable.append("calibration reference")
    if position_error is None:
        unavailable.append("end-effector position error")
    if contact_f1 is None:
        unavailable.append("contact-event F1")
    if not isinstance(task_buckets, Mapping) or not task_buckets:
        unavailable.append("task-bucket results")
    if not isinstance(ood_summary, Mapping) or not ood_summary:
        unavailable.append("OOD summary")
    if unavailable:
        return FidelityRoundReport(
            status="unavailable",
            run_id=run.run_id,
            model_version=str(spec.config.get("model_version", NOT_APPLICABLE)),
            calibration_ref=spec.calibration_ref or None,
            position_error=position_error,
            contact_f1=contact_f1,
            task_buckets=dict(task_buckets) if isinstance(task_buckets, Mapping) else {},
            ood_summary=dict(ood_summary) if isinstance(ood_summary, Mapping) else {},
            unavailable_reasons=tuple(unavailable),
        )
    return FidelityRoundReport(
        status="computed",
        run_id=run.run_id,
        model_version=str(spec.config.get("model_version", NOT_APPLICABLE)),
        calibration_ref=spec.calibration_ref,
        position_error=float(position_error),
        contact_f1=float(contact_f1),
        task_buckets=dict(task_buckets),
        ood_summary=dict(ood_summary),
        unavailable_reasons=(),
    )


@dataclass(frozen=True)
class FidelityThresholds:
    version: str
    position_error_max: float
    contact_f1_min: float
    ood_limit: float

    def as_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "position_error_max": self.position_error_max,
            "contact_f1_min": self.contact_f1_min,
            "ood_limit": self.ood_limit,
        }


def _finite_number(value: object, label: str) -> float:
    import math

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise FidelityConfigurationError(f"{label} must be numeric")
    number = float(value)
    if not math.isfinite(number):
        raise FidelityConfigurationError(f"{label} must be finite")
    return number


class FidelityThresholdStore:
    """Versioned fidelity thresholds with reversible history."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()

    def _path(self, config_id: str) -> Path:
        name = _nonempty_text(config_id, "config_id")
        if not all(char.isalnum() or char in "._-" for char in name):
            raise FidelityConfigurationError("config_id contains unsupported characters")
        return self.root / "fidelity-thresholds" / f"{name}.json"

    @staticmethod
    def _parse(raw: Mapping[str, Any]) -> FidelityThresholds:
        version = _nonempty_text(raw.get("version"), "version")
        return FidelityThresholds(
            version=version,
            position_error_max=_finite_number(raw.get("position_error_max"), "position_error_max"),
            contact_f1_min=_finite_number(raw.get("contact_f1_min"), "contact_f1_min"),
            ood_limit=_finite_number(raw.get("ood_limit"), "ood_limit"),
        )

    def create(
        self,
        config_id: str,
        *,
        thresholds: FidelityThresholds,
        actor: str,
        at: str,
        reason: str,
    ) -> FidelityThresholds:
        path = self._path(config_id)
        if path.exists():
            raise FidelityConfigurationError(f"fidelity thresholds {config_id} already exist")
        payload = {
            "current": thresholds.as_dict(),
            "history": [thresholds.as_dict()],
            "audits": [
                {
                    "version": thresholds.version,
                    "action": "create",
                    "actor": _nonempty_text(actor, "actor"),
                    "at": _nonempty_text(at, "at"),
                    "reason": _nonempty_text(reason, "reason"),
                }
            ],
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_canonical_json(payload) + "\n", encoding="utf-8")
        return thresholds

    def current(self, config_id: str) -> FidelityThresholds:
        return self._parse(self._read(config_id)["current"])

    def rollback(
        self,
        config_id: str,
        *,
        version: str,
        actor: str,
        at: str,
        reason: str,
    ) -> FidelityThresholds:
        payload = self._read(config_id)
        history = payload.get("history")
        audits = payload.get("audits")
        if not isinstance(history, list) or not isinstance(audits, list):
            raise FidelityConfigurationError("threshold history is corrupt")
        target = next(
            (
                entry
                for entry in history
                if isinstance(entry, Mapping) and entry.get("version") == version
            ),
            None,
        )
        if target is None:
            raise FidelityConfigurationError(
                f"threshold version {version} is not retained"
            )
        thresholds = self._parse(target)
        updated = {
            "current": thresholds.as_dict(),
            "history": list(history),
            "audits": [
                *audits,
                {
                    "version": thresholds.version,
                    "action": "rollback",
                    "actor": _nonempty_text(actor, "actor"),
                    "at": _nonempty_text(at, "at"),
                    "reason": _nonempty_text(reason, "reason"),
                },
            ],
        }
        self._path(config_id).write_text(
            _canonical_json(updated) + "\n", encoding="utf-8"
        )
        return thresholds

    def _read(self, config_id: str) -> dict[str, Any]:
        try:
            raw = json.loads(self._path(config_id).read_text(encoding="utf-8"))
        except OSError as error:
            raise FidelityConfigurationError(
                f"fidelity thresholds {config_id} could not be read: {error}"
            ) from error
        except json.JSONDecodeError as error:
            raise FidelityConfigurationError(
                f"fidelity thresholds {config_id} are not valid JSON: {error}"
            ) from error
        if not isinstance(raw, Mapping):
            raise FidelityConfigurationError("threshold file must contain an object")
        return dict(raw)


@dataclass(frozen=True)
class FidelityReleaseResult:
    status: str
    config_version: str | None
    failed_checks: tuple[str, ...]
    reason: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "config_version": self.config_version,
            "failed_checks": list(self.failed_checks),
            "reason": self.reason,
        }


def evaluate_fidelity_release(
    report: FidelityRoundReport,
    thresholds: FidelityThresholds | None,
) -> FidelityReleaseResult:
    """Missing configuration or evidence blocks release rather than defaulting."""
    if thresholds is None:
        return FidelityReleaseResult(
            status="unavailable",
            config_version=None,
            failed_checks=(),
            reason="fidelity threshold configuration is missing",
        )
    if report.status != "computed":
        return FidelityReleaseResult(
            status="unavailable",
            config_version=thresholds.version,
            failed_checks=tuple(report.unavailable_reasons),
            reason="fidelity report is unavailable; no release claim can be made",
        )
    failed: list[str] = []
    if report.position_error is None or report.position_error > thresholds.position_error_max:
        failed.append("position_error")
    if report.contact_f1 is None or report.contact_f1 < thresholds.contact_f1_min:
        failed.append("contact_f1")
    ood_rate = report.ood_summary.get("rate")
    if (
        isinstance(ood_rate, bool)
        or not isinstance(ood_rate, (int, float))
        or float(ood_rate) > thresholds.ood_limit
    ):
        failed.append("ood_limit")
    if failed:
        return FidelityReleaseResult(
            status="blocked",
            config_version=thresholds.version,
            failed_checks=tuple(failed),
            reason="annotator version did not meet fidelity thresholds",
        )
    return FidelityReleaseResult(
        status="passed",
        config_version=thresholds.version,
        failed_checks=(),
        reason="annotator version met configured fidelity and OOD thresholds",
    )
