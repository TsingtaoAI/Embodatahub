import { createApp, defineComponent, h, nextTick, ref } from 'vue'
import GovernancePanels from '../src/components/quality/GovernancePanels.vue'

if (!window.matchMedia) {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: vi.fn().mockImplementation((query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })),
  })
}
import {
  useGovernancePanels,
  type ConfirmationRequest,
  type GovernancePanelsController,
} from '../src/composables/useGovernancePanels'

function mountComposable(project = 'project-a', episode: number | null = 0) {
  const projectId = ref<string | null>(project)
  const episodeIndex = ref<number | null>(episode)
  let api!: GovernancePanelsController
  const Host = defineComponent({
    setup() {
      api = useGovernancePanels(projectId, episodeIndex)
      return () => h('div')
    },
  })
  const app = createApp(Host)
  const container = document.createElement('div')
  document.body.appendChild(container)
  app.mount(container)
  return { api, projectId, episodeIndex, unmount: () => app.unmount() }
}

function response(body: unknown, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 200 ? 'OK' : 'Error',
    json: async () => body,
  } as Response
}

function goldenBody(overrides: Record<string, unknown> = {}) {
  return {
    status: 'recorded',
    verification: 'verified',
    corpus_id: 'golden',
    version: 'v1',
    frozen: true,
    sample_size: 2,
    metrics: [
      {
        metric: 'subgoal_agreement',
        value: 0.9,
        status: 'pass',
        target: { min: 0.8 },
        sample_size: 2,
        verification: 'verified',
        met: true,
        scope: 'fixture',
      },
    ],
    report_status: 'recorded',
    report_available: true,
    dictionary_version: 'rds-fields@1.0.0',
    fidelity: { status: 'recorded' },
    ...overrides,
  }
}

