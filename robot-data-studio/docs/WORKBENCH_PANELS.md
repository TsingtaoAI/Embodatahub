# Workbench governance panels

The quality workbench renders six governance sections from
`apps/web-vue/src/components/quality/GovernancePanels.vue`, backed by
`apps/web-vue/src/composables/useGovernancePanels.ts` and the typed clients in
`apps/web-vue/src/api/governance/`. Each section loads independently from its
API source, so a failure or explicit `unavailable` response in one section does
not hide recorded data in another.

| Panel | API source | States shown |
| --- | --- | --- |
| Golden & fidelity | `GET /api/projects/{project_id}/golden` | golden corpus id/version, frozen flag, metric status, fidelity, field dictionary, report |
| Model lifecycle | `GET .../model-governance/runs`, `GET .../model-governance/gate-config`, `GET .../models`, `GET .../model-governance/diff` | producer kind, model/version (`not_applicable` for deterministic), gate, same-batch comparison, version diff, recorded-version rerun, gate configuration versions/history |
| Batch & GPU | `GET .../batch-jobs`, `GET .../batch-jobs/{job_id}` | batch state, accepted estimate, GPU admission, block reason, resume/continue/cancel |
| Review & sampling | `GET .../episodes/{episode_index}/arbitration`, `GET .../review-queue`, `GET .../review-sampling/config`, `GET .../review-sampling/report?month=YYYY-MM` | arbitration state, manual queue state, sampling config version/history, monthly sampling report |
| Delivery | `GET .../delivery/audit-dashboard`, `GET .../delivery/data-card`, `GET .../delivery/self-check`, `GET .../delivery/authorization`, `GET .../delivery/grading-basis`, `GET .../delivery/package` | audit dashboard, data card, eight-dimension self-check, graded authorization, grading basis, package completeness and missing members |
| Multimodal evidence | `GET .../episodes/{episode_index}/multimodal-evidence` | v2 truth adapter, alignment thresholds, alignment state, contact/slip decision |

An antdv-next `Segmented` control selects the visible panel. Each panel uses
`Card`, `Table`, `Tag`, `Alert`, `Empty` and `Modal` components. Only the
selected section's table is rendered, and there are no hand-written tables or
form controls. Sections that need an episode (review and multimodal evidence)
show an explicit `unavailable` reason when no episode is selected.

## Explicit unavailable and blocked display

A field with no recorded value is shown as `unavailable` or `not_recorded`; a gate that
failed or a package with missing members is shown as `blocked`. The panel never replaces a
missing value with zero, a fabricated score or a default. When any row is `unavailable`,
`blocked` or `indeterminate`, the panel shows a warning that no default is substituted.
`indeterminate` is used for decisions that cannot be made (for example, an unaligned
tactile stream), and `pending` for a review that is not yet final.

Model panels show recorded versions, comparison, diff and gate results without synthesizing
missing data. Gate configuration viewing, editing and rollback are explicit confirmed write
operations; a blocked gate is shown as `blocked`, not as a successful release. Diff results
are read-only and unavailable versions show an error without a write request.

## Confirmation, write actions and server audit

Reads use GET requests. Mutating actions are not submitted directly from a panel:
selecting an action opens an explicit antdv-next `Modal` that shows the action, target,
summary, impact, reason and any accepted estimate. Confirming submits the action together
with the server confirmation contract; the server validates the confirmation target,
reason and current state, and records the authenticated actor and UTC timestamp. Cancelling
closes the dialog without issuing a request. While a confirmation is submitting, repeated
confirm clicks and cancel are disabled, and one pending confirmation blocks a second
action request.

Write actions covered by this flow use the canonical action identifiers
`open_arbitration`, `conclude_arbitration`, `create_review_queue_item`,
`transition_review_queue_item`, `create_sampling_version`,
`rollback_sampling_config`, `rerun_model_version`, `register_model_version`,
`deprecate_model_version`, `rollback_model_version`, `evaluate_regression_gate`,
`gate_config_update`, `gate_config_rollback`, `create_batch_job`, `resume_batch_job`,
`continue_batch_job`, `cancel_batch_job`, `change_delivery_authorization` and
`assemble_delivery_package`. A successful confirmation refreshes the affected sections and
reads the `Server audit` table from API responses; there is no local audit append or
placeholder injection. A failed confirmation keeps the panel state and open confirmation
dialog, shows the server error, and leaves prior server audit entries unchanged. Historical
recorded results and audit entries are not rewritten by later actions.

## Loading, errors and state clearing on project or episode switch

Each section has `idle`, `loading`, `ready` and `error` states. Failed loads show the error
with a retry action; an empty recorded section shows an empty state while keeping explicit
unavailability reasons visible. Requests carry an `AbortController` signal and a per-section
sequence number so stale responses are discarded when a request is reloaded or superseded.

`useGovernancePanels` watches the project id and selected episode index. Changing either
aborts in-flight requests and resets every section, the active section, pending
confirmation, failure message and the rendered server audit table. No golden, model,
batch, review, delivery or multimodal selection leaks across a project or episode switch.

## Verification

- `tests/governance-api.test.ts` covers typed endpoints, query parameters, confirmation
  payloads and structured error parsing.
- `tests/governance-panels.test.ts` covers per-section loading, explicit unavailable and
  empty states, retry, stale-response discarding, confirmation/cancel/duplicate-submit
  behavior, failure preservation, server audit refresh and project/episode state clearing.
- `vue-tsc --noEmit` type-checks the panel, composable and workbench integration.
- The full web-vue Vitest suite must remain green after workbench integrations.

Real golden metrics, v2 truth data and production MotionCore results are external inputs.
Without them the panels remain `unavailable` / `unverified` and emit no production claim.
