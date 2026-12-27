"""Validate local candidate sample paths, sizes, and SHA-256 digests."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any


DEFAULT_MANIFEST = Path(__file__).resolve().parents[1] / "docs" / "candidate-sample-inventory.json"
DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[2]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate(manifest_path: Path, repo_root: Path) -> list[str]:
    data: dict[str, Any] = json.loads(manifest_path.read_text(encoding="utf-8"))
    errors: list[str] = []
    for candidate in data.get("candidates", []):
        candidate_id = candidate.get("id", "unknown")
        for record in candidate.get("files", []):
            relative_path = Path(record["path"])
            if relative_path.is_absolute() or ".." in relative_path.parts:
                errors.append(f"{candidate_id}: unsafe path {relative_path}")
                continue
            path = (repo_root / relative_path).resolve()
            if not path.is_relative_to(repo_root.resolve()):
                errors.append(f"{candidate_id}: path escapes repository: {relative_path}")
                continue
            if not path.is_file():
                errors.append(f"{candidate_id}: missing file {relative_path}")
                continue
            actual_size = path.stat().st_size
            if actual_size != record["size_bytes"]:
                errors.append(
                    f"{candidate_id}: size mismatch for {relative_path}: "
                    f"expected {record['size_bytes']}, got {actual_size}"
                )
            actual_digest = sha256(path)
            if actual_digest != record["sha256"]:
                errors.append(f"{candidate_id}: SHA-256 mismatch for {relative_path}")

    print(
        json.dumps(
            {
                "manifest": str(manifest_path),
                "candidate_count": len(data.get("candidates", [])),
                "file_count": sum(len(candidate.get("files", [])) for candidate in data.get("candidates", [])),
                "errors": errors,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--repo-root", type=Path, default=DEFAULT_REPO_ROOT)
    args = parser.parse_args()
    return 1 if validate(args.manifest, args.repo_root) else 0


if __name__ == "__main__":
    raise SystemExit(main())