function stitchFetch(routes: Record<string, (url: string, init?: RequestInit) => Promise<Response>>) {
  const fetchMock = vi.fn().mockImplementation((input: string, init?: RequestInit) => {
    const url = new URL(input, 'http://localhost').pathname + new URL(input, 'http://localhost').search
    const match = Object.keys(routes).find((fragment) => url.includes(fragment))
    if (!match) return Promise.resolve(response({ detail: 'not found' }, 404))
    return routes[match](url, init)
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

afterEach(() => {
  vi.unstubAllGlobals()
})

test('loads each section independently with loading, ready, unavailable and retry states', async () => {
  let goldenAttempt = 0
  const fetchMock = stitchFetch({
    '/api/projects/project-a/golden': async () => {
      goldenAttempt += 1
      if (goldenAttempt === 1) {
        return response({ detail: { message: 'golden store unreadable', error: 'unavailable' } }, 503)
      }
      return response(goldenBody())
    },
  })
  const { api, unmount } = mountComposable()

  const pending = api.loadSection('golden')
  expect(api.sections.golden.status).toBe('loading')
  await pending
  expect(api.sections.golden.status).toBe('error')
  expect(api.sections.golden.error).toContain('golden store unreadable')
  expect(api.sections.batch.status).toBe('idle')
  expect(fetchMock).toHaveBeenCalledTimes(1)

  await api.loadSection('golden')
  expect(api.sections.golden.status).toBe('ready')
  expect(api.sections.golden.error).toBeNull()
  expect(api.sections.golden.snapshot).toMatchObject({
    corpusId: 'golden',
    version: 'v1',
    frozen: true,
    status: 'recorded',
    dictionary: 'rds-fields@1.0.0',
  })
  const rows = api.rows.value.golden
  expect(rows.find((item) => item.key === 'corpus')?.value).toBe('golden@v1')
  expect(rows.find((item) => item.key === 'metric')?.value).toContain('subgoal_agreement: 0.9')
  expect(rows.find((item) => item.key === 'fidelity')?.status).toBe('recorded')
  unmount()
})

test('keeps explicit unavailable state and reason from API responses', async () => {
  stitchFetch({
    '/api/projects/project-a/golden': async () =>
      response(
        goldenBody({
          status: 'unavailable',
          verification: 'unverified',
          reason: 'golden corpus is not frozen',
          frozen: false,
          metrics: [
            {
              metric: 'subgoal_agreement',
              value: null,
              status: 'unavailable',
              target: { min: 0.8 },
              sample_size: 0,
              verification: 'unverified',
              met: null,
              scope: 'fixture',
            },
          ],
          report_status: 'not_recorded',
          report_available: false,
          fidelity: { status: 'unavailable' },
        }),
      ),
    '/api/projects/project-a/episodes/0/multimodal-evidence': async () =>
      response({
        status: 'unavailable',
        reason: 'no multimodal adapter binding is recorded',
        adapter: { status: 'unavailable', reason: 'no multimodal adapter binding' },
        thresholds: { status: 'not_recorded' },
        alignment: { status: 'indeterminate', recorded_status: 'not_recorded' },
        contact: { status: 'indeterminate', decision: null },
        slip: { status: 'indeterminate', decision: null },
      }),
  })
  const { api, unmount } = mountComposable()

  await api.loadSection('golden')
  const goldenRows = api.rows.value.golden
  expect(api.sections.golden.snapshot).toMatchObject({
    status: 'unavailable',
    frozen: false,
    report: null,
  })
  expect(goldenRows.find((item) => item.key === 'metric')?.status).toBe('unavailable')
  expect(goldenRows.find((item) => item.key === 'metric')?.reason).toContain('not frozen')
  expect(goldenRows.find((item) => item.key === 'frozen')?.value).toBe('no')

  await api.loadSection('multimodal')
  const multimodalRows = api.rows.value.multimodal
  expect(multimodalRows.find((item) => item.key === 'adapter')?.status).toBe('unavailable')
  expect(multimodalRows.find((item) => item.key === 'alignment')?.status).toBe('indeterminate')
  expect(multimodalRows.find((item) => item.key === 'decision')?.value).toContain('indeterminate')
  unmount()
})

test('discards stale responses when a section is reloaded or the project switches', async () => {
  let resolveFirst!: (value: Response) => void
  let call = 0
  const fetchMock = vi.fn().mockImplementation((input: string) => {
    if (String(input).includes('/golden')) {
      call += 1
      if (call === 1) {
        return new Promise<Response>((resolve) => {
          resolveFirst = resolve
        })
      }
      return Promise.resolve(response(goldenBody({ corpus_id: 'new', version: 'v2' })))
    }
    return Promise.resolve(response({ status: 'unavailable', reason: 'stale' }))
  })
  vi.stubGlobal('fetch', fetchMock)
  const { api, projectId, unmount } = mountComposable()

  const first = api.loadSection('golden')
  await nextTick()
  const second = api.loadSection('golden')
  await second
  expect(api.sections.golden.snapshot).toMatchObject({ corpusId: 'new', version: 'v2' })

  resolveFirst(response(goldenBody({ corpus_id: 'stale', version: 'v0' })))
  await first
  expect(api.sections.golden.snapshot).toMatchObject({ corpusId: 'new', version: 'v2' })

  let resolveAborted!: (value: Response) => void
  fetchMock.mockImplementationOnce(
    () =>
      new Promise<Response>((resolve) => {
        resolveAborted = resolve
      }),
  )
  const third = api.loadSection('golden')
  await nextTick()
  projectId.value = 'project-b'
  await nextTick()
  expect(api.sections.golden.status).toBe('idle')
  expect(api.sections.golden.snapshot).toEqual({})
  expect(api.sections.golden.data).toBeNull()
  resolveAborted(response(goldenBody({ corpus_id: 'other-project' })))
  await third
  expect(api.sections.golden.status).toBe('idle')
  expect(api.sections.golden.data).toBeNull()
  unmount()
})

test('switching project or episode clears every panel, confirmation and server audit', async () => {
  const fetchMock = stitchFetch({
    '/api/projects/project-a/episodes/0/arbitration': async () =>
      response({
        status: 'pending',
        confirmation_target: 'project-a/episodes/0/arbitration',
        audits: [
          {
            action: 'open_arbitration',
            target: 'project-a/episodes/0/arbitration',
            actor: 'server-operator',
            at: '2026-01-01T00:00:00Z',
            reason: 'conflict',
          },
        ],
      }),
    '/api/projects/project-a/review-queue': async () =>
      response({ status: 'not_recorded', items: [], audits: [] }),
    '/api/projects/project-a/review-sampling/config': async () =>
      response({ status: 'not_recorded', current: null, history: [], audits: [] }),
    '/api/projects/project-a/review-sampling/report': async () =>
      response({ status: 'not_recorded', audits: [] }),
    '/api/': async () => response({ status: 'not_recorded', items: [], audits: [] }),
  })
  const { api, projectId, episodeIndex, unmount } = mountComposable()

  await api.loadSection('review')
  expect(api.sections.review.status).toBe('ready')
  expect(api.rows.value.review.find((item) => item.key === 'arbitration')?.status).toBe('pending')
  expect(api.audits.value).toHaveLength(1)
  expect(api.audits.value[0]).toMatchObject({
    action: 'open_arbitration',
    actor: 'server-operator',
    section: 'review',
  })

  const accepted = api.requestConfirmation({
    action: 'open_arbitration',
    target: 'project-a/episodes/0/arbitration',
    summary: 'open conflict arbitration',
    execute: vi.fn().mockResolvedValue({}),
  })
  expect(accepted).toBe(true)
  expect(api.pendingConfirmation.value).not.toBeNull()
  api.activeSection.value = 'delivery'

  projectId.value = 'project-b'
  await nextTick()
  expect(api.sections.review.status).toBe('idle')
  expect(api.sections.review.data).toBeNull()
  expect(api.rows.value.review.every((item) => item.value === 'unavailable')).toBe(true)
  expect(api.audits.value).toEqual([])
  expect(api.pendingConfirmation.value).toBeNull()
  expect(api.activeSection.value).toBe('golden')

  await api.loadSection('review')
  expect(api.sections.review.status).toBe('ready')
  api.requestConfirmation({
    action: 'open_arbitration',
    target: 'project-b/episodes/0/arbitration',
    summary: 'open conflict arbitration',
    execute: vi.fn(),
  })
  episodeIndex.value = 1
  await nextTick()
  expect(api.sections.review.status).toBe('idle')
  expect(api.pendingConfirmation.value).toBeNull()
  expect(api.sections.review.data).toBeNull()
  expect(fetchMock.mock.calls.length).toBeGreaterThan(0)
  unmount()
})

test('confirmation submits once, cancels without request, refreshes panels and server audits', async () => {
  let arbitrationLoading = 0
  let currentAuditReason = 'two reviewers disagree'
  const fetchMock = stitchFetch({
    '/api/projects/project-a/episodes/0/arbitration': async () => {
      arbitrationLoading += 1
      if (arbitrationLoading > 1) {
        currentAuditReason = 'server recorded conclusion'
      }
      return response({
        status: arbitrationLoading > 1 ? 'recorded' : 'pending',
        confirmation_target: 'project-a/episodes/0/arbitration',
        audits: [
          {
            action: 'open_arbitration',
            target: 'project-a/episodes/0/arbitration',
            actor: 'alice',
            at: `2026-01-01T00:00:0${arbitrationLoading}Z`,
            reason: currentAuditReason,
          },
        ],
      })
    },
    '/api/projects/project-a/review-queue': async () =>
      response({ status: 'not_recorded', items: [], audits: [] }),
    '/api/projects/project-a/review-sampling/config': async () =>
      response({ status: 'not_recorded', current: null, history: [], audits: [] }),
    '/api/projects/project-a/review-sampling/report': async () =>
      response({ status: 'not_recorded', audits: [] }),
  })
  const { api, unmount } = mountComposable()
  await api.loadSection('review')
  expect(api.audits.value[0]?.reason).toBe('two reviewers disagree')

  const execute = vi.fn().mockResolvedValue({ status: 'recorded' })
  const request: ConfirmationRequest = {
    action: 'conclude_arbitration',
    target: 'project-a/episodes/0/arbitration',
    summary: 'conclude pending arbitration',
    impact: 'effective review state changes after server validation',
    refresh: ['review'],
    execute,
  }
  expect(api.requestConfirmation(request)).toBe(true)
  expect(api.requestConfirmation({ ...request, action: 'cancel' })).toBe(false)
  api.cancelConfirmation()
  expect(api.pendingConfirmation.value).toBeNull()
  expect(execute).not.toHaveBeenCalled()

  api.requestConfirmation(request)
  api.requestConfirmation(request)
  const confirmed = api.confirm()
  expect(api.submitting.value).toBe(true)
  expect(await api.confirm()).toBe(false)
  expect(api.requestConfirmation(request)).toBe(false)
  expect(await confirmed).toBe(true)
  expect(api.submitting.value).toBe(false)
  expect(execute).toHaveBeenCalledTimes(1)
  expect(api.pendingConfirmation.value).toBeNull()
  expect(fetchMock).toHaveBeenCalledTimes(8)
  expect(api.sections.review.snapshot).toMatchObject({ arbitration: 'recorded' })
  expect(api.audits.value[0]?.reason).toBe('server recorded conclusion')
  unmount()
})

test('failed confirmation keeps panel state, stays open and shows server error', async () => {
  stitchFetch({
    '/api/projects/project-a/episodes/0/arbitration': async () =>
      response({
        status: 'pending',
        confirmation_target: 'project-a/episodes/0/arbitration',
        audits: [],
      }),
    '/api/projects/project-a/review-queue': async () =>
      response({ status: 'not_recorded', items: [], audits: [] }),
    '/api/projects/project-a/review-sampling/config': async () =>
      response({ status: 'not_recorded', current: null, history: [], audits: [] }),
    '/api/projects/project-a/review-sampling/report': async () =>
      response({ status: 'not_recorded', audits: [] }),
  })
  const { api, unmount } = mountComposable()
  await api.loadSection('review')
  const before = api.sections.review.snapshot

  api.requestConfirmation({
    action: 'conclude_arbitration',
    target: 'project-a/episodes/0/arbitration',
    summary: 'conclude pending arbitration',
    refresh: ['review'],
    execute: vi
      .fn()
      .mockRejectedValue(
        Object.assign(new Error('final_conclusion is required'), { status: 422, field: 'final_conclusion' }),
      ),
  })
  expect(await api.confirm()).toBe(false)
  expect(api.sections.review.snapshot).toEqual(before)
  expect(api.pendingConfirmation.value).not.toBeNull()
  expect(api.failedAction.value).toBe('conclude_arbitration: final_conclusion is required')
  expect(api.submitting.value).toBe(false)
  api.cancelConfirmation()
  expect(api.failedAction.value).toBeNull()
  unmount()
})

test('production composable exposes no snapshot injection or local audit confirmation', () => {
  const { api, unmount } = mountComposable()
  expect('setSnapshot' in api).toBe(false)
  expect('confirmLocal' in api).toBe(false)
  unmount()
})

async function flushUi(iterations = 12) {
  for (let index = 0; index < iterations; index += 1) {
    await new Promise((resolve) => setTimeout(resolve, 5))
    await nextTick()
  }
}

function openModal(): HTMLElement | null {
  const wraps = [...document.querySelectorAll('.ant-modal-wrap')] as HTMLElement[]
  const visible = wraps.find((wrap) => wrap.style.display !== 'none')
  return visible?.querySelector('.ant-modal') ?? null
}

function scopedButton(root: ParentNode, label: string): HTMLButtonElement | undefined {
  return [...root.querySelectorAll('button')].find(
    (button) => button.textContent?.trim() === label,
  ) as HTMLButtonElement | undefined
}

function setField(root: ParentNode, label: string, value: string, selector = 'input') {
  const input = root.querySelector(`${selector}[aria-label="${label}"]`) as
    | HTMLInputElement
    | HTMLTextAreaElement
  expect(input, `control ${label}`).toBeTruthy()
  input.value = value
  input.dispatchEvent(new Event('input', { bubbles: true }))
}

async function switchPanel(host: HTMLElement, label: string) {
  const item = [...host.querySelectorAll('.ant-segmented-item, [role="radio"]')].find(
    (element) => element.textContent?.trim() === label,
  ) as HTMLElement
  expect(item, `section ${label}`).toBeTruthy()
  item.click()
  await flushUi()
}

function mountPanels(projectId = 'project-a', episodeIndex = 0) {
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(GovernancePanels, { projectId, episodeIndex })
  app.mount(host)
  return { host, app }
}

function settle(app: { unmount: () => void }, host?: HTMLElement) {
  app.unmount()
  if (host) host.remove()
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
}

test('renders all six governance sections from APIs with explicit unavailable and empty states', async () => {
  const fetchMock = vi.fn().mockImplementation((input: string) => {
    const url = String(input)
    if (url.includes('/golden')) {
      return Promise.resolve(
        response(
          goldenBody({
            status: 'unavailable',
            reason: 'golden corpus is not frozen',
            frozen: false,
            metrics: [
              {
                metric: 'subgoal_agreement',
                value: null,
                status: 'unavailable',
                target: { min: 0.8 },
                sample_size: 0,
                verification: 'unverified',
                met: null,
                scope: 'fixture',
              },
            ],
            report_status: 'not_recorded',
            report_available: false,
            fidelity: { status: 'unavailable' },
          }),
        ),
      )
    }
    if (url.includes('/model-governance/runs')) {
      return Promise.resolve(
        response({
          status: 'recorded',
          count: 1,
          runs: [
            {
              run_id: 'run-a',
              binding: {
                kind: 'deterministic',
                model: 'not_applicable',
                model_version: 'not_applicable',
                taxonomy_version: 't1',
                batch_version: 'b1',
              },
              gate_status: 'not_recorded',
              lifecycle_status: 'not_applicable',
              version_fingerprint: 'fp-1',
            },
          ],
        }),
      )
    }
    if (url.includes('/model-governance/gate-config')) {
      return Promise.resolve(
        response({
          status: 'not_recorded',
          current: null,
          history: [],
          audits: [],
          confirmation_target: 'project-a/model-governance/gate-config',
        }),
      )
    }
    if (url.includes('/model-governance/models')) {
      return Promise.resolve(response({ status: 'not_recorded', models: {}, audits: [] }))
    }
    if (url.includes('/batch-jobs')) {
      return Promise.resolve(
        response({
          status: 'recorded',
          count: 1,
          confirmation_target: 'project-a/batch-jobs',
          jobs: [
            {
              job_id: 'job-1',
              status: 'paused',
              reason: 'budget exceeded',
              budget_pause: { estimate: 1.5 },
              gpu_decision: { status: 'waiting' },
            },
          ],
        }),
      )
    }
    if (url.includes('/arbitration')) {
      return Promise.resolve(
        response({
          status: 'pending',
          confirmation_target: 'project-a/episodes/0/arbitration',
          audits: [],
        }),
      )
    }
    if (url.includes('/review-queue')) {
      return Promise.resolve(
        response({
          status: 'recorded',
          items: [],
          audits: [],
          confirmation_target: 'project-a/review-queue',
        }),
      )
    }
    if (url.includes('/review-sampling/config')) {
      return Promise.resolve(
        response({
          status: 'recorded',
          current: { version: 's1', ratio: 0.2, minimum_sample: 3, month_boundary_day: 10 },
          history: [],
          audits: [],
          confirmation_target: 'project-a/review-sampling/config',
        }),
      )
    }
    if (url.includes('/review-sampling/report')) {
      return Promise.resolve(response({ status: 'recorded', audits: [] }))
    }
    if (url.includes('/delivery/audit-dashboard')) {
      return Promise.resolve(response({ status: 'recorded', total: 2 }))
    }
    if (url.includes('/delivery/data-card')) {
      return Promise.resolve(response({ status: 'recorded' }))
    }
    if (url.includes('/delivery/self-check')) {
      return Promise.resolve(response({ status: 'recorded', disclaimer: 'not a conformity statement' }))
    }
    if (url.includes('/delivery/authorization')) {
      return Promise.resolve(
        response({
          status: 'not_recorded',
          grade: null,
          reason: 'graded authorization is not recorded',
          audits: [],
          confirmation_target: 'project-a/delivery/authorization',
        }),
      )
    }
    if (url.includes('/delivery/grading-basis')) {
      return Promise.resolve(response({ status: 'recorded' }))
    }
    if (url.includes('/delivery/package')) {
      return Promise.resolve(
        response({
          status: 'blocked',
          reason: 'required delivery members are missing',
          missing_members: ['audit_evidence'],
          confirmation_target: 'project-a/delivery/package',
          audits: [],
        }),
      )
    }
    if (url.includes('/multimodal-evidence')) {
      return Promise.resolve(
        response({
          status: 'unavailable',
          reason: 'no multimodal adapter binding is recorded',
          adapter: { status: 'unavailable', reason: 'no multimodal adapter binding' },
          thresholds: { status: 'not_recorded' },
          alignment: { status: 'indeterminate', recorded_status: 'not_recorded' },
          contact: { status: 'indeterminate', decision: null },
          slip: { status: 'indeterminate', decision: null },
        }),
      )
    }
    return Promise.resolve(response({ detail: 'not found' }, 404))
  })
  vi.stubGlobal('fetch', fetchMock)
  const { host, app } = mountPanels()
  await flushUi()
  expect(host.textContent).toContain('golden@v1')
  expect(host.textContent).toContain('unavailable')
  expect(host.textContent).toContain('golden corpus is not frozen')

  await switchPanel(host, 'Model lifecycle')
  expect(host.textContent).toContain('not_applicable')
  expect(host.textContent).toContain('deterministic')
  expect(host.textContent).toContain('No gate configuration version is recorded')

  await switchPanel(host, 'Batch & GPU')
  expect(host.textContent).toContain('paused')
  expect(host.textContent).toContain('1.5')
  expect(host.textContent).toContain('waiting')

  await switchPanel(host, 'Review & sampling')
  expect(host.textContent).toContain('arbitration')
  expect(host.textContent).toContain('pending')
  expect(host.textContent).toContain('s1')
  expect(host.textContent).toContain('pending')

  await switchPanel(host, 'Delivery')
  expect(host.textContent).toContain('blocked')
  expect(host.textContent).toContain('required delivery members are missing')

  await switchPanel(host, 'Multimodal evidence')
  expect(host.textContent).toContain('indeterminate')
  expect(host.textContent).toContain('no multimodal adapter binding is recorded')
  expect(fetchMock.mock.calls.every(([, init]) => !init?.method || init.method === 'GET')).toBe(true)
  settle(app, host)
}, 30000)

test('governance panel shows load failure, retries and renders empty batch state', async () => {
  let goldenCalls = 0
  vi.stubGlobal(
    'fetch',
    vi.fn().mockImplementation((input: string) => {
      const url = String(input)
      if (url.includes('/golden')) {
        goldenCalls += 1
        if (goldenCalls === 1) {
          return Promise.resolve(response({ detail: 'golden service unavailable' }, 500))
        }
        return Promise.resolve(response(goldenBody()))
      }
      if (url.includes('/batch-jobs')) {
        return Promise.resolve(
          response({
            status: 'not_recorded',
            count: 0,
            jobs: [],
            reason: 'no batch jobs are recorded',
          }),
        )
      }
      return Promise.resolve(response({ detail: 'not found' }, 404))
    }),
  )
  const { host, app } = mountPanels()
  await flushUi()
  expect(host.textContent).toContain('Failed to load Golden & fidelity: golden service unavailable')
  const retry = scopedButton(host.querySelector('.governance-section')!, 'Retry')!
  retry.click()
  await flushUi()
  expect(host.textContent).not.toContain('Failed to load Golden & fidelity')
  expect(host.textContent).toContain('golden@v1')

  await switchPanel(host, 'Batch & GPU')
  expect(host.textContent).toContain('Batch & GPU: no data recorded')
  expect(host.textContent).toContain('no batch jobs are recorded')
  settle(app, host)
}, 30000)

test('review governance actions submit confirmed payloads and refresh server audits', async () => {
  const serverAudits: Array<Record<string, unknown>> = []
  const postCalls: Array<{ url: string; body: Record<string, any> }> = []
  const fetchMock = vi.fn().mockImplementation((input: string, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    if (method === 'POST') {
      const body = JSON.parse(String(init?.body))
      postCalls.push({ url, body })
      serverAudits.push({
        action: body.confirmation.action,
        confirmation_action: body.confirmation.action,
        target: body.confirmation.target,
        actor: 'server-operator',
        at: `2026-01-01T00:00:${String(postCalls.length).padStart(2, '0')}Z`,
        reason: body.reason,
        accepted_estimate: null,
      })
      if (url.includes('/arbitration/conclude')) {
        return Promise.resolve(response({ status: 'recorded', audits: serverAudits }))
      }
      if (url.includes('/arbitration')) {
        return Promise.resolve(response({ status: 'pending', audits: serverAudits }))
      }
      if (url.includes('/review-queue')) {
        return Promise.resolve(response({ status: 'recorded', audits: serverAudits }))
      }
      return Promise.resolve(response({ status: 'recorded', audits: serverAudits }))
    }
    if (url.includes('/golden')) {
      return Promise.resolve(response({ status: 'unavailable', reason: 'no golden', metrics: [] }))
    }
    if (url.includes('/arbitration')) {
      return Promise.resolve(
        response({
          status: 'pending',
          confirmation_target: 'project-a/episodes/0/arbitration',
          audits: serverAudits,
        }),
      )
    }
    if (url.includes('/review-queue')) {
      return Promise.resolve(
        response({
          status: 'recorded',
          items: [{ item_id: 'q-1', status: 'pending', assignee: 'alice', selection_reason: 'ambiguous' }],
          audits: serverAudits,
          confirmation_target: 'project-a/review-queue',
        }),
      )
    }
    if (url.includes('/review-sampling/config')) {
      return Promise.resolve(
        response({
          status: 'recorded',
          current: { version: 's1', ratio: 0.2, minimum_sample: 3, month_boundary_day: 10 },
          history: [],
          audits: serverAudits,
          confirmation_target: 'project-a/review-sampling/config',
        }),
      )
    }
    if (url.includes('/review-sampling/report')) {
      return Promise.resolve(response({ status: 'recorded', audits: serverAudits }))
    }
    return Promise.resolve(response({ detail: 'not found' }, 404))
  })
  vi.stubGlobal('fetch', fetchMock)
  const { host, app } = mountPanels()
  await flushUi()
  await switchPanel(host, 'Review & sampling')
  const actions = host.querySelector('.governance-actions-card')!
  setField(actions, 'Action reason', 'operator approved')
  setField(
    actions,
    'Arbitration reviews',
    '[{"reviewer":"alice","conclusion":"approve","basis_event_ids":[],"at":"2026-01-01T00:00:00Z"},{"reviewer":"bob","conclusion":"reject","basis_event_ids":[],"at":"2026-01-01T00:00:00Z"}]',
    'textarea',
  )

  scopedButton(actions, 'Open arbitration')!.click()
  await flushUi()
  let modal = openModal()!
  expect(modal.textContent).toContain('open_arbitration')
  expect(modal.textContent).toContain('project-a/episodes/0/arbitration')
  expect(modal.textContent).toContain('episode review state becomes pending/arbitrating')
  scopedButton(modal, 'Cancel')!.click()
  await flushUi()
  expect(openModal()).toBeNull()
  expect(postCalls).toHaveLength(0)

  scopedButton(actions, 'Open arbitration')!.click()
  await flushUi()
  scopedButton(openModal()!, 'Confirm')!.click()
  await flushUi()
  expect(postCalls).toHaveLength(1)
  expect(postCalls[0].url).toContain('/episodes/0/arbitration')
  expect(postCalls[0].body.confirmation.action).toBe('open_arbitration')
  expect(postCalls[0].body.reviews).toHaveLength(2)
  expect(host.querySelector('.governance-audits')?.textContent).toContain('server-operator')

  actions.querySelector<HTMLInputElement>('input[type="radio"][value="reject"]')!.click()
  await nextTick()
  scopedButton(actions, 'Conclude arbitration')!.click()
  await flushUi()
  scopedButton(openModal()!, 'Confirm')!.click()
  await flushUi()
  expect(postCalls[1].url).toContain('/episodes/0/arbitration/conclude')
  expect(postCalls[1].body).toMatchObject({
    final_conclusion: 'reject',
    confirmation: { action: 'conclude_arbitration' },
  })

  setField(actions, 'Queue selection reason', 'ambiguous review')
  setField(actions, 'Queue assignee', 'alice')
  setField(actions, 'Queue item id', 'q-2')
  scopedButton(actions, 'Create queue item')!.click()
  await flushUi()
  scopedButton(openModal()!, 'Confirm')!.click()
  await flushUi()
  expect(postCalls[2].url).toContain('/review-queue')
  expect(postCalls[2].body).toMatchObject({
    episode_index: 0,
    selection_reason: 'ambiguous review',
    assignee: 'alice',
    item_id: 'q-2',
    confirmation: { action: 'create_review_queue_item', target: 'project-a/review-queue' },
  })

  setField(actions, 'Transition item id', 'q-1')
  actions.querySelector<HTMLInputElement>('input[type="radio"][value="completed"]')!.click()
  await nextTick()
  scopedButton(actions, 'Transition review item')!.click()
  await flushUi()
  scopedButton(openModal()!, 'Confirm')!.click()
  await flushUi()
  expect(postCalls[3].url).toContain('/review-queue/q-1/transitions')
  expect(postCalls[3].body).toMatchObject({
    status: 'completed',
    confirmation: {
      action: 'transition_review_queue_item',
      target: 'project-a/review-queue/q-1',
    },
  })

  setField(actions, 'Sampling version', 's2')
  setField(actions, 'Sampling ratio', '0.25')
  setField(actions, 'Sampling minimum sample', '5')
  setField(actions, 'Sampling boundary day', '15')
  scopedButton(actions, 'Save sampling version')!.click()
  await flushUi()
  scopedButton(openModal()!, 'Confirm')!.click()
  await flushUi()
  expect(postCalls[4].url).toContain('/review-sampling/config/versions')
  expect(postCalls[4].body).toMatchObject({
    version: 's2',
    ratio: 0.25,
    minimum_sample: 5,
    month_boundary_day: 15,
    confirmation: { action: 'create_sampling_version', target: 'project-a/review-sampling/config' },
  })

  setField(actions, 'Rollback sampling version', 's1')
  scopedButton(actions, 'Rollback sampling')!.click()
  await flushUi()
  scopedButton(openModal()!, 'Confirm')!.click()
  await flushUi()
  expect(postCalls[5].url).toContain('/review-sampling/config/rollback')
  expect(postCalls[5].body).toMatchObject({
    version: 's1',
    confirmation: { action: 'rollback_sampling_config' },
  })
  expect(host.querySelectorAll('.governance-audits tbody tr').length).toBeGreaterThan(0)
  settle(app, host)
}, 40000)

test('model governance actions confirm rerun, lifecycle and gate payloads', async () => {
  const postCalls: Array<{ url: string; body: Record<string, any> }> = []
  vi.stubGlobal(
    'fetch',
    vi.fn().mockImplementation((input: string, init?: RequestInit) => {
      const url = String(input)
      if (init?.method === 'POST') {
        const body = JSON.parse(String(init.body))
        postCalls.push({ url, body })
        if (url.includes('/model-governance/reruns')) {
          return Promise.resolve(response({
            status: 'recorded',
            run: {
              run_id: 'rerun-run-1',
              lineage: { source_run_id: 'run-a', model_version: 'm1' },
              cost: 0.15,
            },
            audits: [],
          }))
        }
        return Promise.resolve(
          response({
            status: 'recorded',
            audits: [
              {
                action: body.confirmation.action,
                target: body.confirmation.target,
                actor: 'server-operator',
                at: '2026-01-01T00:00:00Z',
                reason: body.reason,
              },
            ],
          }),
        )
      }
      if (url.includes('/golden')) {
        return Promise.resolve(response({ status: 'unavailable', reason: 'no golden', metrics: [] }))
      }
      if (url.includes('/model-governance/runs')) {
        return Promise.resolve(
          response({
            status: 'recorded',
            count: 2,
            runs: [
              {
                run_id: 'run-a',
                binding: { kind: 'model', model: 'vlm-a', model_version: 'm1' },
                gate_status: 'not_recorded',
              },
              {
                run_id: 'run-b',
                binding: { kind: 'model', model: 'vlm-b', model_version: 'm1' },
                gate_status: 'not_recorded',
              },
            ],
          }),
        )
      }
      if (url.includes('/model-governance/gate-config')) {
        return Promise.resolve(
          response({
            status: 'recorded',
            current: { version: 'cfg-1', thresholds: { subgoal_agreement: 0.9 }, review_types: ['human_review'] },
            history: [],
            audits: [],
            confirmation_target: 'project-a/model-governance/gate-config',
          }),
        )
      }
      if (url.includes('/model-governance/models')) {
        return Promise.resolve(response({ status: 'not_recorded', models: {}, audits: [] }))
      }
      return Promise.resolve(response({ detail: 'not found' }, 404))
    }),
  )
  const { host, app } = mountPanels()
  await flushUi()
  await switchPanel(host, 'Model lifecycle')
  const actions = () => host.querySelector('.governance-actions-card')!
  setField(actions(), 'Action reason', 'operator approved')

  setField(actions(), 'Register model', 'vlm-x')
  setField(actions(), 'Register version', 'v2')
  scopedButton(actions(), 'Register model version')!.click()
  await flushUi()
  scopedButton(openModal()!, 'Confirm')!.click()
  await flushUi()
  expect(postCalls[0].url).toContain('/model-governance/models')
  expect(postCalls[0].body).toMatchObject({
    model: 'vlm-x',
    version: 'v2',
    confirmation: {
      action: 'register_model_version',
      target: 'project-a/model-governance/models',
    },
  })

  setField(actions(), 'Model id', 'vlm-x')
  setField(actions(), 'Model version', 'v1')
  scopedButton(actions(), 'Deprecate version')!.click()
  await flushUi()
  scopedButton(openModal()!, 'Confirm')!.click()
  await flushUi()
  expect(postCalls[1].url).toContain('/model-governance/models/vlm-x/versions/v1/deprecate')
  expect(postCalls[1].body.confirmation).toMatchObject({
    action: 'deprecate_model_version',
    target: 'project-a/model-governance/models/vlm-x/versions/v1',
  })

  scopedButton(actions(), 'Rollback model')!.click()
  await flushUi()
  scopedButton(openModal()!, 'Confirm')!.click()
  await flushUi()
  expect(postCalls[2].url).toContain('/model-governance/models/vlm-x/rollback')
  expect(postCalls[2].body).toMatchObject({
    version: 'v1',
    confirmation: {
      action: 'rollback_model_version',
      target: 'project-a/model-governance/models/vlm-x',
    },
  })

  setField(actions(), 'Gate baseline run', 'run-a')
  setField(actions(), 'Gate candidate run', 'run-b')
  scopedButton(actions(), 'Evaluate gate')!.click()
  await flushUi()
  scopedButton(openModal()!, 'Confirm')!.click()
  await flushUi()
  expect(postCalls[3].url).toContain('/model-governance/gate')
  expect(postCalls[3].body).toMatchObject({
    baseline_run_id: 'run-a',
    candidate_run_id: 'run-b',
    confirmation: {
      action: 'evaluate_regression_gate',
      target: 'project-a/model-governance/gate',
    },
  })

  setField(actions(), 'Rerun source run', 'run-a')
  scopedButton(actions(), 'Rerun version')!.click()
  await flushUi()
  scopedButton(openModal()!, 'Confirm')!.click()
  await flushUi()
  expect(postCalls[4].url).toContain('/model-governance/reruns')
  expect(postCalls[4].body).toMatchObject({
    source_run_id: 'run-a',
    confirmation: {
      action: 'rerun_model_version',
      target: 'project-a/model-governance/reruns',
    },
  })
  expect(host.textContent).toContain('rerun-run-1')
  expect(host.textContent).toContain('source_run_id')
  settle(app, host)
}, 40000)

test('batch actions submit resume, continue with accepted estimate, and cancel confirmations', async () => {
  const postCalls: Array<{ url: string; body: Record<string, any> }> = []
  let resolveResume!: (value: Response) => void
  let resumePending = false
  vi.stubGlobal(
    'fetch',
    vi.fn().mockImplementation((input: string, init?: RequestInit) => {
      const url = String(input)
      if (init?.method === 'POST') {
        const body = JSON.parse(String(init.body))
        postCalls.push({ url, body })
        if (url.includes('/resume') && !resumePending) {
          resumePending = true
          return new Promise<Response>((resolve) => {
            resolveResume = resolve
          })
        }
        return Promise.resolve(
          response({
            status: 'recorded',
            job_id: 'job-1',
            audits: [
              {
                action: body.confirmation.action,
                target: body.confirmation.target,
                actor: 'server-operator',
                at: '2026-01-01T00:00:00Z',
                reason: body.reason,
              },
            ],
          }),
        )
      }
      if (url.includes('/golden')) {
        return Promise.resolve(response({ status: 'unavailable', reason: 'no golden', metrics: [] }))
      }
      if (url.includes('/batch-jobs')) {
        return Promise.resolve(
          response({
            status: 'recorded',
            count: 1,
            confirmation_target: 'project-a/batch-jobs',
            jobs: [
              {
                job_id: 'job-1',
                status: 'paused',
                reason: 'budget exceeded',
                budget_pause: { estimate: 1.2 },
              },
            ],
          }),
        )
      }
      return Promise.resolve(response({ detail: 'not found' }, 404))
    }),
  )
  const { host, app } = mountPanels()
  await flushUi()
  await switchPanel(host, 'Batch & GPU')
  const actions = host.querySelector('.governance-actions-card')!
  setField(actions, 'Action reason', 'operator approved')
  setField(actions, 'Batch job id', 'job-1')

  scopedButton(actions, 'Resume batch')!.click()
  await flushUi()
  let modal = openModal()!
  expect(modal.textContent).toContain('resume_batch_job')
  expect(modal.textContent).toContain('project-a/batch-jobs/job-1')
  scopedButton(modal, 'Confirm')!.click()
  await nextTick()
  modal = openModal()!
  const okButton = scopedButton(modal, 'Confirm')!
  expect(okButton.disabled).toBe(true)
  resolveResume(response({ status: 'recorded', audits: [] }))
  await flushUi()
  expect(postCalls[0].url).toContain('/batch-jobs/job-1/resume')
  expect(postCalls[0].body.confirmation).toMatchObject({
    action: 'resume_batch_job',
    target: 'project-a/batch-jobs/job-1',
  })

  setField(actions, 'Batch accepted estimate', '1.25')
  scopedButton(actions, 'Continue batch')!.click()
  await flushUi()
  modal = openModal()!
  expect(modal.textContent).toContain('Accepted estimate: 1.25')
  scopedButton(modal, 'Confirm')!.click()
  await flushUi()
  expect(postCalls[1].url).toContain('/batch-jobs/job-1/continue')
  expect(postCalls[1].body.confirmation).toMatchObject({
    action: 'continue_batch_job',
    target: 'project-a/batch-jobs/job-1',
    accepted_estimate: 1.25,
  })

  scopedButton(actions, 'Cancel batch')!.click()
  await flushUi()
  scopedButton(openModal()!, 'Confirm')!.click()
  await flushUi()
  expect(postCalls[2].url).toContain('/batch-jobs/job-1/cancel')
  expect(postCalls[2].body.confirmation).toMatchObject({
    action: 'cancel_batch_job',
    target: 'project-a/batch-jobs/job-1',
  })
  settle(app, host)
}, 40000)

test('renders per-episode batch execution details and same-batch model comparison results', async () => {
  const fetchMock = vi.fn().mockImplementation((input: string) => {
    const url = String(input)
    if (url.includes('/batch-jobs/job-1')) {
      return Promise.resolve(response({
        job_id: 'job-1',
        status: 'running',
        executor_state: 'production',
        cost_total: 0.25,
        episode_ids: ['p/ep-0', 'p/ep-1'],
        completed_episode_ids: ['p/ep-0'],
        pending_episode_ids: ['p/ep-1'],
        execution_boundary: { status: 'configured', mode: 'production' },
        records: [{
          episode_id: 'p/ep-0',
          status: 'failed',
          attempt: 2,
          executor_mode: 'production',
          failure_stage: 'labeling',
          error_context: { reason: 'model timeout' },
          cost_entry: { cost: 0.25 },
        }],
      }))
    }
    if (url.includes('/batch-jobs')) return Promise.resolve(response({ jobs: [], count: 0 }))
    if (url.includes('/model-governance/runs')) return Promise.resolve(response({ runs: [], count: 0 }))
    if (url.includes('/model-governance/gate-config')) return Promise.resolve(response({ status: 'unavailable', reason: 'not configured' }))
    if (url.includes('/model-governance/models')) return Promise.resolve(response({ models: [] }))
    if (url.includes('/model-governance/comparisons')) {
      expect(url).toContain('run_ids=run-a%2Crun-b')
      return Promise.resolve(response({
        status: 'recorded',
        run_ids: ['run-a', 'run-b'],
        agreement: 0.8,
        compared_items: 2,
        difference_count: 1,
        bindings: {
          'm1@v1': { model: 'm1', model_version: 'v1' },
          'm2@v2': { model: 'm2', model_version: 'v2' },
        },
        costs: { 'm1@v1': 0.1, 'm2@v2': 0.2 },
        differences: [{ item_id: 'p/ep-0', field: 'outcome', before: 'success', after: 'failed' }],
      }))
    }
    return Promise.resolve(response({ status: 'unavailable', reason: 'not configured' }))
  })
  vi.stubGlobal('fetch', fetchMock)
  const { host, app } = mountPanels()
  await flushUi()
  await switchPanel(host, 'Batch & GPU')
  const actions = host.querySelector('.governance-actions-card')!
  setField(actions, 'Batch job id', 'job-1')
  scopedButton(actions, 'Load batch detail')!.click()
  await flushUi()
  expect(host.textContent).toContain('model timeout')
  expect(host.textContent).toContain('production')
  expect(host.textContent).toContain('labeling')
  expect(host.textContent).toContain('0.25')
  expect(host.textContent).toContain('Execution boundary')
  expect(host.textContent).toContain('configured')
  expect(host.textContent).toContain('1/2 completed · 1 pending')
  await switchPanel(host, 'Model lifecycle')
  setField(host, 'Comparison run ids', 'run-a, run-b')
  scopedButton(host, 'Load comparison')!.click()
  await flushUi()
  expect(host.textContent).toContain('run-a')
  expect(host.textContent).toContain('m1')
  expect(host.textContent).toContain('v2')
  expect(host.textContent).toContain('0.2')
  expect(host.textContent).toContain('Agreement')
  expect(host.textContent).toContain('0.8')
  expect(host.textContent).toContain('Per-model failure and metric details were not returned')
  settle(app, host)
})

test('delivery authorization and package actions confirm, preserve failure and refresh on retry', async () => {
  const calls: Array<{ url: string; method: string; body: Record<string, any> | null }> = []
  const serverAudits: Array<Record<string, unknown>> = []
  let packageAttempts = 0
  vi.stubGlobal(
    'fetch',
    vi.fn().mockImplementation((input: string, init?: RequestInit) => {
      const url = String(input)
      const method = init?.method ?? 'GET'
      if (method !== 'GET') {
        const body = JSON.parse(String(init?.body))
        calls.push({ url, method, body })
        if (url.includes('/delivery/package')) {
          packageAttempts += 1
          if (packageAttempts === 1) {
            return Promise.resolve(
              response(
                {
                  detail: {
                    error: 'conflict',
                    message: 'delivery package is blocked by missing members: audit_evidence',
                    missing: ['audit_evidence'],
                  },
                },
                409,
              ),
            )
          }
          serverAudits.push({
            action: 'assemble_delivery_package',
            target: body.confirmation.target,
            actor: 'server-operator',
            at: '2026-01-01T00:00:00Z',
            reason: body.reason,
          })

          return Promise.resolve(
            response({
              status: 'assembled',
              manifest_digest: 'sha256-abc',
              audits: serverAudits,
            }),
          )
        }
        return Promise.resolve(response({ status: 'recorded', grade: body.grade, audits: [] }))
      }
      if (url.includes('/golden')) {
        return Promise.resolve(response({ status: 'unavailable', reason: 'no golden', metrics: [] }))
      }
      if (url.includes('/delivery/audit-dashboard')) {
        return Promise.resolve(response({ status: 'recorded', total: 2 }))
      }
      if (url.includes('/delivery/data-card')) {
        return Promise.resolve(response({ status: 'recorded' }))
      }
      if (url.includes('/delivery/self-check')) {
        return Promise.resolve(response({ status: 'recorded' }))
      }
      if (url.includes('/delivery/authorization')) {
        return Promise.resolve(
          response({
            status: 'not_recorded',
            grade: null,
            reason: 'graded authorization is not recorded',
            audits: [],
            confirmation_target: 'project-a/delivery/authorization',
          }),
        )
      }
      if (url.includes('/delivery/grading-basis')) {
        return Promise.resolve(response({ status: 'recorded' }))
      }
      if (url.includes('/delivery/package')) {
        return Promise.resolve(
          response({
            status: packageAttempts >= 2 ? 'assembled' : 'blocked',
            reason: packageAttempts >= 2 ? null : 'required delivery members are missing',
            missing_members: packageAttempts >= 2 ? [] : ['audit_evidence'],
            confirmation_target: 'project-a/delivery/package',
            audits: serverAudits,
            package: packageAttempts >= 2 ? { manifest_digest: 'sha256-abc' } : null,
          }),
        )
      }
      return Promise.resolve(response({ detail: 'not found' }, 404))
    }),
  )
  const { host, app } = mountPanels()
  await flushUi()
  await switchPanel(host, 'Delivery')
  const actions = host.querySelector('.governance-actions-card')!
  setField(actions, 'Action reason', 'operator approved')
  actions.querySelector<HTMLInputElement>('input[type="radio"][value="synthetic_only"]')!.click()
  await nextTick()

  scopedButton(actions, 'Change authorization')!.click()
  await flushUi()
  let modal = openModal()!
  expect(modal.textContent).toContain('change_delivery_authorization')
  expect(modal.textContent).toContain('synthetic_only')
  expect(modal.textContent).toContain('Only administrators can change the grade')
  scopedButton(modal, 'Confirm')!.click()
  await flushUi()
  expect(calls[0].url).toContain('/delivery/authorization')
  expect(calls[0].method).toBe('PUT')
  expect(calls[0].body).toMatchObject({
    grade: 'synthetic_only',
    confirmation: {
      action: 'change_delivery_authorization',
      target: 'project-a/delivery/authorization',
      acknowledged: true,
    },
  })

  scopedButton(actions, 'Assemble package')!.click()
  await flushUi()
  modal = openModal()!
  expect(modal.textContent).toContain('assemble_delivery_package')
  expect(modal.textContent).toContain('project-a/delivery/package')
  scopedButton(modal, 'Confirm')!.click()
  await flushUi()
  modal = openModal()!
  expect(modal).toBeTruthy()
  expect(modal.textContent).toContain(
    'delivery package is blocked by missing members: audit_evidence',
  )
  expect(host.querySelector('.governance-section')!.textContent).toContain('blocked')
  scopedButton(modal, 'Confirm')!.click()
  await flushUi()
  expect(openModal()).toBeNull()
  expect(calls.filter((call) => call.url.includes('/delivery/package'))).toHaveLength(2)
  expect(calls[1].body).toMatchObject({
    confirmation: {
      action: 'assemble_delivery_package',
      target: 'project-a/delivery/package',
      acknowledged: true,
    },
  })
  expect(host.querySelector('.governance-audits')?.textContent).toContain('assemble_delivery_package')
  settle(app, host)
}, 40000)

test('multi-model execution confirms shared inputs and shows per-model result and failure details', async () => {
  const calls: Array<{ url: string; body: Record<string, any> }> = []
  vi.stubGlobal(
    'fetch',
    vi.fn().mockImplementation((input: string, init?: RequestInit) => {
      const url = String(input)
      if (init?.method === 'POST') {
        const body = JSON.parse(String(init.body))
        calls.push({ url, body })
        return Promise.resolve(
          response({
            status: 'recorded',
            input_snapshot: { snapshot_id: 'snapshot-123', episode_ids: ['ep-1'] },
            model_results: [
              {
                source_run_id: 'run-a',
                run_id: 'result-a',
                binding: { model: 'vlm-a', model_version: 'v1' },
                status: 'completed',
                metrics: { completed_episode_rate: 1 },
                cost: 0.25,
                errors: [],
              },
              {
                source_run_id: 'run-b',
                run_id: 'result-b',
                binding: { model: 'vlm-b', model_version: 'v2' },
                status: 'partial',
                metrics: { completed_episode_rate: 0.5 },
                cost: 0.1,
                errors: [{ error: 'provider timeout' }],
              },
            ],
            comparison: { status: 'recorded', difference_count: 1 },
          }),
        )
      }
      return Promise.resolve(response({ status: 'unavailable', reason: 'not configured' }))
    }),
  )
  const { host, app } = mountPanels()
  await flushUi()
  await switchPanel(host, 'Model lifecycle')
  const actions = host.querySelector('.governance-actions-card')!
  setField(actions, 'Action reason', 'compare candidates')
  setField(actions, 'Comparison run ids', 'run-a, run-b')
  scopedButton(actions, 'Run models on shared batch')!.click()
  await flushUi()
  const modal = openModal()!
  expect(modal.textContent).toContain('run_multi_model_batch')
  scopedButton(modal, 'Confirm')!.click()
  await flushUi()
  expect(calls).toHaveLength(1)
  expect(calls[0].url).toContain('/model-governance/multi-model-runs')
  expect(calls[0].body.source_run_ids).toEqual(['run-a', 'run-b'])
  expect(calls[0].body.confirmation.acknowledged).toBe(true)
  expect(host.textContent).toContain('snapshot-123')
  expect(host.textContent).toContain('ep-1')
  expect(host.textContent).toContain('result-a')
  expect(host.textContent).toContain('result-b')
  expect(host.textContent).toContain('vlm-a')
  expect(host.textContent).toContain('vlm-b')
  expect(host.textContent).toContain('provider timeout')
  settle(app, host)
})
