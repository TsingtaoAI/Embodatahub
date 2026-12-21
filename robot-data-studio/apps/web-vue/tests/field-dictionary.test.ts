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

function field(path: string, overrides: Record<string, unknown> = {}) {
  return {
    path,
    semantics: 'pose',
    unit: 'rad',
    axis: 'z',
    sampling_rate_hz: 30.0,
    range: { min: -1.0, max: 1.0 },
    action_target: false,
    version_ref: 'rds-fields@2.0.0',
    declaration_ref: `rds-fields@2.0.0#${path}`,
    ...overrides,
  }
}

function dictionary(version: string, fields: Array<Record<string, unknown>>, extra: Record<string, unknown> = {}) {
  return {
    status: 'recorded',
    dictionary_id: 'rds-fields',
    version,
    dictionary_version: version,
    is_current: true,
    historical: false,
    field_count: fields.length,
    declared_paths: fields.map((item) => item.path),
    fields,
    selection: { source: 'binding' },
    ...extra,
  }
}

function mountFieldMap(projectId: string | null = 'project-a') {
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(FieldMapPage, {
    copy: translations.en,
    initialPath: '',
    projectId,
  })
  app.use(VueQueryPlugin)
  app.mount(host)
  return { host, app }
}

function findButton(host: HTMLElement, label: string): HTMLButtonElement | undefined {
  const scope = host.querySelector('.field-dictionary-panel') ?? host
  return [...scope.querySelectorAll('button')].find(
    (button) => button.textContent?.trim() === label,
  ) as HTMLButtonElement | undefined
}

function setInput(host: HTMLElement, label: string, value: string) {
  const input = host.querySelector(`input[aria-label="${label}"]`) as HTMLInputElement
  input.value = value
  input.dispatchEvent(new Event('input', { bubbles: true }))
}

