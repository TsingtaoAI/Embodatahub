# Delivery, compliance and main-site integration

Main-site `rds_episode` and `rds_cleaning_result` gain nullable source, provenance and
fidelity fields. Up/down migration preserves existing rows: rolling back removes only the
new fields, and legacy rows read as `unclassified` / `unrecorded` without a bulk rewrite.

```python
from robot_data_studio.quality import (
    UNCLASSIFIED,
    UNRECORDED,
    downgrade_row,
    filter_governed_rows,
    read_governed_row,
    upgrade_row,
    writeback_governed_fields,
)

original = {"id": "r1", "status": "approved", "cost": 3.5}
fields = writeback_governed_fields(
    source="real",
    provenance_ref="prov-1",
    provenance_hash="a" * 64,
    fidelity_status="recorded",
    fidelity_value=0.9,
    fidelity_reason=None,
)
governed = {**original, **fields}
assert read_governed_row(governed)["source"] == "real"
assert downgrade_row(governed) == original
assert upgrade_row(original)["source"] is None
legacy = read_governed_row({"id": "old"})
assert legacy["source"] == UNCLASSIFIED
assert legacy["fidelity_status"] == UNRECORDED
assert [row["id"] for row in filter_governed_rows([governed, {"id": "old"}], source=UNCLASSIFIED)] == ["old"]
```

## Audit dashboard, data card and eight-dimension self-check

Filters are echoed in the result; unknown sources stay a separate bucket. Data-card fields
that were not recorded are named `unrecorded` rather than guessed. The self-check merges
MotionCore evidence beside RDS evidence, keeps conflicts visible and states that the
standard full text is unavailable.

Production MotionCore signal imports contribute provenance evidence with their remote task
reference and artifact hash. Mock-only or absent production results leave
`motioncore_status: not_recorded` and provide a `motioncore_gap` explanation; mock output is
not promoted into a production self-check result. Conflicting conclusions from RDS and
MotionCore remain visible side by side.

```python
from robot_data_studio.quality import (
    AuditFinding,
    DimensionEvidence,
    UNCLASSIFIED,
    aggregate_audit,
    build_data_card,
    build_self_check,
)

findings = [
    AuditFinding("dataset-1", "kitchen", "pick", "real", "high", "contact", "2026-01"),
    AuditFinding("dataset-1", "kitchen", "pick", "other", "low", "timing", "2026-01"),
]
dashboard = aggregate_audit(findings, dataset_id="dataset-1")
assert dashboard.total == 2
assert dashboard.by_source[UNCLASSIFIED] == 1
assert dashboard.filters["dataset_id"] == "dataset-1"

card = build_data_card(
    dataset_id="dataset-1",
    scale=None,
    scenes=["kitchen"],
    tasks=None,
    collection_conditions=None,
    sensors=None,
    findings=findings,
).as_dict()
assert card["tasks"] == "unrecorded"
assert card["sensors"] == "unrecorded"
assert card["issue_distribution"] == {"high": 1, "low": 1}

self_check = build_self_check(
    [
        DimensionEvidence("fidelity", "rds", "recorded", "fidelity-v1"),
        DimensionEvidence("fidelity", "motioncore", "unavailable", "mc-f1"),
    ]
)
assert self_check.conflicts == ("fidelity",)
assert "gap" in {value["status"] for value in self_check.dimensions.values()}
assert "not a conformity statement" in self_check.disclaimer
```

## Graded authorization, grading basis and delivery package

Real-only and synthetic-only grades add to the existing ACL/path-sandbox boundary. Denials
are returned as auditable records. Grading exposes provenance/fidelity evidence but never a
price. Packaging blocks when a required member is missing.

```python
from robot_data_studio.quality import (
    PRICING_OUT_OF_SCOPE,
    REQUIRED_PACKAGE_MEMBERS,
    assemble_delivery_package,
    authorize_graded_access,
    grading_basis_for,
    pricing_response,
)

denied = authorize_graded_access(
    grade="synthetic_only",
    dataset_source="real",
    actor="alice",
    dataset_id="dataset-1",
    at="2026-01-01T00:00:00Z",
    path_sandbox_allows=True,
)
assert denied.allowed is False
assert "outside grade" in denied.reason

basis = grading_basis_for(governed).as_dict()
assert basis["pricing"] == PRICING_OUT_OF_SCOPE
assert pricing_response()["status"] == "out_of_scope"

members = {name: f"artifacts/{name}.json" for name in REQUIRED_PACKAGE_MEMBERS}
package = assemble_delivery_package(dataset_id="dataset-1", members=members)
assert len(package.manifest_digest) == 64
incomplete = dict(members)
incomplete.pop("provenance_manifest")
try:
    assemble_delivery_package(dataset_id="dataset-1", members=incomplete)
except Exception as error:
    missing_member_blocked = "provenance_manifest" in str(error)
else:
    missing_member_blocked = False
assert missing_member_blocked
```

## Monitoring with explicit unavailable states

Provenance coverage, isolation rate and task failure rate come from configurable
thresholds. A metric that cannot be computed is `unavailable` with a reason, never zero.

```python
from robot_data_studio.quality import (
    MonitoringThresholds,
    compute_monitoring_metrics,
    evaluate_monitoring_alerts,
)

metrics = compute_monitoring_metrics(rows=[governed], task_outcomes=["completed", "failed"])
assert metrics["provenance_coverage"]["value"] == 1.0
thresholds = MonitoringThresholds(
    provenance_coverage_min=0.9, isolation_rate_min=0.95, task_failure_max=0.05
)
alerts = evaluate_monitoring_alerts(metrics, thresholds)
assert alerts["task_failure_rate"]["status"] == "alert"

empty = compute_monitoring_metrics(rows=[], task_outcomes=[])
assert empty["provenance_coverage"]["value"] is None
assert empty["provenance_coverage"]["status"] == "unavailable"
assert all(item["status"] == "unavailable" for item in evaluate_monitoring_alerts(empty, None).values())
```
