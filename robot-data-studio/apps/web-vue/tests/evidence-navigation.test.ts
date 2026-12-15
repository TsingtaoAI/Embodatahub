import { createApp, nextTick } from 'vue'
import { VueQueryPlugin } from '@tanstack/vue-query'
import SignalChart from '../src/components/quality/SignalChart.vue'
import EvidencePanel from '../src/components/quality/EvidencePanel.vue'
import LabelTimelinePanel from '../src/components/quality/LabelTimelinePanel.vue'
import NormalizedEventList from '../src/components/quality/NormalizedEventList.vue'
import {
  selectionFromNormalizedEvent,
  selectionFromQualityFinding,
  selectionFromTimelineAnnotation,
  stageForFindingCode,
  type EvidenceSelection,
} from '../src/components/quality/evidenceSelection'
import {
  buildSignalHighlightBand,
  buildSignalIntervalSlice,
  resolveEpisodeDuration,
  timeRangeToIndices,
} from '../src/components/quality/signalInterval'
import type {
  FilterDetail,
  FilterStageId,
  LabelTimeline,
  NormalizedAuditEvent,
  NormalizedEventEntry,
  NormalizedLegacyView,
  QualityFinding,
} from '../src/api'
import { classifyNormalizedEventEpisode, entryMatchesEpisode } from '../src/api/normalizedEvents'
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

const allStageIds: FilterStageId[] = [
  'visual_quality',
  'sudden_change',
  'state_action_alignment',
  'extreme_value',
  'kinematic_consistency',
  'orientation_alignment',
  'metadata_completeness',
  'multimodal_alignment',
]

function auditEvent(overrides: Partial<NormalizedAuditEvent> = {}): NormalizedAuditEvent {
  return {
    schema_version: '1.0',
    event_id: 'evt-1',
    dataset_id: 'project',
    scope: 'episode',
    episode_id: 'project/ep-0',
    code: 'state_action_alignment',
    category: 'recording_fault',
    severity: 'warn',
    summary: 'state and action streams drifted',
    start_seconds: 1,
    end_seconds: 2,
    detail_target: {
      project_id: 'project',
      run_id: 'filter-summary',
      stage_id: 'state_action_alignment',
      episode_id: 'project/ep-0',
    },
    evidence: [
      {
        kind: 'frame',
        camera: 'front',
        frame: 3,
        artifact_ref: 'artifacts/events/frame.jpg',
      },
      {
        kind: 'interval',
        start_seconds: 1,
        end_seconds: 2,
        signal: 'observation.state',
      },
    ],
    confidence: 0.9,
    limitation: 'deterministic drift check',
    producer: {
      kind: 'vlm',
      name: 'test-vlm',
      version: '1.0',
      model_name: 'model-a',
      model_version: 'v1',
      prompt_version: 'p1',
    },
    created_at: '2026-01-01T00:00:00Z',
    ...overrides,
  }
}

function eventEntry(
  event: NormalizedAuditEvent | NormalizedLegacyView,
  original: Record<string, unknown> = {},
): NormalizedEventEntry {
  return { event, original, notes: [] }
}

function legacyEvent(
  overrides: Partial<NormalizedLegacyView> = {},
): NormalizedLegacyView {
  return {
    view: 'legacy',
    original: {
      code: 'blur',
      message: 'legacy blur finding',
      episode_id: 'project/ep-0',
      custom_field: 'kept-verbatim',
    },
    taxonomy_status: 'legacy-alias',
    missing_fields: ['confidence', 'producer'],
    ...overrides,
  }
}

function finding(overrides: Partial<QualityFinding> = {}): QualityFinding {
  return {
    code: 'action_jump',
    severity: 'warn',
    message: 'Action jumped',
    ...overrides,
  }
}

const timelineProducer = {
  name: 'deterministic-stage',
  kind: 'deterministic',
  inputs: ['observation.state'],
  output: 'annotation',
  confidence_semantics: 'anchor based',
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
  end_seconds: 0.2,
  artifact_ref: 'artifacts/label-timeline/evidence/thumb.jpg',
  resolved: true,
  unresolved_references: [],
}

