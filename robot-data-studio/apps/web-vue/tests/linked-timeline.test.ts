import { createApp, h, nextTick, ref } from 'vue'
import LinkedAnnotationTimeline from '../src/components/quality/LinkedAnnotationTimeline.vue'
import { buildAnnotationTracks, locateItem, resolveItemCamera } from '../src/components/quality/annotationTracks'
import type { EvidenceSelection } from '../src/components/quality/evidenceSelection'
import { useAnnotationClock } from '../src/composables/useAnnotationClock'
import { translations } from '../src/i18n'
import type { Episode, FilterStageId, LabelTimeline, NormalizedEventEntry, ReportSignals } from '../src/api'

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
  for (let index = 0; index < 20; index += 1) {
    await new Promise((resolve) => setTimeout(resolve, 10))
    await nextTick()
  }
}

function makeEpisode(overrides: Partial<Episode> = {}): Episode {
  return {
    episode_index: 0,
    length: 40,
    duration_seconds: 4,
    tasks: ['pick'],
    data_file: 'data/file-000.parquet',
    video_files: { 'observation.images.cam_high': 'videos/file-000.mp4' },
    video_start_seconds: { 'observation.images.cam_high': 0 },
    video_end_seconds: { 'observation.images.cam_high': 4 },
    ...overrides,
  }
}

const producer = {
  name: 'deterministic-stage',
  kind: 'deterministic',
  inputs: ['observation.state'],
  output: 'annotation',
  confidence_semantics: 'gripper anchors',
  provenance: {
    source: 'tests',
    model: null,
    model_version: null,
    prompt_version: null,
    taxonomy_version: 'label-timeline-v1',
  },
}
const evidence = {
  frame: 4,
  start_frame: 10,
  end_frame: 20,
  start_seconds: 1,
  end_seconds: 2,
  artifact_ref: 'artifacts/label-timeline/thumb.jpg',
  resolved: true,
  unresolved_references: [],
}

function makeTimeline(stages = 1): LabelTimeline {
  return {
    view: 'v1',
    episode_id: 'project/ep-0',
    label_version: 'a'.repeat(64),
    artifact_ref: 'artifacts/label-timeline/label.json',
    producer_identity: 'deterministic-stage',
    canonical_inputs: [],
    stages: Array.from({ length: stages }, (_, index) => ({
      name: `stage-${index}`,
      confidence: 0.9,
      limitation: 'deterministic anchor',
      producer,
      evidence: { ...evidence, start_seconds: index * 2.4, end_seconds: index * 2.4 + 1 },
      start_seconds: index * 2.4,
      end_seconds: index * 2.4 + 1,
    })),
    subgoals: [
      {
        name: 'reach',
        status: 'achieved',
        confidence: 0.8,
        limitation: 'derived from stage',
        producer,
        evidence,
        start_seconds: 0.4,
        end_seconds: 0.8,
      },
    ],
    mistakes: [
      {
        type: 'slip',
        confidence: 0.7,
        limitation: 'visible slip',
        producer,
        evidence,
        start_seconds: 1.2,
        end_seconds: 1.6,
        recovery: {
          start_seconds: 1.6,
          end_seconds: 2,
          start_frame: 16,
          end_frame: 20,
          evidence,
        },
      },
    ],
    outcome: { status: 'partial', progress: 0.5, confidence: 0.9, limitation: 'gap', producer, evidence },
    execution_score: { value: 0.8, producer_name: 'deterministic-stage', limitation: 'derived' },
    linked_event_ids: ['evt-1'],
    instruction_verifications: [
      {
        reference: 'task-0',
        verdict: 'match',
        reason: 'visible placement',
        declared_language: 'en',
        declared_task_type: 'pick_place',
        confidence: 0.85,
        limitation: 'instruction evidence',
        producer,
        evidence,
        start_seconds: 0.1,
        end_seconds: 2,
      },
    ],
  } as LabelTimeline
}

function makeEvents(): NormalizedEventEntry[] {
  return [
    {
      event: {
        schema_version: '1.0',
        event_id: 'evt-1',
        dataset_id: 'project',
        scope: 'episode',
        episode_id: 'project/ep-0',
        code: 'state_action_alignment',
        category: 'recording_fault',
        severity: 'warn',
        summary: 'drift',
        start_seconds: 1,
        end_seconds: 2,
        detail_target: {
          project_id: 'project',
          run_id: 'filter-summary',
          stage_id: 'state_action_alignment',
          episode_id: 'project/ep-0',
        },
        evidence: [{ kind: 'frame', camera: 'observation.images.cam_high', frame: 3, artifact_ref: null }],
        confidence: 0.9,
        limitation: 'deterministic',
        producer: { kind: 'deterministic', name: 'checker', version: '1.0' },
        created_at: '2026-01-01T00:00:00Z',
      },
      original: {},
      notes: [],
    } as unknown as NormalizedEventEntry,
  ]
}

