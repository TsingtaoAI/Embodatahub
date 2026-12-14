"""Contract tests for HDF5 provenance attributes and legacy compatibility."""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
PACKAGES = REPO_ROOT / "robot-data-studio" / "packages"
sys.path.insert(0, str(PACKAGES))

# The formats package __init__ imports h5py; load the pure decision module by
# path so the attribute decision stays testable without optional dependencies.
_HELPER_PATH = PACKAGES / "robot_data_studio" / "formats" / "provenance_attrs.py"
_spec = importlib.util.spec_from_file_location("rds_hdf5_provenance_attrs", _HELPER_PATH)
assert _spec is not None and _spec.loader is not None
_helper = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_helper)
hdf5_provenance_attrs = _helper.hdf5_provenance_attrs
hdf5_dataset_provenance_attrs = _helper.hdf5_dataset_provenance_attrs

try:
    import h5py  # noqa: F401

    H5PY_AVAILABLE = True
except ImportError:
    H5PY_AVAILABLE = False


def _record(origin: str, **overrides: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "origin": origin,
        "provenance_ref": "provenance/asset.json",
        "provenance_sha256": "sha256-abc123",
    }
    record.update(overrides)
    return record


class HDF5ProvenanceAttrTests(unittest.TestCase):
    def test_without_provenance_preserves_legacy_decision(self) -> None:
        self.assertEqual(hdf5_provenance_attrs(None), {})

    def test_real_sets_boolean_sim_false(self) -> None:
        attrs = hdf5_provenance_attrs(_record("real"))
        self.assertEqual(attrs["asset_source"], "real")
        self.assertIs(attrs["sim"], False)
        self.assertEqual(attrs["provenance_ref"], "provenance/asset.json")
        self.assertEqual(attrs["provenance_sha256"], "sha256-abc123")

    def test_synthetic_sets_boolean_sim_true(self) -> None:
        attrs = hdf5_provenance_attrs(_record("synthetic"))
        self.assertEqual(attrs["asset_source"], "synthetic")
        self.assertIs(attrs["sim"], True)

    def test_mixed_omits_sim(self) -> None:
        attrs = hdf5_provenance_attrs(_record("mixed"))
        self.assertEqual(attrs["asset_source"], "mixed")
        self.assertNotIn("sim", attrs)

    def test_unclassified_omits_sim(self) -> None:
        attrs = hdf5_provenance_attrs(_record("unclassified"))
        self.assertEqual(attrs["asset_source"], "unclassified")
        self.assertNotIn("sim", attrs)

    def test_missing_or_unknown_origin_fails_closed_as_unclassified(self) -> None:
        for record in ({}, _record("unexpected"), _record("")):
            with self.subTest(record=record):
                attrs = hdf5_provenance_attrs(record)
                self.assertEqual(attrs["asset_source"], "unclassified")
                self.assertNotIn("sim", attrs)

    def test_null_reference_and_hash_are_not_emitted(self) -> None:
        attrs = hdf5_provenance_attrs(
            _record("real", provenance_ref=None, provenance_sha256=None)
        )
        self.assertNotIn("provenance_ref", attrs)
        self.assertNotIn("provenance_sha256", attrs)
        self.assertIs(attrs["sim"], False)

    def test_boolean_sim_required_rejects_mixed_and_unclassified(self) -> None:
        for origin in ("mixed", "unclassified"):
            with self.subTest(origin=origin):
                with self.assertRaises(ValueError):
                    hdf5_provenance_attrs(_record(origin), require_boolean_sim=True)

    def test_boolean_sim_required_accepts_real_and_synthetic(self) -> None:
        for origin in ("real", "synthetic"):
            with self.subTest(origin=origin):
                attrs = hdf5_provenance_attrs(_record(origin), require_boolean_sim=True)
                self.assertIn("sim", attrs)

    @unittest.skipUnless(H5PY_AVAILABLE, "h5py is not installed")
    def test_writer_applies_provenance_attributes_to_file(self) -> None:
        from robot_data_studio.formats.hdf5 import write_act_hdf5

        frame = SimpleNamespace(
            action=[0.1, 0.2], observation_state=[0.3, 0.4], timestamp=0.0
        )

        class _Adapter:
            @staticmethod
            def read_episode_frames(episode_index: int) -> list[Any]:
                return [frame]

            @staticmethod
            def metadata() -> Any:
                return SimpleNamespace(format="act_hdf5")

        with tempfile.TemporaryDirectory() as tmp:
            output = write_act_hdf5(
                _Adapter(),
                [0],
                Path(tmp) / "episode.hdf5",
                provenance=_record("synthetic", provenance_document={"source": "synthetic"}),
            )
            with h5py.File(output, "r") as file:
                self.assertEqual(file.attrs["asset_source"], "synthetic")
                self.assertEqual(bool(file.attrs["sim"]), True)
                self.assertEqual(file.attrs["provenance_sha256"], "sha256-abc123")
                self.assertEqual(file.attrs["provenance_ref"], "#/attrs/provenance_json")
                self.assertEqual(json.loads(file.attrs["provenance_json"])["source"], "synthetic")
                self.assertIn("action", file)
                self.assertIn("observations/qpos", file)

            legacy = write_act_hdf5(_Adapter(), [0], Path(tmp) / "legacy.hdf5")
            with h5py.File(legacy, "r") as file:
                self.assertNotIn("sim", file.attrs)
                self.assertNotIn("asset_source", file.attrs)


