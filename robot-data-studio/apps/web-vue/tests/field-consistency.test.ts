import { createApp, nextTick, reactive } from 'vue'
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

function findButton(
  host: HTMLElement,
  label: string,
  selector = '.field-consistency-panel',
): HTMLButtonElement | undefined {
  const scope = host.querySelector(selector) ?? host
  return [...scope.querySelectorAll('button')].find(
    (button) => button.textContent?.trim() === label,
  ) as HTMLButtonElement | undefined
}

afterEach(() => {
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

test('field map page shows mismatch items by field and episode with dictionary version', async () => {
  const consistency = {
    status: 'inconsistent',
    dictionary_id: 'rds-fields',
    dictionary_version: '1.0.0',
    evaluated_episodes: 2,
    mismatches: [
      {
        dimension: 'unit',
        code: 'unit_mismatch',
        field_path: 'observation.state',
        expected: 'rad',
        observed: { '0': 'rad', '1': 'deg' },
        episode_indexes: [1],
        dictionary_version: '1.0.0',
        version_ref: 'rds-fields@1.0.0',
        message: 'unit differs from declaration',
      },
      {
        dimension: 'camera_order',
        code: 'camera_order_mismatch',
        field_path: 'camera.front',
        expected: ['front', 'back'],
        observed: ['back', 'front'],
        episode_indexes: [1, 2],
        dictionary_version: '1.0.0',
        version_ref: 'rds-fields@1.0.0',
        message: 'camera order differs from declaration',
      },
    ],
    limitations: ['only recorded observations are evaluated'],
    source: 'recorded',
    selection: { source: 'binding' },
  }
  const fetchMock = vi.fn().mockImplementation((input: string) => {
    const url = String(input)
    if (url.includes('/field-consistency')) return Promise.resolve(response(consistency))
    if (url.includes('/field-dictionary')) {
      return Promise.resolve(response({ status: 'not_recorded', fields: [], field_count: 0 }))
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
  expect(text).toContain('Field consistency is inconsistent: 2 mismatch(es)')
  expect(text).toContain('observation.state')
  expect(text).toContain('unit_mismatch')
  expect(text).toContain('rad')
  expect(text).toContain('camera_order_mismatch')
  expect(text).toContain('camera.front')
  expect(text).toContain('rds-fields')
  expect(text).toContain('1.0.0')
  expect(text).toContain('Mismatches by field')
  expect(text).toContain('Mismatches by episode')
  expect(text).toContain('only recorded observations are evaluated')
  const consistencyCall = fetchMock.mock.calls.find(([input]) =>
    String(input).includes('/api/projects/project-a/field-consistency'),
  )!
  expect(consistencyCall).toBeDefined()
  app.unmount()
})

test('unavailable consistency reason has retry and empty state after recovery', async () => {
  let calls = 0
  vi.stubGlobal(
    'fetch',
    vi.fn().mockImplementation((input: string) => {
      const url = String(input)
      if (url.includes('/field-consistency')) {
        calls += 1
        if (calls === 1) {
          return Promise.resolve(
            response({
              status: 'unavailable',
              reason: 'multiple field dictionary bindings exist',
              fields: [],
              mismatches: [],
            }),
          )
        }
        return Promise.resolve(
          response({
            status: 'consistent',
            dictionary_id: 'rds-fields',
            dictionary_version: '1.0.0',
            evaluated_episodes: 2,
            mismatches: [],
            limitations: [],
            source: 'recorded',
            selection: { source: 'binding' },
          }),
        )
      }
      if (url.includes('/field-dictionary')) {
        return Promise.resolve(response({ status: 'not_recorded', fields: [], field_count: 0 }))
      }
      if (url.includes('/api/adapters')) {
        return Promise.resolve(response({ status: 'recorded', count: 0, registered_formats: [], adapters: [] }))
      }
      return Promise.resolve(response({ detail: 'not found' }, 404))
    }),
  )
  const { host, app } = mountFieldMap('project-a')
  await waitForUpdates()
  expect(host.textContent).toContain(
    'Field consistency unavailable: multiple field dictionary bindings exist',
  )
  const retry = findButton(host, 'Retry')
  expect(retry).toBeDefined()
  retry!.click()
  await waitForUpdates()
  expect(host.textContent).toContain('Field consistency is consistent')
  expect(host.textContent).toContain('No field inconsistency is recorded')
  expect(calls).toBe(2)
  app.unmount()
})

test('field consistency failure shows error and retry recovers', async () => {
  let calls = 0
  vi.stubGlobal(
    'fetch',
    vi.fn().mockImplementation((input: string) => {
      const url = String(input)
      if (url.includes('/field-consistency')) {
        calls += 1
        if (calls === 1) {
          return Promise.resolve(
            response({ detail: { message: 'consistency store corrupted', error: 'unavailable' } }, 500),
          )
        }
        return Promise.resolve(
          response({
            status: 'consistent',
            dictionary_version: '1.0.0',
            evaluated_episodes: 1,
            mismatches: [],
            limitations: [],
          }),
        )
      }
      if (url.includes('/field-dictionary')) {
        return Promise.resolve(response({ status: 'not_recorded', fields: [], field_count: 0 }))
      }
      if (url.includes('/api/adapters')) {
        return Promise.resolve(response({ status: 'recorded', count: 0, registered_formats: [], adapters: [] }))
      }
      return Promise.resolve(response({ detail: 'not found' }, 404))
    }),
  )
  const { host, app } = mountFieldMap('project-a')
  await waitForUpdates()
  expect(host.textContent).toContain('Failed to load field consistency: consistency store corrupted')
  const retry = findButton(host, 'Retry')
  retry!.click()
  await waitForUpdates()
  expect(host.textContent).toContain('Field consistency is consistent')
  expect(calls).toBe(2)
  app.unmount()
})

test('clears consistency report when project changes and shows no data without project', async () => {
  const state = reactive({ projectId: 'project-a' as string | null })
  const fetchMock = vi.fn().mockImplementation((input: string) => {
    const url = String(input)
    if (url.includes('/api/projects/project-a/field-consistency')) {
      return Promise.resolve(
        response({
          status: 'inconsistent',
          dictionary_version: '1.0.0',
          evaluated_episodes: 1,
          mismatches: [
            {
              dimension: 'unit',
              code: 'unit_mismatch',
              field_path: 'observation.state',
              episode_indexes: [0],
              message: 'unit differs',
            },
          ],
        }),
      )
    }
    if (url.includes('/field-dictionary')) {
      return Promise.resolve(response({ status: 'not_recorded', fields: [], field_count: 0 }))
    }
    if (url.includes('/api/adapters')) {
      return Promise.resolve(response({ status: 'recorded', count: 0, registered_formats: [], adapters: [] }))
    }
    return Promise.resolve(response({ detail: 'not found' }, 404))
  })
  vi.stubGlobal('fetch', fetchMock)
  const Host = {
    components: { FieldMapPage },
    setup: () => ({ state, copy: translations.en }),
    template: '<FieldMapPage :copy="copy" initial-path="" :project-id="state.projectId" />',
  }
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(Host)
  app.use(VueQueryPlugin)
  app.mount(host)
  await waitForUpdates()
  expect(host.textContent).toContain('observation.state')

  state.projectId = null
  await nextTick()
  expect(host.textContent).not.toContain('observation.state')
  expect(host.textContent).toContain('No field consistency report is available')
  app.unmount()
})