const reportSignals: ReportSignals = {
  episode_index: 0,
  gripper_series: [
    { label: 'gripper', dimension_index: 0, points: [{ timestamp: 0, value: 0 }, { timestamp: 4, value: 1 }] },
  ],
  episode_durations: [],
  mean_episode_duration_seconds: 4,
  gripper_unavailable_reason: null,
}

function selectionWithStage(stageId: FilterStageId | null): EvidenceSelection {
  return {
    key: 'selection-1',
    stageId,
    frame: null,
    interval: { startSeconds: 1, endSeconds: 2, startFrame: null, endFrame: null },
    evidenceItems: [],
  } as unknown as EvidenceSelection
}

function stubVideoFetch() {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input)
    if (url.includes('/video-url')) {
      return new Response(JSON.stringify({
        url: '/api/episode-media?exp=1&sig=test',
        camera: 'observation.images.cam_high',
        expires_at: 9999999999,
        boundary: 'not guaranteed',
      }))
    }
    return new Response('{}')
  })
  vi.stubGlobal('fetch', fetchMock)
  vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => {
    callback(0)
    return 1
  })
  vi.stubGlobal('cancelAnimationFrame', () => undefined)
  return fetchMock
}

function mountTimeline(options: {
  episode?: Episode
  stages?: number
  selection?: unknown
  reportSignals?: ReportSignals | null
  onSelect?: (selection: unknown) => void
  onStage?: (stage: unknown) => void
} = {}) {
  const episode = options.episode ?? makeEpisode()
  const clock = useAnnotationClock({
    durationSeconds: ref(episode.duration_seconds),
    frameCount: ref(episode.length),
    fps: ref(10),
  })
  const host = document.createElement('div')
  document.body.appendChild(host)
  const app = createApp(LinkedAnnotationTimeline, {
    projectId: 'project',
    episode,
    timeline: makeTimeline(options.stages ?? 1),
    events: makeEvents(),
    reportSignals: options.reportSignals === undefined ? reportSignals : options.reportSignals,
    selection: options.selection ?? null,
    clock,
    copy: translations.en,
    onSelect: options.onSelect,
    onStage: options.onStage,
  })
  const instance = app.mount(host) as unknown as { onSliderChange: (value: number) => void }
  return { app, host, clock, instance }
}

afterEach(() => {
  vi.unstubAllGlobals()
  document.body.replaceChildren()
})

test('clock seeks deterministically and rejects invalid ranges', () => {
  const clock = useAnnotationClock({
    durationSeconds: ref(4),
    frameCount: ref(40),
    fps: ref(10),
  })
  expect(clock.duration.value).toBe(4)
  expect(clock.seek(2)).toBe(true)
  expect(clock.currentTime.value).toBe(2)
  expect(clock.seek(Number.NaN)).toBe(false)
  expect(clock.seek(9)).toBe(false)
  expect(clock.currentTime.value).toBe(2)
  expect(clock.frameToTime(10)).toBe(1)
  expect(clock.frameToTime(10, 0.5)).toBe(1.5)
  expect(clock.resolveRange({ startSeconds: 1, endSeconds: 2, startFrame: 99 }).range).toEqual({
    startSeconds: 1,
    endSeconds: 2,
  })
  expect(clock.resolveRange({ startFrame: 10, endFrame: 20 }).range).toEqual({
    startSeconds: 1,
    endSeconds: 2,
  })
  clock.reset()
  expect(clock.currentTime.value).toBe(0)
})

