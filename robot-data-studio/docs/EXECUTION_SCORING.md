# Execution scoring and unified total

This document describes the `quality-rules-v3` scoring contract implemented by
`robot_data_studio.quality.scorer`, `quality.execution`, and
`quality.golden_set`.

## Three deterministic execution factors

`EpisodeQualityResult.execution_factors` contains `cleanliness`, `steadiness` and
`efficiency`. Each entry has `value` (a finite number in `[0, 1]`) or `null`,
and `limitation` (a reason that is always present when `value` is `null`).

- **cleanliness**: weighted average of available stage scores `visual_quality`,
  `extreme_value`, `metadata_completeness`, `kinematic_consistency` and
  `orientation_alignment`, using existing per-stage `quality_weights`.
- **steadiness**: weighted average of available stage scores `sudden_change`,
  `state_action_alignment` and `multimodal_alignment`, using existing
  per-stage `quality_weights`. The `multimodal_alignment` stage only
  contributes when its score comes from real evidence-backed checks with no
  unavailable/partial results; an unavailable or partial `review` stage keeps
  `score=null`, is excluded from this weighted average, and records its
  `skipped_reason` or `limitation_reason` in the factor `limitation` (for
  example `multimodal_alignment (tactile_evidence_unavailable)`). New
  evidence-backed stage statuses carry
  `semantics_version="multimodal_alignment.v2"`; legacy stored placeholder
  cross-modal scores remain readable and are not rewritten, but the scorer
  ignores unmarked or older-version `multimodal_alignment` scores and records
  `multimodal_alignment (legacy_unverified_score)` in the factor limitation.
- **efficiency**: average of available deterministic path efficiency (trajectory
  `observation.state` path) and runtime efficiency (episode duration against the
  dataset nominal/median duration). Zero or missing nominal duration is
  unavailable rather than treated as perfect.

Existing per-stage `per_attribute_scores` remain exposed as evidence. Missing or
unconfigured evidence is never replaced by an invented default: the factor is
`null` with an explicit limitation. When only some factors are available, the
deterministic score aggregates the available factors using their configured
weights. When none are available, `data_quality_score` is `null` and status is
`unscored`.

## Configurable factor weights

`CleaningConfig.execution_weights` must contain exactly `cleanliness`,
`steadiness` and `efficiency`. Each weight must be finite and within
`[0.25, 3.0]`; the default is `1.0` for all three. Invalid, incomplete or
non-finite weights are rejected at request validation before any filter or model
call runs. Stage-level `quality_weights` remain supported as inputs inside
factor aggregation.

## Unified total and VLM fusion

The result keeps three inspectable score fields:

- `data_quality_score`: deterministic three-factor execution score;
- `task_success_score`: VLM task-success score when a valid VLM evaluation is
  available, otherwise `null`;
- `score`: unified total.

Fusion policy:

- When a valid VLM score in `[0, 1]` is available:
  `score = 0.7 * data_quality_score + 0.3 * task_success_score`.
- When VLM scoring is disabled, unavailable, errors, or returns an invalid
  score: `score = data_quality_score`, with `task_success_score` staying `null`
  (or the recorded failed evaluation) and the limitation explicitly reported.
- A critical deterministic integrity finding keeps the episode `excluded` with
  score `0.0` regardless of VLM output.
- An unsuccessful VLM evaluation cannot yield `passed`, and VLM output cannot
  promote a deterministically non-passed episode to `passed`.
- When no deterministic score exists, status is `unscored` unless a critical
  gate applies.

## Versioning and legacy results

The scorer version is `quality-rules-v3`. Previously stored `quality-rules-v2`
results remain readable with their original score fields and
`execution_factors` as `null`, which the workbench displays as unrecorded or
unavailable rather than inventing values. A stored cleaning summary whose
`scorer_version` differs from the current scorer is returned with
`requires_rerun: true` and `previous_scorer_version`; it is not silently
rewritten or re-scored.

Main-site RDS writeback continues to use the existing
`score` (now the unified total), `perAttributeScores` (stage scores) and
`scorerVersion` fields; no main-site schema migration is added.

## Workbench presentation

`CleaningRules.vue` exposes `cleanliness`, `steadiness` and `efficiency` weight
sliders and `useCleaning` sends them as `execution_weights` alongside the
existing stage rules. `ReviewPanel.vue` shows each factor value or its
unavailable reason, the deterministic and VLM components, and the unified
total. `CleaningReport.vue` shows the `requires_rerun` state and factor
summary without changing review transitions.

## Golden-set rank-correlation evaluation

`evaluate_golden_set(golden_set, results, fixture_only=False)` in
`robot_data_studio.quality.golden_set` computes Spearman rank correlation
between unified `score` values and an explicit human-ranked golden set. The
documented target is `>= 0.7`.

- Without an annotated golden set, the result has `available: false`,
  `value: null`, `status: "unavailable"`, `verification: "unverified"`, and a
  reason naming the missing golden set. The target is recorded only as a target.
- With at least two comparable episodes with rank variation, the result reports
  the correlation and `status: "pass"` or `"fail"` against the `>= 0.7` target.
- Constructed fixtures must pass `fixture_only=True`; those results carry
  `scope: "fixture_validation"` and are labelled as contract/calculation
  validation only, never production accuracy.

Current acceptance output: `docs/EXECUTION_SCORING_ACCEPTANCE.md` (metric
unavailable/unverified because no golden set is present).
