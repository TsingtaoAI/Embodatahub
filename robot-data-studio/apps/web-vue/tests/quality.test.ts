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

async function waitForUpdates() {
  for (let index = 0; index < 15; index += 1) {
    await new Promise((resolve) => setTimeout(resolve, 10))
    await nextTick()
  }
}

test('loads and searches episodes and keeps selection separate from checking', async () => {
  const episodes = [
    { episode_index: 1, tasks: ['pick'], subtasks: [], length: 10, duration_seconds: 1 },
    { episode_index: 2, tasks: ['place'], subtasks: [], length: 20, duration_seconds: 2 },
  ]
  vi.stubGlobal('fetch', vi.fn().mockImplementation((input: string) => {
    const url = String(input)
    if (url.includes('/filters/normalized') || url.includes('/normalized-events')) {
      return Promise.resolve(new Response(JSON.stringify([])))
    }
    if (url.includes('/subtasks/legacy')) {
      return Promise.resolve(new Response(JSON.stringify({
        view: 'legacy', episode_id: 'project/ep-1', subtasks: [], missing_v1_fields: [],
      })))
    }
    if (url.includes('/label-timeline')) {
      return Promise.resolve(new Response(JSON.stringify({ detail: 'no label timeline' }), { status: 404 }))
    }
    if (url.includes('/archive')) {
      return Promise.resolve(new Response(JSON.stringify({
        mission_uuid: null,
        dataset_name: 'data',
        items: [],
        summary: { archived: 0, failed: 0, passed: 0 },
      })))
    }
    if (url.includes('/missions')) {
      return Promise.resolve(new Response(JSON.stringify({ project_uuid: null, missions: [] })))
    }
    if (url.includes('/api/formats')) {
      return Promise.resolve(new Response(JSON.stringify([])))
    }
    return Promise.resolve(new Response(JSON.stringify(episodes)))
  }))
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(QualityPage, {
    copy: translations.en,
    vlm: {
      enabled: false,
      provider: 'OpenAI',
      model: '',
      api_base_url: null,
      prompt: '',
      sample_frames: 4,
    },
    vlmDirty: false,
    project: {
      id: 'project',
      dataset: { path: '/data', total_episodes: 2, total_frames: 30, fps: 10 },
    },
  })
  app.use(VueQueryPlugin)
  app.mount(host)
  await waitForUpdates()
  const first = [...host.querySelectorAll('button')].find((button) =>
    button.textContent?.includes('000001'),
  )!
  first.click()
  await nextTick()
  const secondCheckbox = host.querySelector<HTMLInputElement>(
    'input[aria-label="Select episode 2"]',
  )!
  secondCheckbox.click()
  await nextTick()
  expect(host.querySelector('article')?.textContent).toContain('000001')
  const search = host.querySelector(
    `input[aria-label="${translations.en.filters.search}"]`,
  ) as HTMLInputElement
  search.value = 'place'
  search.dispatchEvent(new Event('input', { bubbles: true }))
  await nextTick()
  expect(host.querySelectorAll('li')).toHaveLength(1)
  expect(host.querySelector('li')?.textContent).toContain('000002')
  const resizer = host.querySelector('[role="separator"]')!
  resizer.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowLeft', bubbles: true }))
  await nextTick()
  expect(resizer.getAttribute('aria-valuenow')).toBe('310')
  resizer.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true, clientX: 400 }))
  document.dispatchEvent(new MouseEvent('pointermove', { bubbles: true, clientX: 360 }))
  document.dispatchEvent(new MouseEvent('pointerup', { bubbles: true, clientX: 360 }))
  await nextTick()
  expect(resizer.getAttribute('aria-valuenow')).toBe('350')
  app.unmount()
  host.remove()
  vi.unstubAllGlobals()
})

function workspaceDetail(stage: string, episodeIndex: number, series: Record<string, number[]> = {}) {
  return {
    stage_id: stage,
    episode_index: episodeIndex,
    title: `Detail ${stage}`,
    status: 'review',
    series,
    thresholds: {},
    table_rows: [],
    parameters: {},
    findings: [],
    skipped_reason: null,
  }
}

