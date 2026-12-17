import { createApp, nextTick } from 'vue'
import { VueQueryPlugin } from '@tanstack/vue-query'
import TrainingPage from '../src/pages/TrainingPage.vue'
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

test('creates a training job with project lineage', async () => {
  const fetchMock = vi.fn().mockImplementation((url: string, options?: RequestInit) => {
    if (options?.method === 'POST') return Promise.resolve(new Response('{}'))
    if (url.endsWith('/configs')) return Promise.resolve(new Response('[{"config_id":"demo"}]'))
    return Promise.resolve(new Response('[]'))
  })
  vi.stubGlobal('fetch', fetchMock)
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(TrainingPage, { copy: translations.en, projectId: 'project-1' })
  app.use(VueQueryPlugin)
  app.mount(host)
  await waitForUpdates()
  const name = [...host.querySelectorAll<HTMLInputElement>('input')].find(
    (input) => input.title === translations.en.training.runNameHint,
  )!
  name.value = 'run-one'
  name.dispatchEvent(new Event('input', { bubbles: true }))
  await nextTick()
  const submit = [...host.querySelectorAll('button')].find((button) =>
    button.textContent?.trim() === translations.en.training.submit,
  )!
  submit.click()
  await waitForUpdates()
  const request = fetchMock.mock.calls.find(([, options]) => options?.method === 'POST')!
  expect(JSON.parse(request[1].body)).toMatchObject({
    config_id: 'demo',
    run_name: 'run-one',
    project_ids: ['project-1'],
  })
  app.unmount()
  host.remove()
  vi.unstubAllGlobals()
})

test('shows job logs and enforces stop and delete states', async () => {
  const spec = { run_name: 'run-one', config_id: 'demo', gpu_indexes: [1], max_steps: 20 }
  const jobs = [
    { id: 'active', state: 'running', spec, created_at: '2026-01-01T00:00:00Z', last_step: 3 },
    { id: 'finished', state: 'succeeded', spec, created_at: '2026-01-01T00:00:00Z', last_step: 20 },
  ]
  const fetchMock = vi.fn().mockImplementation((url: string, options?: RequestInit) => {
    if (options?.method === 'DELETE') return Promise.resolve(new Response(null, { status: 204 }))
    if (options?.method === 'POST') return Promise.resolve(new Response('{}'))
    if (url.includes('/logs')) return Promise.resolve(new Response('{"text":"training log","offset":12}'))
    if (url.endsWith('/jobs')) return Promise.resolve(new Response(JSON.stringify(jobs)))
    return Promise.resolve(new Response('[]'))
  })
  vi.stubGlobal('fetch', fetchMock)
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(TrainingPage, { copy: translations.en, projectId: null })
  app.use(VueQueryPlugin)
  app.mount(host)
  await waitForUpdates()
  const jobRows = [...host.querySelectorAll('tbody tr')].filter((row) => row.querySelector('button'))
  expect(jobRows.length).toBe(2)
  const activeButtons = jobRows[0].querySelectorAll('button')
  const finishedButtons = jobRows[1].querySelectorAll('button')
  expect(activeButtons[1].disabled).toBe(false)
  expect(activeButtons[2].disabled).toBe(true)
  expect(finishedButtons[1].disabled).toBe(true)
  expect(finishedButtons[2].disabled).toBe(false)
  activeButtons[0].click()
  await waitForUpdates()
  expect(host.textContent).toContain('training log')
  activeButtons[1].click()
  finishedButtons[2].click()
  await waitForUpdates()
  expect(fetchMock.mock.calls.some(([url, options]) => url.endsWith('/active/stop') && options?.method === 'POST')).toBe(true)
  expect(fetchMock.mock.calls.some(([url, options]) => url.endsWith('/finished') && options?.method === 'DELETE')).toBe(true)
  app.unmount()
  host.remove()
  vi.unstubAllGlobals()
})
