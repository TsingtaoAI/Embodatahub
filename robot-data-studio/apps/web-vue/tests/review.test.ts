import { createApp, nextTick } from 'vue'
import ReviewPanel from '../src/components/quality/ReviewPanel.vue'
import { translations } from '../src/i18n'
import type { EpisodeQualityResult } from '../src/api'

function result(stage: 'pending' | 'verified' | 'approved'): EpisodeQualityResult {
  return {
    episode_index: 1,
    score: 0.8,
    data_quality_score: 0.8,
    task_success_score: null,
    status: 'review',
    source: 'auto',
    per_attribute_scores: {},
    findings: [],
    review_note: null,
    review: { stage, verification: null, approval: null, manual: null, rejected_at: null },
    cost: null,
    updated_at: '2026-01-01',
  }
}

test('displays execution factor values, unavailable reasons and legacy missing factors', async () => {
  const quality = {
    ...result('pending'),
    score: 0.76,
    data_quality_score: 1,
    task_success_score: 0.2,
    execution_factors: {
      cleanliness: { value: 1, limitation: null },
      steadiness: { value: null, limitation: 'unavailable stages: sudden_change' },
      efficiency: { value: 0.5, limitation: null },
    },
  }
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(ReviewPanel, { copy: translations.en, quality, pending: false })
  app.mount(host)
  await nextTick()
  const text = host.textContent ?? ''
  expect(text).toContain(translations.en.quality.unifiedScore)
  expect(text).toContain(translations.en.quality.deterministicScore)
  expect(text).toContain(translations.en.quality.vlmScore)
  expect(text).toContain('76')
  expect(text).toContain('unavailable stages: sudden_change')
  expect(text).toContain(translations.en.quality.cleanliness)
  expect(text).toContain(translations.en.quality.efficiency)
  app.unmount()
  host.remove()

  const legacy = result('pending')
  const legacyHost = document.createElement('div')
  document.body.append(legacyHost)
  const legacyApp = createApp(ReviewPanel, {
    copy: translations.en,
    quality: legacy,
    pending: false,
  })
  legacyApp.mount(legacyHost)
  await nextTick()
  expect(legacyHost.textContent).toContain(translations.en.quality.notRecorded)
  expect(legacyHost.textContent).not.toContain('NaN')
  legacyApp.unmount()
  legacyHost.remove()
})

test('displays per-episode cost with measured marker and unrecorded state', async () => {
  const host = document.createElement('div')
  document.body.append(host)
  const withCost = {
    ...result('verified'),
    cost: {
      episode_index: 1,
      image_count: 4,
      duration_seconds: 2.5,
      input_tokens: 1000,
      output_tokens: 200,
      input_price_per_million: 1.5,
      output_price_per_million: 3,
      cost: 0.0021,
      cost_source: 'measured' as const,
    },
  }
  const app = createApp(ReviewPanel, {
    copy: translations.en,
    quality: withCost,
    pending: false,
    'onReview': vi.fn(),
  })
  app.mount(host)
  await nextTick()
  expect(host.textContent).toContain(translations.en.cost.perEpisode)
  expect(host.textContent).toContain(translations.en.cost.measured)
  expect(host.textContent).toContain('1000 in / 200 out')
  app.unmount()
  host.remove()

  const emptyHost = document.createElement('div')
  document.body.append(emptyHost)
  const emptyApp = createApp(ReviewPanel, {
    copy: translations.en,
    quality: result('pending'),
    pending: false,
    'onReview': vi.fn(),
  })
  emptyApp.mount(emptyHost)
  await nextTick()
  expect(emptyHost.textContent).toContain(translations.en.cost.unrecorded)
  emptyApp.unmount()
  emptyHost.remove()
})