class HDF5DatasetProvenanceAttrTests(unittest.TestCase):
    def test_without_records_emits_nothing(self) -> None:
        self.assertEqual(hdf5_dataset_provenance_attrs([]), {})
        self.assertEqual(hdf5_dataset_provenance_attrs([None]), {})

    def test_a_missing_record_next_to_a_declared_one_counts_as_unclassified(self) -> None:
        attrs = hdf5_dataset_provenance_attrs([_record("real"), None])
        self.assertEqual(attrs["asset_source"], "mixed")
        self.assertNotIn("sim", attrs)
        self.assertNotIn("provenance_sha256", attrs)

    def test_one_shared_origin_is_kept_with_reference_and_sim(self) -> None:
        attrs = hdf5_dataset_provenance_attrs([_record("real"), _record("real")])
        self.assertEqual(attrs["asset_source"], "real")
        self.assertIs(attrs["sim"], False)
        self.assertEqual(attrs["provenance_sha256"], "sha256-abc123")

    def test_differing_origins_make_the_dataset_mixed(self) -> None:
        attrs = hdf5_dataset_provenance_attrs([_record("real"), _record("synthetic")])
        self.assertEqual(attrs["asset_source"], "mixed")
        self.assertNotIn("sim", attrs)

    def test_differing_references_are_not_carried_on_the_root(self) -> None:
        attrs = hdf5_dataset_provenance_attrs(
            [
                _record("real", provenance_sha256="a" * 64),
                _record("real", provenance_sha256="b" * 64),
            ]
        )
        self.assertEqual(attrs["asset_source"], "real")
        self.assertNotIn("provenance_sha256", attrs)
        self.assertNotIn("provenance_ref", attrs)

    def test_unknown_origin_counts_as_unclassified_and_omits_sim(self) -> None:
        attrs = hdf5_dataset_provenance_attrs([{"origin": "unexpected"}])
        self.assertEqual(attrs["asset_source"], "unclassified")
        self.assertNotIn("sim", attrs)

    def test_boolean_sim_required_rejects_mixed_merged_export(self) -> None:
        with self.assertRaises(ValueError):
            hdf5_dataset_provenance_attrs(
                [_record("real"), _record("synthetic")], require_boolean_sim=True
            )


if __name__ == "__main__":
    unittest.main()