function timeline(): LabelTimeline {
  return {
    view: 'v1',
    episode_id: 'project/ep-0',
    label_version: 'a'.repeat(64),
    artifact_ref: `artifacts/label-timeline/label-${'a'.repeat(64)}.json`,
    producer_identity: 'deterministic-stage',
    canonical_inputs: ['dataset://project/ep-0/frames'],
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
        end_seconds: 0.2,
      },
    ],
    subgoals: [],
    mistakes: [
      {
        type: 'slip',
        confidence: 0.7,
        limitation: 'visible slip',
        producer: timelineProducer,
        evidence: timelineEvidence,
        start_frame: 1,
        end_frame: 2,
        start_seconds: 0.1,
        end_seconds: 0.2,
        recovery: {
          start_frame: 2,
          end_frame: 3,
          start_seconds: 0.2,
          end_seconds: 0.3,
          evidence: {
            ...timelineEvidence,
            artifact_ref: 'artifacts/label-timeline/evidence/recovery.jpg',
          },
        },
      },
    ],
    outcome: {
      status: 'partial',
      progress: 0.5,
      confidence: 0.9,
      limitation: 'subgoal incomplete',
      producer: timelineProducer,
      evidence: timelineEvidence,
    },
    execution_score: {
      value: 0.8,
      producer_name: 'deterministic-stage',
      limitation: 'computed from subgoals',
    },
    linked_event_ids: ['evt-1'],
    instruction_verifications: [
      {
        reference: 'task-0',
        verdict: 'match',
        reason: 'visible cup placement',
        declared_language: 'en',
        declared_task_type: 'pick_place',
        confidence: 0.85,
        limitation: 'instruction evidence',
        producer: timelineProducer,
        evidence: {
          ...timelineEvidence,
          start_frame: null,
          end_frame: null,
          start_seconds: 0.4,
          end_seconds: 0.6,
          artifact_ref: null,
        },
      },
    ],
  }
}

function seriesDetail(): FilterDetail {
  return {
    stage_id: 'state_action_alignment',
    episode_index: 0,
    title: 'State action alignment',
    status: 'review',
    series: { 'observation.state': [0, 1, 2, 3, 4] },
    thresholds: {},
    table_rows: [],
    parameters: {},
    findings: [],
    skipped_reason: null,
  }
}

test('matches episode identifiers without assigning foreign or dataset events', () => {
  const canonical = eventEntry(auditEvent())
  const short = eventEntry(auditEvent({ event_id: 'evt-2', episode_id: 'ep-0' }))
  const raw = eventEntry(auditEvent({ event_id: 'evt-3', episode_id: '0' }))
  const original = eventEntry(
    auditEvent({ event_id: 'evt-4', episode_id: 'custom-episode' }),
    { episode_index: 0 },
  )
  const otherEpisode = eventEntry(
    auditEvent({ event_id: 'evt-5', episode_id: 'project/ep-1' }),
  )
  const dataset = eventEntry(
    auditEvent({
      event_id: 'evt-dataset',
      scope: 'dataset',
      episode_id: undefined,
      detail_target: { project_id: 'project', run_id: 'filter-summary', stage_id: 'visual_quality' },
    }),
  )
  const legacy = eventEntry(legacyEvent())
  const legacyNoEpisode = eventEntry(
    legacyEvent({ original: { code: 'blur', message: 'no episode' } }),
  )

  for (const entry of [canonical, short, raw, original, legacy]) {
    expect(entryMatchesEpisode(entry, 'project', 0)).toBe(true)
  }
  expect(classifyNormalizedEventEpisode(otherEpisode, 'project', 0)).toBe('other-episode')
  expect(entryMatchesEpisode(otherEpisode, 'project', 0)).toBe(false)
  expect(classifyNormalizedEventEpisode(dataset, 'project', 0)).toBe('dataset')
  expect(entryMatchesEpisode(dataset, 'project', 0)).toBe(false)
  expect(classifyNormalizedEventEpisode(legacyNoEpisode, 'project', 0)).toBe('unmatched')
})

