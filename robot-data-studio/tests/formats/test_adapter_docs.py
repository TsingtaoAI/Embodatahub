from __future__ import annotations

import re
from pathlib import Path

from robot_data_studio.formats.contract import (
    CAPABILITY_FIELDS,
    NORMALIZED_METADATA_FIELDS,
)

STUDIO_ROOT = Path(__file__).resolve().parents[2]
DOC_PATH = STUDIO_ROOT / "docs" / "DATASET_ADAPTERS.md"


def test_adapter_guide_covers_contract_fixture_commands_and_checklist() -> None:
    document = DOC_PATH.read_text(encoding="utf-8")
    assert "版本化适配器契约" in document
    assert "失败关闭边界" in document
    assert "新增数据集接入步骤" in document
    assert "验收清单" in document
    assert "≤ 1 人日" in document
    assert "fixture" in document.lower()

    lower_document = document.lower()
    for field in NORMALIZED_METADATA_FIELDS:
        assert field in lower_document
    for field in CAPABILITY_FIELDS:
        assert field in lower_document
    assert "robodojo_demo@1.0" in document
    assert "droid_demo@1.0" in document

    for relative_fixture in (
        "tests/formats/fixtures/robodojo_demo",
        "tests/formats/fixtures/droid_demo",
    ):
        assert relative_fixture in document
        assert (STUDIO_ROOT / relative_fixture).is_dir()

    assert "pytest -q" in document
    test_files = set(re.findall(r"tests/formats/test_[a-z_]+\.py", document))
    for relative_test in test_files:
        assert (STUDIO_ROOT / relative_test).is_file(), relative_test
    assert "tests/formats/test_adapter_contract.py" in test_files
    assert "tests/formats/test_robodojo_adapter.py" in test_files
    assert "tests/formats/test_droid_adapter.py" in test_files
    assert "tests/formats/test_adapter_fail_closed.py" in test_files
    assert "tests/formats/test_new_adapter_onboarding.py" in test_files

    hours = [float(value) for value in re.findall(r"预估\s+([0-9.]+)h", document)]
    assert len(hours) >= 4
    assert sum(hours) <= 8.0

    for readme_name in ("README.md", "README.zh-CN.md"):
        readme = (STUDIO_ROOT / readme_name).read_text(encoding="utf-8")
        assert "docs/DATASET_ADAPTERS.md" in readme
