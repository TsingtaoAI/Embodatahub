"""Contract tests for the read-only episode action-source summary."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "robot-data-studio" / "packages"))

from robot_data_studio.audit import provenance  # noqa: E402


class ActionSourceSummaryTests(unittest.TestCase):
    def test_recorded_action_signals_summarize_as_recorded(self) -> None:
        derivations = {
            "observation.state": "recorded",
            "action": "recorded",
        }
        self.assertEqual(
            provenance.summarize_action_source(derivations),
            "recorded",
        )
        self.assertEqual(
            provenance.summarize_action_source(
                {"action.left": "recorded", "action.right": "recorded"},
                action_signals=("action.left", "action.right"),
            ),
            "recorded",
        )

    def test_estimated_and_distilled_actions_summarize_as_estimated(self) -> None:
        for derivation in ("estimated", "distilled"):
            with self.subTest(derivation=derivation):
                derivations = {
                    "observation.state": "recorded",
                    "action": derivation,
                }
                snapshot = dict(derivations)
                self.assertEqual(
                    provenance.summarize_action_source(derivations),
                    "estimated",
                )
                self.assertEqual(derivations, snapshot)

        mixed = {"action.left": "estimated", "action.right": "distilled"}
        self.assertEqual(
            provenance.summarize_action_source(
                mixed, action_signals=("action.left", "action.right")
            ),
            "estimated",
        )
        self.assertEqual(mixed["action.right"], "distilled")

    def test_absent_cases_summarize_as_absent(self) -> None:
        declared = {"observation.state": "recorded"}
        self.assertEqual(
            provenance.summarize_action_source(declared, action_signals=()),
            "absent",
        )
        self.assertEqual(
            provenance.summarize_action_source(
                {"observation.state": "recorded", "action": "absent"}
            ),
            "absent",
        )
        self.assertEqual(
            provenance.summarize_action_source(
                {"action": "recorded", "gripper.action": "absent"},
                action_signals=("action", "gripper.action"),
            ),
            "absent",
        )

    def test_legacy_and_missing_declarations_stay_unclassified(self) -> None:
        self.assertEqual(provenance.summarize_action_source(None), "unclassified")
        self.assertEqual(provenance.summarize_action_source({}), "unclassified")
        self.assertEqual(
            provenance.summarize_action_source({"observation.state": "recorded"}),
            "unclassified",
        )
        self.assertEqual(
            provenance.summarize_action_source({"action": "unknown"}),
            "unclassified",
        )

    def test_invalid_summary_inputs_are_rejected_explicitly(self) -> None:
        with self.assertRaises(ValueError):
            provenance.summarize_action_source({"action": "recorded"}, action_signals="action")
        with self.assertRaises(ValueError):
            provenance.summarize_action_source(
                {"action": "recorded"}, action_signals=("action", "action")
            )
        with self.assertRaises(ValueError):
            provenance.summarize_action_source(
                {"action": "recorded"}, action_signals=("",)
            )
        with self.assertRaises(ValueError):
            provenance.summarize_action_source(["action"])


if __name__ == "__main__":
    unittest.main()
