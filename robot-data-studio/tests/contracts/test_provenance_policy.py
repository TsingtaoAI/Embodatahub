"""Contract tests for the shared provenance policy helpers."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "robot-data-studio" / "packages"))

from robot_data_studio.audit import policy, provenance  # noqa: E402

FIXTURES = REPO_ROOT / "contracts" / "audit-provenance" / "v1" / "fixtures"
HASH_A = "a" * 64
HASH_B = "b" * 64


def _fixture(name: str) -> dict[str, Any]:
    document = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    return document


def _episode(
    episode_id: str,
    origin: Any,
    derivations: dict[str, Any] | None = None,
    *,
    provenance_hash: Any = HASH_A,
) -> dict[str, Any]:
    return {
        "episode_id": episode_id,
        "origin": origin,
        "signal_derivations": derivations if derivations is not None else {},
        "provenance_sha256": provenance_hash,
    }


def _reasons_contain(result: policy.PolicyResult, fragment: str) -> bool:
    return any(fragment in reason for reason in result.reasons)


class ProvenancePolicyTests(unittest.TestCase):
    def test_valid_real_dataset_with_all_recorded_signals_is_accepted(self) -> None:
        document = _fixture("asset_provenance_valid_real_recorded.json")
        result = policy.validate_ingestion_declaration(
            "real",
            [
                {"episode_id": "ep-1", "origin": "real"},
                {"episode_id": "ep-2", "origin": "real"},
            ],
            provenance_document=document,
            signal_declarations={
                "observation.state": "recorded",
                "action": "recorded",
            },
        )

        self.assertTrue(result.allowed, result.reasons)
        self.assertEqual(result.reasons, ())

    def test_dataset_origin_conflict_is_rejected(self) -> None:
        result = policy.validate_ingestion_declaration(
            "real",
            [
                {"episode_id": "ep-real", "origin": "real"},
                {"episode_id": "ep-synth", "origin": "synthetic"},
            ],
            signal_declarations={"action": "recorded"},
        )

        self.assertFalse(result.allowed)
        self.assertTrue(_reasons_contain(result, "dataset_origin"))
        self.assertTrue(_reasons_contain(result, "episodes[1].origin"))

    def test_synthetic_without_provenance_is_rejected(self) -> None:
        result = policy.validate_ingestion_declaration(
            "synthetic",
            [{"episode_id": "ep-synth", "origin": "synthetic"}],
            signal_declarations={"action": "estimated"},
        )

        self.assertFalse(result.allowed)
        self.assertTrue(_reasons_contain(result, "provenance_document"))

    def test_distilled_missing_evidence_is_rejected_by_provenance_validator(self) -> None:
        invalid = _fixture("asset_provenance_invalid_distilled_missing_evidence.json")
        result = policy.validate_ingestion_declaration(
            "real",
            [{"episode_id": "ep-distilled-bad", "origin": "real"}],
            provenance_document=invalid,
            signal_declarations={"action": "distilled"},
        )

        self.assertFalse(result.allowed)
        self.assertTrue(_reasons_contain(result, "teacher_dataset_refs"), result.reasons)
        self.assertTrue(_reasons_contain(result, "provenance_document"), result.reasons)

        valid = _fixture("asset_provenance_valid_distilled.json")
        accepted = policy.validate_ingestion_declaration(
            "real",
            [{"episode_id": "ep-distilled-001", "origin": "real"}],
            provenance_document=valid,
            signal_declarations={"action": "distilled"},
        )
        self.assertTrue(accepted.allowed, accepted.reasons)

    def test_provenance_document_export_delegates_to_shared_validator(self) -> None:
        typed_asset = policy.validate_provenance_document(
            _fixture("asset_provenance_valid_synthetic_generators.json")
        )
        self.assertIsInstance(typed_asset, provenance.AssetProvenance)

        typed_audit = policy.validate_provenance_document(
            _fixture("mixed_export_audit_valid.json")
        )
        self.assertIsInstance(typed_audit, provenance.MixedExportAudit)

        with self.assertRaises(ValueError):
            policy.validate_provenance_document(
                _fixture("asset_provenance_invalid_mixed_without_generators.json")
            )

    def test_real_only_selection_rejects_all_non_real_origins(self) -> None:
        for origin in ("synthetic", "mixed", "unclassified", None, "unexpected"):
            with self.subTest(origin=origin):
                result = policy.check_real_only_selection(
                    [
                        {
                            "episode_id": "ep-1",
                            "origin": origin,
                            "signal_derivations": {"action": "recorded"},
                        }
                    ],
                    ["action"],
                    operation="training",
                )
                self.assertFalse(result.allowed)
                self.assertTrue(_reasons_contain(result, "episodes[0].origin"))
                self.assertTrue(
                    _reasons_contain(result, "episodes[0].provenance_sha256")
                )

    def test_real_only_selection_rejects_derived_absent_and_unknown_signals(self) -> None:
        for derivation in ("estimated", "distilled", "absent", "unexpected"):
            with self.subTest(derivation=derivation):
                result = policy.check_real_only_selection(
                    [_episode("ep-1", "real", {"action": derivation})],
                    ["action"],
                    operation="export",
                )
                self.assertFalse(result.allowed)
                self.assertTrue(
                    _reasons_contain(result, "episodes[0].signal_derivations.action")
                )

        missing = policy.check_real_only_selection(
            [_episode("ep-1", "real", {"observation.state": "recorded"})],
            ["action"],
        )
        self.assertFalse(missing.allowed)
        self.assertTrue(_reasons_contain(missing, "required signal derivation is unknown"))

        extra_derived = policy.check_real_only_selection(
            [
                _episode(
                    "ep-1",
                    "real",
                    {"action": "recorded", "observation.gripper": "estimated"},
                )
            ],
            ["action"],
        )
        self.assertFalse(extra_derived.allowed)
        self.assertTrue(
            _reasons_contain(extra_derived, "episodes[0].signal_derivations.observation.gripper")
        )

    def test_real_only_selection_accepts_explicit_real_recorded_inputs(self) -> None:
        result = policy.check_real_only_selection(
            [_episode("ep-1", "real", {"action": "recorded"})],
            ["action"],
            operation="training",
        )

        self.assertTrue(result.allowed, result.reasons)
        self.assertEqual(result.reasons, ())

    def test_real_only_selection_rejects_an_empty_resolved_input_list(self) -> None:
        """空清单不是「没有被拒绝的数据」, 而是**根本没有解析出输入** —— 必须拒。

        训练配置一个数据集路径都没解析出来时, 以前会放行一个什么都没加载的任务。
        """
        for operation in ("training", "export"):
            with self.subTest(operation=operation):
                result = policy.check_real_only_selection(
                    [], ["action"], operation=operation
                )
                self.assertFalse(result.allowed)
                self.assertTrue(
                    _reasons_contain(result, "at least one resolved input")
                )

        generator = policy.check_real_only_selection(
            (item for item in []), ["action"], operation="training"
        )
        self.assertFalse(generator.allowed)
        self.assertTrue(_reasons_contain(generator, "at least one resolved input"))

    def test_passed_status_and_automatic_archive_gates(self) -> None:
        good = _episode("ep-1", "real", {"action": "recorded"})
        self.assertTrue(
            policy.check_passed_status(good, relevant_signals=["action"]).allowed
        )
        self.assertTrue(
            policy.check_automatic_archive(good, relevant_signals=["action"]).allowed
        )

        for gate in (
            policy.check_passed_status,
            policy.check_automatic_archive,
        ):
            for derivation in ("estimated", "distilled", "absent", "unexpected", None):
                with self.subTest(gate=gate.__name__, derivation=derivation):
                    episode = _episode("ep-1", "real", {"action": derivation})
                    result = gate(episode, relevant_signals=["action"])
                    self.assertFalse(result.allowed)
                    self.assertTrue(
                        _reasons_contain(result, "episode.signal_derivations.action")
                    )

            non_real = gate(
                _episode("ep-1", "synthetic", {"action": "recorded"}),
                relevant_signals=["action"],
            )
            self.assertFalse(non_real.allowed)
            self.assertTrue(_reasons_contain(non_real, "episode.origin"))

    def test_is_non_real_export_triggers_on_unclassified_and_derived_signals(self) -> None:
        self.assertFalse(
            policy.is_non_real_export(
                [_episode("ep-1", "real", {"action": "recorded"})], ["action"]
            )
        )
        self.assertTrue(
            policy.is_non_real_export(
                [_episode("ep-1", "unclassified", {"action": "recorded"})], ["action"]
            )
        )
        self.assertTrue(
            policy.is_non_real_export(
                [_episode("ep-1", "mixed", {"action": "recorded"})], ["action"]
            )
        )
        self.assertTrue(
            policy.is_non_real_export(
                [_episode("ep-1", "real", {"action": "estimated"})], ["action"]
            )
        )
        self.assertTrue(
            policy.is_non_real_export(
                [_episode("ep-1", "real", {"observation.state": "recorded"})], ["action"]
            )
        )

    def test_origin_counts_use_all_selected_episodes_and_count_mixed_once(self) -> None:
        episodes = [
            {"episode_id": "e1", "origin": "real"},
            {"episode_id": "e2", "origin": "synthetic"},
            {"episode_id": "e3", "origin": "mixed", "internal_composition": {"real": 99}},
            {"episode_id": "e4", "origin": "mixed"},
            {"episode_id": "e5", "origin": "unclassified"},
        ]

        counts, proportions = policy.build_origin_counts(episodes)

        self.assertEqual(
            counts, {"real": 1, "synthetic": 1, "mixed": 2, "unclassified": 1}
        )
        self.assertEqual(sum(counts.values()), len(episodes))
        self.assertEqual(
            proportions,
            {"real": 0.2, "synthetic": 0.2, "mixed": 0.4, "unclassified": 0.2},
        )

    def test_digest_verification_accepts_unchanged_and_rejects_changed_selection(self) -> None:
        entries = [
            {
                "episode_id": "ep-2",
                "origin": "synthetic",
                "provenance_sha256": HASH_B,
            },
            {
                "episode_id": "ep-1",
                "origin": "real",
                "provenance_sha256": HASH_A,
            },
        ]
        selection = {"episodes": entries, "destination": "s3://exports/run-1"}
        digest = provenance.selection_digest(
            episode_ids=["ep-1", "ep-2"],
            origins=["real", "synthetic"],
            provenance_hashes=[HASH_A, HASH_B],
            destination="s3://exports/run-1",
        )

        accepted = policy.verify_selection_digest(selection, digest)
        self.assertTrue(accepted.allowed, accepted.reasons)

        moved = {"episodes": entries, "destination": "s3://exports/run-2"}
        self.assertFalse(policy.verify_selection_digest(moved, digest).allowed)

        changed_hash = {
            "episodes": [entries[0], {**entries[1], "provenance_sha256": HASH_B}],
            "destination": "s3://exports/run-1",
        }
        self.assertFalse(policy.verify_selection_digest(changed_hash, digest).allowed)


if __name__ == "__main__":
    unittest.main()
