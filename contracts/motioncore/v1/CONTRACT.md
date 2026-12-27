# MotionCore HTTP contract v1

This is the proposed RDS client contract. The external service provider has not
confirmed it yet; see `confirmation.json`. Production integration must remain
unavailable until that record is completed from written provider confirmation.

## Endpoints

- `POST /v1/tasks`: submit `{client_task_id, scope, pipeline, inputs}`.
- `GET /v1/tasks/{id}`: return `{task_id, state, progress, error, artifacts}`.
- `GET /v1/tasks?client_task_id={client_task_id}`: look up the task created for
  a client task id, returning the same task status shape or HTTP 404 when no
  task exists for that id.
- `POST /v1/tasks/{id}/cancel`: send `{actor, reason}` for audit and return
  `{task_id, state}`.
- `GET /v1/tasks/{id}/artifacts/{artifact_id}`: return artifact bytes with a
  SHA-256 or metadata containing its SHA-256, media type and size.

Requests use `Authorization: Bearer <credential>` and
`Idempotency-Key: <client_task_id>`. Credentials must not be written to logs,
responses or artifacts. Task states are `queued`, `running`, `succeeded`,
`failed` and `cancelled`; terminal states do not transition further. Allowed
transitions are `queued -> running|cancelled|failed` and
`running -> succeeded|failed|cancelled`.

`GET`, cancel and artifact requests retry only after timeout or 5xx, at most
three attempts with bounded backoff. `POST /v1/tasks` sends
`Idempotency-Key: <client_task_id>` and retries after timeout or 5xx only with
that same key, at most three attempts with bounded backoff. After any
ambiguous submission outcome (timeout or 5xx) the client queries
`GET /v1/tasks?client_task_id={client_task_id}` before resubmitting: a found
task is returned instead of creating another, a 404 allows resubmission with
the same key, and a failed lookup is reported as `ambiguous_submission` with
no resubmission, so duplicate tasks or costs are not created. 4xx responses
are not retried. Unknown states and malformed responses are protocol errors.
The schema files in this directory define the request and response payloads;
exact provider URL, authentication details, state semantics and artifact
delivery remain pending external confirmation.

## Registered derived signals

RDS accepts imported derived signals through project-scoped endpoints:

- `POST /api/projects/{project_id}/motioncore/signals` registers an `mc.*`
  signal name, value type and derivation.
- `GET /api/projects/{project_id}/motioncore/signals` lists registrations.
- `POST /api/projects/{project_id}/motioncore/signals/import` imports all
  declared signal values for one episode with provenance and mode.
- `GET /api/projects/{project_id}/episodes/{episode_index}/motioncore/signals`
  reads stored values and lineage. LeRobot episode frames expose the same
  values under `derived_signals`, separate from recorded state and action.

An import is rejected as a whole if a field is unregistered, malformed, has a
different number of values than episode frames, or lacks lineage. No signal in
that request is stored on rejection.
