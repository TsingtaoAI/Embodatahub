"""Contract tests for fail-closed v2 provenance profile detection and audits."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "robot-data-studio" / "packages"))

from robot_data_studio.audit import policy, provenance
from robot_data_studio.projects import provenance_boundary as boundary


def _v1_synthetic_document(asset_id: str) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "asset_type": "dataset",
        "asset_id": asset_id,
        "source": "synthetic",
        "generators": [
            {"name": "generator-1", "version": "2.0", "asset_refs": [asset_id]}
        ],
        "signals": [{"signal": "action", "derivation": "recorded"}],
    }


def _v2_document(asset_id: str) -> dict[str, Any]:
    return {
        "schema_version": "2.0",
        "asset_type": "dataset",
        "asset_id": asset_id,
        "source": "synthetic",
        "generators": [
            {"name": "generator-1", "version": "2.0", "asset_refs": [asset_id]}
        ],
        "signals": [{"signal": "action", "derivation": "estimated"}],
        "appendix_c": {"timestamp_basis": "unverified"},
    }


def _canonical_digest(document: dict[str, Any]) -> str:
    payload = json.dumps(
        document, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _rejection_files(artifact_dir: Path) -> list[Path]:
    directory = artifact_dir / "profile-rejections"
    if not directory.is_dir():
        return []
    return sorted(directory.glob("*.json"))


class V2ProfileDetectionTests(unittest.TestCase):
    def test_v1_document_is_accepted_without_v2_contract_error(self) -> None:
        document = _v1_synthetic_document("v1-ds")
        typed = provenance.validate_asset_provenance(document)
        self.assertEqual(typed.schema_version, "1.0")

        result = policy.validate_ingestion_declaration(
            "synthetic",
            [{"episode_id": "ep-1", "origin": "synthetic"}],
            provenance_document=document,
            signal_declarations={"action": "recorded"},
        )
        self.assertTrue(result.allowed, result.reasons)

    def test_v2_schema_version_is_rejected_with_contract_gap(self) -> None:
        document = _v2_document("v2-ds")
        with self.assertRaises(provenance.UnsupportedProvenanceProfileError) as caught:
            provenance.validate_asset_provenance(document)
        error = caught.exception
        self.assertEqual(error.profile, "v2")
        self.assertEqual(error.declaration, {"schema_version": "2.0"})
        self.assertIn("v2 provenance contract unavailable", str(error))
        self.assertIn("not registered", str(error))
        self.assertIsInstance(error, ValueError)

        denied = policy.validate_ingestion_declaration(
            "synthetic",
            [{"episode_id": "ep-1", "origin": "synthetic"}],
            provenance_document=document,
            signal_declarations={"action": "estimated"},
        )
        self.assertFalse(denied.allowed)
        self.assertTrue(
            any("v2 provenance contract unavailable" in reason for reason in denied.reasons),
            denied.reasons,
        )

    def test_explicit_v2_profile_declaration_is_rejected(self) -> None:
        document = _v1_synthetic_document("v2-profile-ds")
        document["profile"] = "v2-appendix-c"
        with self.assertRaises(provenance.UnsupportedProvenanceProfileError) as caught:
            provenance.parse_provenance_document(document)
        self.assertEqual(caught.exception.declaration, {"profile": "v2-appendix-c"})

    def test_profile_selector_normalization_fails_closed(self) -> None:
        self.assertEqual(provenance.normalize_provenance_profile(None), "v1")
        self.assertEqual(provenance.normalize_provenance_profile("v1"), "v1")
        self.assertEqual(provenance.normalize_provenance_profile("v2"), "v2")
        self.assertEqual(
            provenance.normalize_provenance_profile("v2-appendix-c"), "v2"
        )
        with self.assertRaises(ValueError):
            provenance.normalize_provenance_profile("v9")


class V2ProfileBoundaryTests(unittest.TestCase):
    def test_v1_upload_still_writes_v1_artifact_without_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            artifact_dir = Path(tmp) / "provenance"
            binding = boundary.validate_upload_declaration(
                "synthetic",
                provenance_json=json.dumps(_v1_synthetic_document("v1-ds")),
                asset_id="v1-ds",
                artifact_dir=artifact_dir,
            )
            self.assertEqual(binding.origin, "synthetic")
            self.assertTrue(Path(binding.provenanceRef).is_file())
            self.assertEqual(
                [path.name for path in artifact_dir.glob("*.json")],
                [f"{binding.provenanceSha256}.json"],
            )
            self.assertEqual(_rejection_files(artifact_dir), [])

    def test_v2_upload_rejection_audits_and_creates_no_v1_artifact(self) -> None:
        document = _v2_document("v2-ds")
        with tempfile.TemporaryDirectory() as tmp:
            artifact_dir = Path(tmp) / "provenance"
            with self.assertRaises(provenance.UnsupportedProvenanceProfileError) as caught:
                boundary.validate_upload_declaration(
                    "synthetic",
                    provenance_json=json.dumps(document),
                    asset_id="v2-ds",
                    artifact_dir=artifact_dir,
                    document_ref="upload:form#provenance_json",
                )
            self.assertIn("v2 provenance contract unavailable", str(caught.exception))
            self.assertEqual(list(artifact_dir.glob("*.json")), [])
            self.assertFalse((artifact_dir / f"{_canonical_digest(document)}.json").exists())

            files = _rejection_files(artifact_dir)
            self.assertEqual(len(files), 1)
            raw = json.loads(files[0].read_text(encoding="utf-8"))
            typed = provenance.validate_provenance_profile_rejection(raw)
            self.assertEqual(typed.profile, "v2")
            self.assertEqual(typed.document_ref, "upload:form#provenance_json")
            self.assertEqual(typed.content_sha256, _canonical_digest(document))
            self.assertEqual(typed.declaration, {"schema_version": "2.0"})
            self.assertIn("v2 provenance contract unavailable", typed.reason)
            self.assertIn("not registered", typed.reason)
            self.assertIsNotNone(datetime.fromisoformat(typed.rejected_at).tzinfo)

    def test_v2_synthetic_declaration_is_not_admitted_by_profile_version(self) -> None:
        document = _v2_document("v2-synthetic")
        with tempfile.TemporaryDirectory() as tmp:
            artifact_dir = Path(tmp) / "provenance"
            with self.assertRaises(provenance.UnsupportedProvenanceProfileError):
                boundary.validate_upload_declaration(
                    "synthetic",
                    provenance_json=json.dumps(document),
                    asset_id="v2-synthetic",
                    artifact_dir=artifact_dir,
                )
            self.assertEqual(list(artifact_dir.glob("*.json")), [])
            self.assertEqual(len(_rejection_files(artifact_dir)), 1)

    def test_repeated_v2_rejection_preserves_prior_audit_history(self) -> None:
        document = _v2_document("v2-repeat")
        with tempfile.TemporaryDirectory() as tmp:
            artifact_dir = Path(tmp) / "provenance"
            for _ in range(2):
                with self.assertRaises(provenance.UnsupportedProvenanceProfileError):
                    boundary.validate_upload_declaration(
                        "synthetic",
                        provenance_json=json.dumps(document),
                        asset_id="v2-repeat",
                        artifact_dir=artifact_dir,
                    )
            files = _rejection_files(artifact_dir)
            self.assertEqual(len(files), 2)
            records = [
                provenance.validate_provenance_profile_rejection(
                    json.loads(path.read_text(encoding="utf-8"))
                )
                for path in files
            ]
            self.assertNotEqual(records[0].record_id, records[1].record_id)
            self.assertEqual(
                {record.content_sha256 for record in records},
                {_canonical_digest(document)},
            )
            self.assertTrue(all(path.is_file() for path in files))

    def test_persist_v2_binding_is_rejected_and_audited(self) -> None:
        document = _v2_document("v2-adopt")
        with tempfile.TemporaryDirectory() as tmp:
            artifact_dir = Path(tmp) / "provenance"
            with self.assertRaises(provenance.UnsupportedProvenanceProfileError):
                boundary.persist_provenance_binding(
                    document,
                    artifact_dir,
                    document_ref="adopt:v2-adopt",
                )
            self.assertEqual(list(artifact_dir.glob("*.json")), [])
            files = _rejection_files(artifact_dir)
            self.assertEqual(len(files), 1)
            record = provenance.validate_provenance_profile_rejection(
                json.loads(files[0].read_text(encoding="utf-8"))
            )
            self.assertEqual(record.document_ref, "adopt:v2-adopt")
            self.assertEqual(record.content_sha256, _canonical_digest(document))


if __name__ == "__main__":
    unittest.main()
