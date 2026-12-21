import {
  assembleDeliveryPackage,
  buildConfirmation,
  createGateConfigVersion,
  createReviewQueueItem,
  createSamplingVersion,
  deprecateModelVersion,
  evaluateModelGate,
  gateConfigConfirmation,
  getAdapter,
  getArbitration,
  getDeliveryAuditDashboard,
  getDeliveryAuthorization,
  getDeliveryPackage,
  getFieldConsistency,
  getFieldDictionary,
  getGateConfig,
  getGoldenStatus,
  getLabelWindows,
  getModelComparisons,
  getModelDiff,
  getModelRuns,
  getMultimodalEvidence,
  getSamplingReport,
  getSamplingConfig,
  getSubgoalReport,
  listAdapters,
  listBatchJobs,
  listReviewQueue,
  openArbitration,
  rerunModelVersion,
  resumeBatchJob,
  rollbackGateConfig,
  rollbackModel,
  rollbackSamplingConfig,
  transitionReviewQueueItem,
  updateDeliveryAuthorization,
} from '../src/api/governance'
import { request } from '../src/api/client'

afterEach(() => {
  vi.unstubAllGlobals()
})

function mockResponse(body: unknown, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 200 ? 'OK' : 'Error',
    json: async () => body,
  } as Response
}

