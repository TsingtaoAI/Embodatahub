import { createApp, nextTick } from 'vue'
import { VueQueryPlugin } from '@tanstack/vue-query'
import QualityPage from '../src/pages/QualityPage.vue'
import { translations } from '../src/i18n'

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