test('track identities and camera rules avoid guessing cameras', () => {
  const episode = makeEpisode()
  const clock = useAnnotationClock({
    durationSeconds: ref(4),
    frameCount: ref(40),
    fps: ref(10),
  })
  const tracks = buildAnnotationTracks({
    timeline: makeTimeline(),
    events: makeEvents(),
    projectId: 'project',
    episode,
    labels: translations.en.linkedTimeline.tracks,
  })
  const keys = tracks.flatMap((track) => track.items.map((item) => item.key))
  expect(keys).toContain('stage-0')
  expect(keys).toContain('mistake-0-recovery')
  expect(keys).toContain('evt-1')

  const timelineItem = tracks.find((track) => track.key === 'stage')!.items[0]
  expect(resolveItemCamera(timelineItem, episode)).toBe('observation.images.cam_high')
  const multiCamera = makeEpisode({
    video_files: { cam_a: 'a.mp4', cam_b: 'b.mp4' },
    video_start_seconds: { cam_a: 0, cam_b: 0 },
    video_end_seconds: { cam_a: 4, cam_b: 4 },
  })
  expect(resolveItemCamera(timelineItem, multiCamera)).toBeNull()
  expect(locateItem(timelineItem, multiCamera, clock).reason).toBe('camera-unavailable')
})

test('clicking a track item seeks, selects evidence and opens its stage without writes', async () => {
  const fetchMock = stubVideoFetch()
  const onSelect = vi.fn()
  const onStage = vi.fn()
  const { host, clock } = mountTimeline({ onSelect, onStage })
  await waitForUpdates()

  const item = Array.from(host.querySelectorAll<HTMLButtonElement>('.track-item')).find(
    (button) => button.textContent?.includes('drift'),
  )
  expect(item).toBeTruthy()
  item!.click()
  await nextTick()

  expect(onSelect).toHaveBeenCalledTimes(1)
  expect(onStage).toHaveBeenCalledWith('state_action_alignment')
  expect(clock.currentTime.value).toBe(1)
  expect(host.querySelector('.selected-band')).toBeTruthy()
  expect(fetchMock.mock.calls.every(([input]) => {
    const init = (input as { method?: string }) as unknown as RequestInit
    return !init?.method || init.method === 'GET'
  })).toBe(true)
})

test('continuous dragging reuses fetched data and windows long tracks', async () => {
  const fetchMock = stubVideoFetch()
  const longEpisode = makeEpisode({ duration_seconds: 1200, length: 12000 })
  const { host, clock, instance } = mountTimeline({ episode: longEpisode, stages: 500 })
  await waitForUpdates()
  const fetchesAfterMount = fetchMock.mock.calls.length
  const renderedBefore = host.querySelectorAll('.track-item').length
  expect(renderedBefore).toBeLessThan(500)

  for (let index = 0; index < 30; index += 1) instance.onSliderChange(index * 2)
  await nextTick()

  expect(clock.currentTime.value).toBe(58)
  expect(fetchMock.mock.calls.length).toBe(fetchesAfterMount)
  expect(host.querySelectorAll('.track-item').length).toBeLessThan(500)
})

test('clock marks frame conversion unavailable when fps is invalid', () => {
  const clock = useAnnotationClock({
    durationSeconds: ref(4),
    frameCount: ref(40),
    fps: ref(0),
  })
  expect(clock.resolveRange({ startFrame: 0, endFrame: 4 }).reason).toBe('fps-unavailable')
  expect(clock.frameToTime(4)).toBeNull()
})

test('curve source follows stage selection and falls back to report signals', async () => {
  stubVideoFetch()
  const staged = mountTimeline({ selection: selectionWithStage('state_action_alignment') })
  await nextTick()
  expect(staged.host.textContent).toContain(translations.en.linkedTimeline.curveFromDetail)

  const unstaged = mountTimeline({ selection: selectionWithStage(null) })
  await nextTick()
  expect(unstaged.host.textContent).toContain(translations.en.linkedTimeline.curveFromReport)

  const none = mountTimeline({ selection: selectionWithStage(null), reportSignals: null })
  await nextTick()
  expect(none.host.textContent).toContain(translations.en.linkedTimeline.curveUnavailable)
})

test('episode changes reset the shared clock and timeline-local state', async () => {
  stubVideoFetch()
  const current = ref(makeEpisode())
  const clock = useAnnotationClock({
    durationSeconds: ref(4),
    frameCount: ref(40),
    fps: ref(10),
  })
  const host = document.createElement('div')
  document.body.appendChild(host)
  const app = createApp({
    setup() {
      return () =>
        h(LinkedAnnotationTimeline, {
          projectId: 'project',
          episode: current.value,
          timeline: makeTimeline(),
          events: makeEvents(),
          reportSignals,
          selection: selectionWithStage(null),
          clock,
          copy: translations.en,
        })
    },
  })
  app.mount(host)
  await waitForUpdates()
  clock.seek(3)
  current.value = makeEpisode({ episode_index: 1 })
  await waitForUpdates()

  expect(clock.currentTime.value).toBe(0)
  expect(host.querySelector('.selected-band')).toBeNull()
})
