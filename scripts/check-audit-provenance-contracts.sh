#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

echo "== shared JSON Schema fixtures (v1) =="
python3 contracts/audit-provenance/v1/validate_fixtures.py

echo "== shared JSON Schema fixtures (v2 repo-owned profile) =="
python3 contracts/audit-provenance/v2/validate_fixtures.py

echo "== Python domain, adapters, policy and boundary tests =="
PYTHONPYCACHEPREFIX=/tmp/rds_pycache python3 -m unittest discover -s robot-data-studio/tests/contracts -v

echo "== main-site TypeScript validator fixtures =="
node --experimental-strip-types --test backend/tests/provenance/validate-fixtures.ts

echo "== OpenSpec capability validation =="
openspec validate dataset-provenance-governance --strict --no-interactive
openspec validate quality-audit-events --strict --no-interactive
