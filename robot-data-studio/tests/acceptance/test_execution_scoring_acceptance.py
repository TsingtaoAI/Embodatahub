from __future__ import annotations

from pathlib import Path

from robot_data_studio.quality.golden_set import evaluate_golden_set

from scripts import generate_execution_scoring_acceptance_report as report_script

REPORT_PATH = Path(__file__).resolve().parents[2] / "docs" / "EXECUTION_SCORING_ACCEPTANCE.md"


def test_execution_scoring_acceptance_report_records_unavailable_golden_set() -> None:
    evaluation = evaluate_golden_set(None, [])
    assert REPORT_PATH.read_text(encoding="utf-8") == report_script.render_report(evaluation)


def test_report_records_target_without_production_claim() -> None:
    text = REPORT_PATH.read_text(encoding="utf-8")

    assert "spearman_rank_correlation" in text
    assert ">= 0.7" in text
    assert "`unavailable`" in text
    assert "`unverified`" in text
    assert "golden set is missing" in text
    assert "no production-accuracy claim" in text
    assert "constructed fixtures validate the contract and calculation only" in text
    assert "`production_accuracy_claim` | `false`" in text
    assert "## Batch processing evidence" in text
    assert "`failure_stage` and `error_context`" in text
    assert "GPU admission rationale and budget pause reason" in text
    assert "do not establish scoring accuracy" in " ".join(text.split())


def test_generator_reproduces_committed_report(tmp_path) -> None:
    output = tmp_path / "EXECUTION_SCORING_ACCEPTANCE.md"
    assert report_script.main(["--output", str(output)]) == 0
    assert output.read_text(encoding="utf-8") == REPORT_PATH.read_text(encoding="utf-8")
