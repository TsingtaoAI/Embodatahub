"""Contract tests for real-only training manifest binding.

These tests load ``manifest.py`` by file path because the ``training`` package
initializer imports pydantic-dependent modules; pydantic is intentionally not
installed in this contract-test environment.
"""

from __future__ import annotations

import importlib.util
import json
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
PACKAGES = REPO_ROOT / "robot-data-studio" / "packages"
sys.path.insert(0, str(PACKAGES))
MANIFEST_PATH = PACKAGES / "robot_data_studio" / "training" / "manifest.py"

spec = importlib.util.spec_from_file_location("rds_contract_training_manifest", MANIFEST_PATH)
assert spec is not None and spec.loader is not None
manifest = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = manifest
spec.loader.exec_module(manifest)

REAL = "real"
SYNTHETIC = "synthetic"
RECORDED = "recorded"
ESTIMATED = "estimated"
DEFAULT_SIGNALS = ["observation.state", "action"]


def _episode(
    episode_id: str,
    origin: str,
    derivations: dict[str, str] | None = None,
    provenance_hash: str = "a" * 64,
) -> dict[str, Any]:
    return {
        "episode_id": episode_id,
        "origin": origin,
        "provenance_sha256": provenance_hash,
        "signal_derivations": (
            {signal: RECORDED for signal in DEFAULT_SIGNALS}
            if derivations is None
            else derivations
        ),
    }


def _resolver(*records: dict[str, Any]):
    resolved = list(records)

    def resolver(dataset_path: str) -> list[dict[str, Any]]:
        del dataset_path
        return [dict(record) for record in resolved]

    return resolver


class TrainingManifestTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.config_path = self.root / "training.yaml"
        self.dataset_path = self.root / "dataset"
        self.dataset_path.mkdir()
        (self.dataset_path / "data.bin").write_bytes(b"original data")

    def _write_config(
        self, dataset_path: Path | str | None = None, **extra: Any
    ) -> None:
        document: dict[str, Any] = {
            "train": {"dataset_root": str(dataset_path or self.dataset_path)},
        }
        document.update(extra)
        self.config_path.write_text(
            yaml.safe_dump(document, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )

    def _resolve(self, resolver=None):
        return manifest.resolve_manifest(
            self.config_path,
            artifact_root=self.root,
            provenance_resolver=resolver,
        )

    def test_content_changes_change_manifest_digest(self) -> None:
        self._write_config()
        resolver = _resolver(_episode("ep-1", REAL))
        first = self._resolve(resolver)
        (self.dataset_path / "data.bin").write_bytes(b"changed data")
        second = self._resolve(resolver)
        self.assertNotEqual(first.sha256, second.sha256)
        self._write_config(learning_rate=0.1)
        third = self._resolve(resolver)
        self.assertNotEqual(second.sha256, third.sha256)

    def test_unverified_sidecar_does_not_prove_episode_coverage(self) -> None:
        self._write_config()
        (self.dataset_path / "provenance.json").write_text(
            json.dumps({"source": "real", "signals": []}), encoding="utf-8"
        )
        self.assertFalse(manifest.check_real_only(self._resolve()).allowed)

    # 1. 配置指向真实且已解析的数据集 -> 放行
    def test_config_with_real_resolved_dataset_passes(self) -> None:
        self._write_config()
        resolver = _resolver(_episode("ep-1", REAL))
        training_manifest = self._resolve(resolver)

        self.assertEqual(training_manifest.dataset_paths, (str(self.dataset_path),))
        self.assertEqual(
            training_manifest.required_signals, tuple(DEFAULT_SIGNALS)
        )
        self.assertEqual(len(training_manifest.episodes), 1)
        self.assertNotEqual(training_manifest.sha256, "")
        self.assertTrue(manifest.check_real_only(training_manifest).allowed)

    # 2. 配置加载合成/未分类数据集 -> 拒绝(与 project_ids 无关)
    def test_config_loading_synthetic_unclassified_dataset_is_denied(self) -> None:
        self._write_config()
        resolver = _resolver(_episode("synth-1", SYNTHETIC))
        training_manifest = self._resolve(resolver)

        decision = manifest.check_real_only(training_manifest)
        self.assertFalse(decision.allowed)
        self.assertTrue(
            any("origin 'synthetic' is not real" in reason for reason in decision.reasons)
        )

        # 没有 provenance 时默认 unclassified, 同样不能进入真实训练。
        unresolved = self._resolve(None)
        unresolved_decision = manifest.check_real_only(unresolved)
        self.assertFalse(unresolved_decision.allowed)
        self.assertTrue(
            any(
                "legacy unclassified origin is not real" in reason
                for reason in unresolved_decision.reasons
            )
        )

    # 3. 必需信号 estimated/distilled -> 拒绝
    def test_config_with_estimated_required_signal_is_denied(self) -> None:
        self._write_config()
        derivations = {signal: RECORDED for signal in DEFAULT_SIGNALS}
        derivations["action"] = ESTIMATED
        training_manifest = self._resolve(_resolver(_episode("ep-1", REAL, derivations)))

        decision = manifest.check_real_only(training_manifest)
        self.assertFalse(decision.allowed)
        self.assertTrue(
            any("'estimated' is not allowed" in reason for reason in decision.reasons)
        )

    # 3b. 配置覆盖 required_signals -> 按覆盖后的信号门禁
    def test_required_signals_override_from_config_is_enforced(self) -> None:
        self._write_config(required_signals=["action"])
        training_manifest = self._resolve(
            _resolver(_episode("ep-1", REAL, {"action": RECORDED}))
        )

        self.assertEqual(training_manifest.required_signals, ("action",))
        self.assertTrue(manifest.check_real_only(training_manifest).allowed)

        self._write_config(signals=["observation.state"])
        missing = self._resolve(
            _resolver(_episode("ep-1", REAL, {"action": RECORDED}))
        )
        decision = manifest.check_real_only(missing)
        self.assertFalse(decision.allowed)
        self.assertTrue(
            any("required signal derivation is unknown" in reason for reason in decision.reasons)
        )

    # 4. provenance 改变 -> 哈希改变, verify_manifest_binding 能发现
    def test_manifest_hash_changes_with_provenance_and_binding_detects_it(self) -> None:
        self._write_config()
        first = self._resolve(_resolver(_episode("ep-1", REAL, provenance_hash="a" * 64)))
        second = self._resolve(_resolver(_episode("ep-1", REAL, provenance_hash="b" * 64)))

        self.assertNotEqual(first.sha256, second.sha256)
        manifest.persist_manifest(first, self.root)

        # 原绑定仍然有效; 新清单找不到自己的绑定文件。
        self.assertTrue(manifest.verify_manifest_binding(first, self.root).allowed)
        changed = manifest.verify_manifest_binding(second, self.root)
        self.assertFalse(changed.allowed)
        self.assertTrue(any("not found" in reason for reason in changed.reasons))

        # 即便强行改写第一份绑定文件, 重算摘要也不会匹配。
        first_path = self.root / "training" / "manifests" / f"{first.sha256}.json"
        first_path.chmod(stat.S_IRUSR | stat.S_IWUSR)
        first_path.write_text(json.dumps(second.to_dict()), encoding="utf-8")
        tampered = manifest.verify_manifest_binding(first, self.root)
        self.assertFalse(tampered.allowed)
        self.assertTrue(
            any(
                "does not match" in reason or "differs" in reason
                for reason in tampered.reasons
            )
        )

    # 5. 持久化写入不可变 JSON
    def test_persist_manifest_writes_immutable_json(self) -> None:
        self._write_config()
        training_manifest = self._resolve(_resolver(_episode("ep-1", REAL)))
        target = manifest.persist_manifest(training_manifest, self.root)

        self.assertEqual(
            target,
            self.root / "training" / "manifests" / f"{training_manifest.sha256}.json",
        )
        self.assertTrue(target.is_file())
        self.assertFalse(target.stat().st_mode & stat.S_IWUSR)
        payload = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(payload["sha256"], training_manifest.sha256)
        self.assertEqual(payload["dataset_paths"], [str(self.dataset_path)])
        self.assertEqual(payload["required_signals"], DEFAULT_SIGNALS)

    # 6. project_ids 不参与输入选择: resolver 只看配置路径
    def test_project_ids_do_not_affect_manifest_resolution(self) -> None:
        self._write_config("/some/actual/dataset")
        misleading_ids = ["real-project"]
        resolver_calls: list[str] = []

        def resolver(dataset_path: str) -> list[dict[str, Any]]:
            resolver_calls.append(dataset_path)
            return [_episode("synth-1", SYNTHETIC)]

        training_manifest = manifest.resolve_manifest(
            self.config_path,
            artifact_root=self.root,
            provenance_resolver=resolver,
        )

        # 没有任何 project_ids 进入清单或解析器, 因此真实的合成来源不会被误导。
        self.assertEqual(resolver_calls, ["/some/actual/dataset"])
        self.assertEqual(training_manifest.dataset_paths, ("/some/actual/dataset",))
        self.assertNotIn("project_ids", manifest.__dict__)
        self.assertFalse(manifest.check_real_only(training_manifest).allowed)
        del misleading_ids

    # 7. 递归收集常见 dataset/data 键
    def test_collects_dataset_paths_recursively_from_common_keys(self) -> None:
        document = {
            "train": {
                "dataset": "/data/a",
                "nested": {
                    "datasets": ["/data/b", {"data_path": "/data/c"}],
                    "ignored": "not a dataset key",
                },
            },
            "data_root": "/data/root",
        }
        self.config_path.write_text(yaml.safe_dump(document), encoding="utf-8")
        training_manifest = self._resolve(_resolver())

        self.assertEqual(
            training_manifest.dataset_paths,
            ("/data/root", "/data/a", "/data/b", "/data/c"),
        )


if __name__ == "__main__":
    unittest.main()
