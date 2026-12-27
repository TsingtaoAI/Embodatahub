# Main Site RDS Provenance

RDS writes each episode's provenance declaration and signal-level provenance document to the main site's `rds_cleaning_result` record. The main site stores a document snapshot so its API does not need to read files from the RDS container's artifact volume.

## Stored fields

| Field | Meaning |
| --- | --- |
| `origin` | Episode source: `real`, `synthetic`, or `mixed`. |
| `provenanceRef` | Reference to the provenance artifact. |
| `provenanceSha256` | SHA-256 of the provenance artifact. |
| `provenanceDocument` | Nullable JSON snapshot containing the episode's signal declarations. |
| `fidelityValue` | Nullable fidelity score from 0 to 1. |
| `fidelityStatus` | `recorded`, `unavailable`, or `unverified` when declared. |
| `fidelityReason` | Optional explanation, required when status is `unavailable`. |

Historical rows are not backfilled. Reads represent a missing source as `unclassified` and missing fidelity status as `unrecorded`; missing signal declarations remain unclassified. These values describe missing records and do not infer that the data is real or recorded.

## Query API

The main site exposes:

```http
GET /rds/datasets/{uuid}/provenance
```

The request must be authenticated and the caller must have read access to the dataset's project. Optional query parameters are `source` (`real`, `synthetic`, `mixed`, `unclassified`) and `fidelityStatus` (`recorded`, `unavailable`, `unverified`, `unrecorded`). When both are supplied, both filters apply.

The response contains `datasetUuid` and an `episodes` array. Each episode includes its index, source, provenance reference/hash, fidelity fields, `provenanceStatus`, and `signals`. Each signal entry contains `signal`, `source`, `derivation`, and `reference`.

The endpoint returns `400` for an unsupported filter value, `401` when the caller is not signed in, `403` when project read access is missing, and `404` for an unknown dataset.

## Database migrations

The main site adds these columns through reversible TypeORM migrations:

- `1770000000004-add-rds-cleaning-provenance-fidelity-fields` adds the nullable source, provenance reference/hash, and fidelity fields plus the source/fidelity lookup index.
- `1770000000005-add-rds-cleaning-provenance-document` adds the nullable JSON document snapshot.

Apply pending migrations with the main site's standard migration command. To revert both migrations, run `migration:revert` twice so the document column is dropped before the other fields and index. A rollback deletes values stored in the added columns; back up any values that need to be retained.