test('maps events, findings and timeline annotations into a shared selection shape', () => {
  const eventSelection = selectionFromNormalizedEvent(eventEntry(auditEvent()))
  expect(eventSelection.source).toBe('event')
  expect(eventSelection.key).toBe('event:evt-1')
  expect(eventSelection.stageId).toBe('state_action_alignment')
  expect(eventSelection.frame).toEqual({ camera: 'front', frame: 3 })
  expect(eventSelection.interval).toEqual({
    startSeconds: 1,
    endSeconds: 2,
    startFrame: null,
    endFrame: null,
  })
  expect(eventSelection.artifactRefs).toEqual(['artifacts/events/frame.jpg'])
  expect(eventSelection.signalNames).toEqual(['observation.state'])
  expect(eventSelection.confidence).toBe(0.9)
  expect(eventSelection.producer).toMatchObject({
    name: 'test-vlm',
    kind: 'vlm',
    version: '1.0',
    model: 'model-a',
    modelVersion: 'v1',
    promptVersion: 'p1',
  })
  expect(eventSelection.unavailableReasons).toEqual([])

  const legacySelection = selectionFromNormalizedEvent(eventEntry(legacyEvent()))
  expect(legacySelection.legacy).toBe(true)
  expect(legacySelection.original).toMatchObject({ custom_field: 'kept-verbatim' })
  expect(legacySelection.missingFields).toEqual(['confidence', 'producer'])
  expect(legacySelection.unavailableReasons).toContain('legacy-v1-fields')
  expect(legacySelection.confidence).toBeNull()

  for (const stage of allStageIds) {
    expect(stageForFindingCode(stage)).toBe(stage)
    const selection = selectionFromQualityFinding(finding({ code: stage }), 0)
    expect(selection.source).toBe('finding')
    expect(selection.stageId).toBe(stage)
    expect(selection.unavailableReasons).toContain('location')
    const eventSelection = selectionFromNormalizedEvent(
      eventEntry(
        auditEvent({
          event_id: `evt-${stage}`,
          detail_target: {
            project_id: 'project',
            run_id: 'filter-summary',
            stage_id: stage,
            episode_id: 'project/ep-0',
          },
        }),
      ),
    )
    expect(eventSelection.stageId).toBe(stage)
  }
  const mappedFinding = selectionFromQualityFinding(finding(), 2)
  expect(mappedFinding.stageId).toBe('sudden_change')

  const label = timeline()
  const stageSelection = selectionFromTimelineAnnotation('stage', label.stages[0], label, 0)
  expect(stageSelection.source).toBe('timeline')
  expect(stageSelection.summary).toBe('approach')
  expect(stageSelection.confidence).toBe(0.9)
  expect(stageSelection.producer?.taxonomyVersion).toBe('label-timeline-v1')
  expect(stageSelection.artifactRefs).toEqual([
    'artifacts/label-timeline/evidence/thumb.jpg',
  ])

  const mistakeSelection = selectionFromTimelineAnnotation(
    'mistake',
    label.mistakes[0],
    label,
    0,
  )
  expect(mistakeSelection.recovery).not.toBeNull()
  expect(mistakeSelection.recovery?.interval).toEqual({
    startSeconds: 0.2,
    endSeconds: 0.3,
    startFrame: 2,
    endFrame: 3,
  })
  expect(mistakeSelection.artifactRefs).toContain(
    'artifacts/label-timeline/evidence/recovery.jpg',
  )

  const instructionSelection = selectionFromTimelineAnnotation(
    'instruction',
    label.instruction_verifications[0],
    label,
    0,
  )
  expect(instructionSelection.interval).toEqual({
    startSeconds: 0.4,
    endSeconds: 0.6,
    startFrame: null,
    endFrame: null,
  })
})

