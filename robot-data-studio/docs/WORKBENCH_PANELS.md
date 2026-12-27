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
| Model lifecycle | `GET .../model-governance/runs`, `GET .../model-governance/gate-config`, `GET .../models`, `GET .../model-governance/diff`, `POST .../model-governance/multi-model-runs` | producer kind, model/version (`not_applicable` for deterministic), gate, same-batch comparison, version diff, recorded-version rerun, shared-snapshot multi-model execution, gate configuration versions/history |
| Batch & GPU | `GET .../batch-jobs`, `GET .../batch-jobs/{job_id}` | batch state, accepted estimate, GPU admission, block reason, resume/continue/cancel |
| Review & sampling | `GET .../episodes/{episode_index}/arbitration`, `GET .../review-queue`, `GET .../review-sampling/config`, `GET .../review-sampling/report?month=YYYY-MM` | arbitration state, manual queue state, sampling config version/history, monthly sampling report |
| Delivery | `GET .../delivery/audit-dashboard`, `GET .../delivery/data-card`, `GET .../delivery/self-check`, `GET .../delivery/authorization`, `GET .../delivery/grading-basis`, `GET .../delivery/package` | audit dashboard, data card, eight-dimension self-check, graded authorization, grading basis, package completeness and missing members |
| Multimodal evidence | `GET .../episodes/{episode_index}/multimodal-evidence` | v2 truth adapter, alignment thresholds, alignment state, contact/slip decision |

The episode view also loads deterministic checks from
`GET .../episodes/{episode_index}/check-runs`. It shows each run's check status,
reason and limitations, plus v1 event confidence and evidence. Selecting an
event uses the existing evidence panel and stage navigation. Events without a
frame remain details-only and never select a fabricated frame. Historical
summary disagreements are shown with the recorded and expected status, counts
and reasons.

## Cross-service handoff checked against the current API contracts

The check-run client calls `GET /api/projects/{project_id}/episodes/{episode_index}/check-runs`; the response carries the stored run status, checks and events. The Quality page also reads `GET /api/projects/{project_id}/review-alerts` and shows each persisted open refusal's episode, attempted action, reason and timestamp. `GET /api/projects/{project_id}/review-refusals` remains the paginated refusal-record endpoint with optional `episode_index`, `limit` and `offset`. A failed main-site writeback from `review_sync` remains a separate warning from an unauthenticated review-write alert.

RDS archive verification is `GET /api/projects/{project_id}/archive/evidence/{episode_index}` and returns `bundle_status`, manifest, member references/hashes and per-member verification. `audit_report`, `label_package` and `provenance` are required bundle roles; `motioncore` is included when the verified bundle has that member. MotionCore production evidence is derived only from recorded production signal lineage; mock imports do not qualify. The delivery package check is a separate project-level gate over `dataset`, `data_card`, `quality_report`, `provenance_manifest` and `audit_evidence`; MotionCore is not one of those five required package members.

The structured-result writeback posts to the main site's `/rds/datasets/{datasetUuid}/results`. Its dataset block carries the main-site `projectUuid` and RDS `rdsProjectId`; episode rows carry source and provenance snapshot fields, plus cleaning/review/cost data. The main-site Vue page calls `/rds/datasets/{uuid}/provenance`, `/rds/projects/{projectUuid}/costs`, `/rds/projects/{projectUuid}/archive-bundles` and `/rds/archive-bundles/{bundleId}/download`. Changing the RDS project grade synchronizes through `POST /rds/projects/{projectUuid}/authorization-grade`; those main-site reads apply that stored grade and do not infer missing provenance or cost.

The operator registry and MotionCore signal panels load registered operator
versions and `mc.*` signal declarations, show activation state, support manifest
registration/activation and display episode import results or API refusals.
The MotionCore panel also reads `GET /api/projects/{project_id}/motioncore/runtime`
to show the resolved mode, endpoint/credential/protocol availability and
recorded task states, failures and cancellation outcomes, and reads
`GET /api/projects/{project_id}/archive/evidence/{episode_index}` to show
bundle status and whether a verified `motioncore` archive member exists. An
unavailable runtime or archive response is shown with its reason instead of
being inferred from signal imports.

The batch panel can load a job detail and show executor mode, per-episode
attempts, costs and failure context. Resume, continue and cancel remain behind
the existing confirmation dialog. Model comparison calls the recorded
same-batch comparison API and presents its returned bindings, costs, agreement
and differences. The current API does not return per-model metric or failure
records for the read-only comparison endpoint. The confirmed multi-model run
action now executes the selected recorded versions on one shared episode list
and shows each new run id, result status, metrics, cost and failure details
alongside the input snapshot. Dense, window and subgoal production output is shown by
`DenseAnnotationPanel`. A recorded-version rerun executes the labeling pipeline
and displays its new lineage and execution record in the model panel.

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
