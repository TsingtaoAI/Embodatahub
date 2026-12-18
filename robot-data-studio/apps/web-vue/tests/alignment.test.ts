import { createApp, nextTick } from 'vue'
import { VueQueryPlugin } from '@tanstack/vue-query'
import AlignmentPage from '../src/pages/AlignmentPage.vue'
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

test('validates input and displays temporal alignment results', async () => {
  const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({
    alignment_score: 0.9, total_duration_s: 2, aligned_frame_count: 60,
    sensor_stats: {}, issues: [],
  })))
  vi.stubGlobal('fetch', fetchMock)
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(AlignmentPage, { copy: translations.en })
  app.use(VueQueryPlugin)
  app.mount(host)
  const input = host.querySelector('textarea')!
  const run = [...host.querySelectorAll('button')].find((button) =>
    button.textContent?.trim() === translations.en.alignment.runAlignment,
  )!
  input.value = 'invalid'
  input.dispatchEvent(new Event('input', { bubbles: true }))
  await nextTick()
  run.click()
  await nextTick()
  expect(host.textContent).toContain('JSON 格式无效')
  expect(fetchMock).not.toHaveBeenCalled()
  input.value = '[]'
  input.dispatchEvent(new Event('input', { bubbles: true }))
  await nextTick()
  run.click()
  await waitForUpdates()
  expect(host.textContent).toContain('0.9000')
  expect(fetchMock.mock.calls[0][0]).toContain('/api/alignment/temporal')
  app.unmount()
  host.remove()
  vi.unstubAllGlobals()
})

test('lists alignment models and requests a download', async () => {
  const models = {
    clip: { id: 'clip', display_name: 'CLIP', description: 'vision model', file_size_mb: 10, required: true, cached: false },
  }
  const fetchMock = vi.fn().mockImplementation((_url: string, options?: RequestInit) => {
    if (options?.method === 'POST') return Promise.resolve(new Response(null, { status: 204 }))
    return Promise.resolve(new Response(JSON.stringify({ models })))
  })
  vi.stubGlobal('fetch', fetchMock)
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(AlignmentPage, { copy: translations.en })
  app.use(VueQueryPlugin)
  app.mount(host)
  const modelsTab = [...host.querySelectorAll('[role="tab"]')].find((tab) =>
    tab.textContent?.trim() === translations.en.alignment.models,
  )! as HTMLElement
  modelsTab.click()
  await waitForUpdates()
  expect(host.textContent).toContain('CLIP')
  const download = [...host.querySelectorAll('button')].find((button) => button.textContent?.trim() === 'Download')!
  download.click()
  await waitForUpdates()
  expect(fetchMock.mock.calls.some(([url, options]) => url.endsWith('/models/clip/download') && options?.method === 'POST')).toBe(true)
  app.unmount()
  host.remove()
  vi.unstubAllGlobals()
})

test('removes an installed model and refreshes the model list', async () => {
  const models = {
    clip: { id: 'clip', display_name: 'CLIP', description: 'vision model', file_size_mb: 10, required: true, cached: true },
  }
  const fetchMock = vi.fn().mockImplementation((_url: string, options?: RequestInit) => {
    if (options?.method === 'POST') return Promise.resolve(new Response(null, { status: 204 }))
    return Promise.resolve(new Response(JSON.stringify({ models })))
  })
  vi.stubGlobal('fetch', fetchMock)
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(AlignmentPage, { copy: translations.en })
  app.use(VueQueryPlugin)
  app.mount(host)
  const tab = [...host.querySelectorAll('[role="tab"]')].find((item) => item.textContent?.trim() === translations.en.alignment.models)! as HTMLElement
  tab.click()
  await waitForUpdates()
  const remove = [...host.querySelectorAll('button')].find((button) => button.textContent?.trim() === 'Remove')!
  remove.click()
  await waitForUpdates()
  expect(fetchMock.mock.calls.some(([url, options]) => url.endsWith('/models/clip/remove') && options?.method === 'POST')).toBe(true)
  expect(fetchMock.mock.calls.filter(([url]) => url.endsWith('/models')).length).toBeGreaterThan(1)
  app.unmount()
  host.remove()
  vi.unstubAllGlobals()
})