test('normalized event list filters episodes, renders all stages and legacy views, and emits selection', async () => {
  const entries: NormalizedEventEntry[] = [
    ...allStageIds.map((stage) =>
      eventEntry(
        auditEvent({
          event_id: `evt-${stage}`,
          summary: `Summary ${stage}`,
          detail_target: {
            project_id: 'project',
            run_id: 'filter-summary',
            stage_id: stage,
            episode_id: 'project/ep-0',
          },
        }),
      ),
    ),
    eventEntry(legacyEvent()),
    eventEntry(
      auditEvent({
        event_id: 'evt-other',
        episode_id: 'project/ep-1',
        summary: 'Other episode summary',
      }),
    ),
    eventEntry(
      auditEvent({
        event_id: 'evt-dataset',
        scope: 'dataset',
        episode_id: undefined,
        summary: 'Dataset level summary',
        detail_target: { project_id: 'project', run_id: 'filter-summary', stage_id: 'visual_quality' },
      }),
    ),
  ]
  const onSelect = vi.fn()
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(NormalizedEventList, {
    copy: translations.en,
    entries,
    projectId: 'project',
    episodeIndex: 0,
    onSelect,
  })
  app.mount(host)
  await nextTick()

  for (const stage of allStageIds) {
    expect(host.textContent).toContain(`Summary ${stage}`)
  }
  expect(host.textContent).toContain('legacy blur finding')
  expect(host.textContent).toContain(translations.en.normalizedEvents.legacy)
  expect(host.textContent).toContain('confidence')
  expect(host.textContent).toContain('kept-verbatim')
  expect(host.textContent).not.toContain('Other episode summary')
  expect(host.textContent).toContain(translations.en.normalizedEvents.unmatchedTitle)
  expect(host.textContent).toContain('Dataset level summary')

  const rows = [...host.querySelectorAll('tbody tr')]
  const eventRow = rows.find((row) => row.textContent?.includes('Summary state_action_alignment'))!
  eventRow.dispatchEvent(new MouseEvent('click', { bubbles: true }))
  await nextTick()
  expect(onSelect).toHaveBeenCalledTimes(1)
  const firstSelection = onSelect.mock.calls[0][0] as EvidenceSelection
  expect(firstSelection.source).toBe('event')
  expect(firstSelection.stageId).toBe('state_action_alignment')

  const legacyRow = rows.find((row) => row.textContent?.includes('legacy blur finding'))!
  legacyRow.dispatchEvent(new MouseEvent('click', { bubbles: true }))
  await nextTick()
  expect(onSelect).toHaveBeenCalledTimes(2)
  const legacySelection = onSelect.mock.calls[1][0] as EvidenceSelection
  expect(legacySelection.legacy).toBe(true)
  expect(legacySelection.missingFields).toEqual(['confidence', 'producer'])
  expect(legacySelection.original).toMatchObject({ custom_field: 'kept-verbatim' })

  app.unmount()
  host.remove()
})

test('normalized event list shows loading and non-blocking error states', async () => {
  const host = document.createElement('div')
  document.body.append(host)
  const loadingApp = createApp(NormalizedEventList, {
    copy: translations.en,
    entries: [],
    loading: true,
    projectId: 'project',
    episodeIndex: 0,
  })
  loadingApp.mount(host)
  await nextTick()
  expect(host.querySelector('.ant-spin')).not.toBeNull()
  loadingApp.unmount()

  const errorHost = document.createElement('div')
  document.body.append(errorHost)
  const errorApp = createApp(NormalizedEventList, {
    copy: translations.en,
    entries: [eventEntry(auditEvent({ summary: 'Still visible summary' }))],
    error: 'normalized request failed',
    projectId: 'project',
    episodeIndex: 0,
  })
  errorApp.mount(errorHost)
  await nextTick()
  expect(errorHost.textContent).toContain('normalized request failed')
  expect(errorHost.textContent).toContain('Still visible summary')
  errorApp.unmount()
  errorHost.remove()
})

