# API Documentation

For each entity, the API provides a named controller, thus all requests are grouped by entity. The API follows the
RESTful API design principles.

Available Modules are:

<ApiModulesTable />

::: warning

The API is not designed to be accessed directly, but rather through the Python package, CLI or via the frontend. If you
want to access it directly, you need to pass a valid `Cookie` header and set the `kleinkram-client-version` header to the
same version as the backend is running.

The latter allows us to display depreciation warnings for outdated client packages.

Example:

```bash
curl 'http://localhost:3000/user/me' \
  -H 'Accept: application/json, text/plain, */*' \
  -H 'Kleinkram-Client-Version: 0.50.0' \
  -b 'authtoken=...; refreshtoken=...'
```

### API Key Authentication

For programmatic access, you can use an API key. Pass it in the `x-api-key` header.

```bash
curl 'http://localhost:3000/user/me' \
  -H 'x-api-key: YOUR_API_KEY' \
  -H 'Kleinkram-Client-Version: 0.50.0'
```

::: tip

**Exception:** The `/api/health` endpoint does not require a kleinkram client version header.

:::

## RDS Provenance

`GET /rds/datasets/{uuid}/provenance` returns stored provenance for each episode in an RDS dataset. The caller must be signed in and have read access to the dataset's project.

Optional query parameters:

| Parameter | Values | Meaning |
| --- | --- | --- |
| `source` | `real`, `synthetic`, `mixed`, `unclassified` | Keep episodes with this declared source. |
| `fidelityStatus` | `recorded`, `unavailable`, `unverified`, `unrecorded` | Keep episodes with this fidelity status. |
| `grade` | `real_only`, `synthetic_only` | Must match the project's synchronized authorization grade. If omitted, the project grade is applied automatically. |

The response contains `datasetUuid`, `authorizationGrade`, `excludedEpisodeCount`, and an `episodes` array. Each episode includes its `origin`, provenance reference and SHA-256, fidelity value/status/reason, `provenanceStatus`, and a `signals` array. Each signal entry has `signal`, `source`, `derivation`, and `reference`. `excludedEpisodeCount` counts episodes hidden by the project authorization grade; query filters do not change this count.

Records written before provenance fields were introduced are returned as `origin: "unclassified"`, `provenanceStatus: "unclassified"`, and `fidelityStatus: "unrecorded"`. The endpoint does not infer provenance for those records.

Errors: `400` for an unsupported source or fidelity filter, `401` when not signed in, `403` without project read access or when the requested grade/source is outside project authorization, and `404` when the dataset does not exist.

## RDS Project Datasets

`GET /rds/projects/{projectUuid}/datasets` returns dataset summaries visible under the project's synchronized authorization grade. Optional query parameters are `source` (`real`, `synthetic`, `mixed`, `unclassified`), `fidelityStatus` (`recorded`, `unavailable`, `unverified`, `unrecorded`), `grade` (`real_only`, `synthetic_only`), `scene`, and `task`. `origin` is accepted as an alias for `source`. A supplied grade must match the project grade; when omitted, the project grade is applied automatically. The response excludes episodes outside the grade, and summaries include `authorizationGrade` and `excludedEpisodeCount` when a grade is configured.

Errors: `400` for unsupported source or fidelity values, `401` when not signed in, `403` without project read access or when the requested grade/source is outside project authorization, and `404` when the project does not exist.

RDS records keep two project identifiers distinct: `projectUuid` is the main-site project UUID used for ownership and access checks; `rdsProjectId` is the RDS project identifier used to read its archive state and budget events. RDS creates or updates these through `/rds/datasets` and `/rds/datasets/{uuid}/results`. Result writeback persists the per-episode source, provenance document snapshot, review trace and cost fields; historical rows are not inferred or backfilled.

The RDS project authorization grade is synchronized to the main site with `POST /rds/projects/{projectUuid}/authorization-grade` and `{ "grade": "real_only" | "synthetic_only" }`. This route is admin-only. The RDS workbench calls it after a confirmed project authorization change; main-site dataset, provenance, cost and archive reads apply the stored project grade. The caller cannot use the optional `grade` query to broaden that scope.

## RDS Archive Bundles

`GET /rds/projects/{projectUuid}/archive-bundles` lists archive metadata for episodes visible under the project's authorization grade. Each item includes `bundleId` (`{datasetUuid}~{episodeIndex}`), `datasetUuid`, `episodeIndex`, `status`, `archiveStatus`, `bundleRef`, `bundleSha256`, `missingMembers`, and `error`. `status` reports bundle completeness (`complete`, `incomplete`, or `legacy_unverified`); `archiveStatus` reports the archive record state.

`GET /rds/archive-bundles/{bundleId}/download` streams a ZIP archive and records a successful download in the access audit. Downloads are available only for episodes allowed by the project grade and bundles accepted by the RDS archive service. Incomplete or legacy-unverified bundles are not downloadable.

For both endpoints, `401` means the caller is not signed in and `403` means project access is denied; the download endpoint also returns `403` for an invalid bundle identifier or an episode outside the project grade. `404` means the project, dataset, or bundle does not exist. `409` means archive state is unavailable or the bundle cannot be downloaded in its current state.

## RDS Project Costs

`GET /rds/projects/{projectUuid}/costs` returns costs for episodes visible under the project's authorization grade. The response contains `authorizationGrade`, per-episode `cost` and `costSource`, totals (`projectTotal`, `measured`, `estimated`, `unrecordedCount`), `calibrationStatus`, `calibrationErrorMargin`, and `budgetEvents`. `costSource` is `measured`, `estimated`, or `unrecorded`; unrecorded costs have a `null` cost and are not treated as zero in the totals. `projectTotal` is the sum of recorded measured and estimated costs. The current report is `uncalibrated` with a `null` error margin until calibration evidence is available. Budget events are returned from RDS and include its pause/continue history when present.

Errors: `401` when not signed in, `403` without project read access, `404` when the project does not exist, and `409` when RDS budget history is unavailable.