afterEach(() => {
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

test('shows dictionary version, semantic declarations and missing declarations', async () => {
  const fetchMock = vi.fn().mockImplementation((input: string) => {
    const url = String(input)
    if (url.includes('/field-dictionary')) {
      return Promise.resolve(
        response(
          dictionary('2.0.0', [
            field('observation.state', {
              semantics: 'pose',
              unit: 'rad',
              axis: 'z',
              sampling_rate_hz: 30,
              range: { min: -1, max: 1 },
              action_target: false,
            }),
            field('action', {
              semantics: null,
              unit: null,
              axis: null,
              action_target: true,
            }),
          ]),
        ),
      )
    }
    if (url.includes('/field-consistency')) {
      return Promise.resolve(response({ status: 'unavailable', reason: 'no fields', mismatches: [] }))
    }
    if (url.includes('/api/adapters')) {
      return Promise.resolve(response({ status: 'recorded', count: 0, registered_formats: [], adapters: [] }))
    }
    return Promise.resolve(response({ detail: 'not found' }, 404))
  })
  vi.stubGlobal('fetch', fetchMock)
  const { host, app } = mountFieldMap('project-a')
  await waitForUpdates()
  const text = host.textContent ?? ''
  expect(text).toContain('Field dictionary')
  expect(text).toContain('rds-fields')
  expect(text).toContain('2.0.0')
  expect(text).toContain('current binding')
  expect(text).toContain('observation.state')
  expect(text).toContain('pose')
  expect(text).toContain('rad')
  expect(text).toContain('30')
  expect(text).toContain('Action target')
  expect(host.textContent).toContain('action')
  expect(text).toContain('unavailable')
  const call = fetchMock.mock.calls.find(([input]) => String(input).includes('/field-dictionary'))
  expect(String(call![0])).toContain('/api/projects/project-a/field-dictionary')
  app.unmount()
})

test('switches dictionary version selector and shows historical declaration', async () => {
  const fetchMock = vi.fn().mockImplementation((input: string) => {
    const url = String(input)
    if (url.includes('/field-dictionary')) {
      if (url.includes('version=1.0.0')) {
        return Promise.resolve(
          response(
            dictionary(
              '1.0.0',
              [
                field('observation.state', {
                  unit: 'deg',
                  version_ref: 'rds-fields@1.0.0',
                  declaration_ref: 'rds-fields@1.0.0#observation.state',
                }),
              ],
              { is_current: false, historical: true, selection: { source: 'explicit' } },
            ),
          ),
        )
      }
      return Promise.resolve(response(dictionary('2.0.0', [field('observation.state')])))
    }
    if (url.includes('/field-consistency')) {
      return Promise.resolve(response({ status: 'unavailable', reason: 'no fields', mismatches: [] }))
    }
    if (url.includes('/api/adapters')) {
      return Promise.resolve(response({ status: 'recorded', count: 0, registered_formats: [], adapters: [] }))
    }
    return Promise.resolve(response({ detail: 'not found' }, 404))
  })
  vi.stubGlobal('fetch', fetchMock)
  const { host, app } = mountFieldMap('project-a')
  await waitForUpdates()
  expect(host.textContent).toContain('2.0.0')
  expect(host.textContent).toContain('rad')

  setInput(host, 'Dictionary version selector', '1.0.0')
  await nextTick()
  const load = findButton(host, 'Load dictionary version')!
  load.click()
  await waitForUpdates()
  const text = host.textContent ?? ''
  expect(text).toContain('1.0.0')
  expect(text).toContain('historical selection')
  expect(text).toContain('deg')
  const requests = fetchMock.mock.calls
    .map(([input]) => String(input))
    .filter((url) => url.includes('/field-dictionary'))
  expect(requests.some((url) => url.includes('version=1.0.0'))).toBe(true)
  app.unmount()
})

test('unbound or ambiguous dictionary shows unavailable reason and retry recovers', async () => {
  let dictionaryCalls = 0
  const fetchMock = vi.fn().mockImplementation((input: string) => {
    const url = String(input)
    if (url.includes('/field-dictionary')) {
      dictionaryCalls += 1
      if (dictionaryCalls === 1) {
        return Promise.resolve(
          response({
            status: 'unavailable',
            reason: 'multiple field dictionary bindings exist',
            dictionary_id: null,
            version: null,
            fields: [],
            field_count: 0,
            candidates: [
              { dictionary_id: 'rds-fields', version: '1.0.0' },
              { dictionary_id: 'rds-fields', version: '2.0.0' },
            ],
            selection: { source: 'unavailable' },
          }),
        )
      }
      return Promise.resolve(response(dictionary('2.0.0', [field('observation.state')])))
    }
    if (url.includes('/field-consistency')) {
      return Promise.resolve(response({ status: 'unavailable', reason: 'no fields', mismatches: [] }))
    }
    if (url.includes('/api/adapters')) {
      return Promise.resolve(response({ status: 'recorded', count: 0, registered_formats: [], adapters: [] }))
    }
    return Promise.resolve(response({ detail: 'not found' }, 404))
  })
  vi.stubGlobal('fetch', fetchMock)
  const { host, app } = mountFieldMap('project-a')
  await waitForUpdates()
  const text = host.textContent ?? ''
  expect(text).toContain('Field dictionary unavailable: multiple field dictionary bindings exist')
  expect(text).toContain('rds-fields@1.0.0')
  expect(text).toContain('rds-fields@2.0.0')
  expect(text).not.toContain('observation.state')

  const retry = findButton(host, 'Retry')
  expect(retry).toBeDefined()
  retry!.click()
  await waitForUpdates()
  expect(host.textContent).toContain('observation.state')
  expect(host.textContent).not.toContain('rds-fields@1.0.0')
  expect(dictionaryCalls).toBe(2)
  app.unmount()
})

test('dictionary load failure shows error and retry succeeds', async () => {
  let dictionaryCalls = 0
  vi.stubGlobal(
    'fetch',
    vi.fn().mockImplementation((input: string) => {
      const url = String(input)
      if (url.includes('/field-dictionary')) {
        dictionaryCalls += 1
        if (dictionaryCalls === 1) {
          return Promise.resolve(response({ detail: 'dictionary store denied' }, 403))
        }
        return Promise.resolve(response(dictionary('2.0.0', [field('observation.state')])))
      }
      if (url.includes('/field-consistency')) {
        return Promise.resolve(response({ status: 'unavailable', reason: 'no fields', mismatches: [] }))
      }
      if (url.includes('/api/adapters')) {
        return Promise.resolve(response({ status: 'recorded', count: 0, registered_formats: [], adapters: [] }))
      }
      return Promise.resolve(response({ detail: 'not found' }, 404))
    }),
  )
  const { host, app } = mountFieldMap('project-a')
  await waitForUpdates()
  expect(host.textContent).toContain('Failed to load field dictionary: dictionary store denied')
  const retry = findButton(host, 'Retry')
  retry!.click()
  await waitForUpdates()
  expect(host.textContent).toContain('observation.state')
  expect(dictionaryCalls).toBe(2)
  app.unmount()
})
