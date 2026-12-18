from __future__ import annotations

from typing import Any

import pytest
from robot_data_studio.quality import (
    PRICING_OUT_OF_SCOPE,
    REQUIRED_PACKAGE_MEMBERS,
    SELF_CHECK_DIMENSIONS,
    UNCLASSIFIED,
    UNRECORDED,
    AuditFinding,
    DeliveryComplianceError,
    DimensionEvidence,
    MonitoringThresholds,
    PackageError,
    aggregate_audit,
    assemble_delivery_package,
    authorize_graded_access,
    build_data_card,
    build_self_check,
    compute_monitoring_metrics,
    downgrade_row,
    evaluate_monitoring_alerts,
    filter_governed_rows,
    grading_basis_for,
    pricing_response,
    read_governed_row,
    upgrade_row,
    writeback_governed_fields,
)


def _finding(**overrides: Any) -> AuditFinding:
    parameters: dict[str, Any] = {
        "dataset_id": "dataset-1",
        "scene": "kitchen",
        "task": "pick",
        "source": "real",
        "severity": "high",
        "code": "contact",
        "at": "2026-01",
    }
    parameters.update(overrides)
    return AuditFinding(**parameters)


def _member_package() -> dict[str, str]:
    return {name: f"artifacts/{name}.json" for name in REQUIRED_PACKAGE_MEMBERS}


def test_main_site_fields_round_trip_and_migration_preserves_rows() -> None:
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
    restored = read_governed_row(governed)
    assert restored["source"] == "real"
    assert restored["fidelity_status"] == "recorded"
    assert downgrade_row(restored) == original
    assert upgrade_row(original)["source"] is None

    legacy = read_governed_row({"id": "old"})
    assert legacy["source"] == UNCLASSIFIED
    assert legacy["fidelity_status"] == UNRECORDED
    assert legacy.get("status") is None

    with pytest.raises(DeliveryComplianceError, match="source must be one of"):
        writeback_governed_fields(
            source="unknown",
            provenance_ref=None,
            provenance_hash=None,
            fidelity_status="recorded",
            fidelity_value=None,
            fidelity_reason=None,
        )


def test_governed_filtering_keeps_unknown_sources_separate() -> None:
    rows = [
        {"id": "1", **writeback_governed_fields(
            source="real", provenance_ref="p", provenance_hash="h",
            fidelity_status="recorded", fidelity_value=None, fidelity_reason=None
        )},
        {"id": "2"},
        {"id": "3", **writeback_governed_fields(
            source="synthetic", provenance_ref="p2", provenance_hash="h2",
            fidelity_status="unavailable", fidelity_value=None, fidelity_reason="no calibration"
        )},
    ]
    real_rows = filter_governed_rows(rows, source="real")
    assert [row["id"] for row in real_rows] == ["1"]
    unknown = filter_governed_rows(rows, source=UNCLASSIFIED)
    assert [row["id"] for row in unknown] == ["2"]
    unavailable = filter_governed_rows(rows, fidelity_status="unavailable")
    assert [row["id"] for row in unavailable] == ["3"]


def test_audit_aggregation_filters_and_source_separation() -> None:
    findings = [
        _finding(),
        _finding(source="synthetic", severity="low", task="place"),
        _finding(source="weird", severity="high"),
        _finding(scene="living", task="pick"),
    ]
    dashboard = aggregate_audit(findings, dataset_id="dataset-1")
    assert dashboard.total == 4
    assert dashboard.by_source[UNCLASSIFIED] == 1
    assert dashboard.by_source["real"] == 2
    assert dashboard.by_severity == {"high": 3, "low": 1}
    assert dashboard.trend == {"2026-01": 4}

    filtered = aggregate_audit(findings, scene="kitchen", task="pick", severity="high")
    assert filtered.total == 2
    assert filtered.filters["scene"] == "kitchen"
    assert filtered.by_source[UNCLASSIFIED] == 1

    source_filtered = aggregate_audit(findings, source=UNCLASSIFIED)
    assert source_filtered.total == 1
    assert UNCLASSIFIED in source_filtered.by_source


def test_data_card_marks_missing_fields_unrecorded() -> None:
    card = build_data_card(
        dataset_id="dataset-1",
        scale=None,
        scenes=["kitchen"],
        tasks=None,
        collection_conditions=None,
        sensors=None,
        findings=[_finding(), _finding(source="weird")],
    )
    document = card.as_dict()
    assert document["scale"] == UNRECORDED
    assert document["tasks"] == UNRECORDED
    assert document["collection_conditions"] == UNRECORDED
    assert document["sensors"] == UNRECORDED
    assert document["scenes"] == ["kitchen"]
    assert document["source_composition"]["real"] == 1
    assert document["source_composition"][UNCLASSIFIED] == 1
    assert document["issue_distribution"] == {"high": 2}


