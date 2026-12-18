"""Cross-cutting verification for blocker notices, markers and honest reports."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STUDIO = ROOT / "robot-data-studio"
DOCS = STUDIO / "docs"

REPORTS = (
    (
        "generate_quality_acceptance_report.py",
        "--output",
        "DETERMINISTIC_CHECKS_ACCEPTANCE.md",
    ),
    (
        "generate_execution_scoring_acceptance_report.py",
        "--output",
        "EXECUTION_SCORING_ACCEPTANCE.md",
    ),
    (
        "generate_label_timeline_acceptance_report.py",
        "--report",
        "LABEL_TIMELINE_ACCEPTANCE.md",
    ),
)

FORBIDDEN_CLAIMS = (
    "golden set accuracy achieved",
    "golden-set accuracy achieved",
    "production accuracy measured",
    "eight-dimension conformity achieved",
    "standard conformity certified",
    "v2 provenance mapping registered",
    "real MotionCore end-to-end completed",
    "end-to-end acceptance achieved",
)


def _run_report(script: str, flag: str, output: Path) -> str:
    completed = subprocess.run(
        [
            sys.executable,
            str(STUDIO / "scripts" / script),
            flag,
            str(output),
        ],
        cwd=STUDIO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    return output.read_text(encoding="utf-8")


def test_reports_regenerate_deterministically_without_forbidden_claims(
    tmp_path: Path,
) -> None:
    for index, (script, flag, committed_name) in enumerate(REPORTS):
        generated = _run_report(script, flag, tmp_path / f"report-{index}.md")
        committed = (DOCS / committed_name).read_text(encoding="utf-8")
        assert generated == committed, committed_name
        lowered = generated.lower()
        for forbidden in FORBIDDEN_CLAIMS:
            assert forbidden.lower() not in lowered, (committed_name, forbidden)
        assert "no production accuracy" in lowered, committed_name


def test_docs_keep_external_blocker_notices_and_mock_markers() -> None:
    blockers = {
        "GOLDEN_CORPUS_AND_DENSE_ANNOTATION.md": (
            "50-episode golden corpus is not yet available",
            "fixture_validation",
        ),
        "MOTIONCORE_MOCK_INTEGRATION.md": (
            "mock_non_production",
            "end-to-end MotionCore claim",
        ),
        "DELIVERY_COMPLIANCE.md": (
            "not a conformity statement",
            "grading basis",
        ),
        "MULTIMODAL_EVIDENCE.md": (
            "no mapping is guessed",
            "no production claim",
        ),
        "FIDELITY_GOVERNANCE.md": (
            "no production fidelity or accuracy claim",
        ),
        "WORKBENCH_PANELS.md": (
            "Real golden metrics, v2 truth data and production MotionCore results are external",
        ),
        "MODEL_GOVERNANCE.md": (
            "50-episode golden corpus is not yet available",
        ),
    }
    for name, required in blockers.items():
        text = (DOCS / name).read_text(encoding="utf-8")
        for phrase in required:
            assert phrase in text, (name, phrase)


def test_no_documented_price_calculation_or_production_claim() -> None:
    delivery = (DOCS / "DELIVERY_COMPLIANCE.md").read_text(encoding="utf-8")
    assert "PRICING_OUT_OF_SCOPE" in delivery
    assert "out_of_scope" in delivery
    for name in (
        "MOTIONCORE_MOCK_INTEGRATION.md",
        "BATCH_ORCHESTRATION.md",
        "FIDELITY_GOVERNANCE.md",
    ):
        text = (DOCS / name).read_text(encoding="utf-8")
        lowered = text.lower()
        for forbidden in ("end-to-end acceptance achieved", "production accuracy measured"):
            assert forbidden not in lowered, (name, forbidden)
