import { createApp, nextTick } from 'vue'
import { VueQueryPlugin } from '@tanstack/vue-query'
import FieldMapPage from '../src/pages/FieldMapPage.vue'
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

function response(body: unknown, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 200 ? 'OK' : 'Error',
    json: async () => body,
  } as Response
}

const demoAdapter = {
  format_id: 'robodojo_demo',
  label: 'RoboDojo demo',
  format_version: '1.0',
  contract_version: '1.0',
  can_import: true,
  can_export: false,
  capabilities: {
    can_import: true,
    can_export: false,
    supports_frames: true,
    supports_video: false,
    supports_subtasks: true,
  },
  validation_rules: [
    { rule_id: 'manifest_readable', description: 'manifest is readable', severity: 'error' },
  ],
  metadata_output: { fps: 'manifest.fps', total_episodes: 'manifest.total_episodes' },
  sidecar_requirements: [
    {
      name: 'robodojo_manifest',
      path: 'robodojo.manifest.json',
      required: true,
      description: 'manifest sidecar',
    },
  ],
  fixture: {
    fixture_id: 'robodojo_demo',
    status: 'available',
    available: true,
    path: '/fixtures/robodojo_demo',
    reason: null,
    production_claim: false,
  },
}

const unavailableFixtureAdapter = {
  format_id: 'lerobot_v3',
  format_version: '3.0',
  contract_version: '1.0',
  can_import: true,
  can_export: true,
  capabilities: { can_import: true, can_export: true, supports_frames: true },
  validation_rules: ['episode_index_required'],
  metadata_output: { fps: 'meta.fps' },
  sidecar_requirements: [],
  fixture: {
    fixture_id: 'lerobot_v3',
    status: 'unavailable',
    available: false,
    path: null,
    reason: 'demonstration fixture directory was not found',
    production_claim: false,
  },
}

const incompatibleAdapter = {
  format_id: 'legacy_reader',
  format_version: '0.1',
  contract_version: '1.0',
  can_import: false,
  can_export: false,
  capabilities: { can_import: false, can_export: false },
  validation_rules: [],
  metadata_output: null,
  sidecar_requirements: [],
  fixture: {
    fixture_id: null,
    status: 'unavailable',
    available: false,
    reason: 'no demonstration fixture is declared for this adapter',
    production_claim: false,
  },
}

function mountFieldMap() {
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(FieldMapPage, {
    copy: translations.en,
    initialPath: '',
    projectId: null,
  })
  app.use(VueQueryPlugin)
  app.mount(host)
  return { host, app }
}

function setInput(host: HTMLElement, label: string, value: string) {
  const input = host.querySelector(`input[aria-label="${label}"]`) as HTMLInputElement
  input.value = value
  input.dispatchEvent(new Event('input', { bubbles: true }))
}

function panelButton(host: HTMLElement, label: string): HTMLButtonElement | undefined {
  const scope = host.querySelector('.adapter-capabilities-panel') ?? host
  return [...scope.querySelectorAll('button')].find(
    (button) => button.textContent?.trim() === label,
  ) as HTMLButtonElement | undefined
}

afterEach(() => {
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

test('shows adapter capabilities, fixture availability and incompatible reason without import actions', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn().mockResolvedValue(
      response({
        status: 'recorded',
        count: 3,
        registered_formats: ['legacy_reader', 'lerobot_v3', 'robodojo_demo'],
        adapters: [demoAdapter, unavailableFixtureAdapter, incompatibleAdapter],
      }),
    ),
  )
  const { host, app } = mountFieldMap()
  await waitForUpdates()
  const text = host.textContent ?? ''
  expect(text).toContain('robodojo_demo')
  expect(text).toContain('supports_frames: true')
  expect(text).toContain('manifest_readable (error)')
  expect(text).toContain('robodojo_manifest: robodojo.manifest.json (required: true)')
  expect(text).toContain('available')
  expect(text).toContain('unavailable')
  expect(text).toContain('demonstration fixture directory was not found')
  expect(text).toContain('legacy_reader')
  expect(text).toContain('incompatible')
  const panel = host.querySelector('.adapter-capabilities-panel')!
  const labels = [...panel.querySelectorAll('button')].map((button) => button.textContent?.trim())
  expect(labels).not.toContain('Import')
  expect(labels).not.toContain('Register')
  expect(labels.some((label) => /import|register/i.test(label ?? ''))).toBe(false)
  app.unmount()
})

