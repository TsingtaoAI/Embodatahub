import { createApp, nextTick } from 'vue'
import { VueQueryPlugin } from '@tanstack/vue-query'
import { translations } from '../src/i18n'
import ScanPage from '../src/pages/ScanPage.vue'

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

const flush = async () => {
  for (let i = 0; i < 12; i++) {
    await new Promise((r) => setTimeout(r, 10))
    await nextTick()
  }
}
let app: ReturnType<typeof createApp>
afterEach(() => {
  app?.unmount()
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
})

test('scans a path and exposes dataset and mapping actions', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          dataset_count: 1,
          unmapped_count: 1,
          total_size_bytes: 10,
          scanned_at: 'now',
          truncated: false,
          datasets: [
            {
              name: 'sample',
              path: '/sample',
              kind: 'unmapped_hdf5',
              format: null,
              format_label: null,
              size_bytes: 10,
              total_episodes: null,
              total_frames: null,
              fps: null,
              duration_seconds: null,
              video_keys: [],
            },
          ],
        }),
        { status: 200 },
      ),
    ),
  )
  const host = document.createElement('div')
  document.body.append(host)
  const onFieldmap = vi.fn()
  app = createApp(ScanPage, { copy: translations.en, onFieldmap })
  app.use(VueQueryPlugin)
  app.mount(host)
  const input = host.querySelector('input')!
  input.value = '/data'
  input.dispatchEvent(new Event('input', { bubbles: true }))
  await nextTick()
  host
    .querySelector('form')!
    .dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
  await flush()
  expect(host.textContent).toContain('sample')
  const button = [...host.querySelectorAll('button')].find((el) =>
    el.textContent?.includes('Configure field map'),
  )!
  button.click()
  expect(onFieldmap).toHaveBeenCalledWith('/sample')
})

test('shows an API error when scanning fails', async () => {
  vi.stubGlobal(
    'fetch',
    vi
      .fn()
      .mockResolvedValue(new Response(JSON.stringify({ detail: 'Scan denied' }), { status: 403 })),
  )
  const host = document.createElement('div')
  document.body.append(host)
  app = createApp(ScanPage, { copy: translations.en })
  app.use(VueQueryPlugin)
  app.mount(host)
  const input = host.querySelector('input')!
  input.value = '/data'
  input.dispatchEvent(new Event('input', { bubbles: true }))
  await nextTick()
  host
    .querySelector('form')!
    .dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
  await flush()
  expect(host.textContent).toContain('Scan denied')
})

test('escapes CSV values and keeps the existing column order', async () => {
  const { toCsv } = await import('../src/utils/scan')
  const row = {
    name: 'a,"b"',
    path: '/data',
    kind: 'dataset' as const,
    format: 'hdf5',
    format_label: null,
    size_bytes: 12,
    total_episodes: 1,
    total_frames: 2,
    fps: 30,
    duration_seconds: 3,
    video_keys: ['front'],
    scalar_keys: [],
    robot_type: null,
    has_fieldmap: false,
    error: null,
  }
  expect(toCsv([row])).toContain('"a,""b""",/data,dataset,hdf5,12,1,2,30,3,front')
})
