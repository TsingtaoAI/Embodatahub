# Acceptance decision register

The register covers five unresolved requirement groups: R1.1/F9.1, F4.4,
R3.1/R4.2/R4.3, F2.3 and F9.4. Each item records its question, disposition,
status, confirmer, confirmation date, and evidence references. The checked-in
[template](ACCEPTANCE_DECISION_REGISTER_TEMPLATE.json) leaves every item
`pending` because no requirement-owner confirmation has been recorded.

A confirmed item must have a non-empty disposition, confirmer, `YYYY-MM-DD`
confirmation date, and at least one evidence reference. The record store
validates those fields when a `decision-register` version is created. A pending
item remains a sign-off blocker; creating a new version preserves its earlier
history.

```sh
python robot-data-studio/scripts/acceptance_records.py \
  --artifact-dir /path/to/rds-artifacts create acceptance-2026-12 decision-register \
  @robot-data-studio/docs/ACCEPTANCE_DECISION_REGISTER_TEMPLATE.json
python robot-data-studio/scripts/acceptance_records.py \
  --artifact-dir /path/to/rds-artifacts get acceptance-2026-12 decision-register
```

`pending_decision_blockers()` returns the item IDs that must be resolved before
formal sign-off.