test('unknown adapter format reports structured error and retry loads selected adapter', async () => {
  let singleCalls = 0
  vi.stubGlobal(
    'fetch',
    vi.fn().mockImplementation((input: string) => {
      const url = String(input)
      if (url.includes('/api/adapters')) {
        if (url.includes('format_id=')) {
          singleCalls += 1
          if (singleCalls === 1) {
            return Promise.resolve(
              response(
                {
                  detail: {
                    error: 'not_found',
                    message: "adapter format 'unknown_fmt' is not registered",
                    field: 'format_id',
                    missing: ['unknown_fmt'],
                    format_id: 'unknown_fmt',
                    registered_formats: ['droid_demo', 'robodojo_demo'],
                  },
                },
                404,
              ),
            )
          }
          return Promise.resolve(
            response({
              status: 'recorded',
              format_id: 'droid_demo',
              registered_formats: ['droid_demo', 'robodojo_demo'],
              adapter: { ...demoAdapter, format_id: 'droid_demo', fixture: unavailableFixtureAdapter.fixture },
            }),
          )
        }
        return Promise.resolve(
          response({
            status: 'recorded',
            count: 2,
            registered_formats: ['droid_demo', 'robodojo_demo'],
            adapters: [demoAdapter],
          }),
        )
      }
      return Promise.resolve(response({ detail: 'not found' }, 404))
    }),
  )
  const { host, app } = mountFieldMap()
  await waitForUpdates()
  setInput(host, 'Adapter format id', 'unknown_fmt')
  await nextTick()
  panelButton(host, 'Load adapter')!.click()
  await waitForUpdates()
  const errorText = host.textContent ?? ''
  expect(errorText).toContain("adapter format 'unknown_fmt' is not registered")
  expect(errorText).toContain('HTTP 404')
  expect(errorText).toContain('missing: unknown_fmt')
  expect(errorText).toContain('registered formats: droid_demo, robodojo_demo')

  setInput(host, 'Adapter format id', 'droid_demo')
  await nextTick()
  panelButton(host, 'Retry')!.click()
  await waitForUpdates()
  expect(host.textContent).toContain('Formatdroid_demo')
  expect(host.textContent).toContain('demonstration fixture directory was not found')
  expect(singleCalls).toBe(2)
  app.unmount()
})

test('adapter catalog failure shows retry and clears error after reload', async () => {
  let catalogCalls = 0
  vi.stubGlobal(
    'fetch',
    vi.fn().mockImplementation((input: string) => {
      const url = String(input)
      if (url.includes('/api/adapters')) {
        catalogCalls += 1
        if (catalogCalls === 1) {
          return Promise.resolve(response({ detail: 'adapter catalog unreadable' }, 500))
        }
        return Promise.resolve(
          response({
            status: 'recorded',
            count: 1,
            registered_formats: ['robodojo_demo'],
            adapters: [demoAdapter],
          }),
        )
      }
      return Promise.resolve(response({ detail: 'not found' }, 404))
    }),
  )
  const { host, app } = mountFieldMap()
  await waitForUpdates()
  expect(host.textContent).toContain('Failed to load adapter catalog: adapter catalog unreadable')
  panelButton(host, 'Retry')!.click()
  await waitForUpdates()
  expect(host.textContent).not.toContain('Failed to load adapter catalog')
  expect(host.textContent).toContain('robodojo_demo')
  expect(catalogCalls).toBe(2)
  app.unmount()
})
