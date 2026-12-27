import { createApp, nextTick } from 'vue'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import CheckRunsPanel from '../src/components/quality/CheckRunsPanel.vue'
import OperatorMotionCorePanels from '../src/components/quality/OperatorMotionCorePanels.vue'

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

const tick = async () => {
  for (let index = 0; index < 10; index += 1) {
    await new Promise((resolve) => setTimeout(resolve, 5))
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

function mount(component: any, props: Record<string, unknown>) {
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(component, props)
  app.use(VueQueryPlugin, {
    queryClient: new QueryClient({ defaultOptions: { queries: { retry: false } } }),
  })
  app.mount(host)
  return { host, app }
}

afterEach(() => vi.unstubAllGlobals())

test('loads deterministic checks, shows unavailable runs and summary contradiction counts', async () => {
  vi.stubGlobal('fetch', vi.fn(async (input: string) => {
    expect(input).toContain('/episodes/3/check-runs')
    return response({
      project_id: 'p',
      episode_index: 3,
      runs: [
        {
          run_id: 'run-1',
          status: 'available',
          checks: [{ check_id: 'camera_stream', status: 'unconfigured', reason: 'camera missing', limitations: ['no declaration'] }],
          events: [{
            schema_version: 'v1',
            event_id: 'event-1',
            episode_id: 'p/ep-3',
            scope: 'episode',
            code: 'video_missing',
            category: 'video',
            severity: 'warning',
            summary: 'Video missing',
            detail_target: { project_id: 'p', run_id: 'run-1', stage_id: 'visual_quality' },
            evidence: [{ kind: 'frame', camera: 'cam_front', frame: 8, timestamp_seconds: 1.2 }],
            confidence: 0.7,
            limitation: 'no video source',
            producer: { kind: 'deterministic', name: 'checks', version: '1' },
            created_at: '2026-12-27T00:00:00Z',
          }, {
            schema_version: 'v1',
            event_id: 'event-2',
            episode_id: 'p/ep-3',
            scope: 'episode',
            code: 'signal_jump',
            category: 'signal',
            severity: 'warning',
            summary: 'Signal interval',
            start_seconds: 2,
            end_seconds: 4,
            detail_target: { project_id: 'p', run_id: 'run-1', stage_id: 'sudden_change' },
            evidence: [{ kind: 'interval', start_seconds: 2, end_seconds: 4, signal: 'action.gripper' }],
            confidence: 0.8,
            limitation: 'sampled interval',
            producer: { kind: 'deterministic', name: 'checks', version: '1' },
            created_at: '2026-12-27T00:00:00Z',
          }, {
            schema_version: 'v1',
            event_id: 'event-3',
            episode_id: 'p/ep-3',
            scope: 'episode',
            code: 'metadata_missing',
            category: 'metadata',
            severity: 'warning',
            summary: 'Metadata context only',
            detail_target: { project_id: 'p', run_id: 'run-1', stage_id: 'metadata_completeness' },
            evidence: [],
            confidence: null,
            limitation: 'source metadata absent',
            producer: { kind: 'deterministic', name: 'checks', version: '1' },
            created_at: '2026-12-27T00:00:00Z',
          }],
        },
        { run_id: 'run-2', status: 'unavailable', reason: 'checks.json is unreadable', checks: [], events: [] },
      ],
      total: 2,
      limit: 100,
      offset: 0,
    })
  }))
  const selected = vi.fn()
  const { host, app } = mount(CheckRunsPanel, {
    projectId: 'p',
    episodeIndex: 3,
    onSelect: selected,
    filterSummary: {
      consistency: {
        consistent: false,
        inconsistencies: [{
          stage_id: 'visual_quality',
          stored_status: 'passed',
          expected_status: 'skipped',
          status_counts: { skipped: 2 },
          reasons: ['video_missing'],
        }],
      },
    },
  })
  await tick()
  expect(host.textContent).toContain('camera missing')
  expect(host.textContent).toContain('checks.json is unreadable')
  expect(host.textContent).toContain('Counts: {"skipped":2}')
  expect(host.textContent).toContain('Confidence')
  const frameButton = [...host.querySelectorAll('button')].find((button) => button.textContent?.includes('Video missing'))!
  frameButton.click()
  expect(selected.mock.calls[0][0]).toMatchObject({ frame: { camera: 'cam_front', frame: 8 } })
  const signalButton = [...host.querySelectorAll('button')].find((button) => button.textContent?.includes('Signal interval'))!
  signalButton.click()
  expect(selected.mock.calls[1][0]).toMatchObject({
    stageId: 'sudden_change',
    interval: { startSeconds: 2, endSeconds: 4 },
    signalNames: ['action.gripper'],
  })
  const contextButton = [...host.querySelectorAll('button')].find((button) => button.textContent?.includes('Metadata context only'))!
  contextButton.click()
  expect(selected.mock.calls[2][0]).toMatchObject({
    stageId: 'metadata_completeness',
    frame: null,
    original: { code: 'metadata_missing' },
  })
  app.unmount()
})

test('shows operator registry, resolved MotionCore runtime, tasks and archive state', async () => {
  vi.stubGlobal('fetch', vi.fn(async (input: string, init?: RequestInit) => {
    if (input.includes('/annotation-operators')) {
      if (init?.method === 'POST') return response({ detail: 'manifest is incomplete' }, 400)
      return response({ operators: [{
        operator_id: 'op',
        versions: { '1.0.0': { active: true, capabilities: { signal: true }, manifest: { capabilities: { signal: true } } } },
      }] })
    }
    if (input.includes('/episodes/2/motioncore/signals')) {
      return response({
        mode: 'mock',
        signals: { 'mc.grip': [0, 1] },
        lineage: {
          remote_task_id: 'task-1',
          artifact_id: 'artifact-1',
          provenance_ref: 'motioncore/task-1/artifact-1',
          provenance_hash: 'a'.repeat(64),
        },
      })
    }
    if (input.includes('/motioncore/runtime')) {
      return response({
        mode: 'production',
        status: 'unavailable',
        reason: 'protocol_unconfirmed',
        endpoint_configured: true,
        credential_configured: true,
        protocol_confirmed: false,
        tasks: [
          {
            client_task_id: 'client-1',
            task_id: null,
            state: 'failed',
            progress: null,
            error: null,
            artifacts: [],
            mode: 'production',
            cancellation: null,
            transport_error: { kind: 'timeout', message: 'timed out' },
          },
          {
            client_task_id: 'client-2',
            task_id: 'task-2',
            state: 'cancelled',
            progress: null,
            error: null,
            artifacts: [],
            mode: 'production',
            cancellation: { actor: 'reviewer-1', reason: 'operator stop' },
            transport_error: null,
          },
        ],
      })
    }
    if (input.includes('/archive/evidence/2')) {
      return response({
        episode_index: 2,
        bundle_status: 'complete',
        members: [{ role: 'motioncore', ref: 'bundle://motioncore', sha256: 'b'.repeat(64), valid: true, errors: [] }],
        verification: { valid: true, errors: [] },
      })
    }
    if (input.includes('/motioncore/signals/import')) return response({ detail: 'mc.unknown is not registered' }, 400)
    return response({ signals: [{ name: 'mc.grip', value_type: 'scalar', derivation: 'test' }] })
  }))
  const { host, app } = mount(OperatorMotionCorePanels, { projectId: 'p', episodeIndex: 2 })
  await tick()
  expect(host.textContent).toContain('op')
  expect(host.textContent).toContain('1.0.0')
  expect(host.textContent).toContain('mock')
  expect(host.textContent).toContain('1 signals')
  expect(host.textContent).toContain('Resolved mode')
  expect(host.textContent).toContain('production · unavailable (protocol_unconfirmed)')
  expect(host.textContent).toContain('Endpoint availability')
  expect(host.textContent).toContain('endpoint configured · credential configured · protocol unconfirmed')
  expect(host.textContent).toContain('Task status / failure / cancellation')
  expect(host.textContent).toContain('client-1 failed failure=timeout')
  expect(host.textContent).toContain('client-2 cancelled cancelled_by=reviewer-1:operator stop')
  expect(host.textContent).toContain('Production archive state')
  expect(host.textContent).toContain('complete · motioncore member verified')
  expect(host.textContent).toContain('task-1')
  expect(host.textContent).toContain('artifact-1')
  expect(host.textContent).toContain('motioncore/task-1/artifact-1')
  const manifest = host.querySelector<HTMLTextAreaElement>('textarea[aria-label="Operator manifest JSON"]')!
  manifest.value = '{}'
  manifest.dispatchEvent(new Event('input', { bubbles: true }))
  await nextTick()
  const register = [...host.querySelectorAll('button')].find((button) => button.textContent?.includes('Register operator manifest'))!
  register.click()
  await tick()
  expect(host.textContent).toContain('manifest is incomplete')

  const importInput = host.querySelector<HTMLTextAreaElement>('textarea[aria-label="MotionCore signal import JSON"]')!
  importInput.value = JSON.stringify({ signals: [], lineage: {} })
  importInput.dispatchEvent(new Event('input', { bubbles: true }))
  await nextTick()
  const importButton = [...host.querySelectorAll('button')].find((button) => button.textContent?.includes('Import mc.* signals'))!
  importButton.click()
  await tick()
  const confirmImport = [...document.body.querySelectorAll('button')].find((button) => button.textContent?.trim() === 'OK')!
  confirmImport.click()
  await tick()
  expect(host.textContent).toContain('mc.unknown is not registered')
  app.unmount()
})
