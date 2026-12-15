import { createApp, nextTick } from 'vue'
import FilterDetailView from '../src/components/quality/FilterDetail.vue'
import { translations } from '../src/i18n'

test('filters visual incidents by camera and renders evidence URLs', async () => {
  const onSelect = vi.fn()
  const host = document.createElement('div')
  document.body.append(host)
  const detail = {
    stage_id: 'visual_quality', episode_index: 1, title: 'Visual quality', status: 'review',
    series: {}, thresholds: { visual_quality: { blur_laplacian: 5 } }, table_rows: [], parameters: {}, findings: [], skipped_reason: null,
    visual_quality: {
      sampled_frame_count: 2, camera_count: 2, issue_sample_count: 2, affected_camera_count: 2,
      episode_frame_count: 10, episode_duration_seconds: 1,
      metrics: { front: [{ frame: 1, timestamp: 0.1, sharpness: 3, brightness: 10, contrast: 2 }] },
      incidents: ['front', 'rear'].map((camera) => ({
        id: camera, camera, issue: 'blur', start_frame: 1, end_frame: 2,
        start_timestamp: 0.1, end_timestamp: 0.2, sample_count: 1, worst_value: 0,
        threshold: 1, representative_frames: [{ frame: 1, timestamp: 0.1 }],
      })),
    },
  }
  const app = createApp(FilterDetailView, { copy: translations.en, projectId: 'project', detail, onSelect })
  app.mount(host)
  expect(host.querySelectorAll('.incident')).toHaveLength(2)
  const select = host.querySelector('select')!
  select.value = 'front'
  select.dispatchEvent(new Event('change', { bubbles: true }))
  await nextTick()
  expect(host.querySelectorAll('.incident')).toHaveLength(1)
  expect(host.querySelector('img')?.getAttribute('src')).toContain('camera=front&frame=1')
  host.querySelector('img')!.dispatchEvent(new Event('error'))
  await nextTick()
  expect(host.textContent).toContain(translations.en.filterDetail.visualImageUnavailable)
  host.querySelector<HTMLButtonElement>('.incident button')!.click()
  await nextTick()
  expect(onSelect).toHaveBeenCalled()
  const frameSelection = onSelect.mock.calls.at(-1)![0]
  expect(frameSelection.frame).toEqual({ camera: 'front', frame: 1 })
  expect(frameSelection.stageId).toBe('visual_quality')
  expect(frameSelection.interval.startSeconds).toBeCloseTo(0.1)
  expect(frameSelection.interval.endSeconds).toBeCloseTo(0.2)
  const metricsButton = [...host.querySelectorAll('button')].find((button) =>
    button.textContent?.trim() === translations.en.filterDetail.visualMetrics,
  )!
  metricsButton.click()
  await nextTick()
  expect(host.querySelector('[aria-label="front sharpness"]')).not.toBeNull()
  expect(host.textContent).toContain('5')
  app.unmount()
  host.remove()
})

test('shows localized metadata inspection results and fallback details', () => {
  const host = document.createElement('div')
  document.body.append(host)
  const detail = {
    stage_id: 'metadata_completeness', episode_index: 1, title: 'Metadata', status: 'review',
    series: {}, thresholds: {}, parameters: { summary: { passed: 1, total_checks: 2 } },
    findings: [{ code: 'missing', severity: 'warn', message: 'Missing value' }], skipped_reason: null,
    table_rows: [
      { kind: 'inspection', check: 'task_description', scope: 'dataset', status: 'passed', expected: 'yes', value: 'yes' },
      { kind: 'inspection', check: 'resolution', scope: 'episode', status: 'warning', expected: 'HD', value: 'SD', detail: 'low resolution' },
    ],
  }
  const app = createApp(FilterDetailView, { copy: translations.en, projectId: 'project', detail })
  app.mount(host)
  expect(host.textContent).toContain('1/2 checks passed')
  expect(host.textContent).toContain('Task description')
  expect(host.textContent).toContain('low resolution')
  expect(host.textContent).toContain('Warning')
  app.unmount()
  host.remove()
})
