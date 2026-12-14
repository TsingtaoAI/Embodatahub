"""Contract tests for the ingestion and export provenance boundaries."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "robot-data-studio" / "packages"))

from robot_data_studio.audit import policy, provenance  # noqa: E402
from robot_data_studio.projects import provenance_boundary as boundary  # noqa: E402

HASH_A = "a" * 64
HASH_B = "b" * 64
REQUIRED_SIGNALS = ("observation.state", "action")
RECORDED = {"observation.state": "recorded", "action": "recorded"}


def _episode(
    episode_id: str,
    origin: str,
    *,
    provenance_hash: str | None = HASH_A,
    derivations: dict[str, str] | None = None,
) -> dict[str, Any]:
    return {
        "episode_id": episode_id,
        "origin": origin,
        "provenance_sha256": provenance_hash,
        "signal_derivations": dict(derivations if derivations is not None else RECORDED),
    }


def _synthetic_document(asset_id: str, source: str = "synthetic") -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "asset_type": "dataset",
        "asset_id": asset_id,
        "source": source,
        "generators": [
            {"name": "generator-1", "version": "2.0", "asset_refs": [asset_id]}
        ],
        "signals": [{"signal": "action", "derivation": "recorded"}],
    }


def _audit_files(root: Path) -> list[Path]:
    audit_dir = root / "provenance" / "export-audits"
    if not audit_dir.is_dir():
        return []
    return sorted(audit_dir.glob("*.json"))


class UploadBoundaryTests(unittest.TestCase):
    def test_real_upload_with_inline_recorded_signals_is_persisted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            artifact_dir = Path(tmp) / "provenance"
            binding = boundary.validate_upload_declaration(
                "real",
                signals_json=json.dumps(RECORDED),
                asset_id="real-upload",
                artifact_dir=artifact_dir,
            )

            self.assertEqual(binding.origin, "real")
            self.assertEqual(len(binding.provenanceSha256), 64)
            path = Path(binding.provenanceRef)
            self.assertTrue(path.is_file())
            self.assertEqual(path.stem, binding.provenanceSha256)
            self.assertEqual(binding.document["source"], "real")
            self.assertEqual(
                {signal["signal"]: signal["derivation"] for signal in binding.document["signals"]},
                RECORDED,
            )
            loaded = boundary.load_provenance_binding(
                binding.provenanceRef, binding.provenanceSha256
            )
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded.document, binding.document)

    def test_synthetic_upload_without_provenance_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            artifact_dir = Path(tmp) / "provenance"
            with self.assertRaises(ValueError) as caught:
                boundary.validate_upload_declaration(
                    "synthetic",
                    signals_json=json.dumps({"action": "estimated"}),
                    asset_id="synth-upload",
                    artifact_dir=artifact_dir,
                )
            self.assertIn("provenance_json", str(caught.exception))
            self.assertFalse(artifact_dir.exists())

    def test_unclassified_upload_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            artifact_dir = Path(tmp) / "provenance"
            with self.assertRaises(ValueError) as caught:
                boundary.validate_upload_declaration(
                    "unclassified",
                    signals_json=json.dumps(RECORDED),
                    asset_id="legacy-upload",
                    artifact_dir=artifact_dir,
                )
            self.assertIn("unclassified", str(caught.exception))
            self.assertFalse(artifact_dir.exists())

    def test_an_episode_typed_document_is_rejected_for_a_dataset_upload(self) -> None:
        """自称为 episode 的声明会和集索引对不上, 认领到项目后永远查不到。"""
        with tempfile.TemporaryDirectory() as tmp:
            document = _synthetic_document("synth-upload")
            document["asset_type"] = "episode"
            with self.assertRaises(ValueError) as caught:
                boundary.validate_upload_declaration(
                    "synthetic",
                    provenance_json=json.dumps(document),
                    asset_id="synth-upload",
                    artifact_dir=Path(tmp) / "provenance",
                )
            self.assertIn("asset_type", str(caught.exception))


class ExportBoundaryTests(unittest.TestCase):
    def test_real_only_export_needs_no_confirmation_and_writes_no_audit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            episodes = [
                _episode("ep-1", "real"),
                _episode("ep-2", "real"),
            ]
            decision = boundary.build_export_decision(
                episodes,
                REQUIRED_SIGNALS,
                confirm_non_real=False,
                actor_id=None,
                destination="/exports/real-only",
                artifact_root=root,
            )

            self.assertTrue(decision.allowed, decision.reasons)
            self.assertFalse(decision.requires_confirmation)
            self.assertIsNone(decision.audit)
            self.assertEqual(_audit_files(root), [])

    def test_non_real_export_without_confirmation_is_rejected(self) -> None:
        for origin in ("synthetic", "mixed", "unclassified"):
            with self.subTest(origin=origin), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                episodes = [_episode("ep-1", origin)]
                decision = boundary.build_export_decision(
                    episodes,
                    REQUIRED_SIGNALS,
                    confirm_non_real=False,
                    actor_id=None,
                    destination=f"/exports/{origin}",
                    artifact_root=root,
                )

                self.assertFalse(decision.allowed)
                self.assertTrue(decision.requires_confirmation)
                self.assertTrue(
                    any("confirm_non_real_export" in reason for reason in decision.reasons),
                    decision.reasons,
                )
                self.assertIsNone(decision.audit)
                self.assertEqual(_audit_files(root), [])

    def test_confirmed_unclassified_export_records_origin_proportions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            episodes = [
                _episode("ep-1", "unclassified", provenance_hash=None),
                _episode("ep-2", "unclassified", provenance_hash=None),
            ]
            decision = boundary.build_export_decision(
                episodes,
                REQUIRED_SIGNALS,
                confirm_non_real=True,
                actor_id="actor-1",
                destination="/exports/unclassified",
                artifact_root=root,
            )

            self.assertTrue(decision.allowed, decision.reasons)
            audit = decision.audit
            self.assertIsNotNone(audit)
            self.assertEqual(audit["total_episodes"], 2)
            self.assertEqual(audit["origin_counts"]["unclassified"], 2)
            self.assertEqual(sum(audit["origin_counts"].values()), 2)
            self.assertAlmostEqual(
                sum(audit["origin_proportions"].values()), 1.0, places=12
            )
            self.assertEqual(audit["origin_proportions"]["unclassified"], 1.0)
            self.assertEqual(len(decision.selection_digest or ""), 64)
            self.assertEqual(len(_audit_files(root)), 1)

    def test_changed_provenance_hash_requires_new_confirmation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            episodes = [_episode("ep-1", "synthetic")]
            confirmed = boundary.build_export_decision(
                episodes,
                REQUIRED_SIGNALS,
                confirm_non_real=True,
                actor_id="actor-2",
                destination="/exports/synthetic",
                artifact_root=root,
                audit_id="confirm-001",
            )
            self.assertTrue(confirmed.allowed, confirmed.reasons)

            changed = [
                _episode("ep-1", "synthetic", provenance_hash=HASH_B)
            ]
            denied = boundary.build_export_decision(
                changed,
                REQUIRED_SIGNALS,
                confirm_non_real=True,
                actor_id="actor-2",
                destination="/exports/synthetic",
                artifact_root=root,
                audit_id="confirm-001",
            )

            self.assertFalse(denied.allowed)
            self.assertTrue(
                any("selection changed" in reason for reason in denied.reasons),
                denied.reasons,
            )

    def test_audit_records_actor_time_and_destination(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            episodes = [_episode("ep-1", "mixed")]
            destination = "s3://exports/2026-12-14"
            decision = boundary.build_export_decision(
                episodes,
                REQUIRED_SIGNALS,
                confirm_non_real=True,
                actor_id="actor-3",
                destination=destination,
                artifact_root=root,
            )

            self.assertTrue(decision.allowed, decision.reasons)
            files = _audit_files(root)
            self.assertEqual(len(files), 1)
            raw = json.loads(files[0].read_text(encoding="utf-8"))
            typed = policy.validate_provenance_document(raw)
            self.assertIsInstance(typed, provenance.MixedExportAudit)
            self.assertEqual(raw["actor_id"], "actor-3")
            self.assertEqual(raw["destination"], destination)
            self.assertEqual(raw["selection_digest"], decision.selection_digest)
            confirmed_at = datetime.fromisoformat(raw["confirmed_at"])
            self.assertIsNotNone(confirmed_at.tzinfo)


if __name__ == "__main__":
    unittest.main()