test('evidence panel shows fields, previews, signal slice and error fallback', async () => {
  const selection = selectionFromNormalizedEvent(eventEntry(auditEvent()))
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(EvidencePanel, {
    copy: translations.en,
    projectId: 'project',
    episodeIndex: 0,
    selection,
    detail: seriesDetail(),
    episodeDurationSeconds: 4,
    frameCount: 40,
    fps: 10,
  })
  app.mount(host)
  await nextTick()

  const text = host.textContent ?? ''
  expect(text).toContain('state and action streams drifted')
  expect(text).toContain('evt-1')
  expect(text).toContain('state_action_alignment')
  expect(text).toContain('recording_fault')
  expect(text).toContain('1–2s')
  expect(text).toContain('front · Frame 3')
  expect(text).toContain('0.90')
  expect(text).toContain('deterministic drift check')
  expect(text).toContain('test-vlm (vlm)')
  expect(text).toContain('model-a')
  expect(text).toContain('artifacts/events/frame.jpg')
  expect(text).toContain(translations.en.evidence.signalInterval.title)
  expect(text).toContain('observation.state')
  expect(text).toContain('1, 2')
  expect(text).toContain('Points: 2')

  const images = [...host.querySelectorAll('img')]
  const frameImage = images.find((image) => image.getAttribute('src')?.includes('visual-quality/frame'))
  expect(frameImage?.getAttribute('src')).toContain('camera=front&frame=3')
  const artifactImage = images.find((image) => image.getAttribute('src')?.includes('evidence/artifact'))
  expect(artifactImage?.getAttribute('src')).toContain(
    'reference=artifacts%2Fevents%2Fframe.jpg',
  )

  frameImage!.dispatchEvent(new Event('error'))
  await nextTick()
  expect(host.textContent).toContain(translations.en.evidence.previewUnavailable)
  artifactImage!.dispatchEvent(new Event('error'))
  await nextTick()
  expect(host.querySelectorAll('img')).toHaveLength(0)
  expect(host.textContent).toContain('artifacts/events/frame.jpg')

  app.unmount()
  host.remove()
})

test('evidence panel marks unavailable, legacy and missing-location fields explicitly', async () => {
  const legacySelection = selectionFromNormalizedEvent(eventEntry(legacyEvent()))
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(EvidencePanel, {
    copy: translations.en,
    projectId: 'project',
    episodeIndex: 0,
    selection: legacySelection,
  })
  app.mount(host)
  await nextTick()

  const text = host.textContent ?? ''
  expect(text).toContain(translations.en.evidence.legacyPayload)
  expect(text).toContain('kept-verbatim')
  expect(text).toContain(translations.en.evidence.unavailableReasons['legacy-v1-fields'])
  expect(text).toContain(translations.en.evidence.framePreviewUnavailable)
  expect(text).toContain(translations.en.evidence.artifactPreviewUnavailable)
  expect(text).toContain(translations.en.evidence.locationUnavailable)
  expect(text).toContain(translations.en.evidence.unavailable)
  app.unmount()

  const findingHost = document.createElement('div')
  document.body.append(findingHost)
  const findingApp = createApp(EvidencePanel, {
    copy: translations.en,
    projectId: 'project',
    episodeIndex: 0,
    selection: selectionFromQualityFinding(finding(), 0),
  })
  findingApp.mount(findingHost)
  await nextTick()
  const findingText = findingHost.textContent ?? ''
  expect(findingText).toContain('Action jumped')
  expect(findingText).toContain(translations.en.evidence.signalInterval.reasons['no-range'])
  expect(findingText).toContain(translations.en.evidence.unavailableReasons.location)
  findingApp.unmount()
  findingHost.remove()
})

