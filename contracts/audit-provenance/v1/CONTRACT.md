# Audit / provenance contract v1

## Normative ownership

- `openspec/changes/define-audit-provenance-contracts/specs/quality-audit-events/spec.md` owns `AuditEvent`, evidence variants, `EventProducer`, the canonical registry, aliases, status-only values and the legacy view.
- `openspec/changes/define-audit-provenance-contracts/specs/dataset-provenance-governance/spec.md` owns `AssetProvenance`, `SignalProvenance`, `MixedExportAudit`, the origin field mapping and the isolation gates.
- The JSON Schemas, fixtures and this directory are derived language-neutral artifacts. Python domain logic lives in `robot_data_studio/audit/`; legacy conversion stays in producer adapters.
- `openspec/changes/define-audit-provenance-contracts/contract-v1.md` is non-normative; it is a reading aid only and must not override either spec delta.
- `contracts/audit-provenance/v2/` defines a separate repo-owned strict profile; it does not replace v1 and makes no external Appendix C conformance claim.

## Dependency direction

`spec deltas` → `schemas + fixtures` → `stdlib-only Python audit domain` → `boundary adapters (ingestion, export, archive, API)`.

- `audit.events` imports only stdlib and `audit.taxonomy`; it never imports api, storage, UI, provenance or training modules.
- `audit.provenance` imports only stdlib; it never imports persistence, api, UI, training or event modules.
- Boundaries validate external input once and delegate inward. Cross-field rules JSON Schema cannot express (ordered bounds, matching episode targets, unique signal paths, count sums and proportions) are checked identically by `validate_fixtures.py` and the Python domain validators.

## Frozen cross-boundary field mapping

| concept                  | provenance artifact    | RDS API / DTO / entity           | archive metadata                       | HDF5 attribute                    |
| ------------------------ | ---------------------- | -------------------------------- | -------------------------------------- | --------------------------------- |
| asset origin             | `source`               | `origin`                         | `origin`                               | `asset_source`                    |
| provenance reference     | artifact/ref field     | `provenanceRef`                  | `provenance_ref`                       | `provenance_ref`                  |
| provenance content hash  | `sha256`               | `provenanceSha256`               | `provenance_sha256`                    | `provenance_sha256`               |
| signal derivation        | `signals[].derivation` | resolved through `provenanceRef` | `provenance_ref` + `provenance_sha256` | resolved through `provenance_ref` |
| cleaning decision origin | —                      | `source` stays `auto` / `manual` | `source` unchanged                     | —                                 |

New writes declare `real`, `synthetic` or `mixed`; `unclassified` is a legacy read representation only. Artifact and archive names are snake_case; RDS API names are camelCase.

Event DOCX 3.1 adapter mapping: `type` → `category` (`instruction_mismatch` → `instruction_problem`); `start_ts` / `end_ts` → `start_seconds` / `end_seconds`; `source` → `producer.kind`; `model` → `producer.model_name`; `prompt_version` → `producer.prompt_version`; frame `ts` / `uri` → `timestamp_seconds` / `artifact_ref`; signal `field` / `range` → `interval.signal` / `start_seconds` / `end_seconds`. v1 adds `producer.model_version`; it is never invented from a DOCX example.
