# Runtime acceptance evidence

`scripts/generate_acceptance_runtime_report.py` reads one retained evidence
snapshot, computes the 11.5 metrics, and appends an immutable `runtime-report`
record for the acceptance ID. The snapshot must identify itself as
`evidence_kind: runtime` and include source references. Constructed fixtures,
missing references, and absent evidence produce `unavailable`, never a pass.

## Evidence snapshot fields

The input JSON uses these fields:

| Field | Contents |
| --- | --- |
| `episode_scope` | Episode IDs included in this acceptance run |
| `cost_entries` | Per-episode `cost` and `source` (`measured` or `estimated`) |
| `checks_runs` | Check-run records with stored v1 `events` documents |
| `normalized_events` | Normalized v1 event documents; deduplicated by `event_id` against check-run events |
| `legacy_events` | Legacy events counted separately from the v1 jumpability denominator |
| `event_navigation` | Per-event browser evidence: `click_count`, `target_match`, `context_loaded`, and optional `failure_reason` |
| `budget` | `status: calibrated`, `calibration_version`, and predicted/actual cost observations |
| `episode_provenance` | Episode ID and declared origin (`real`, `synthetic`, or `mixed`) |
| `exports` | Artifact reference and schema validation result |
| `archive_entries` | Episode archive status and evidence-bundle status |
| `review_events` | Reviewer identity fields used to calculate the anonymous-review ratio |
| `signal_provenance` | Total signal count and signals with provenance |
| `human_model_samples` | Paired human and model conclusions |
| `source_refs` | Paths or stable references for the retained source artifacts |

Event jumpability counts only episode-scoped v1 events in `episode_scope`,
deduplicated by `event_id`. An event counts as navigable only when one click
reaches its expected frame or time interval and loads the stage/field context.
Missing location or browser evidence stays in the denominator and appears in
`failures`. Legacy events have their own count.

The report records cost accounting, event jumpability, calibrated budget error,
synthetic/mixed contamination, export schema validity, archive completeness,
anonymous review ratio, signal-level provenance coverage, and model-human
agreement. Thresholds are 100%, under 20%, zero, 90%, or 85% as applicable in
the OpenSpec task. Missing input collections remain unavailable.

Budget calibration reads immutable `formal-run` records whose payload has
`status: completed`, `model_profile`, `dataset_profile`, estimated and actual
cost, and estimated and actual duration. It fits a separate multiplier for each
model/dataset profile pair, records the maximum post-calibration relative error
and observation references, and appends a `budget-calibration` record. An
incomplete run is excluded with a reason; no eligible completed observations
produce `uncalibrated`.

Generate and persist a report:

```sh
python robot-data-studio/scripts/generate_acceptance_runtime_report.py \
  acceptance-2026-12 /path/to/runtime-evidence.json \
  --artifact-dir /path/to/rds-artifacts
```

Calibrate from the completed formal-run records already stored for the same
acceptance ID. Pass `--project-id` to filter formal runs carrying that
`project_id` and persist a project-scoped calibration record; the RDS project
cost endpoint and the main-site cost view read the latest calibrated record
for that project and otherwise report `uncalibrated`:

```sh
python robot-data-studio/scripts/calibrate_acceptance_budget.py \
  acceptance-2026-12 --artifact-dir /path/to/rds-artifacts
```

The current unavailable example is
[`ACCEPTANCE_RUNTIME_REPORT_EXAMPLE.json`](ACCEPTANCE_RUNTIME_REPORT_EXAMPLE.json).
It demonstrates missing-evidence handling and is not real-run evidence.