function stubFetch(body: unknown = { status: 'recorded' }) {
  const fetchMock = vi.fn().mockResolvedValue(mockResponse(body))
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

function lastCall(fetchMock: ReturnType<typeof vi.fn>) {
  const call = fetchMock.mock.calls.at(-1)
  const [url, init] = call as [string, RequestInit]
  return { url, init, body: init.body ? JSON.parse(String(init.body)) : null }
}

test('governance read clients use project scoped endpoints and query parameters', async () => {
  const fetchMock = stubFetch()

  await getGoldenStatus('project-a', { corpusId: 'golden', version: 'v2' })
  expect(lastCall(fetchMock).url).toContain(
    '/api/projects/project-a/golden?corpus_id=golden&version=v2',
  )

  await getModelRuns('project-a')
  expect(lastCall(fetchMock).url).toContain('/api/projects/project-a/model-governance/runs')

  await getModelComparisons('project-a', ['run-a', 'run-b'])
  expect(lastCall(fetchMock).url).toContain(
    '/api/projects/project-a/model-governance/comparisons?run_ids=run-a%2Crun-b',
  )

  await getModelDiff('project-a', 'run-a', 'run-b')
  expect(lastCall(fetchMock).url).toContain(
    '/api/projects/project-a/model-governance/diff?from_run=run-a&to_run=run-b',
  )

  await getGateConfig('project-a')
  expect(lastCall(fetchMock).url).toContain(
    '/api/projects/project-a/model-governance/gate-config',
  )

  await listBatchJobs('project-a', { status: 'paused' })
  expect(lastCall(fetchMock).url).toContain(
    '/api/projects/project-a/batch-jobs?status=paused',
  )

  await getArbitration('project-a', 2)
  expect(lastCall(fetchMock).url).toContain('/api/projects/project-a/episodes/2/arbitration')

  await listReviewQueue('project-a', { status: 'pending', assignee: 'alice' })
  expect(lastCall(fetchMock).url).toContain(
    '/api/projects/project-a/review-queue?status=pending&assignee=alice',
  )

  await getSamplingConfig('project-a')
  expect(lastCall(fetchMock).url).toContain(
    '/api/projects/project-a/review-sampling/config',
  )

  await getSamplingReport('project-a', '2026-12')
  expect(lastCall(fetchMock).url).toContain(
    '/api/projects/project-a/review-sampling/report?month=2026-12',
  )

  await getDeliveryAuditDashboard('project-a', { source: 'real', severity: 'high' })
  expect(lastCall(fetchMock).url).toContain(
    '/api/projects/project-a/delivery/audit-dashboard?source=real&severity=high',
  )

  await getDeliveryAuthorization('project-a')
  expect(lastCall(fetchMock).url).toContain(
    '/api/projects/project-a/delivery/authorization',
  )

  await getDeliveryPackage('project-a')
  expect(lastCall(fetchMock).url).toContain('/api/projects/project-a/delivery/package')

  await getMultimodalEvidence('project-a', 1, { adapterId: 'truth-a', version: 'v1' })
  expect(lastCall(fetchMock).url).toContain(
    '/api/projects/project-a/episodes/1/multimodal-evidence?adapter_id=truth-a&version=v1',
  )

  await getFieldDictionary('project-a', { dictionaryId: 'rds-fields', version: '1.0.0' })
  expect(lastCall(fetchMock).url).toContain(
    '/api/projects/project-a/field-dictionary?dictionary_id=rds-fields&version=1.0.0',
  )

  await getFieldConsistency('project-a', { dictionaryId: 'rds-fields' })
  expect(lastCall(fetchMock).url).toContain(
    '/api/projects/project-a/field-consistency?dictionary_id=rds-fields',
  )

  await getLabelWindows('project-a', 0, { windowSeconds: 60, overlapSeconds: 5 })
  expect(lastCall(fetchMock).url).toContain(
    '/api/projects/project-a/episodes/0/label-windows?window_seconds=60&overlap_seconds=5',
  )

  await getSubgoalReport('project-a', 0)
  expect(lastCall(fetchMock).url).toContain(
    '/api/projects/project-a/episodes/0/subgoal-report',
  )

  await listAdapters()
  expect(lastCall(fetchMock).url).toContain('/api/adapters')

  await getAdapter('droid_demo')
  expect(lastCall(fetchMock).url).toContain('/api/adapters?format_id=droid_demo')
})

test('governance write clients send explicit confirmation payloads and reason', async () => {
  const fetchMock = stubFetch({ status: 'recorded' })
  const payload = {
    reason: 'operator approved',
    confirmation: buildConfirmation('resume', 'project-a/batch-jobs/job-1', 12.5),
  }
  expect(payload.confirmation).toEqual({
    action: 'resume',
    target: 'project-a/batch-jobs/job-1',
    acknowledged: true,
    accepted_estimate: 12.5,
  })

  await resumeBatchJob('project-a', 'job-1', payload)
  expect(lastCall(fetchMock).init.method).toBe('POST')
  expect(lastCall(fetchMock).url).toContain(
    '/api/projects/project-a/batch-jobs/job-1/resume',
  )
  expect(lastCall(fetchMock).body.confirmation).toEqual(payload.confirmation)

  await openArbitration('project-a', 0, payload)
  expect(lastCall(fetchMock).url).toContain(
    '/api/projects/project-a/episodes/0/arbitration',
  )
  expect(lastCall(fetchMock).init.method).toBe('POST')

  await createReviewQueueItem('project-a', payload)
  expect(lastCall(fetchMock).url).toContain('/api/projects/project-a/review-queue')

  await transitionReviewQueueItem('project-a', 'item-1', payload)
  expect(lastCall(fetchMock).url).toContain(
    '/api/projects/project-a/review-queue/item-1/transitions',
  )

  await createSamplingVersion('project-a', payload)
  expect(lastCall(fetchMock).url).toContain(
    '/api/projects/project-a/review-sampling/config/versions',
  )

  await rollbackSamplingConfig('project-a', payload)
  expect(lastCall(fetchMock).url).toContain(
    '/api/projects/project-a/review-sampling/config/rollback',
  )

  await rerunModelVersion('project-a', payload)
  expect(lastCall(fetchMock).url).toContain(
    '/api/projects/project-a/model-governance/reruns',
  )

  await deprecateModelVersion('project-a', 'model-1', 'v1', payload)
  expect(lastCall(fetchMock).url).toContain(
    '/api/projects/project-a/model-governance/models/model-1/versions/v1/deprecate',
  )

  await rollbackModel('project-a', 'model-1', payload)
  expect(lastCall(fetchMock).url).toContain(
    '/api/projects/project-a/model-governance/models/model-1/rollback',
  )

  await evaluateModelGate('project-a', payload)
  expect(lastCall(fetchMock).url).toContain(
    '/api/projects/project-a/model-governance/gate',
  )

  await createGateConfigVersion('project-a', {
    ...payload,
    thresholds: { subgoal_agreement: 0.9 },
    review_types: ['human_review'],
  })
  expect(lastCall(fetchMock).body.thresholds).toEqual({ subgoal_agreement: 0.9 })
  expect(lastCall(fetchMock).url).toContain(
    '/api/projects/project-a/model-governance/gate-config/versions',
  )

  const rollback = gateConfigConfirmation('gate_config_rollback', 'project-a/gate-config')
  await rollbackGateConfig('project-a', {
    reason: 'restore previous version',
    confirmation: rollback,
  })
  expect(lastCall(fetchMock).url).toContain(
    '/api/projects/project-a/model-governance/gate-config/rollback',
  )
  expect(lastCall(fetchMock).body.confirmation.action).toBe('gate_config_rollback')

  await updateDeliveryAuthorization('project-a', {
    ...payload,
    grade: 'L1',
  })
  expect(lastCall(fetchMock).init.method).toBe('PUT')
  expect(lastCall(fetchMock).url).toContain(
    '/api/projects/project-a/delivery/authorization',
  )
  expect(lastCall(fetchMock).body.grade).toBe('L1')

  await assembleDeliveryPackage('project-a', payload)
  expect(lastCall(fetchMock).url).toContain('/api/projects/project-a/delivery/package')
  expect(lastCall(fetchMock).body.confirmation.action).toBe('resume')
})

test('governance errors parse structured detail fields and HTTP status', async () => {
  const fetchMock = vi.fn().mockResolvedValue(
    mockResponse(
      {
        detail: {
          error: 'conflict',
          message: 'batch job is not resumable',
          field: 'status',
          missing: ['member-a', 'member-b'],
          conflicts: ['gate-config@1'],
          reasons: ['budget paused', 'gpu busy'],
        },
      },
      409,
    ),
  )
  vi.stubGlobal('fetch', fetchMock)

  const error = await request('/api/projects/project-a/batch-jobs/job-1/resume').catch(
    (caught) => caught,
  )
  expect(error).toMatchObject({
    message: 'batch job is not resumable',
    status: 409,
    code: 'conflict',
    field: 'status',
    missing: ['member-a', 'member-b'],
    conflicts: ['gate-config@1'],
    reasons: ['budget paused', 'gpu busy'],
  })
})

test('confirmation payload omits accepted estimate when not applicable', () => {
  expect(buildConfirmation('cancel', 'project-a/batch-jobs/job-1')).toEqual({
    action: 'cancel',
    target: 'project-a/batch-jobs/job-1',
    acknowledged: true,
  })
  expect(buildConfirmation('resume', 'target', null)).toEqual({
    action: 'resume',
    target: 'target',
    acknowledged: true,
  })
})
