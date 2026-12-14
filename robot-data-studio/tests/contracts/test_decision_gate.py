"""Contract tests for the passed-status and automatic-archive decision gates."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "robot-data-studio" / "packages"))

from robot_data_studio.projects import decision_gate  # noqa: E402

SIGNALS = ("observation.state", "action")
RECORDED = {"observation.state": "recorded", "action": "recorded"}


def _episode(index: int, origin: str, derivations: dict[str, str]) -> dict[str, Any]:
    return {
        "episode_index": index,
        "episode_id": str(index),
        "origin": origin,
        "signal_derivations": dict(derivations),
    }


class DecisionGateTests(unittest.TestCase):
    def test_real_recorded_passed_result_stays_passed(self) -> None:
        status, reasons = decision_gate.gate_cleaning_result(
            {"status": "passed"},
            _episode(1, "real", RECORDED),
            relevant_signals=SIGNALS,
        )

        self.assertEqual(status, "passed")
        self.assertEqual(reasons, ())

    def test_derived_passed_result_becomes_review_with_reasons(self) -> None:
        for signal, derivation in (("action", "estimated"), ("observation.state", "distilled")):
            with self.subTest(signal=signal, derivation=derivation):
                episode = _episode(1, "real", {**RECORDED, signal: derivation})
                status, reasons = decision_gate.gate_cleaning_result(
                    {"status": "passed"}, episode, relevant_signals=SIGNALS
                )

                self.assertEqual(status, "review")
                self.assertTrue(
                    any(signal in reason and derivation in reason for reason in reasons),
                    reasons,
                )

    def test_non_real_episode_passed_result_becomes_review(self) -> None:
        for origin in ("unclassified", "mixed", "synthetic"):
            with self.subTest(origin=origin):
                status, reasons = decision_gate.gate_cleaning_result(
                    {"status": "passed"},
                    _episode(1, origin, RECORDED),
                    relevant_signals=SIGNALS,
                )

                self.assertEqual(status, "review")
                self.assertTrue(any("origin" in reason for reason in reasons), reasons)

    def test_automatic_archive_keeps_only_real_recorded_passed(self) -> None:
        episodes = [
            _episode(0, "real", RECORDED),
            _episode(1, "real", {**RECORDED, "action": "estimated"}),
            _episode(2, "synthetic", RECORDED),
            _episode(3, "real", RECORDED),
        ]
        results = [
            {"episode_index": 0, "status": "passed"},
            {"episode_index": 1, "status": "passed"},
            {"episode_index": 2, "status": "passed"},
            {"episode_index": 3, "status": "review"},
        ]

        allowed, denied = decision_gate.filter_archive_indexes(
            [0, 1, 2, 3], results, episodes, relevant_signals=SIGNALS
        )

        self.assertEqual(allowed, [0])
        self.assertEqual(set(denied), {1, 2, 3})
        self.assertTrue(any("estimated" in reason for reason in denied[1]), denied[1])
        self.assertTrue(any("origin" in reason for reason in denied[2]), denied[2])
        self.assertEqual(denied[3], ("result status is not passed",))

    def test_manual_approve_denial_preserves_caller_review_record(self) -> None:
        episode = _episode(7, "real", {**RECORDED, "action": "estimated"})
        approval = {
            "action": "approve",
            "actor": "operator-1",
            "at": "2026-12-14T00:00:00Z",
            "note": "operator rationale",
        }
        result = {
            "episode_index": 7,
            "status": "passed",
            "source": "manual",
            "review_note": "operator rationale",
            "review": {"approval": approval},
        }

        status, reasons = decision_gate.gate_cleaning_result(
            result, episode, relevant_signals=SIGNALS
        )

        self.assertEqual(status, "review")
        self.assertTrue(any("action" in reason for reason in reasons), reasons)
        self.assertEqual(result["review"]["approval"], approval)
        self.assertEqual(result["source"], "manual")
        self.assertEqual(result["review_note"], "operator rationale")


if __name__ == "__main__":
    unittest.main()
