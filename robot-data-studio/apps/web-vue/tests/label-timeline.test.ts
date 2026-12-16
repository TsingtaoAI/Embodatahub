import { createApp, nextTick } from 'vue'
import { VueQueryPlugin } from '@tanstack/vue-query'
import LabelTimelinePanel from '../src/components/quality/LabelTimelinePanel.vue'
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
  for (let index = 0; index < 20; index += 1) {
    await new Promise((resolve) => setTimeout(resolve, 10))
    await nextTick()
  }
}

const producer = {
  name: 'deterministic-stage',
  kind: 'deterministic',
  inputs: ['observation.state', 'frame'],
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
  frame: 1,
  start_frame: 0,
  end_frame: 2,
  start_seconds: 0,
  end_seconds: 0.2,
  artifact_ref: 'artifacts/label-timeline/thumb.jpg',
  resolved: true,
  unresolved_references: [],
}

const labelVersion = 'a'.repeat(64)
const reference = `artifacts/label-timeline/label-${labelVersion}.json`
const timeline = {
  view: 'v1',
  episode_id: 'project/ep-0',
  label_version: labelVersion,
  artifact_ref: reference,
  producer_identity: 'deterministic-stage',
  canonical_inputs: ['dataset://project/ep-0/frames'],
  stages: [
    {
      name: 'approach',
      confidence: 0.9,
      limitation: 'deterministic anchor',
      producer,
      evidence,
      start_frame: 0,
      end_frame: 2,
      start_seconds: 0,
      end_seconds: 0.2,
    },
  ],
  subgoals: [
    {
      name: 'reach',
      status: 'achieved',
      confidence: 0.8,
      limitation: 'derived from stage',
      producer,
      evidence,
      start_frame: 0,
      end_frame: 2,
      start_seconds: 0,
      end_seconds: 0.2,
    },
  ],
  mistakes: [
    {
      type: 'slip',
      confidence: 0.7,
      limitation: 'visible slip',
      producer,
      evidence,
      start_frame: 1,
      end_frame: 2,
      start_seconds: 0.1,
      end_seconds: 0.2,
      recovery: {
        start_frame: 2,
        end_frame: 3,
        start_seconds: 0.2,
        end_seconds: 0.3,
        evidence,
      },
    },
  ],
  outcome: {
    status: 'partial',
    progress: 0.5,
    confidence: 0.9,
    limitation: 'subgoal incomplete',
    producer,
    evidence,
  },
  execution_score: {
    value: 0.8,
    producer_name: 'deterministic-stage',
    limitation: 'computed from subgoals',
  },
  linked_event_ids: ['evt-01'],
  instruction_verifications: [
    {
      reference: 'task-0',
      verdict: 'match',
      reason: 'visible cup placement',
      declared_language: 'en',
      declared_task_type: 'pick_place',
      confidence: 0.85,
      limitation: 'instruction evidence',
      producer,
      evidence,
    },
  ],
}

const legacy = {
  view: 'legacy',
  episode_id: 'project/ep-0',
  subtasks: [
    {
      start_frame: 0,
      end_frame: 2,
      start_seconds: 0,
      end_seconds: 0.2,
      prompt: 'legacy prompt',
      skill: 'pick',
      track: null,
      is_mistake: false,
    },
  ],
  missing_v1_fields: ['confidence', 'producer'],
}

const replayResult = {
  reference: `artifacts/label-timeline/label-${'b'.repeat(64)}.json`,
  current_ref: reference,
  replay: {
    producer_name: 'deterministic-stage',
    version: 'deterministic/label-timeline-v1',
    inputs: ['dataset://project/ep-0/frames'],
    available: true,
    unavailable_reason: null,
  },
  semantic: { available: true, reason: null },
}

