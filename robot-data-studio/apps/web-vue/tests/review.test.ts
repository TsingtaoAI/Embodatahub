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
    updated_at: '2026-01-01',
  }
}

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
