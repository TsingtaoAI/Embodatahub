import { createApp, nextTick } from 'vue'
import { VueQueryPlugin } from '@tanstack/vue-query'
import App from '../src/App.vue'

async function waitForUpdates() {
  for (let index = 0; index < 12; index += 1) {
    await new Promise((resolve) => setTimeout(resolve, 10))
    await nextTick()
  }
}

test('initializes the requested page, project, dataset and language from the host', async () => {
  const storage = new Map<string, string>()
  Object.defineProperty(window, 'localStorage', {
    configurable: true,
    value: { getItem: (key: string) => storage.get(key) ?? null, setItem: (key: string, value: string) => storage.set(key, value) },
  })
  window.history.replaceState({}, '', '/?page=import&dataset=%2Fdata%2Fdemo&projectUuid=abc&projectName=Demo&lang=zh')
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('[]')))
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(App)
  app.use(VueQueryPlugin)
  app.mount(host)
  await waitForUpdates()
  const path = host.querySelector<HTMLInputElement>('input[aria-label="Dataset path"]')
  expect(path?.value).toBe('/data/demo')
  expect(host.textContent).toContain('Demo')
  expect(storage.get('robot-data-studio-language')).toBe('zh')
  const source = { postMessage: vi.fn() }
  window.dispatchEvent(new MessageEvent('message', {
    data: { type: 'rds-parent-origin' }, origin: 'https://host.example', source: source as unknown as Window,
  }))
  expect(source.postMessage).toHaveBeenCalledWith({ type: 'rds-ready' }, { targetOrigin: 'https://host.example' })
  app.unmount()
  host.remove()
  vi.unstubAllGlobals()
  window.history.replaceState({}, '', '/')
})

test('falls back to quality page and stored language when opened independently', async () => {
  const storage = new Map([['robot-data-studio-language', 'en']])
  Object.defineProperty(window, 'localStorage', {
    configurable: true,
    value: { getItem: (key: string) => storage.get(key) ?? null, setItem: (key: string, value: string) => storage.set(key, value) },
  })
  window.history.replaceState({}, '', '/?page=unknown')
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('[]')))
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(App)
  app.use(VueQueryPlugin)
  app.mount(host)
  await waitForUpdates()
  expect(host.textContent).toContain('Open a robot dataset')
  const chineseButton = [...host.querySelectorAll('button')].find((button) => button.textContent?.replace(/\s/g, '') === '中文')!
  chineseButton.click()
  await nextTick()
  expect(storage.get('robot-data-studio-language')).toBe('zh')
  app.unmount()
  host.remove()
  vi.unstubAllGlobals()
  window.history.replaceState({}, '', '/')
})
