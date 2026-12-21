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
import FieldMapPage from '../src/pages/FieldMapPage.vue'
import { translations } from '../src/i18n'

async function waitForUpdates() {
  for (let index = 0; index < 15; index += 1) {
    await new Promise((resolve) => setTimeout(resolve, 10))
    await nextTick()
  }
}

test('loads the existing mapping and clears the group when saving glob layout', async () => {
  const suggested = {
    version: 1,
    episode_glob: '*.h5',
    episode_group: null,
    action_dataset: '/suggested',
    state_dataset: null,
    timestamp_dataset: null,
    image_dataset: null,
    fps: 30,
    robot_type: 'robot',
  }
  const existing = { ...suggested, action_dataset: '/action', episode_group: '/demo_*' }
  const structure = {
    path: '/data',
    inspected_file: '/data/a.h5',
    file_count: 1,
    truncated: false,
    nodes: [{ path: '/action', kind: 'dataset', shape: [2], dtype: 'float', attrs: {} }],
    suggestions: {},
    suggested_fieldmap: suggested,
    fieldmap_path: '/data/map.json',
    existing_fieldmap: existing,
  }
  const fetchMock = vi.fn().mockImplementation((url: string, options?: RequestInit) => {
    if (url.includes('/inspect')) return Promise.resolve(new Response(JSON.stringify(structure)))
    if (options?.method === 'PUT')
      return Promise.resolve(
        new Response(JSON.stringify({ fieldmap_path: '/data/map.json', episode_count: 2 })),
      )
    return Promise.resolve(new Response(JSON.stringify(existing)))
  })
  vi.stubGlobal('fetch', fetchMock)
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(FieldMapPage, { copy: translations.en, initialPath: '/data' })
  app.use(VueQueryPlugin)
  app.mount(host)

  host
    .querySelector('form')!
    .dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
  await waitForUpdates()
  const actionSelect = host.querySelector(
    `select[aria-label="${translations.en.fieldMap.actionDataset}"]`,
  ) as HTMLSelectElement
  expect(actionSelect.value).toBe('/action')
  const glob = host.querySelector('input[type="radio"][value="glob"]') as HTMLInputElement
  glob.click()
  await nextTick()
  const saveButton = [...host.querySelectorAll('button')].find(
    (button) => button.textContent?.trim() === translations.en.fieldMap.save,
  )!
  saveButton.click()
  await waitForUpdates()
  const saveCall = fetchMock.mock.calls.find(([, options]) => options?.method === 'PUT')!
  expect(JSON.parse(saveCall[1].body).mapping.episode_group).toBeNull()

  app.unmount()
  host.remove()
  vi.unstubAllGlobals()
})

test('shows an inspection error returned by the server', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
    new Response(JSON.stringify({ detail: 'Inspection denied' }), { status: 403 }),
  ))
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(FieldMapPage, { copy: translations.en, initialPath: '/private' })
  app.use(VueQueryPlugin)
  app.mount(host)
  host.querySelector('form')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
  await waitForUpdates()
  expect(host.textContent).toContain('Inspection denied')
  app.unmount()
  host.remove()
  vi.unstubAllGlobals()
})

test('edits a suggested group mapping and shows a save failure', async () => {
  const suggested = {
    version: 1, episode_glob: '*.h5', episode_group: null, action_dataset: '/action',
    state_dataset: null, timestamp_dataset: null, image_dataset: null, fps: 30, robot_type: 'robot',
  }
  const structure = {
    path: '/data', inspected_file: '/data/a.h5', file_count: 1, truncated: false,
    nodes: [{ path: '/action', kind: 'dataset', shape: [2], dtype: 'float', attrs: {} }],
    suggestions: {}, suggested_fieldmap: suggested, fieldmap_path: '/data/map.json', existing_fieldmap: null,
  }
  const fetchMock = vi.fn().mockImplementation((url: string, options?: RequestInit) => {
    if (url.includes('/inspect')) return Promise.resolve(new Response(JSON.stringify(structure)))
    if (options?.method === 'PUT') return Promise.resolve(new Response(JSON.stringify({ detail: 'Save denied' }), { status: 403 }))
    return Promise.resolve(new Response(JSON.stringify({ detail: 'Not found' }), { status: 404 }))
  })
  vi.stubGlobal('fetch', fetchMock)
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(FieldMapPage, { copy: translations.en, initialPath: '/data' })
  app.use(VueQueryPlugin)
  app.mount(host)
  host.querySelector('form')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
  await waitForUpdates()
  const group = host.querySelector<HTMLInputElement>('input[type="radio"][value="group"]')!
  group.click()
  await nextTick()
  const groupInput = host.querySelector<HTMLInputElement>(`input[aria-label="${translations.en.fieldMap.episodeGroup}"]`)!
  groupInput.value = '/demo_*'
  groupInput.dispatchEvent(new Event('input', { bubbles: true }))
  await nextTick()
  const save = [...host.querySelectorAll('button')].find((button) => button.textContent?.trim() === translations.en.fieldMap.save)!
  save.click()
  await waitForUpdates()
  const request = fetchMock.mock.calls.find(([, options]) => options?.method === 'PUT')!
  expect(JSON.parse(request[1].body).mapping.episode_group).toBe('/demo_*')
  expect(host.textContent).toContain('Save denied')
  app.unmount()
  host.remove()
  vi.unstubAllGlobals()
})