test('signal interval helper slices actual values and reports unavailable reasons', () => {
  const detail = seriesDetail()
  const selection = selectionFromNormalizedEvent(eventEntry(auditEvent()))
  const options = { episodeDurationSeconds: 4, frameCount: 40, fps: 10 }

  expect(resolveEpisodeDuration(options)).toBe(4)
  expect(resolveEpisodeDuration({ frameCount: 40, fps: 10 })).toBe(4)
  expect(timeRangeToIndices(5, { startSeconds: 1, endSeconds: 2 }, 4)).toEqual({
    startIndex: 1,
    endIndex: 2,
  })

  const slice = buildSignalIntervalSlice(detail, selection, options)
  expect(slice.available).toBe(true)
  expect(slice.bounds).toEqual({ startSeconds: 1, endSeconds: 2 })
  expect(slice.signals).toHaveLength(1)
  expect(slice.signals[0]).toMatchObject({
    name: 'observation.state',
    startIndex: 1,
    endIndex: 2,
    values: [1, 2],
    min: 1,
    max: 2,
    pointCount: 2,
  })
  const band = buildSignalHighlightBand(selection, options)
  expect(band?.startRatio).toBeCloseTo(0.25)
  expect(band?.endRatio).toBeCloseTo(0.5)

  const noSignalName = { ...selection, signalNames: [] }
  expect(buildSignalIntervalSlice(detail, noSignalName, options).reason).toBe('no-signal-name')
  const missingSignal = { ...selection, signalNames: ['missing.signal'] }
  const missingSlice = buildSignalIntervalSlice(detail, missingSignal, options)
  expect(missingSlice.available).toBe(false)
  expect(missingSlice.reason).toBe('signal-missing')
  expect(missingSlice.missingSignalNames).toEqual(['missing.signal'])
  expect(
    buildSignalIntervalSlice(
      { ...detail, series: {} },
      selection,
      options,
    ).reason,
  ).toBe('no-series')
  expect(buildSignalIntervalSlice(null, selection, options).reason).toBe('no-detail')
  const outOfRange = {
    ...selection,
    interval: { ...selection.interval, startSeconds: 5, endSeconds: 6 },
  }
  expect(buildSignalIntervalSlice(detail, outOfRange, options).reason).toBe('out-of-range')
  expect(buildSignalHighlightBand(outOfRange, options)).toBeNull()

  const frameOnly = {
    ...selection,
    interval: { startSeconds: null, endSeconds: null, startFrame: 10, endFrame: 20 },
  }
  const frameSlice = buildSignalIntervalSlice(detail, frameOnly, { fps: 10, frameCount: 40 })
  expect(frameSlice.bounds).toEqual({ startSeconds: 1, endSeconds: 2 })
})

test('signal chart renders an accessible highlighted band from time ratios', async () => {
  const detail = seriesDetail()
  const selection = selectionFromNormalizedEvent(eventEntry(auditEvent()))
  const band = buildSignalHighlightBand(selection, {
    episodeDurationSeconds: 4,
    frameCount: 40,
    fps: 10,
  })
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(SignalChart, { detail, highlight: band })
  app.mount(host)
  await nextTick()

  const highlight = host.querySelector('.signal-highlight')
  expect(highlight).not.toBeNull()
  expect(highlight?.getAttribute('aria-label')).toContain('1.00–2.00s')
  const rect = highlight?.querySelector('rect')
  expect(Number(rect?.getAttribute('x'))).toBeCloseTo(180)
  expect(Number(rect?.getAttribute('width'))).toBeCloseTo(180)
  expect(highlight?.textContent).toContain('1.00–2.00s')

  app.unmount()
  host.remove()
})

test('label timeline annotation rows emit timeline evidence selections', async () => {
  const label = timeline()
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input)
    if (url.includes('/subtasks/legacy')) {
      return new Response(
        JSON.stringify({
          view: 'legacy',
          episode_id: 'project/ep-0',
          subtasks: [],
          missing_v1_fields: [],
        }),
      )
    }
    if (url.endsWith('/label-timeline')) {
      return new Response(JSON.stringify(label))
    }
    return new Response(JSON.stringify({ detail: 'unexpected request' }), { status: 500 })
  })
  vi.stubGlobal('fetch', fetchMock)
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

  const rows = [...host.querySelectorAll('tbody tr')]
  const stageRow = rows.find((row) => row.textContent?.includes('approach'))!
  stageRow.dispatchEvent(new MouseEvent('click', { bubbles: true }))
  await nextTick()
  expect(onSelect).toHaveBeenCalledTimes(1)
  const stageSelection = onSelect.mock.calls[0][0] as EvidenceSelection
  expect(stageSelection.source).toBe('timeline')
  expect(stageSelection.summary).toBe('approach')
  expect(stageSelection.artifactRefs).toEqual([
    'artifacts/label-timeline/evidence/thumb.jpg',
  ])

  const mistakeRow = rows.find((row) => row.textContent?.includes('slip'))!
  mistakeRow.dispatchEvent(new MouseEvent('click', { bubbles: true }))
  await nextTick()
  expect(onSelect).toHaveBeenCalledTimes(2)
  const mistakeSelection = onSelect.mock.calls[1][0] as EvidenceSelection
  expect(mistakeSelection.recovery).not.toBeNull()
  expect(mistakeSelection.artifactRefs).toContain(
    'artifacts/label-timeline/evidence/recovery.jpg',
  )

  app.unmount()
  host.remove()
  vi.unstubAllGlobals()
})
