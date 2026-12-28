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

import { createApp, nextTick } from 'vue'
import { VueQueryPlugin } from '@tanstack/vue-query'
import ImportPage from '../src/pages/ImportPage.vue'
import { translations } from '../src/i18n'

async function waitForUpdates() {
  for (let index = 0; index < 15; index += 1) {
    await new Promise((resolve) => setTimeout(resolve, 10))
    await nextTick()
  }
}

test('imports the selected path with the parent project context', async () => {
  const project = { id: 'local-project', dataset: { path: '/data' } }
  const fetchMock = vi.fn().mockImplementation((url: string, options?: RequestInit) => {
    if (options?.method === 'POST') return Promise.resolve(new Response(JSON.stringify(project)))
    return Promise.resolve(new Response('[]'))
  })
  vi.stubGlobal('fetch', fetchMock)
  const host = document.createElement('div')
  document.body.append(host)
  const onImported = vi.fn()
  const app = createApp(ImportPage, {
    copy: translations.en,
    initialPath: '/data',
    projectUuid: 'parent-project',
    projectName: 'Parent',
    onImported,
  })
  app.use(VueQueryPlugin)
  app.mount(host)
  await waitForUpdates()

  const button = [...host.querySelectorAll('button')].find(
    (item) => item.textContent?.trim() === translations.en.import.importDataset,
  )!
  button.click()
  await waitForUpdates()

  const request = fetchMock.mock.calls.find(([, options]) => options?.method === 'POST')!
  expect(request[0]).toContain('project_uuid=parent-project')
  expect(JSON.parse(request[1].body).path).toBe('/data')
  expect(onImported).toHaveBeenCalledWith(project)

  app.unmount()
  host.remove()
  vi.unstubAllGlobals()
})
