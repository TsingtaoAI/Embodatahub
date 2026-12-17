"""Contract tests for archive idempotency with provenance and quality version."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "robot-data-studio" / "packages"))

try:
    # Prefer the public re-export when pydantic is installed.
    from robot_data_studio.projects.archive_state import archive_idempotent
except ImportError:
    # The decision itself is stdlib-only; this environment omits pydantic.
    from robot_data_studio.projects.archive_idempotency import archive_idempotent

CURRENT: dict[str, Any] = {
    "status": "archived",
    "mission_uuid": "mission-1",
    "source_updated_at": "2026-01-01T00:00:00+00:00",
    "provenanceSha256": "hash-1",
    "qualityVersion": "scorer-1",
    "bundle_sha256": "bundle-1",
}


def _previous(**overrides: Any) -> dict[str, Any]:
    record = dict(CURRENT)
    record.update(overrides)
    return record


class ArchiveIdempotencyTests(unittest.TestCase):
    def test_unchanged_provenance_and_quality_are_idempotent(self) -> None:
        self.assertTrue(archive_idempotent(_previous(), CURRENT))

    def test_missing_previous_requires_archive(self) -> None:
        self.assertFalse(archive_idempotent(None, CURRENT))

    def test_quality_version_change_forces_rearchive(self) -> None:
        previous = _previous(qualityVersion="scorer-0")
        self.assertFalse(archive_idempotent(previous, CURRENT))

    def test_provenance_hash_change_forces_rearchive(self) -> None:
        previous = _previous(provenanceSha256="hash-0")
        self.assertFalse(archive_idempotent(previous, CURRENT))

    def test_bundle_digest_change_forces_rearchive(self) -> None:
        previous = _previous(bundle_sha256="bundle-0")
        self.assertFalse(archive_idempotent(previous, CURRENT))

    def test_legacy_null_bundle_digest_forces_rearchive(self) -> None:
        previous = _previous(bundle_sha256=None)
        self.assertFalse(archive_idempotent(previous, CURRENT))

    def test_legacy_null_hash_vs_new_hash_forces_rearchive(self) -> None:
        previous = _previous(provenanceSha256=None)
        self.assertFalse(archive_idempotent(previous, CURRENT))

    def test_legacy_null_quality_version_vs_new_forces_rearchive(self) -> None:
        previous = _previous(qualityVersion=None)
        self.assertFalse(archive_idempotent(previous, CURRENT))

    def test_new_null_against_old_value_forces_rearchive(self) -> None:
        current = dict(CURRENT, provenanceSha256=None, qualityVersion=None)
        self.assertFalse(archive_idempotent(_previous(), current))

    def test_both_legacy_null_fields_remain_idempotent(self) -> None:
        previous = _previous(provenanceSha256=None, qualityVersion=None)
        current = dict(CURRENT, provenanceSha256=None, qualityVersion=None)
        self.assertTrue(archive_idempotent(previous, current))

    def test_status_mission_and_timestamp_still_gate_idempotency(self) -> None:
        for overrides in (
            {"status": "failed"},
            {"mission_uuid": "mission-2"},
            {"source_updated_at": "2026-01-02T00:00:00+00:00"},
        ):
            with self.subTest(overrides=overrides):
                self.assertFalse(archive_idempotent(_previous(**overrides), CURRENT))


if __name__ == "__main__":
    unittest.main()
