# Workbench governance panels

The quality workbench renders six additional read-only panels from
`apps/web-vue/src/components/quality/GovernancePanels.vue`, backed by
`apps/web-vue/src/composables/useGovernancePanels.ts`:

| Panel | States shown |
| --- | --- |
| Golden & fidelity | golden corpus id/version, frozen flag, metric status, fidelity, field dictionary, report |
| Model lifecycle | producer kind, model/version (`not_applicable` for deterministic), gate, same-batch comparison, version diff, recorded-version rerun |
| Batch & GPU | batch state, accepted estimate, GPU admission, block reason |
| Review & sampling | arbitration state, manual queue state, monthly sampling report |
| Delivery | audit dashboard, data card, eight-dimension self-check, graded authorization, grading basis, package completeness |
| Multimodal evidence | v2 truth adapter, alignment thresholds, alignment state, contact/slip decision |

An antdv-next `Segmented` control selects the visible panel. Each panel uses `Card`,
`Table`, `Tag`, `Alert`, `Empty` and `Popconfirm` components. Only the selected section's
table is rendered. There are no hand-written tables or form controls.

## Explicit unavailable and blocked display

A field with no recorded value is shown as `unavailable` or `not_recorded`; a gate that
failed or a package with missing members is shown as `blocked`. The panel never replaces a
missing value with zero, a fabricated score or a default. When any row is `unavailable`,
`blocked` or `indeterminate`, the panel shows a warning that no default is substituted.
`indeterminate` is used for decisions that cannot be made (for example, an unaligned
tactile stream), and `pending` for a review that is not yet final.

Model panels are display-only: they show recorded versions, comparison, diff and gate
results without offering an edit action. A blocked gate is shown as `blocked`, not as a
successful release.

## Confirmation and audit behavior

Mutating actions are not performed directly from a panel. `request-action` opens an
explicit confirmation step; the pending request records the action, target and summary, and
an over-budget resume also records the accepted estimate. Only `@confirm` appends an audit
entry with actor, time and accepted estimate; `@cancel-confirm` discards the request without
changing state. A failed action is shown separately and does not alter prior audit entries.
All six actions (`resume`, `cancel`, `publish`, `rollback`, `authorization_change`,
`package_assembly`) use this flow. A second action request is rejected while one is pending.

## State clearing on project or episode switch

`useGovernancePanels` watches the project id and selected episode index. Changing either
resets the snapshot, active section, pending confirmation, audits and failure message. No
golden, batch, review, delivery or multimodal selection leaks across a project or episode
switch.

## Verification

- `tests/governance-panels.test.ts` covers unavailable display, deterministic
  `not_applicable` versions, multimodal `indeterminate` reasons, the confirmation/audit
  flow, failure preservation and project/episode state clearing.
- `vue-tsc --noEmit` type-checks the panel, composable and workbench integration.
- The full web-vue Vitest suite must remain green after the QualityPage integration.

Real golden metrics, v2 truth data and production MotionCore results are external inputs.
Without them the panels remain `unavailable` / `unverified` and emit no production claim.
