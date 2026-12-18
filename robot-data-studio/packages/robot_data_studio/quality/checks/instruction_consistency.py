"""Deterministic instruction language, task-type and conflict checks.

Language and task type come from dataset or project metadata. They are never
inferred from instruction text, and instruction text is matched to configured
forms by exact normalized text rather than by a model.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from robot_data_studio.quality.declaration_snapshot import (
    DeclarationSnapshotError,
    DeclarationSnapshotStore,
)
from robot_data_studio.quality.field_rules import (
    FieldRuleProfile,
    InstructionRule,
    InstructionRuleProfile,
)

from .models import (
    CheckCoverage,
    CheckIdentity,
    CheckScope,
    CheckStatus,
    InstructionConsistencyCheckResult,
    InstructionConsistencyFinding,
    InstructionDeclaration,
    InstructionEpisode,
    aggregate_status,
    profile_snapshot_payload,
)

INSTRUCTION_CONSISTENCY_CHECK_ID = "instruction_consistency"

_INSTRUCTION_LIMITATION = (
    "Instruction checks use declared language and task type and exact normalized form "
    "matching; no language detection or semantic inference is performed."
)

_FindingCode = Literal[
    "instruction_language_mismatch",
    "instruction_task_mismatch",
    "instruction_conflict",
]


@dataclass(frozen=True)
class _Draft:
    code: _FindingCode
    episode_id: str
    expected: dict[str, object]
    observed: dict[str, object]
    references: tuple[str, ...]
    texts: tuple[str, ...]
    summary: str


def _normalize_text(value: str) -> str:
    return " ".join(value.split()).casefold()


def _language_key(value: str) -> str:
    return value.strip().replace("_", "-").casefold()


def _languages_match(declared: str, expected: str) -> bool:
    left = _language_key(declared)
    right = _language_key(expected)
    if left == right or ("-" not in left and right.startswith(f"{left}-")):
        return True
    return "-" not in right and left.startswith(f"{right}-")


def _task_key(value: str) -> str:
    return value.strip().casefold()


class _RuleIndex:
    """Resolve instruction text to its unique configured rule."""

    def __init__(self, instructions: InstructionRuleProfile) -> None:
        self._by_form: dict[str, InstructionRule] = {}
        for rule in instructions.rules:
            for form in rule.forms:
                self._by_form[_normalize_text(form)] = rule
        self._pairs = {tuple(sorted(pair)) for pair in instructions.incompatible_pairs}

    def rule_for(self, text: str) -> InstructionRule | None:
        return self._by_form.get(_normalize_text(text))

    def incompatible(self, first: str, second: str) -> bool:
        return tuple(sorted((first, second))) in self._pairs


def _declaration_language(
    declaration: InstructionDeclaration, episode: InstructionEpisode
) -> str | None:
    return declaration.language or episode.language


def _declaration_task_type(
    declaration: InstructionDeclaration, episode: InstructionEpisode
) -> str | None:
    return declaration.task_type or episode.task_type


def _episode_drafts(
    episode: InstructionEpisode, index: _RuleIndex
) -> tuple[list[_Draft], list[str], bool]:
    if not episode.instructions:
        return [], [f"episode {episode.episode_id} has no instruction declaration"], False

    drafts: list[_Draft] = []
    notes: list[str] = []
    fully_evaluated = True
    applicable: list[tuple[InstructionDeclaration, InstructionRule]] = []

    for declaration in episode.instructions:
        rule = index.rule_for(declaration.text)
        if rule is None:
            fully_evaluated = False
            notes.append(
                f"instruction {declaration.reference} matches no configured instruction "
                "rule, so it is not judged"
            )
            continue
        applicable.append((declaration, rule))

        language = _declaration_language(declaration, episode)
        if language is None:
            fully_evaluated = False
            notes.append(
                f"instruction {declaration.reference} has no declared language, "
                "so a language mismatch is not established"
            )
        elif not _languages_match(language, rule.language):
            drafts.append(
                _Draft(
                    code="instruction_language_mismatch",
                    episode_id=episode.episode_id,
                    expected={"rule": rule.id, "language": rule.language},
                    observed={
                        "rule": rule.id,
                        "language": language,
                        "text": declaration.text,
                    },
                    references=(declaration.reference,),
                    texts=(declaration.text,),
                    summary=(
                        f"Instruction {declaration.reference} matches rule {rule.id} but "
                        f"declares language {language!r}, expected {rule.language!r}"
                    ),
                )
            )

        task_type = _declaration_task_type(declaration, episode)
        if task_type is None:
            fully_evaluated = False
            notes.append(
                f"instruction {declaration.reference} has no declared task type, "
                "so a task-type mismatch is not established"
            )
        elif _task_key(task_type) != _task_key(rule.task_type):
            drafts.append(
                _Draft(
                    code="instruction_task_mismatch",
                    episode_id=episode.episode_id,
                    expected={"rule": rule.id, "task_type": rule.task_type},
                    observed={
                        "rule": rule.id,
                        "task_type": task_type,
                        "text": declaration.text,
                    },
                    references=(declaration.reference,),
                    texts=(declaration.text,),
                    summary=(
                        f"Instruction {declaration.reference} matches rule {rule.id} but "
                        f"declares task type {task_type!r}, expected {rule.task_type!r}"
                    ),
                )
            )

    seen_pairs: set[tuple[str, str]] = set()
    for position, (first_declaration, first_rule) in enumerate(applicable):
        for second_declaration, second_rule in applicable[position + 1 :]:
            if first_rule.id == second_rule.id:
                continue
            pair = tuple(sorted((first_rule.id, second_rule.id)))
            if pair in seen_pairs or not index.incompatible(*pair):
                continue
            seen_pairs.add(pair)
            drafts.append(
                _Draft(
                    code="instruction_conflict",
                    episode_id=episode.episode_id,
                    expected={"incompatible_pair": list(pair)},
                    observed={
                        "rules": [first_rule.id, second_rule.id],
                        "references": [
                            first_declaration.reference,
                            second_declaration.reference,
                        ],
                        "texts": [first_declaration.text, second_declaration.text],
                    },
                    references=(
                        first_declaration.reference,
                        second_declaration.reference,
                    ),
                    texts=(first_declaration.text, second_declaration.text),
                    summary=(
                        f"Episode {episode.episode_id} declares instructions for "
                        f"incompatible rules {first_rule.id!r} and {second_rule.id!r}"
                    ),
                )
            )

    return drafts, notes, fully_evaluated


def _materialize(
    draft: _Draft, store: DeclarationSnapshotStore, identity: CheckIdentity
) -> InstructionConsistencyFinding:
    payload: dict[str, object] = {
        "check": INSTRUCTION_CONSISTENCY_CHECK_ID,
        "profile": profile_snapshot_payload(identity),
        "episode_id": draft.episode_id,
        "code": draft.code,
        "expected": draft.expected,
        "observed": draft.observed,
        "references": list(draft.references),
        "texts": list(draft.texts),
        "summary": draft.summary,
    }
    artifact_ref = store.write(payload)
    store.resolve(artifact_ref)
    return InstructionConsistencyFinding(
        code=draft.code,
        episode_id=draft.episode_id,
        artifact_ref=artifact_ref,
        expected=draft.expected,
        observed=draft.observed,
        references=draft.references,
        summary=draft.summary,
        limitation=_INSTRUCTION_LIMITATION,
    )


def evaluate_instruction_consistency_check(
    profile: FieldRuleProfile,
    episodes: Iterable[InstructionEpisode],
    *,
    snapshot_store: DeclarationSnapshotStore | None,
    scope: CheckScope = "dataset",
) -> InstructionConsistencyCheckResult:
    """Evaluate declared instruction language, task type and conflicts."""
    identity = CheckIdentity(
        profile_id=profile.profile_id,
        version=profile.version,
        digest=profile.content_digest(),
        dictionary_id=profile.dictionary_id,
        dictionary_version=profile.dictionary_version,
        dictionary_digest=profile.dictionary_digest,
    )
    if profile.instructions is None:
        return InstructionConsistencyCheckResult(
            check_id=INSTRUCTION_CONSISTENCY_CHECK_ID,
            status="unconfigured",
            identity=identity,
            scope=scope,
            reason="the instruction rule section is absent from the field-rule profile",
            coverage=CheckCoverage(evaluated=0, total=0),
            limitations=("Instruction checks are unconfigured; no instruction rule exists.",),
        )

    index = _RuleIndex(profile.instructions)
    drafts: list[_Draft] = []
    statuses: list[CheckStatus] = []
    limitations: list[str] = []
    evaluated = 0
    total = 0
    for episode in episodes:
        total += 1
        episode_drafts, notes, complete = _episode_drafts(episode, index)
        drafts.extend(episode_drafts)
        limitations.extend(notes)
        if episode_drafts:
            status: CheckStatus = "finding"
        elif not episode.instructions:
            status = "unavailable"
        elif notes:
            status = "indeterminate"
        else:
            status = "passed"
        statuses.append(status)
        if complete:
            evaluated += 1

    if snapshot_store is None:
        return InstructionConsistencyCheckResult(
            check_id=INSTRUCTION_CONSISTENCY_CHECK_ID,
            status="unavailable",
            identity=identity,
            scope=scope,
            reason=(
                "declaration snapshots are required to publish instruction findings, "
                "but no snapshot store was supplied"
            ),
            coverage=CheckCoverage(evaluated=evaluated, total=total),
            limitations=tuple(limitations),
        )

    try:
        findings = tuple(_materialize(draft, snapshot_store, identity) for draft in drafts)
    except DeclarationSnapshotError as error:
        return InstructionConsistencyCheckResult(
            check_id=INSTRUCTION_CONSISTENCY_CHECK_ID,
            status="unavailable",
            identity=identity,
            scope=scope,
            reason=f"declaration snapshots could not be published: {error}",
            coverage=CheckCoverage(evaluated=evaluated, total=total),
            limitations=tuple(limitations),
        )

    status = aggregate_status(statuses) if statuses else "unavailable"
    return InstructionConsistencyCheckResult(
        check_id=INSTRUCTION_CONSISTENCY_CHECK_ID,
        status=status,
        identity=identity,
        scope=scope,
        reason=_instruction_reason(status, findings, total),
        coverage=CheckCoverage(evaluated=evaluated, total=total),
        limitations=tuple(limitations),
        findings=findings,
    )


def _instruction_reason(
    status: CheckStatus,
    findings: tuple[InstructionConsistencyFinding, ...],
    total: int,
) -> str:
    if status == "finding":
        counts: dict[str, int] = {}
        for finding in findings:
            counts[finding.code] = counts.get(finding.code, 0) + 1
        parts = ", ".join(f"{count} {code}" for code, count in sorted(counts.items()))
        return f"instruction consistency check found {parts}"
    if status == "passed":
        return (
            "instruction consistency check passed: every declared instruction matched a rule "
            "and agreed with its declared language, task type and incompatible rules"
        )
    if status == "unconfigured":
        return "instruction consistency check is unconfigured"
    if status == "indeterminate":
        return (
            "instruction consistency check is indeterminate: declared metadata or a matching "
            "rule is missing"
        )
    if total == 0:
        return "instruction consistency check is unavailable: no episode was supplied"
    return f"instruction consistency check is unavailable: {total} episode(s) lack usable input"