test('navigates events, timeline and evidence previews and resets on episode change', async () => {
  const episodes = [
    { episode_index: 1, tasks: ['pick'], subtasks: [], length: 100, duration_seconds: 10 },
    { episode_index: 2, tasks: ['place'], subtasks: [], length: 50, duration_seconds: 5 },
  ]
  const producer = {
    kind: 'vlm',
    name: 'vlm-check',
    version: '1.0',
    model_name: 'model-a',
    model_version: 'v1',
    prompt_version: 'p1',
  }
  const frameEvent = {
    schema_version: '1.0',
    event_id: 'evt-1',
    dataset_id: 'project',
    scope: 'episode',
    episode_id: 'project/ep-1',
    code: 'state_action_alignment',
    category: 'recording_fault',
    severity: 'warn',
    summary: 'State drift event',
    start_seconds: 1,
    end_seconds: 2,
    detail_target: {
      project_id: 'project',
      run_id: 'filter-summary',
      stage_id: 'state_action_alignment',
      episode_id: 'project/ep-1',
    },
    evidence: [
      { kind: 'frame', camera: 'front', frame: 3, artifact_ref: 'artifacts/events/frame.jpg' },
      { kind: 'interval', start_seconds: 1, end_seconds: 2, signal: 'observation.state' },
    ],
    confidence: 0.9,
    limitation: 'sampled drift',
    producer,
    created_at: '2026-01-01T00:00:00Z',
  }
  const missingLocationEvent = {
    ...frameEvent,
    event_id: 'evt-missing',
    code: 'metadata_completeness',
    category: 'data_quality',
    summary: 'No location event',
    start_seconds: undefined,
    end_seconds: undefined,
    detail_target: {
      project_id: 'project',
      run_id: 'filter-summary',
      stage_id: 'metadata_completeness',
      episode_id: 'project/ep-1',
    },
    evidence: [{ kind: 'measurement', name: 'count', value: 1 }],
  }
  const otherEpisodeEvent = {
    ...frameEvent,
    event_id: 'evt-ep2',
    episode_id: 'project/ep-2',
    summary: 'Other episode event',
    detail_target: {
      ...frameEvent.detail_target,
      episode_id: 'project/ep-2',
    },
  }
  const legacyEvent = {
    event: {
      view: 'legacy',
      original: {
        code: 'blur',
        message: 'Legacy blur event',
        episode_id: 'project/ep-1',
        custom_field: 'kept-verbatim',
      },
      taxonomy_status: 'legacy-alias',
      missing_fields: ['confidence', 'producer'],
    },
    original: { episode_id: 'project/ep-1' },
    notes: ['legacy'],
  }
  const normalizedEntries = [
    { event: frameEvent, original: {}, notes: [] },
    { event: missingLocationEvent, original: {}, notes: [] },
    legacyEvent,
    { event: otherEpisodeEvent, original: {}, notes: [] },
  ]
  const timelineProducer = {
    name: 'deterministic-stage',
    kind: 'deterministic',
    inputs: ['observation.state'],
    output: 'annotation',
    confidence_semantics: 'anchors',
    provenance: {
      source: 'tests',
      model: null,
      model_version: null,
      prompt_version: null,
      taxonomy_version: 'label-timeline-v1',
    },
  }
  const timelineEvidence = {
    frame: 1,
    start_frame: 0,
    end_frame: 2,
    start_seconds: 0,
    end_seconds: 2,
    artifact_ref: 'artifacts/label-timeline/evidence/thumb.jpg',
    resolved: true,
    unresolved_references: [],
  }
  const timeline = {
    view: 'v1',
    episode_id: 'project/ep-1',
    label_version: 'a'.repeat(64),
    artifact_ref: 'artifacts/label-timeline/label.json',
    producer_identity: 'deterministic-stage',
    canonical_inputs: ['dataset://project/ep-1/frames'],
    stages: [
      {
        name: 'approach',
        confidence: 0.9,
        limitation: 'deterministic anchor',
        producer: timelineProducer,
        evidence: timelineEvidence,
        start_frame: 0,
        end_frame: 2,
        start_seconds: 0,
        end_seconds: 2,
      },
    ],
    subgoals: [],
    mistakes: [],
    outcome: {
      status: 'partial',
      progress: 0.5,
      confidence: 0.9,
      limitation: 'subgoal incomplete',
      producer: timelineProducer,
      evidence: timelineEvidence,
    },
    execution_score: { value: 0.8, producer_name: 'deterministic-stage', limitation: 'derived' },
    linked_event_ids: ['evt-1'],
    instruction_verifications: [],
  }
  const fetchMock = vi.fn().mockImplementation((input: string) => {
    const url = String(input)
    if (url.includes('/filters/normalized')) {
      return Promise.resolve(new Response(JSON.stringify(normalizedEntries)))
    }
    if (url.includes('/filters/state_action_alignment/episodes/1')) {
      return Promise.resolve(new Response(JSON.stringify(workspaceDetail(
        'state_action_alignment',
        1,
        { 'observation.state': [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10] },
      ))))
    }
    if (url.includes('/filters/')) {
      return Promise.resolve(new Response(JSON.stringify(workspaceDetail(
        url.includes('/visual_quality/') ? 'visual_quality' : 'metadata_completeness',
        1,
      ))))
    }
    if (url.includes('/label-timeline')) {
      return Promise.resolve(new Response(JSON.stringify(timeline)))
    }
    if (url.includes('/subtasks/legacy')) {
      return Promise.resolve(new Response(JSON.stringify({
        view: 'legacy', episode_id: 'project/ep-1', subtasks: [], missing_v1_fields: [],
      })))
    }
    if (url.includes('/archive')) {
      return Promise.resolve(new Response(JSON.stringify({
        mission_uuid: null, dataset_name: 'data', items: [], summary: { archived: 0, failed: 0, passed: 0 },
      })))
    }
    if (url.includes('/missions')) {
      return Promise.resolve(new Response(JSON.stringify({ project_uuid: null, missions: [] })))
    }
    if (url.includes('/api/formats')) {
      return Promise.resolve(new Response(JSON.stringify([])))
    }
    return Promise.resolve(new Response(JSON.stringify(episodes)))
  })
  vi.stubGlobal('fetch', fetchMock)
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
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(QualityPage, {
    copy: translations.en,
    vlm: { enabled: false, provider: 'OpenAI', model: '', api_base_url: null, prompt: '', sample_frames: 4 },
    vlmDirty: false,
    project: {
      id: 'project',
      dataset: { path: '/data', total_episodes: 2, total_frames: 100, fps: 10 },
    },
  })
  app.use(VueQueryPlugin)
  app.mount(host)
  await waitForUpdates()

  const episodeOne = [...host.querySelectorAll('button')].find((button) =>
    button.textContent?.includes('000001'),
  )!
  episodeOne.click()
  await waitForUpdates()
  expect(host.textContent).toContain('State drift event')
  expect(host.textContent).toContain('Legacy blur event')
  expect(host.textContent).not.toContain('Other episode event')
  const callsBeforeNavigation = fetchMock.mock.calls.length

  const eventRow = [...host.querySelectorAll('tbody tr')].find((row) =>
    row.textContent?.includes('State drift event'),
  )!
  eventRow.dispatchEvent(new MouseEvent('click', { bubbles: true }))
  await waitForUpdates()
  await waitForUpdates()
  expect(
    fetchMock.mock.calls.some(([url]) =>
      String(url).includes('/filters/state_action_alignment/episodes/1'),
    ),
  ).toBe(true)
  expect(host.querySelector('.selected-event-row')).not.toBeNull()
  const panel = host.querySelector('.evidence-panel')!
  expect(panel).not.toBeNull()
  expect(panel.textContent).toContain('State drift event')
  expect(panel.textContent).toContain('state_action_alignment')
  expect(panel.textContent).toContain('0.90')
  expect(panel.textContent).toContain('sampled drift')
  expect(panel.textContent).toContain('model-a')
  expect(panel.textContent).toContain('p1')
  expect(panel.querySelector('img')?.getAttribute('src')).toContain(
    '/visual-quality/frame?camera=front&frame=3&width=640',
  )
  const artifactImage = [...panel.querySelectorAll('img')].find((image) =>
    image.getAttribute('src')?.includes('/evidence/artifact'),
  )
  expect(artifactImage?.getAttribute('src')).toContain(
    '/evidence/artifact?reference=artifacts%2Fevents%2Fframe.jpg',
  )
  const highlight = host.querySelector('.signal-highlight')
  expect(highlight?.getAttribute('aria-label')).toBe('1.00–2.00s')
  expect(panel.textContent).toContain('observation.state')
  expect(panel.textContent).toContain('1, 2')

  const legacyRow = [...host.querySelectorAll('tbody tr')].find((row) =>
    row.textContent?.includes('Legacy blur event'),
  )!
  legacyRow.dispatchEvent(new MouseEvent('click', { bubbles: true }))
  await waitForUpdates()
  const legacyPanel = host.querySelector('.evidence-panel')!
  expect(legacyPanel.textContent).toContain(translations.en.normalizedEvents.legacy)
  expect(legacyPanel.textContent).toContain('confidence')
  expect(legacyPanel.textContent).toContain('kept-verbatim')

  const missingRow = [...host.querySelectorAll('tbody tr')].find((row) =>
    row.textContent?.includes('No location event'),
  )!
  missingRow.dispatchEvent(new MouseEvent('click', { bubbles: true }))
  await waitForUpdates()
  const missingPanel = host.querySelector('.evidence-panel')!
  expect(missingPanel.textContent).toContain(translations.en.evidence.locationUnavailable)

  const timelineRow = [...host.querySelectorAll('tbody tr')].find((row) =>
    row.textContent?.includes('approach'),
  )!
  timelineRow.dispatchEvent(new MouseEvent('click', { bubbles: true }))
  await waitForUpdates()
  expect(host.querySelector('.selected-annotation-row')).not.toBeNull()
  const timelinePanel = host.querySelector('.evidence-panel')!
  expect(timelinePanel.textContent).toContain('approach')
  const timelineArtifact = [...timelinePanel.querySelectorAll('img')].find((image) =>
    image.getAttribute('src')?.includes('/evidence/artifact'),
  )
  expect(timelineArtifact?.getAttribute('src')).toContain(
    '/evidence/artifact?reference=artifacts%2Flabel-timeline%2Fevidence%2Fthumb.jpg',
  )

  const navigationWriteCalls = fetchMock.mock.calls
    .slice(callsBeforeNavigation)
    .filter(([, init]) => {
      const method = (init as RequestInit | undefined)?.method ?? 'GET'
      return method !== 'GET'
    })
  expect(navigationWriteCalls).toEqual([])

  const episodeTwo = [...host.querySelectorAll('button')].find((button) =>
    button.textContent?.includes('000002'),
  )!
  episodeTwo.click()
  await waitForUpdates()
  expect(host.querySelector('.evidence-panel')).toBeNull()
  expect(host.querySelector('.signal-highlight')).toBeNull()
  expect(host.textContent).toContain('Other episode event')
  expect(host.textContent).not.toContain('State drift event')

  app.unmount()
  host.remove()
  vi.unstubAllGlobals()
})

