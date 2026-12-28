# Collection task flow

Collection tasks give each imported dataset a stable Project, Mission, task, and
Dataset identity. A Dataset starts as `draft`; RDS quality pages only accept it
after the task finalization checks pass and the Dataset becomes `ready`.

## User flow

1. Select an existing Project or create one in the main-site collection wizard.
2. For a local folder, the browser reads the relative path and byte-size
   manifest before creating the task. For an open-dataset download, RDS scans
   the completed job output and returns the manifest before task creation.
3. The main site creates a task-specific Mission, CollectionTask, and Draft
   Dataset. Upload sources transfer files directly to object storage using
   resumable multipart uploads. Open-dataset sources keep their server-side
   path and do not copy the data.
4. RDS checks the materialized dataset with the registered format adapter and
   compares its manifest with the selected manifest. The main site checks the
   task declaration and stored upload objects before making the Dataset ready.
5. The wizard opens the quality workbench with the stable task UUID.

## API boundaries

The main-site NestJS API owns Project, Mission, CollectionTask, Dataset state,
authorization, idempotency, upload sessions, object-storage validation, and the
final `draft` to `ready` transition. Its routes are:

- `POST /rds/collection-tasks` — create or return an idempotent task draft.
- `POST /rds/collection-tasks/:taskUuid/upload-session` — create or resume a
  multipart session and issue scoped temporary credentials.
- `PATCH /rds/collection-tasks/:taskUuid/upload-progress` — persist completed
  parts and per-file upload state.
- `POST /rds/collection-tasks/:taskUuid/{pause-upload,resume-upload,cancel-upload}`
  — control the upload session.
- `POST /rds/collection-tasks/:taskUuid/finalize` — validate and publish the
  ready Dataset.

RDS exposes `GET /api/collection/source-types`, `POST /api/collection/prepare`,
and the task orchestration routes under `/api/collection-tasks`. `upload`,
`server_path`, and `open_dataset` adapters live in
`packages/robot_data_studio/collection/adapters.py`. Each adapter returns a
normalized manifest and format identity; format probing and metadata come from
the existing `FormatRegistry`.

## Adding a source adapter

Register a source description in `collection/registry.py`, implement its
`prepare()` contract in `collection/adapters.py`, and add it to the API's
`collection_adapters` map in `apps/api/main.py`. The adapter must validate its
input boundary, reject unsafe relative paths, return regular-file paths and
sizes, and use the format registry rather than guessing a format. Sources that
copy data must also compare the materialized manifest against the manifest
captured before transfer. Sources that reuse a server-side directory should
retain its canonical path and must not silently copy it.

## Legacy datasets and migrations

The migration creates legacy CollectionTask records for existing RDS datasets
and links each dataset to its task. Legacy task archive Mission binding is
lazy: RDS reuses the Mission recorded in the old archive state when possible;
otherwise the main site creates a compatibility Mission in the same Project.
The migration's `down` path removes the new task relation and table. Before
deploying it, back up the database and use the normal backend migration command
for the target environment; validate both `up` and `down` against a disposable
database before production use.

## Local verification

From the repository root, focused checks for this flow are:

```bash
./node_modules/.bin/jest --runInBand --forceExit --runTestsByPath \
  backend/tests/rds/collection-task-init.test.ts \
  backend/tests/rds/collection-task-migration.test.ts
cd robot-data-studio
pytest -q tests/test_collection_sources.py
```

The main-site and RDS services must both be running with the same authentication
cookies and configured object storage for browser upload and quality-workbench
navigation to work end to end.