def test_self_check_preserves_conflicts_gaps_and_disclaimer() -> None:
    evidence = [
        DimensionEvidence("fidelity", "rds", "recorded", "fidelity-v1"),
        DimensionEvidence("fidelity", "motioncore", "unavailable", "mc-f1"),
        DimensionEvidence("provenance", "motioncore", "link", "mc-prov"),
    ]
    report = build_self_check([])
    assert set(report.gaps) == set(SELF_CHECK_DIMENSIONS)
    assert "not a conformity statement" in report.disclaimer

    merged = build_self_check(evidence)
    assert merged.conflicts == ("fidelity",)
    assert "provenance" not in merged.gaps
    assert merged.dimensions["fidelity"]["status"] == "conflict"
    sources = {item["source"] for item in merged.dimensions["fidelity"]["evidence"]}
    assert sources == {"rds", "motioncore"}
    assert PRICING_OUT_OF_SCOPE not in merged.disclaimer


def test_graded_authorization_denies_out_of_grade_and_audits() -> None:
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
    assert denied.as_dict()["actor"] == "alice"

    sandbox_denied = authorize_graded_access(
        grade="synthetic_only",
        dataset_source="synthetic",
        actor="bob",
        dataset_id="dataset-1",
        at="2026-01-02T00:00:00Z",
        path_sandbox_allows=False,
    )
    assert sandbox_denied.allowed is False
    assert "path sandbox" in sandbox_denied.reason

    allowed = authorize_graded_access(
        grade="synthetic_only",
        dataset_source="synthetic",
        actor="carol",
        dataset_id="dataset-1",
        at="2026-01-03T00:00:00Z",
        path_sandbox_allows=True,
    )
    assert allowed.allowed is True


def test_grading_basis_exposes_evidence_without_pricing() -> None:
    row = writeback_governed_fields(
        source="synthetic",
        provenance_ref="prov-1",
        provenance_hash="b" * 64,
        fidelity_status="unavailable",
        fidelity_value=None,
        fidelity_reason="no calibration",
    )
    basis = grading_basis_for(row)
    document = basis.as_dict()
    assert document["source"] == "synthetic"
    assert document["fidelity_status"] == "unavailable"
    assert document["fidelity_reason"] == "no calibration"
    assert document["evidence_refs"] == ["prov-1", "b" * 64]
    assert document["pricing"] == PRICING_OUT_OF_SCOPE
    assert pricing_response() == {"status": "out_of_scope", "reason": PRICING_OUT_OF_SCOPE}


def test_delivery_package_blocks_missing_members() -> None:
    members = _member_package()
    package = assemble_delivery_package(dataset_id="dataset-1", members=members)
    assert len(package.members) == len(REQUIRED_PACKAGE_MEMBERS)
    assert len(package.manifest_digest) == 64

    incomplete = dict(members)
    incomplete.pop("provenance_manifest")
    with pytest.raises(PackageError, match="provenance_manifest"):
        assemble_delivery_package(dataset_id="dataset-1", members=incomplete)


def test_monitoring_alerts_and_unavailable_metrics() -> None:
    thresholds = MonitoringThresholds(
        provenance_coverage_min=0.9,
        isolation_rate_min=0.95,
        task_failure_max=0.05,
    )
    rows = [
        writeback_governed_fields(
            source="real",
            provenance_ref="p",
            provenance_hash="h",
            fidelity_status="recorded",
            fidelity_value=None,
            fidelity_reason=None,
        )
    ]
    metrics = compute_monitoring_metrics(
        rows=rows, task_outcomes=["completed", "completed", "failed"]
    )
    assert metrics["provenance_coverage"]["value"] == 1.0
    assert metrics["task_failure_rate"]["value"] == pytest.approx(1 / 3, abs=1e-6)
    alerts = evaluate_monitoring_alerts(metrics, thresholds)
    assert alerts["isolation_rate"]["status"] == "ok"
    assert alerts["task_failure_rate"]["status"] == "alert"

    empty_metrics = compute_monitoring_metrics(rows=[], task_outcomes=[])
    for name in ("provenance_coverage", "isolation_rate", "task_failure_rate"):
        assert empty_metrics[name]["value"] is None
        assert empty_metrics[name]["status"] == "unavailable"
    unconfigured = evaluate_monitoring_alerts(empty_metrics, None)
    assert all(item["status"] == "unavailable" for item in unconfigured.values())