test('shows normalized event failures without blocking filter detail and timeline', async () => {
  const episodes = [
    { episode_index: 1, tasks: ['pick'], subtasks: [], length: 10, duration_seconds: 1 },
  ]
  const fetchMock = vi.fn().mockImplementation((input: string) => {
    const url = String(input)
    if (url.includes('/filters/normalized')) {
      return Promise.resolve(new Response(JSON.stringify({
        detail: 'normalized unavailable',
      }), { status: 500 }))
    }
    if (url.includes('/filters/state_action_alignment/episodes/1')) {
      return Promise.resolve(new Response(JSON.stringify(
        workspaceDetail('state_action_alignment', 1, { 'observation.state': [1, 2, 3] }),
      )))
    }
    if (url.includes('/label-timeline')) {
      return Promise.resolve(new Response(JSON.stringify({
        detail: 'no label timeline',
      }), { status: 404 }))
    }
    if (url.includes('/subtasks/legacy')) {
      return Promise.resolve(new Response(JSON.stringify({
        view: 'legacy', episode_id: 'project/ep-1', subtasks: [], missing_v1_fields: [],
      })))
    }
    if (url.includes('/archive')) {
      return Promise.resolve(new Response(JSON.stringify({
        mission_uuid: null, dataset_name: 'data', items: [], summary: { archived: 0, failed: 0, passed: 0 },
      })))
    }
    if (url.includes('/missions')) {
      return Promise.resolve(new Response(JSON.stringify({ project_uuid: null, missions: [] })))
    }
    if (url.includes('/api/formats')) {
      return Promise.resolve(new Response(JSON.stringify([])))
    }
    return Promise.resolve(new Response(JSON.stringify(episodes)))
  })
  vi.stubGlobal('fetch', fetchMock)
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(QualityPage, {
    copy: translations.en,
    vlm: { enabled: false, provider: 'OpenAI', model: '', api_base_url: null, prompt: '', sample_frames: 4 },
    vlmDirty: false,
    project: {
      id: 'project',
      dataset: { path: '/data', total_episodes: 1, total_frames: 10, fps: 10 },
    },
  })
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  app.use(VueQueryPlugin, { queryClient })
  app.mount(host)
  await waitForUpdates()
  const episodeOne = [...host.querySelectorAll('button')].find((button) =>
    button.textContent?.includes('000001'),
  )!
  episodeOne.click()
  await waitForUpdates()
  expect(host.textContent).toContain('normalized unavailable')
  const filterLink = [...host.querySelectorAll('button')].find((button) =>
    button.textContent?.trim() === translations.en.filters.stateActionAlignment,
  )!
  filterLink.click()
  await waitForUpdates()
  expect(host.textContent).toContain('Detail state_action_alignment')
  expect(host.textContent).toContain(translations.en.labelTimeline.generate)
  app.unmount()
  host.remove()
  vi.unstubAllGlobals()
})