test('marks estimated per-episode cost without presenting it as measured', async () => {
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(ReviewPanel, {
    copy: translations.en,
    quality: {
      ...result('verified'),
      cost: {
        episode_index: 1,
        image_count: 4,
        duration_seconds: 2.5,
        input_tokens: 1000,
        output_tokens: 200,
        input_price_per_million: 1.5,
        output_price_per_million: 3,
        cost: 0.0021,
        cost_source: 'estimated' as const,
      },
    },
    pending: false,
    onReview: vi.fn(),
  })
  app.mount(host)
  await nextTick()
  expect(host.textContent).toContain(translations.en.cost.estimatedTag)
  expect(host.textContent).not.toContain(translations.en.cost.measured)
  app.unmount()
  host.remove()
})

test('offers verification before approval and hides actions after approval', async () => {
  const host = document.createElement('div')
  document.body.append(host)
  const onReview = vi.fn()
  const app = createApp(ReviewPanel, {
    copy: translations.en,
    quality: result('pending'),
    pending: false,
    onReview,
  })
  app.mount(host)
  await nextTick()
  const verify = [...host.querySelectorAll('button')].find(
    (button) => button.textContent?.trim() === 'Verify',
  )!
  expect(host.textContent).not.toContain('Approve')
  verify.click()
  expect(onReview).toHaveBeenCalledWith('verify')
  app.unmount()
  host.remove()

  const approvedHost = document.createElement('div')
  document.body.append(approvedHost)
  const approvedApp = createApp(ReviewPanel, {
    copy: translations.en,
    quality: result('approved'),
    pending: false,
  })
  approvedApp.mount(approvedHost)
  expect(approvedHost.querySelectorAll('button')).toHaveLength(0)
  approvedApp.unmount()
  approvedHost.remove()
})

test('opens the corresponding filter from a quality finding', () => {
  const quality = result('pending')
  quality.findings = [{ code: 'action_jump', severity: 'warn', message: 'Action jumped' }]
  const onOpen = vi.fn()
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(ReviewPanel, { copy: translations.en, quality, pending: false, onOpen })
  app.mount(host)
  const finding = [...host.querySelectorAll('button')].find((button) => button.textContent?.includes('Action jumped'))!
  finding.click()
  expect(onOpen).toHaveBeenCalledWith('sudden_change')
  app.unmount()
  host.remove()
})

test('displays verification and rejection history with actor and notes', () => {
  const quality = result('verified')
  quality.review!.verification = {
    action: 'verify', at: '2026-01-01T00:00:00Z', note: 'Reviewed',
    actor: { uuid: 'u1', name: 'Alice', email: null, role: null, anonymous: false },
  }
  quality.review!.approval = {
    action: 'reject', at: '2026-01-02T00:00:00Z', note: 'Incorrect',
    actor: { uuid: null, name: null, email: null, role: null, anonymous: true },
  }
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(ReviewPanel, { copy: translations.en, quality, pending: false })
  app.mount(host)
  expect(host.textContent).toContain(translations.en.review.verifiedBy)
  expect(host.textContent).toContain('Alice')
  expect(host.textContent).toContain('Reviewed')
  expect(host.textContent).toContain(translations.en.review.rejectedAtApproval)
  expect(host.textContent).toContain(translations.en.review.anonymous)
  expect(host.textContent).toContain('Incorrect')
  app.unmount()
  host.remove()
})


