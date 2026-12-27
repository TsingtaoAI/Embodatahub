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
  warmRecording: vi.fn(),
  runPipelineStream: vi.fn(),
  updateEpisodeDecision: vi.fn(),
  getReviewAlerts: vi.fn().mockResolvedValue({ items: [], total: 0, limit: 100, offset: 0 }),
  getReportSignals: vi.fn(),
  getFilterDetail: vi.fn(),
  getNormalizedEvents: vi.fn().mockResolvedValue([]),
  getEpisodeNormalizedEvents: vi.fn().mockResolvedValue([]),
  getLabelTimeline: vi.fn().mockResolvedValue(null),
  getLegacySubtasks: vi.fn().mockResolvedValue({
    view: 'legacy',
    episode_id: 'project/ep-1',
    subtasks: [],
    missing_v1_fields: [],
  }),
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

test('verification updates a result without advancing and approval advances to next review', async () => {
  const base = {
    score: 0.5,
    data_quality_score: 0.5,
    task_success_score: null,
    status: 'review',
    source: 'auto',
    per_attribute_scores: {},
    findings: [],
    review_note: null,
    review: null,
    updated_at: '2026-01-01',
  }
  const episodes = [1, 2].map((index) => ({
    episode_index: index,
    tasks: [],
    subtasks: [],
    length: 1,
    duration_seconds: 1,
  }))
  const results = [1, 2].map((index) => ({ ...base, episode_index: index }))
  api.listEpisodes.mockResolvedValue(episodes)
  api.listFormats.mockResolvedValue([])
  api.getArchiveState.mockResolvedValue({
    mission_uuid: null,
    items: [],
    summary: { passed: 0, archived: 0, failed: 0 },
  })
  api.listProjectMissions.mockResolvedValue({ missions: [] })
  api.warmRecording.mockResolvedValue({ status: 'warmed' })
  api.runPipelineStream.mockResolvedValue({
    cleaning: {
      summary: {
        total: 2,
        results,
        passed_count: 0,
        review_count: 2,
        excluded_count: 0,
        unscored_count: 0,
        scorer_version: '1',
      },
    },
    filters: { summary: { episodes: [], stages: [] } },
  })
  api.getReportSignals.mockResolvedValue({
    gripper_series: [],
    episode_durations: [],
    mean_episode_duration_seconds: 0,
    gripper_unavailable_reason: null,
  })
  api.updateEpisodeDecision.mockImplementation((_project, index, { action }) =>
    Promise.resolve({
      ...base,
      episode_index: index,
      status: action === 'approve' ? 'passed' : 'review',
      review: {
        stage: action === 'verify' ? 'verified' : 'approved',
        verification: null,
        approval: null,
        manual: null,
      },
      review_sync: { status: 'skipped', reason: 'dataset is not registered in NestJS' },
    }),
  )
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(QualityPage, {
    copy: translations.en,
    project: {
      id: 'project',
      dataset: {
        path: '/data',
        total_episodes: 2,
        total_frames: 2,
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
  app.use(VueQueryPlugin)
  app.mount(host)
  await waitForUpdates()
  const first = [...host.querySelectorAll('button')].find((button) =>
    button.textContent?.includes('000001'),
  )!
  first.click()
  const clean = [...host.querySelectorAll('button')].find(
    (button) => button.textContent?.trim() === translations.en.viewer.runCleaning,
  )!
  clean.click()
  await waitForUpdates()
  const inspect = [...host.querySelectorAll('button')].find(
    (button) => button.textContent?.trim() === translations.en.report.inspectEpisodes,
  )!
  inspect.click()
  await nextTick()
  const verify = [...host.querySelectorAll('button')].find(
    (button) => button.textContent?.trim() === translations.en.review.verify,
  )!
  verify.click()
  await waitForUpdates()
  expect(host.querySelector('article')?.textContent).toContain('000001')
  const approve = [...host.querySelectorAll('button')].find(
    (button) => button.textContent?.trim() === translations.en.review.approve,
  )!
  approve.click()
  await waitForUpdates()
  expect(host.querySelector('article')?.textContent).toContain('000002')
  app.unmount()
  host.remove()
})

test('disables competing cleaning actions and displays streaming progress', async () => {
  api.listEpisodes.mockResolvedValue([{ episode_index: 1, tasks: [], subtasks: [], length: 1, duration_seconds: 1 }])
  api.listFormats.mockResolvedValue([])
  api.getArchiveState.mockResolvedValue({ mission_uuid: null, items: [], summary: { passed: 0, archived: 0, failed: 0 } })
  api.listProjectMissions.mockResolvedValue({ missions: [] })
  api.warmRecording.mockResolvedValue({ status: 'warmed' })
  let complete!: (value: unknown) => void
  api.runPipelineStream.mockImplementation((_project, _vlm, _indexes, _rules, onProgress) => {
    onProgress({ phase: 'filters', completed: 1, total: 2 })
    return new Promise((resolve) => { complete = resolve })
  })
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(QualityPage, {
    copy: translations.en,
    project: { id: 'project', dataset: { path: '/data', total_episodes: 1, total_frames: 1, fps: 1 } },
    vlm: { enabled: false }, vlmDirty: false,
  })
  app.use(VueQueryPlugin)
  app.mount(host)
  await waitForUpdates()
  const episode = [...host.querySelectorAll('button')].find((button) => button.textContent?.includes('000001'))!
  episode.click()
  await nextTick()
  const selected = [...host.querySelectorAll('button')].find((button) => button.textContent?.trim() === translations.en.viewer.runSelected)!
  const all = [...host.querySelectorAll('button')].find((button) => button.textContent?.trim() === translations.en.viewer.runCleaning)!
  selected.click()
  await waitForUpdates()
  expect(selected.disabled).toBe(true)
  expect(all.disabled).toBe(true)
  expect(host.textContent).toContain('25%')
  complete({ cleaning: { summary: { total: 0, results: [] } }, filters: { summary: { episodes: [], stages: [] } } })
  await waitForUpdates()
  app.unmount()
  host.remove()
})

test('filters by finding without changing cleaning rule configuration', async () => {
  const stages = ['visual_quality', 'sudden_change', 'state_action_alignment', 'extreme_value', 'metadata_completeness', 'multimodal_alignment']
  const episodes = [1, 2].map((index) => ({ episode_index: index, tasks: [], subtasks: [], length: 1, duration_seconds: 1 }))
  const results = [1, 2].map((index) => ({
    episode_index: index, score: 0.5, status: 'review', source: 'auto', per_attribute_scores: {}, findings: [], review: null,
  }))
  const filtered = [1, 2].map((index) => ({
    episode_index: index,
    stage_status: Object.fromEntries(stages.map((stage) => [stage, {
      count: index === 2 && stage === 'sudden_change' ? 0 : 1,
      status: 'review', score: 0.5, severity: 'warning', skipped_reason: null,
    }])),
    critical_findings: [],
  }))
  api.listEpisodes.mockResolvedValue(episodes)
  api.listFormats.mockResolvedValue([])
  api.getArchiveState.mockResolvedValue({ mission_uuid: null, items: [], summary: { passed: 0, archived: 0, failed: 0 } })
  api.listProjectMissions.mockResolvedValue({ missions: [] })
  api.warmRecording.mockResolvedValue({ status: 'warmed' })
  api.getReportSignals.mockResolvedValue({ gripper_series: [], episode_durations: [], mean_episode_duration_seconds: 0, gripper_unavailable_reason: null })
  api.runPipelineStream.mockResolvedValue({
    cleaning: { summary: { total: 2, results, passed_count: 0, review_count: 2, excluded_count: 0, unscored_count: 0, scorer_version: '1' } },
    filters: { summary: { episodes: filtered, stages: [] } },
  })
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(QualityPage, {
    copy: translations.en,
    project: { id: 'project', dataset: { path: '/data', total_episodes: 2, total_frames: 2, fps: 1, features: {}, video_keys: [], format: 'hdf5', version: '1' } },
    vlm: { enabled: false }, vlmDirty: false,
  })
  app.use(VueQueryPlugin)
  app.mount(host)
  await waitForUpdates()
  const clean = [...host.querySelectorAll('button')].find((button) => button.textContent?.trim() === translations.en.viewer.runCleaning)!
  clean.click()
  await waitForUpdates()
  const inspect = [...host.querySelectorAll('button')].find((button) => button.textContent?.trim() === translations.en.report.inspectEpisodes)!
  inspect.click()
  await nextTick()
  const visualFilter = host.querySelector<HTMLInputElement>(`input[aria-label="${translations.en.filters.visualQuality}"]`)!
  visualFilter.click()
  await nextTick()
  expect(host.querySelector('input[aria-label="Select episode 1"]')).not.toBeNull()
  expect(host.querySelector('input[aria-label="Select episode 2"]')).toBeNull()
  clean.click()
  await waitForUpdates()
  const latestCall = api.runPipelineStream.mock.calls.at(-1)!
  expect(latestCall[3].enabled_filter_stages).toContain('visual_quality')
  expect(latestCall[3].execution_weights).toEqual({
    cleanliness: 1,
    steadiness: 1,
    efficiency: 1,
  })
  app.unmount()
  host.remove()
})


test('opens the selected episode filter details and clears them on episode change', async () => {
  api.listEpisodes.mockResolvedValue([1, 2].map((index) => ({
    episode_index: index, tasks: [], subtasks: [], length: 1, duration_seconds: 1,
  })))
  api.listFormats.mockResolvedValue([])
  api.getArchiveState.mockResolvedValue({ mission_uuid: null, items: [], summary: { passed: 0, archived: 0, failed: 0 } })
  api.listProjectMissions.mockResolvedValue({ missions: [] })
  api.warmRecording.mockResolvedValue({ status: 'warmed' })
  api.getFilterDetail.mockResolvedValue({
    stage_id: 'visual_quality', episode_index: 1, title: 'Visual detail', status: 'passed',
    series: {}, thresholds: {}, table_rows: [], parameters: {}, findings: [], skipped_reason: null,
  })
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(QualityPage, {
    copy: translations.en,
    project: { id: 'project', dataset: { path: '/data', total_episodes: 2, total_frames: 2, fps: 1 } },
    vlm: { enabled: false }, vlmDirty: false,
  })
  app.use(VueQueryPlugin)
  app.mount(host)
  await waitForUpdates()
  const first = [...host.querySelectorAll('button')].find((button) => button.textContent?.includes('000001'))!
  first.click()
  await nextTick()
  const visual = [...host.querySelectorAll('button')].find((button) => button.textContent?.trim() === translations.en.filters.visualQuality)!
  visual.click()
  await waitForUpdates()
  expect(api.getFilterDetail).toHaveBeenCalledWith('project', 'visual_quality', 1)
  expect(host.textContent).toContain('Visual detail')
  const second = [...host.querySelectorAll('button')].find((button) => button.textContent?.includes('000002'))!
  second.click()
  await nextTick()
  expect(host.textContent).not.toContain('Visual detail')
  app.unmount()
  host.remove()
})

test('clicking a finding opens its stage and selects evidence without writing', async () => {
  const episodes = [{ episode_index: 1, tasks: [], subtasks: [], length: 20, duration_seconds: 2 }]
  const results = [{
    episode_index: 1,
    score: 0.5,
    status: 'review',
    source: 'auto',
    per_attribute_scores: {},
    findings: [{ code: 'action_jump', severity: 'warn', message: 'Action jumped' }],
    review: null,
  }]
  api.listEpisodes.mockResolvedValue(episodes)
  api.listFormats.mockResolvedValue([])
  api.getArchiveState.mockResolvedValue({
    mission_uuid: null, items: [], summary: { passed: 0, archived: 0, failed: 0 },
  })
  api.listProjectMissions.mockResolvedValue({ missions: [] })
  api.warmRecording.mockResolvedValue({ status: 'warmed' })
  api.getReportSignals.mockResolvedValue({
    gripper_series: [],
    episode_durations: [],
    mean_episode_duration_seconds: 0,
    gripper_unavailable_reason: null,
  })
  api.getNormalizedEvents.mockResolvedValue([])
  api.getLabelTimeline.mockResolvedValue(null)
  api.getLegacySubtasks.mockResolvedValue({
    view: 'legacy', episode_id: 'project/ep-1', subtasks: [], missing_v1_fields: [],
  })
  api.runPipelineStream.mockResolvedValue({
    cleaning: {
      summary: {
        total: 1,
        results,
        passed_count: 0,
        review_count: 1,
        excluded_count: 0,
        unscored_count: 0,
        scorer_version: '1',
      },
    },
    filters: { summary: { episodes: [], stages: [] } },
  })
  api.getFilterDetail.mockClear()
  api.getFilterDetail.mockResolvedValue({
    stage_id: 'sudden_change',
    episode_index: 1,
    title: 'Sudden change detail',
    status: 'review',
    series: { action: [0, 1, 2, 3, 4] },
    thresholds: {},
    table_rows: [],
    parameters: {},
    findings: [],
    skipped_reason: null,
  })
  api.updateEpisodeDecision.mockClear()
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(QualityPage, {
    copy: translations.en,
    project: {
      id: 'project',
      dataset: {
        path: '/data',
        total_episodes: 1,
        total_frames: 20,
        fps: 10,
        features: {},
        video_keys: [],
        format: 'hdf5',
        version: '1',
      },
    },
    vlm: { enabled: false },
    vlmDirty: false,
  })
  app.use(VueQueryPlugin)
  app.mount(host)
  await waitForUpdates()
  const clean = [...host.querySelectorAll('button')].find(
    (button) => button.textContent?.trim() === translations.en.viewer.runCleaning,
  )!
  clean.click()
  await waitForUpdates()
  const inspect = [...host.querySelectorAll('button')].find(
    (button) => button.textContent?.trim() === translations.en.report.inspectEpisodes,
  )!
  inspect.click()
  await nextTick()
  const finding = [...host.querySelectorAll('button')].find((button) =>
    button.textContent?.includes('Action jumped'),
  )!
  finding.click()
  await waitForUpdates()
  expect(api.getFilterDetail).toHaveBeenCalledWith('project', 'sudden_change', 1)
  expect(host.textContent).toContain('Sudden change detail')
  const panel = host.querySelector('.evidence-panel')!
  expect(panel).not.toBeNull()
  expect(panel.textContent).toContain('Action jumped')
  expect(panel.textContent).toContain(translations.en.evidence.locationUnavailable)
  expect(api.updateEpisodeDecision).not.toHaveBeenCalled()
  app.unmount()
  host.remove()
})


function basisEventEntry() {
  return {
    event: {
      schema_version: '1.0',
      event_id: 'evt-1',
      dataset_id: 'project',
      scope: 'episode',
      episode_id: 'project/ep-1',
      code: 'state_action_alignment',
      category: 'recording_fault',
      severity: 'warn',
      summary: 'state and action drifted',
      start_seconds: 1,
      end_seconds: 2,
      detail_target: {
        project_id: 'project',
        run_id: 'cleaning-state',
        stage_id: 'cleaning_state',
        episode_id: '1',
      },
      evidence: [{ kind: 'interval', start_seconds: 1, end_seconds: 2 }],
      confidence: null,
      limitation: 'test',
      producer: {
        kind: 'vlm',
        name: 'vlm-checker',
        version: '2.0',
        model_name: 'gpt-4o-mini',
        model_version: '2026-01',
        prompt_version: 'prompt-v3',
      },
      created_at: '2026-01-01T00:00:00Z',
    },
    original: {},
    notes: [],
  }
}

function legacyBasisEntry() {
  return {
    event: {
      view: 'legacy',
      original: { code: 'blur', message: 'Legacy blur event', episode_id: 'project/ep-1' },
      taxonomy_status: 'legacy-alias',
      missing_fields: ['producer'],
    },
    original: {},
    notes: [],
  }
}

async function mountReviewPage(
  opts: {
    episodeCount?: number
    events?: unknown[]
    eventsError?: Error
    decisionImpl?: (projectId: string, episodeIndex: number, body: any) => Promise<unknown>
  } = {},
) {
  const episodes = Array.from({ length: opts.episodeCount ?? 1 }, (_, offset) => ({
    episode_index: offset + 1,
    tasks: [],
    subtasks: [],
    length: 1,
    duration_seconds: 1,
  }))
  const results = episodes.map((episode) => ({
    episode_index: episode.episode_index,
    score: 0.5,
    data_quality_score: 0.5,
    task_success_score: null,
    status: 'review',
    source: 'auto',
    per_attribute_scores: {},
    findings: [],
    review_note: null,
    review: null,
    updated_at: '2026-01-01',
  }))
  api.listEpisodes.mockResolvedValue(episodes)
  api.listFormats.mockResolvedValue([])
  api.getArchiveState.mockResolvedValue({
    mission_uuid: null,
    items: [],
    summary: { passed: 0, archived: 0, failed: 0 },
  })
  api.listProjectMissions.mockResolvedValue({ missions: [] })
  api.warmRecording.mockResolvedValue({ status: 'warmed' })
  api.getReportSignals.mockResolvedValue({
    gripper_series: [],
    episode_durations: [],
    mean_episode_duration_seconds: 0,
    gripper_unavailable_reason: null,
  })
  api.runPipelineStream.mockResolvedValue({
    cleaning: {
      summary: {
        total: results.length,
        results,
        passed_count: 0,
        review_count: results.length,
        excluded_count: 0,
        unscored_count: 0,
        scorer_version: '1',
      },
    },
    filters: { summary: { episodes: [], stages: [] } },
  })
  api.getEpisodeNormalizedEvents.mockReset()
  if (opts.eventsError) {
    api.getEpisodeNormalizedEvents.mockRejectedValue(opts.eventsError)
  } else {
    api.getEpisodeNormalizedEvents.mockResolvedValue(opts.events ?? [])
  }
  const decision = opts.decisionImpl ?? (async (_projectId, episodeIndex, body) => ({
    ...results.find((item) => item.episode_index === episodeIndex),
    episode_index: episodeIndex,
    review: {
      stage: body.action === 'reject' ? 'rejected' : 'verified',
      verification: {
        action: body.action,
        actor: { uuid: 'u-1', name: 'Reviewer', email: null, role: null, anonymous: false },
        at: '2026-01-02T00:00:00Z',
        note: null,
        basis_event_ids: body.basis_event_ids ?? [],
        basis_events: [],
        producer_snapshots: [],
        vlm_snapshot: null,
        effective_status: 'review',
        gate_denial_reasons: [],
      },
      approval: null,
      manual: null,
      rejected_at: null,
    },
    review_sync: { status: 'skipped', reason: 'dataset is not registered in NestJS' },
  }))
  api.updateEpisodeDecision.mockReset()
  api.updateEpisodeDecision.mockImplementation(decision)
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(QualityPage, {
    copy: translations.en,
    project: {
      id: 'project',
      dataset: {
        path: '/data',
        total_episodes: episodes.length,
        total_frames: episodes.length,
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
  const clean = [...host.querySelectorAll('button')].find(
    (button) => button.textContent?.trim() === translations.en.viewer.runCleaning,
  )!
  clean.click()
  await waitForUpdates()
  const inspect = [...host.querySelectorAll('button')].find(
    (button) => button.textContent?.trim() === translations.en.report.inspectEpisodes,
  )!
  inspect.click()
  await waitForUpdates()
  return { host, app }
}

test('selects basis events read-only, submits them with verify and clears after success', async () => {
  const { host, app } = await mountReviewPage({
    events: [basisEventEntry(), legacyBasisEntry()],
  })
  const panel = host.querySelector('.review-panel')!
  expect(panel.textContent).toContain(translations.en.review.basisTitle)
  expect(panel.textContent).toContain('state and action drifted')
  expect(panel.textContent).toContain(translations.en.review.legacyNotCitable)
  const checkboxes = [...panel.querySelectorAll<HTMLInputElement>('.basis-list input[type="checkbox"]')]
  expect(checkboxes).toHaveLength(2)
  expect(checkboxes[1].disabled).toBe(true)
  checkboxes[0].click()
  await nextTick()
  expect(api.updateEpisodeDecision).not.toHaveBeenCalled()
  expect(panel.textContent).toContain(translations.en.review.selectedBasisCount(1))
  const verify = [...panel.querySelectorAll('button')].find(
    (button) => button.textContent?.trim() === translations.en.review.verify,
  )!
  verify.click()
  await waitForUpdates()
  expect(api.updateEpisodeDecision).toHaveBeenCalledWith('project', 1, {
    action: 'verify',
    basis_event_ids: ['evt-1'],
  })
  expect(host.querySelector('.review-panel')!.textContent).not.toContain(
    translations.en.review.selectedBasisCount(1),
  )
  app.unmount()
  host.remove()
})

test('clears selected basis events when switching episode without submitting', async () => {
  const { host, app } = await mountReviewPage({
    episodeCount: 2,
    events: [basisEventEntry()],
  })
  const panel = host.querySelector('.review-panel')!
  panel.querySelector<HTMLInputElement>('.basis-list input[type="checkbox"]')!.click()
  await nextTick()
  expect(panel.textContent).toContain(translations.en.review.selectedBasisCount(1))
  const second = [...host.querySelectorAll('button')].find(
    (button) => button.textContent?.includes('000002'),
  )!
  second.click()
  await waitForUpdates()
  expect(api.updateEpisodeDecision).not.toHaveBeenCalled()
  expect(host.querySelector('.review-panel')!.textContent).not.toContain(
    translations.en.review.selectedBasisCount(1),
  )
  app.unmount()
  host.remove()
})

test('event load failure does not block review and failed sync shows a warning', async () => {
  const { host, app } = await mountReviewPage({
    eventsError: new Error('events offline'),
    decisionImpl: async (_projectId, episodeIndex) => ({
      episode_index: episodeIndex,
      score: 0.5,
      data_quality_score: 0.5,
      task_success_score: null,
      status: 'review',
      source: 'auto',
      per_attribute_scores: {},
      findings: [],
      review_note: null,
      review: {
        stage: 'verified',
        verification: {
          action: 'verify',
          actor: { uuid: 'u-1', name: 'Reviewer', email: null, role: null, anonymous: false },
          at: '2026-01-02T00:00:00Z',
          note: 'local trace kept',
          basis_event_ids: [],
          basis_events: [],
          producer_snapshots: [],
          vlm_snapshot: null,
          effective_status: 'review',
          gate_denial_reasons: [],
        },
        approval: null,
        manual: null,
        rejected_at: null,
      },
      updated_at: '2026-01-02',
      review_sync: { status: 'failed', error: 'main site down' },
    }),
  })
  const panel = host.querySelector('.review-panel')!
  expect(panel.textContent).toContain(translations.en.review.basisUnavailable)
  const verify = [...panel.querySelectorAll('button')].find(
    (button) => button.textContent?.trim() === translations.en.review.verify,
  )!
  expect(verify.disabled).toBe(false)
  verify.click()
  await waitForUpdates()
  const refreshed = host.querySelector('.review-panel')!
  expect(refreshed.textContent).toContain(translations.en.review.syncFailedTitle)
  expect(refreshed.textContent).toContain('main site down')
  expect(refreshed.textContent).toContain('local trace kept')
  app.unmount()
  host.remove()
})

test('review refusal shows the server reason and leaves the review unchanged', async () => {
  const { host, app } = await mountReviewPage({
    decisionImpl: async () => {
      throw new Error('authenticated actor required')
    },
  })
  const panel = host.querySelector('.review-panel')!
  const reject = [...panel.querySelectorAll('button')].find(
    (button) => button.textContent?.trim() === translations.en.review.reject,
  )!
  reject.click()
  await waitForUpdates()
  expect(host.textContent).toContain('Review was not saved')
  expect(host.textContent).toContain('authenticated actor required')
  expect(panel.textContent).toContain(translations.en.review.verify)
  expect(panel.textContent).toContain(translations.en.review.reject)
  expect(panel.textContent).not.toContain(translations.en.review.stageRejected)
  app.unmount()
  host.remove()
})

test('loads and displays persisted project review refusal alerts', async () => {
  api.getReviewAlerts.mockResolvedValue({
    items: [
      {
        episode_index: 1,
        attempted_action: 'approve',
        reason: 'authenticated actor required',
        actor: { anonymous: true },
        at: '2026-01-02T00:00:00Z',
        alert_type: 'unauthenticated_review_write',
        status: 'open',
      },
    ],
    total: 1,
    limit: 100,
    offset: 0,
  })
  const { host, app } = await mountReviewPage()
  expect(api.getReviewAlerts).toHaveBeenCalledWith('project')
  expect(host.textContent).toContain('Review refusal alerts')
  expect(host.textContent).toContain('Episode 2: approve')
  expect(host.textContent).toContain('authenticated actor required')
  app.unmount()
  host.remove()
})

test('successful review displays the actor and timestamp returned by the API', async () => {
  const { host, app } = await mountReviewPage()
  const verify = [...host.querySelectorAll('button')].find(
    (button) => button.textContent?.trim() === translations.en.review.verify,
  )!
  verify.click()
  await waitForUpdates()
  expect(host.querySelector('.review-panel')?.textContent).toContain('Reviewer')
  expect(host.querySelector('.review-panel')?.textContent).toContain(
    new Date('2026-01-02T00:00:00Z').toLocaleString(),
  )
  app.unmount()
  host.remove()
})
