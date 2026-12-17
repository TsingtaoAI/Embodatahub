import { createApp, nextTick } from 'vue'
import { VueQueryPlugin } from '@tanstack/vue-query'
import CleaningReport from '../src/components/report/CleaningReport.vue'
import { buildCleaningReport, downloadCleaningReport } from '../src/utils/cleaningReport'
import { translations } from '../src/i18n'

const api = vi.hoisted(() => ({ getReportSignals: vi.fn() }))
vi.mock('../src/api', async (original) => ({
  ...(await original<typeof import('../src/api')>()),
  ...api,
}))

async function waitForUpdates() {
  for (let index = 0; index < 15; index += 1) {
    await new Promise((resolve) => setTimeout(resolve, 10))
    await nextTick()
  }
}

const project = {
  id: 'project',
  dataset: {
    path: '/data/demo',
    format: 'hdf5',
    version: '1',
    robot_type: 'robot',
    total_episodes: 2,
    total_frames: 20,
    fps: 10,
    video_keys: ['camera'],
    scalar_keys: [],
    features: {},
  },
}
const episodes = [
  { episode_index: 1, tasks: ['pick'], duration_seconds: 1 },
  { episode_index: 2, tasks: ['place'], duration_seconds: 2 },
]
const summary = {
  total: 2,
  passed_count: 1,
  review_count: 1,
  excluded_count: 0,
  unscored_count: 0,
  scorer_version: '1',
  results: [
    { episode_index: 1, score: 0.9, status: 'passed', per_attribute_scores: { smoothness: 0.8 } },
    { episode_index: 2, score: 0.5, status: 'review', per_attribute_scores: { smoothness: 0.6 } },
  ],
}

test('shows scores, loads signals, switches episodes and exports passed indexes', async () => {
  api.getReportSignals.mockResolvedValue({
    gripper_series: [
      { label: 'gripper', dimension_index: 0, points: [{ timestamp: 0, value: 0.5 }] },
    ],
    episode_durations: [
      { episode_index: 1, duration_seconds: 1 },
      { episode_index: 2, duration_seconds: 2 },
    ],
    mean_episode_duration_seconds: 1.5,
    gripper_unavailable_reason: null,
  })
  const host = document.createElement('div')
  document.body.append(host)
  const onExportClean = vi.fn()
  const app = createApp(CleaningReport, {
    copy: translations.en,
    project,
    episodes,
    summary,
    filters: null,
    exportPending: false,
    exportError: null,
    onExportClean,
  })
  app.use(VueQueryPlugin)
  app.mount(host)
  await waitForUpdates()
  expect(host.textContent).toContain('70 / 100')
  expect(host.textContent).toContain('gripper')
  expect(host.querySelector('[aria-label="Gripper opening curve"]')).not.toBeNull()
  const episodeSelect = host.querySelector('select')!
  episodeSelect.value = '2'
  episodeSelect.dispatchEvent(new Event('change', { bubbles: true }))
  await waitForUpdates()
  expect(api.getReportSignals).toHaveBeenCalledWith('project', 2)
  const exportButton = [...host.querySelectorAll('button')].find(
    (button) => button.textContent?.trim() === translations.en.report.exportCleanDataset,
  )!
  exportButton.click()
  expect(onExportClean).toHaveBeenCalledWith([1])
  app.unmount()
  host.remove()
})

test('shows rerun state and execution factor summary without inventing legacy values', async () => {
  api.getReportSignals.mockResolvedValue({
    gripper_series: [],
    episode_durations: [
      { episode_index: 1, duration_seconds: 1 },
      { episode_index: 2, duration_seconds: 2 },
    ],
    mean_episode_duration_seconds: 1.5,
    gripper_unavailable_reason: null,
  })
  const rerunSummary = {
    ...summary,
    scorer_version: 'quality-rules-v3',
    requires_rerun: true,
    previous_scorer_version: 'quality-rules-v2',
    results: [
      {
        ...summary.results[0],
        execution_factors: {
          cleanliness: { value: 0.9, limitation: null },
          steadiness: { value: null, limitation: 'unavailable stages: sudden_change' },
          efficiency: { value: 0.4, limitation: null },
        },
      },
      { ...summary.results[1], execution_factors: null },
    ],
  }
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(CleaningReport, {
    copy: translations.en,
    project,
    episodes,
    summary: rerunSummary,
    filters: null,
    exportPending: false,
    exportError: null,
  })
  app.use(VueQueryPlugin)
  app.mount(host)
  await waitForUpdates()
  const text = host.textContent ?? ''
  expect(text).toContain(translations.en.quality.rerunRequired)
  expect(text).toContain('quality-rules-v2')
  expect(text).toContain(translations.en.quality.executionFactors)
  expect(text).toContain(translations.en.quality.unifiedScore)
  expect(text).toContain(translations.en.quality.deterministicScore)
  expect(text).toContain(translations.en.quality.vlmScore)
  expect(text).toContain(translations.en.quality.cleanliness)
  expect(text).toContain(translations.en.quality.efficiency)
  expect(text).toContain(translations.en.quality.unavailable)
  app.unmount()
  host.remove()
})

test('report payload keeps statistics, filters and signal error', () => {
  const payload = buildCleaningReport(
    project as never,
    episodes as never,
    summary as never,
    null,
    null,
    new Error('unavailable'),
  )
  expect(payload.episode_statistics).toEqual({
    count: 2,
    duration_seconds: 3,
    tasks: ['pick', 'place'],
  })
  expect(payload.signals).toEqual({ available: false, error: 'unavailable' })
})

test('keeps the duration chart when the gripper dimensions are unavailable', async () => {
  api.getReportSignals.mockResolvedValue({
    gripper_series: [],
    episode_durations: [{ episode_index: 1, duration_seconds: 1 }],
    mean_episode_duration_seconds: 1,
    gripper_unavailable_reason: 'no_named_gripper_dimensions',
  })
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(CleaningReport, {
    copy: translations.en,
    project,
    episodes,
    summary,
    filters: null,
    exportPending: false,
    exportError: null,
  })
  app.use(VueQueryPlugin)
  app.mount(host)
  await waitForUpdates()
  expect(host.textContent).toContain(translations.en.report.noNamedGripperDimensions)
  expect(host.querySelector('[aria-label="Episode duration distribution"]')).not.toBeNull()
  app.unmount()
  host.remove()
})


test('downloads the report with the dataset name and revokes the object URL', () => {
  const createUrl = vi.fn().mockReturnValue('blob:report')
  const revokeUrl = vi.fn()
  vi.stubGlobal('URL', Object.assign(class extends URL {}, { createObjectURL: createUrl, revokeObjectURL: revokeUrl }))
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined)
  const payload = buildCleaningReport(project as never, episodes as never, summary as never, null, null, null)
  downloadCleaningReport('demo', payload)
  expect(createUrl).toHaveBeenCalledWith(expect.any(Blob))
  expect(click).toHaveBeenCalledOnce()
  expect(revokeUrl).toHaveBeenCalledWith('blob:report')
  click.mockRestore()
  vi.unstubAllGlobals()
})