test('displays basis snapshots, producer and VLM versions, effective status and gate reasons', () => {
  const quality = result('verified')
  quality.review!.verification = {
    action: 'approve',
    at: '2026-01-02T00:00:00Z',
    note: 'approved with evidence',
    actor: { uuid: 'u1', name: 'Alice', email: null, role: null, anonymous: false },
    basis_event_ids: ['evt-1'],
    basis_events: [
      {
        event_id: 'evt-1',
        code: 'state_action_alignment',
        severity: 'warn',
        summary: 'State drifted',
        start_seconds: 1,
        end_seconds: 2,
        producer: {
          source: 'audit_event',
          kind: 'vlm',
          name: 'vlm-checker',
          version: '2.0',
          model_name: 'gpt-4o-mini',
          model_version: '2026-01',
          prompt_version: 'prompt-v3',
        },
      },
    ],
    producer_snapshots: [
      {
        source: 'audit_event',
        kind: 'vlm',
        name: 'vlm-checker',
        version: '2.0',
        model_name: 'gpt-4o-mini',
        model_version: '2026-01',
        prompt_version: 'prompt-v3',
      },
      {
        source: 'label_timeline',
        kind: 'model',
        name: 'timeline-vlm',
        version: 'tl-v1',
        model_name: null,
        model_version: null,
        prompt_version: null,
      },
    ],
    vlm_snapshot: {
      provider: 'OpenAI',
      model: 'gpt-4o-mini',
      model_version: null,
      prompt_version: 'sha256:abc',
    },
    effective_status: 'review',
    gate_denial_reasons: ['passed gate denied: origin=real'],
  }
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(ReviewPanel, { copy: translations.en, quality, pending: false })
  app.mount(host)
  const text = host.textContent ?? ''
  expect(text).toContain('State drifted')
  expect(text).toContain('evt-1')
  expect(text).toContain('Model version 2026-01')
  expect(text).toContain('Prompt version prompt-v3')
  expect(text).toContain('Provider OpenAI')
  expect(text).toContain('Prompt version sha256:abc')
  expect(text).toContain(translations.en.review.effectiveStatus)
  expect(text).toContain(translations.en.status.review)
  expect(text).toContain('passed gate denied: origin=real')
  expect(text).toContain(translations.en.review.notRecorded)
  app.unmount()
  host.remove()
})

test('legacy trace fields are shown as not recorded and not applicable', () => {
  const quality = result('verified')
  quality.review!.verification = {
    action: 'verify',
    at: '2026-01-01T00:00:00Z',
    note: null,
    actor: { uuid: 'u1', name: 'Alice', email: null, role: null, anonymous: false },
  }
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(ReviewPanel, { copy: translations.en, quality, pending: false })
  app.mount(host)
  const text = host.textContent ?? ''
  expect(text).toContain(translations.en.review.notRecorded)
  expect(text).not.toContain('undefined')
  app.unmount()
  host.remove()
})

test('selecting a basis event emits only selection state and legacy rows stay disabled', () => {
  const host = document.createElement('div')
  document.body.append(host)
  const onReview = vi.fn()
  const onBasis = vi.fn()
  const app = createApp(ReviewPanel, {
    copy: translations.en,
    quality: result('pending'),
    pending: false,
    basisEvents: [
      {
        event: {
          schema_version: '1.0',
          event_id: 'evt-1',
          dataset_id: 'project',
          scope: 'episode',
          episode_id: 'project/ep-1',
          code: 'state_action_alignment',
          category: 'recording_fault',
          severity: 'warn',
          summary: 'State drifted',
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
          producer: { kind: 'vlm', name: 'vlm-checker', version: '2.0' },
          created_at: '2026-01-01T00:00:00Z',
        },
        original: {},
        notes: [],
      },
      {
        event: {
          view: 'legacy',
          original: { code: 'blur', message: 'Legacy blur' },
          taxonomy_status: 'legacy-alias',
          missing_fields: ['producer'],
        },
        original: {},
        notes: [],
      },
    ],
    basisEventIds: [],
    onReview,
    'onUpdate:basisEventIds': onBasis,
  })
  app.mount(host)
  const checkboxes = [...host.querySelectorAll<HTMLInputElement>('.basis-list input[type="checkbox"]')]
  expect(checkboxes).toHaveLength(2)
  expect(checkboxes[1].disabled).toBe(true)
  checkboxes[0].click()
  expect(onBasis).toHaveBeenCalledWith(['evt-1'])
  expect(onReview).not.toHaveBeenCalled()
  app.unmount()
  host.remove()
})