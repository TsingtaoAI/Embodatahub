"""Contract tests for legacy project artifacts exposed via normalized readers."""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
PACKAGES = REPO_ROOT / "robot-data-studio" / "packages"
FIXTURES = REPO_ROOT / "contracts" / "audit-provenance" / "v1" / "fixtures"
sys.path.insert(0, str(PACKAGES))

from robot_data_studio.audit import events, taxonomy  # noqa: E402

QUALITY_DIR = PACKAGES / "robot_data_studio" / "quality"
LEROBOT_DIR = PACKAGES / "robot_data_studio" / "lerobot"


def _load_module(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


_STUBBED_MODULE_NAMES = (
    "robot_data_studio.quality",
    "robot_data_studio.quality.audit_adapter",
    "robot_data_studio.quality.artifact_reader",
    "robot_data_studio.quality.models",
    "robot_data_studio.quality.store",
    "robot_data_studio.lerobot",
    "robot_data_studio.lerobot.models",
)
_original_modules = {name: sys.modules.get(name) for name in _STUBBED_MODULE_NAMES}

try:
    # The real quality package __init__ imports pydantic, which these contract
    # tests intentionally do not install.  A minimal package shell keeps relative
    # imports working while loading stdlib-only modules from their files.
    quality_pkg = types.ModuleType("robot_data_studio.quality")
    quality_pkg.__path__ = [str(QUALITY_DIR)]
    sys.modules["robot_data_studio.quality"] = quality_pkg

    adapter = _load_module(
        "robot_data_studio.quality.audit_adapter", QUALITY_DIR / "audit_adapter.py"
    )
    reader = _load_module(
        "robot_data_studio.quality.artifact_reader", QUALITY_DIR / "artifact_reader.py"
    )

    placeholder = type("_Placeholder", (), {})
    models_stub = types.ModuleType("robot_data_studio.quality.models")
    for _name in (
        "BudgetContinuation",
        "CleaningConfig",
        "CleaningSummary",
        "CostSettings",
        "EpisodeQualityResult",
        "VlmSettings",
    ):
        setattr(models_stub, _name, placeholder)
    models_stub.SCORER_VERSION = "quality-rules-v3"
    models_stub.utc_now = lambda: "stub"
    sys.modules["robot_data_studio.quality.models"] = models_stub

    lerobot_pkg = types.ModuleType("robot_data_studio.lerobot")
    lerobot_pkg.__path__ = [str(LEROBOT_DIR)]
    sys.modules["robot_data_studio.lerobot"] = lerobot_pkg
    lerobot_models_stub = types.ModuleType("robot_data_studio.lerobot.models")
    lerobot_models_stub.EpisodeSummary = placeholder
    sys.modules["robot_data_studio.lerobot.models"] = lerobot_models_stub

    store = _load_module("robot_data_studio.quality.store", QUALITY_DIR / "store.py")
finally:
    # Keep the stdlib-only stubs local to this module so other suites still see
    # the real pydantic-backed models when pytest collects multiple directories.
    for _name, _original in _original_modules.items():
        if _original is None:
            sys.modules.pop(_name, None)
        else:
            sys.modules[_name] = _original


def _fixture(name: str) -> dict[str, Any]:
    document = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    return document


class ArtifactReaderTests(unittest.TestCase):
    def _cleaning_findings(self) -> tuple[dict[str, Any], list[Any]]:
        payload = _fixture("legacy_cleaning_state.json")
        converted = reader.read_cleaning_state(
            payload,
            project_id="project-legacy",
            run_id="cleaning-legacy",
            dataset_id="dataset-legacy",
            scorer_version=payload["scorer_version"],
        )
        return payload, converted

    def _filter_findings(self) -> list[Any]:
        return reader.read_filter_summary(
            _fixture("legacy_filter_summary.json"),
            project_id="project-legacy",
            run_id="filter-summary",
            dataset_id="project-legacy",
        )

    def test_cleaning_state_returns_one_event_two_legacy_views_and_preserves_originals(
        self,
    ) -> None:
        payload, converted = self._cleaning_findings()
        sources = payload["results"][0]["findings"]

        self.assertEqual(len(converted), 3)
        self.assertEqual(sum(isinstance(item.event, events.AuditEvent) for item in converted), 1)
        self.assertEqual(sum(isinstance(item.event, events.LegacyView) for item in converted), 2)
        for item, source in zip(converted, sources):
            self.assertEqual(item.original, source)

        event = next(item.event for item in converted if isinstance(item.event, events.AuditEvent))
        self.assertEqual(event.code, "freeze")
        self.assertEqual(event.event_id, "evt-legacy-clean-001")
        self.assertEqual(event, events.parse_event_document(sources[0]))

    def test_unknown_code_is_legacy_unclassified(self) -> None:
        _, converted = self._cleaning_findings()
        unknown = next(
            item for item in converted if item.original.get("code") == "future_drift_check"
        )

        self.assertIsInstance(unknown.event, events.LegacyView)
        self.assertIs(
            unknown.event.taxonomy_status, taxonomy.TaxonomyStatus.LEGACY_UNCLASSIFIED
        )
        self.assertEqual(unknown.event.original["code"], "future_drift_check")

    def test_missing_evidence_view_lists_missing_fields(self) -> None:
        _, converted = self._cleaning_findings()
        missing = next(
            item
            for item in converted
            if "without a recorded location" in item.original.get("message", "")
        )

        self.assertIsInstance(missing.event, events.LegacyView)
        self.assertIn("evidence", missing.event.missing_fields)
        self.assertIn("producer", missing.event.missing_fields)

    def test_filter_summary_maps_alias_to_canonical_and_status_only(self) -> None:
        converted = self._filter_findings()

        alias = next(item for item in converted if item.original.get("code") == "time_sync")
        self.assertIsInstance(alias.event, events.AuditEvent)
        self.assertEqual(alias.event.code, "state_action_alignment")
        self.assertEqual(alias.original["code"], "time_sync")
        self.assertTrue(any("time_sync" in note for note in alias.notes), alias.notes)

        status = next(item for item in converted if item.original.get("code") == "video_missing")
        self.assertIsInstance(status.event, events.LegacyView)
        self.assertIs(status.event.taxonomy_status, taxonomy.TaxonomyStatus.STATUS_ONLY)
        self.assertEqual(status.event.missing_fields, ())

    def test_load_filter_summary_artifact_returns_none_for_missing_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "filter_summary.json"
            result = reader.load_filter_summary_artifact(
                missing,
                project_id="project-legacy",
                run_id="filter-summary",
                dataset_id="project-legacy",
            )
        self.assertIsNone(result)

    def test_load_filter_summary_artifact_reads_fixture(self) -> None:
        converted = reader.load_filter_summary_artifact(
            FIXTURES / "legacy_filter_summary.json",
            project_id="project-legacy",
            run_id="filter-summary",
            dataset_id="project-legacy",
        )
        self.assertIsNotNone(converted)
        assert converted is not None
        self.assertEqual(len(converted), 2)

    def test_cleaning_state_store_load_normalized_uses_temp_file(self) -> None:
        payload = _fixture("legacy_cleaning_state.json")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cleaning_state.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            converted = store.CleaningStateStore(path).load_normalized(
                project_id="project-legacy",
                run_id="cleaning-legacy",
                dataset_id="dataset-legacy",
            )
            self.assertIsNotNone(converted)
            assert converted is not None
            self.assertEqual(len(converted), 3)
            self.assertEqual(
                [item.original for item in converted], payload["results"][0]["findings"]
            )
            self.assertIsInstance(converted[0].event, events.AuditEvent)

            missing = store.CleaningStateStore(Path(tmp) / "absent.json").load_normalized(
                project_id="project-legacy",
                run_id="cleaning-legacy",
                dataset_id="dataset-legacy",
            )
            self.assertIsNone(missing)


if __name__ == "__main__":
    unittest.main()
