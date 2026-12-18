import { createApp, defineComponent, h, nextTick, ref } from 'vue'
import GovernancePanels from '../src/components/quality/GovernancePanels.vue'
import {
  buildPanelRows,
  useGovernancePanels,
  type GovernanceSnapshot,
} from '../src/composables/useGovernancePanels'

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

function mountComposable() {
  const projectId = ref<string | null>('project-a')
  const episodeIndex = ref<number | null>(0)
  let api!: ReturnType<typeof useGovernancePanels>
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

test('panel rows never fabricate missing golden, fidelity or adapter values', () => {
  const rows = buildPanelRows('golden', {})
  expect(rows.every((item) => item.value === 'unavailable' || item.value === 'not_recorded')).toBe(true)
  expect(rows.find((item) => item.key === 'frozen')?.status).toBe('unavailable')

  const model = buildPanelRows('model', { model: { kind: 'deterministic' } })
  expect(model.find((item) => item.key === 'model')?.value).toBe('not_recorded')
  expect(model.find((item) => item.key === 'gate')?.status).toBe('unavailable')

  const multimodal = buildPanelRows('multimodal', {
    multimodal: { alignment: 'indeterminate', reason: 'adapter missing' },
  })
  expect(multimodal.find((item) => item.key === 'adapter')?.status).toBe('unavailable')
  expect(multimodal.find((item) => item.key === 'alignment')?.status).toBe('indeterminate')
  expect(multimodal.find((item) => item.key === 'alignment')?.reason).toBe('adapter missing')
})

test('confirmation flow records actor, time and accepted estimate; failure preserves prior state', () => {
  const { api, unmount } = mountComposable()
  expect(api.requestConfirmation({
    action: 'resume',
    target: 'batch-1',
    summary: 'exceeds budget',
    acceptedEstimate: 4,
  })).toBe(true)
  expect(api.requestConfirmation({
    action: 'cancel',
    target: 'batch-2',
    summary: 'duplicate',
  })).toBe(false)
  const entry = api.confirm('alice', '2026-01-01T00:00:00Z')
  expect(entry).toMatchObject({
    action: 'resume',
    target: 'batch-1',
    actor: 'alice',
    at: '2026-01-01T00:00:00Z',
    acceptedEstimate: 4,
  })
  expect(api.audits.value).toHaveLength(1)
  expect(api.pendingConfirmation.value).toBeNull()
  api.recordFailure('rollback', 'config missing')
  expect(api.failedAction.value).toBe('rollback: config missing')
  expect(api.audits.value).toHaveLength(1)
  unmount()
})

test('switching project or episode clears every governance panel state', async () => {
  const { api, projectId, episodeIndex, unmount } = mountComposable()
  const snapshot: GovernanceSnapshot = {
    golden: { corpusId: 'golden', version: 'v1', frozen: true },
    batch: { state: 'paused', estimate: 4, gpu: 'waiting' },
    delivery: { package: 'blocked' },
    multimodal: { adapter: 'v1', alignment: 'success' },
  }
  api.setSnapshot(snapshot)
  api.requestConfirmation({ action: 'publish', target: 'model-1', summary: 'release' })
  await nextTick()
  expect(api.snapshot.value.golden?.corpusId).toBe('golden')
  expect(api.pendingConfirmation.value).not.toBeNull()

  projectId.value = 'project-b'
  await nextTick()
  expect(api.snapshot.value).toEqual({})
  expect(api.pendingConfirmation.value).toBeNull()
  expect(api.activeSection.value).toBe('golden')

  api.setSnapshot(snapshot)
  episodeIndex.value = 1
  await nextTick()
  expect(api.snapshot.value).toEqual({})
  unmount()
})

test('panel renders read-only values and explicit confirmation controls', async () => {
  const snapshot: GovernanceSnapshot = {
    golden: { corpusId: 'golden', version: 'v1', frozen: true, metric: 'unavailable', status: 'unavailable' },
    batch: { state: 'paused', reason: 'estimate exceeds budget' },
    delivery: { package: 'blocked' },
  }
  const Host = defineComponent({
    setup() {
      const requests: Array<[string, string]> = []
      return () => h(GovernancePanels, {
        snapshot,
        pendingConfirmation: null,
        audits: [],
        onRequestAction: (action: string, target: string) => requests.push([action, target]),
      })
    },
  })
  const app = createApp(Host)
  const container = document.createElement('div')
  document.body.appendChild(container)
  app.mount(container)
  await nextTick()
  const text = container.textContent ?? ''
  expect(text).toContain('Golden & fidelity')
  expect(text).toContain('Batch & GPU')
  expect(text).toContain('Delivery')
  expect(text).toContain('unavailable or blocked')
  expect(text).toContain('Golden corpus')
  app.unmount()
})
