import { createApp, nextTick } from 'vue'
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

async function waitForUpdates() {
  for (let index = 0; index < 18; index += 1) {
    await new Promise((resolve) => setTimeout(resolve, 10))
    await nextTick()
  }
}

function response(body: unknown, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 200 ? 'OK' : 'Error',
    json: async () => body,
  } as Response
}

function runsBody() {
  return {
    status: 'recorded',
    count: 3,
    runs: [
      {
        run_id: 'run-a',
        binding: { kind: 'model', model: 'vlm-a', model_version: 'm1' },
        gate_status: 'pass',
        lifecycle_status: 'active',
      },
      {
        run_id: 'run-b',
        binding: { kind: 'model', model: 'vlm-b', model_version: 'm1' },
        gate_status: 'blocked',
        lifecycle_status: 'active',
      },
      {
        run_id: 'run-missing',
        binding: { kind: 'model', model: 'vlm-missing', model_version: 'm1' },
        gate_status: 'not_recorded',
        lifecycle_status: 'unrecorded',
      },
    ],
  }
}

const diffBody = {
  status: 'recorded',
  reason: null,
  added: ['sub-4'],
  removed: ['sub-3'],
  unchanged: ['sub-2'],
  changed: [
    {
      item_id: 'sub-1',
      field: 'status',
      before: 'success',
      after: 'failed',
      before_evidence: { ref: 'old' },
      after_evidence: { ref: 'new' },
      before_binding: { model: 'vlm-a', model_version: 'm1' },
      after_binding: { model: 'vlm-b', model_version: 'm1' },
    },
    {
      item_id: 'sub-1',
      field: 'evidence',
      before: { ref: 'old' },
      after: { ref: 'new' },
      before_evidence: { ref: 'old' },
      after_evidence: { ref: 'new' },
      before_binding: { model: 'vlm-a' },
      after_binding: { model: 'vlm-b' },
    },
  ],
  version_sources: {
    from: { run_id: 'run-a', binding: { model: 'vlm-a', model_version: 'm1' } },
    to: { run_id: 'run-b', binding: { model: 'vlm-b', model_version: 'm1' } },
  },
}

test('renders grouped model diff with before/after values, evidence and version sources', async () => {
  const fetchMock = vi.fn().mockImplementation((input: string, init?: RequestInit) => {
    const url = String(input)
    if (url.includes('/model-governance/runs')) return Promise.resolve(response(runsBody()))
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
    if (url.includes('/model-governance/diff')) {
      if (url.includes('to_run=run-missing')) {
        return Promise.resolve(
          response(
            {
              detail: {
                error: 'not_found',
                message: 'recorded model run missing is unavailable',
                missing: ['run-missing'],
              },
            },
            404,
          ),
        )
      }
      return Promise.resolve(response(diffBody))
    }
    return Promise.resolve(response({ detail: 'not found' }, 404))
  })
  vi.stubGlobal('fetch', fetchMock)

  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(GovernancePanels, {
    projectId: 'project-a',
    episodeIndex: 0,
  })
  app.mount(host)
  await waitForUpdates()
  const modelTab = [...host.querySelectorAll('.ant-segmented-item, [role="radio"]')].find(
    (element) => element.textContent?.trim() === 'Model lifecycle',
  ) as HTMLElement
  modelTab.click()
  await waitForUpdates()

  const fromA = host.querySelector('.diff-from input[value="run-a"]') as HTMLInputElement
  const toB = host.querySelector('.diff-to input[value="run-b"]') as HTMLInputElement
  expect(fromA.checked).toBe(true)
  expect(toB.checked).toBe(true)

  const viewButton = [...host.querySelectorAll('.model-diff-panel button')].find(
    (button) => button.textContent?.trim() === 'View diff',
  ) as HTMLButtonElement
  viewButton.click()
  await waitForUpdates()

  const diffPanel = host.querySelector('.model-diff-panel')!
  const text = diffPanel.textContent ?? ''
  expect(text).toContain('sub-4')
  expect(text).toContain('sub-3')
  expect(text).toContain('sub-2')
  expect(text).toContain('Added:')
  expect(text).toContain('Removed:')
  expect(text).toContain('Unchanged:')
  expect(text).toContain('sub-1')
  expect(text).toContain('status')
  expect(text).toContain('evidence')
  expect(text).toContain('success')
  expect(text).toContain('failed')
  expect(text).toContain('{"ref":"old"}')
  expect(text).toContain('{"ref":"new"}')
  expect(text).toContain('vlm-a')
  expect(text).toContain('vlm-b')
  expect(text).toContain('run-a')
  expect(text).toContain('run-b')
  const diffCall = fetchMock.mock.calls.find(([input]) =>
    String(input).includes('/model-governance/diff'),
  )!
  expect(String(diffCall[0])).toContain('from_run=run-a')
  expect(String(diffCall[0])).toContain('to_run=run-b')
  expect(diffCall[1]?.method ?? 'GET').toBe('GET')
  expect(
    fetchMock.mock.calls.every(([, init]) => !init?.method || init.method === 'GET'),
  ).toBe(true)

  const toMissing = host.querySelector(
    '.diff-to input[value="run-missing"]',
  ) as HTMLInputElement
  toMissing.click()
  await nextTick()
  viewButton.click()
  await waitForUpdates()
  expect(diffPanel.textContent).toContain(
    'Diff unavailable: recorded model run missing is unavailable',
  )
  expect(
    fetchMock.mock.calls.every(([, init]) => !init?.method || init.method === 'GET'),
  ).toBe(true)
  app.unmount()
  host.remove()
  vi.unstubAllGlobals()
}, 30000)
