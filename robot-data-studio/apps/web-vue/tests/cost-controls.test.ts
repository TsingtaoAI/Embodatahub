import { createApp, nextTick } from 'vue'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import QualityPage from '../src/pages/QualityPage.vue'
import { translations } from '../src/i18n'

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

const api = vi.hoisted(() => ({
  listEpisodes: vi.fn(),
  listFormats: vi.fn(),
  getArchiveState: vi.fn(),
  listProjectMissions: vi.fn(),
  getCostTable: vi.fn(),
  continueBudget: vi.fn(),
  runPipelineStream: vi.fn(),
  getFilterDetail: vi.fn(),
  getNormalizedEvents: vi.fn(),
  getEpisodeNormalizedEvents: vi.fn(),
  getLabelTimeline: vi.fn(),
  getLegacySubtasks: vi.fn(),
  produceLabelTimeline: vi.fn(),
  replayLabelTimeline: vi.fn(),
  exportLabelTimeline: vi.fn(),
}))
vi.mock('../src/api', async (original) => ({
  ...(await original<typeof import('../src/api')>()),
  ...api,
}))

async function waitForUpdates() {
  for (let index = 0; index < 20; index += 1) {
    await new Promise((resolve) => setTimeout(resolve, 10))
    await nextTick()
  }
}

function findButton(host: HTMLElement, text: string) {
  const button = [...host.querySelectorAll('button')].find((item) =>
    item.textContent?.includes(text),
  )
  if (!button) throw new Error(`Button not found: ${text}`)
  return button
}

async function mountPage() {
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(QualityPage, {
    copy: translations.en,
    project: {
      id: 'project',
      dataset: {
        path: '/data',
        total_episodes: 1,
        total_frames: 1,
        fps: 1,
        features: {},
        video_keys: [],
        format: 'hdf5',
        version: '1',
      },
    },
    vlm: { enabled: false },
    vlmDirty: false,
  })
  app.use(VueQueryPlugin, {
    queryClient: new QueryClient({ defaultOptions: { queries: { retry: false } } }),
  })
  app.mount(host)
  await waitForUpdates()
  return { host, app }
}

beforeEach(() => {
  Object.values(api).forEach((fn) => fn.mockReset())
  api.listEpisodes.mockResolvedValue([])
  api.listFormats.mockResolvedValue([])
  api.getArchiveState.mockResolvedValue({
    mission_uuid: null,
    items: [],
    summary: { passed: 0, archived: 0, failed: 0 },
  })
  api.listProjectMissions.mockResolvedValue({ missions: [] })
  api.getNormalizedEvents.mockResolvedValue([])
  api.getEpisodeNormalizedEvents.mockResolvedValue([])
  api.getLabelTimeline.mockResolvedValue(null)
  api.getLegacySubtasks.mockResolvedValue({
    view: 'legacy',
    episode_id: 'project/ep-1',
    subtasks: [],
    missing_v1_fields: [],
  })
})

afterEach(() => {
  vi.restoreAllMocks()
})

test('downloads the signed URL returned by the cost-table metadata endpoint', async () => {
  const signedUrl = '/api/artifacts/cost-table-project.json?exp=42&sig=abc'
  api.getCostTable.mockResolvedValue({ format: 'json', url: signedUrl })
  const anchorClick = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  const { host, app } = await mountPage()

  findButton(host, `${translations.en.cost.exportTable} (JSON)`).click()
  await waitForUpdates()

  expect(api.getCostTable).toHaveBeenCalledWith('project', 'json')
  expect(anchorClick).toHaveBeenCalledTimes(1)
  const anchor = anchorClick.mock.instances[0] as unknown as HTMLAnchorElement
  expect(anchor.getAttribute('href')).toBe(signedUrl)
  expect(anchor.getAttribute('download')).toBe('cost-table-project.json')
  app.unmount()
  host.remove()
})

test('shows the cost-table unavailable message when export metadata fails', async () => {
  api.getCostTable.mockRejectedValue(new Error('offline'))
  const { host, app } = await mountPage()

  findButton(host, `${translations.en.cost.exportTable} (CSV)`).click()
  await waitForUpdates()

  expect(api.getCostTable).toHaveBeenCalledWith('project', 'csv')
  expect(host.textContent).toContain(translations.en.cost.costTableUnavailable)
  app.unmount()
  host.remove()
})

test('disables continue while accepting cost and shows its error without duplicating the pause error', async () => {
  const pause = { message: 'run paused for budget', estimated_cost: 12.5, budget: 10 }
  api.runPipelineStream.mockImplementation(
    (_projectId, _vlm, _indexes, _rules, _onProgress, onBudgetPaused) => {
      onBudgetPaused?.(pause)
      return Promise.reject(Object.assign(new Error(pause.message), { budgetPaused: pause }))
    },
  )
  let rejectContinue!: (reason: Error) => void
  api.continueBudget.mockImplementation(
    () => new Promise((_resolve, reject) => { rejectContinue = reject }),
  )
  const { host, app } = await mountPage()

  findButton(host, translations.en.viewer.runCleaning).click()
  await waitForUpdates()
  expect(host.textContent).toContain(translations.en.cost.budgetPaused)
  expect(host.textContent).not.toContain(pause.message)

  const continueButton = findButton(host, translations.en.cost.continue)
  expect(continueButton.disabled).toBe(false)
  continueButton.click()
  await nextTick()
  expect(findButton(host, translations.en.cost.continue).disabled).toBe(true)
  expect(api.continueBudget).toHaveBeenCalledWith('project', 12.5)

  rejectContinue(new Error('continue denied'))
  await waitForUpdates()
  expect(host.textContent).toContain('continue denied')
  expect(host.textContent).not.toContain(pause.message)
  expect(findButton(host, translations.en.cost.continue).disabled).toBe(false)
  app.unmount()
  host.remove()
})