test('loads legacy view, produces timeline, replays and downloads an export', async () => {
  let produced = false
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    if (url.includes('/filters/normalized') || url.includes('/normalized-events')) {
      return new Response(JSON.stringify([]))
    }
    if (url.includes('/evidence/artifact')) {
      return new Response(new Uint8Array([1, 2, 3]), {
        headers: { 'content-type': 'image/jpeg' },
      })
    }
    if (url.includes('/label-timeline/export')) {
      return new Response('{}', {
        headers: {
          'content-disposition': 'attachment; filename="label-timeline-ep-0-aaaaaaaaaaaa.jsonl"',
          'content-type': 'application/x-ndjson',
        },
      })
    }
    if (url.includes('/label-timeline/replay') && method === 'POST') {
      return new Response(JSON.stringify(replayResult))
    }
    if (url.endsWith('/label-timeline') && method === 'POST') {
      produced = true
      return new Response(JSON.stringify({
        timeline,
        reference,
        label_version: labelVersion,
        artifact: {},
        evidence_paths: [evidence.artifact_ref],
        writeback: {},
      }), { status: 201 })
    }
    if (url.endsWith('/label-timeline') && method === 'GET') {
      return produced
        ? new Response(JSON.stringify(timeline))
        : new Response(JSON.stringify({ detail: 'no label timeline' }), { status: 404 })
    }
    if (url.includes('/subtasks/legacy')) {
      return new Response(JSON.stringify(legacy))
    }
    return new Response(JSON.stringify({ detail: 'unexpected request' }), { status: 500 })
  })
  vi.stubGlobal('fetch', fetchMock)
  vi.stubGlobal('URL', {
    ...URL,
    createObjectURL: vi.fn(() => 'blob:mock'),
    revokeObjectURL: vi.fn(),
  })
  const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  const onSelect = vi.fn()
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(LabelTimelinePanel, {
    copy: translations.en,
    projectId: 'project',
    episodeIndex: 0,
    onSelect,
  })
  app.use(VueQueryPlugin)
  app.mount(host)
  await waitForUpdates()

  expect(host.textContent).toContain(translations.en.labelTimeline.notProduced)
  expect(host.textContent).toContain('legacy prompt')

  const generate = [...host.querySelectorAll('button')].find((button) =>
    button.textContent?.includes(translations.en.labelTimeline.generate),
  )!
  generate.click()
  await waitForUpdates()

  expect(host.textContent).toContain('approach')
  expect(host.textContent).toContain('achieved')
  expect(host.textContent).toContain('slip')
  expect(host.textContent).toContain('Recovery')
  expect(host.textContent).toContain('visible cup placement')
  expect(host.textContent).toContain('evt-01')
  expect(host.textContent).toContain('artifacts/label-timeline/thumb.jpg')
  expect(host.textContent).toContain('dataset://project/ep-0/frames')

  const stageRow = [...host.querySelectorAll('tbody tr')].find((row) =>
    row.textContent?.includes('approach'),
  )!
  stageRow.dispatchEvent(new MouseEvent('click', { bubbles: true }))
  await nextTick()
  expect(onSelect).toHaveBeenCalledTimes(1)
  const selection = onSelect.mock.calls[0][0]
  expect(selection.source).toBe('timeline')
  expect(selection.summary).toBe('approach')
  expect(selection.artifactRefs).toEqual(['artifacts/label-timeline/thumb.jpg'])

  const replayButton = [...host.querySelectorAll('button')].find((button) =>
    button.textContent?.includes(translations.en.labelTimeline.replay),
  )!
  replayButton.click()
  await waitForUpdates()
  expect(host.textContent).toContain(translations.en.labelTimeline.replayResult)
  expect(host.textContent).toContain(replayResult.reference)

  const formatSelect = host.querySelectorAll('select')[0] as HTMLSelectElement
  formatSelect.value = 'jsonl'
  formatSelect.dispatchEvent(new Event('change', { bubbles: true }))
  await nextTick()
  const exportButton = [...host.querySelectorAll('button')].find((button) =>
    button.textContent?.includes(translations.en.labelTimeline.exportButton),
  )!
  exportButton.click()
  await waitForUpdates()

  expect(fetchMock).toHaveBeenCalledWith(
    expect.stringContaining('/label-timeline/export?format=jsonl'),
    undefined,
  )
  expect(clickSpy).toHaveBeenCalled()
  expect(host.textContent).toContain(
    translations.en.labelTimeline.downloaded('label-timeline-ep-0-aaaaaaaaaaaa.jsonl'),
  )

  app.unmount()
  host.remove()
  clickSpy.mockRestore()
  vi.unstubAllGlobals()
})

test('surfaces API failures without changing the selected episode', async () => {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    if (method === 'POST' && url.endsWith('/label-timeline')) {
      return new Response(JSON.stringify({ detail: 'produce denied' }), { status: 400 })
    }
    if (url.includes('/filters/normalized') || url.includes('/normalized-events')) {
      return new Response(JSON.stringify([]))
    }
    if (url.includes('/subtasks/legacy')) {
      return new Response(JSON.stringify({
        view: 'legacy', episode_id: 'project/ep-1', subtasks: [], missing_v1_fields: [],
      }))
    }
    if (url.endsWith('/label-timeline')) {
      return new Response(JSON.stringify({ detail: 'no label timeline' }), { status: 404 })
    }
    return new Response('{}')
  })
  vi.stubGlobal('fetch', fetchMock)
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(LabelTimelinePanel, {
    copy: translations.zh,
    projectId: 'project',
    episodeIndex: 1,
  })
  app.use(VueQueryPlugin)
  app.mount(host)
  await waitForUpdates()

  const generate = [...host.querySelectorAll('button')].find((button) =>
    button.textContent?.includes(translations.zh.labelTimeline.generate),
  )!
  generate.click()
  await waitForUpdates()

  expect(host.textContent).toContain('produce denied')
  app.unmount()
  host.remove()
  vi.unstubAllGlobals()
})
