import { createApp, nextTick } from 'vue'
import { VueQueryPlugin } from '@tanstack/vue-query'
import PathPicker from '../src/components/PathPicker.vue'
import { translations } from '../src/i18n'

async function waitForUpdates() {
  for (let attempt = 0; attempt < 12; attempt += 1) {
    await new Promise((resolve) => setTimeout(resolve, 10))
    await nextTick()
  }
}

test('opens the directory picker and selects a file', async () => {
  const getComputedStyle = window.getComputedStyle.bind(window)
  vi.spyOn(window, 'getComputedStyle').mockImplementation((element) => getComputedStyle(element))

  const listing = {
    path: '/data',
    parent: '/',
    truncated: false,
    entries: [{ name: 'sample.h5', path: '/data/sample.h5', kind: 'hdf5', has_fieldmap: false }],
  }
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(listing))))

  const host = document.createElement('div')
  document.body.append(host)
  const onUpdate = vi.fn()
  const app = createApp(PathPicker, {
    modelValue: '/data',
    label: 'Root path',
    copy: translations.en,
    'onUpdate:modelValue': onUpdate,
  })
  app.use(VueQueryPlugin)
  app.mount(host)

  const browseButton = [...host.querySelectorAll('button')].find((button) =>
    button.textContent?.includes(translations.en.pathPicker.browse),
  )
  browseButton?.click()
  await waitForUpdates()

  const fileButton = [...document.querySelectorAll('button')].find((button) =>
    button.textContent?.includes('sample.h5'),
  )
  expect(fileButton).toBeDefined()
  fileButton?.click()
  expect(onUpdate).toHaveBeenCalledWith('/data/sample.h5')

  app.unmount()
  host.remove()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

test('navigates into a folder and closes with Escape', async () => {
  const getComputedStyle = window.getComputedStyle.bind(window)
  vi.spyOn(window, 'getComputedStyle').mockImplementation((element) => getComputedStyle(element))

  const fetchMock = vi.fn().mockImplementation((url: string) => {
    const isChild = url.includes(encodeURIComponent('/data/child'))
    const listing = isChild
      ? { path: '/data/child', parent: '/data', entries: [], truncated: false }
      : {
          path: '/data',
          parent: '/',
          entries: [{ name: 'child', path: '/data/child', kind: 'dir', has_fieldmap: false }],
          truncated: false,
        }
    return Promise.resolve(new Response(JSON.stringify(listing)))
  })
  vi.stubGlobal('fetch', fetchMock)
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(PathPicker, {
    modelValue: '/data',
    label: 'Root path',
    copy: translations.en,
  })
  app.use(VueQueryPlugin)
  app.mount(host)

  const browseButton = [...host.querySelectorAll('button')].find((button) =>
    button.textContent?.includes(translations.en.pathPicker.browse),
  )!
  browseButton.click()
  await waitForUpdates()
  const childButton = [...document.querySelectorAll('button')].find((button) =>
    button.textContent?.includes('child'),
  )!
  childButton.click()
  await waitForUpdates()
  expect(fetchMock.mock.calls.some(([url]) => String(url).includes('%2Fdata%2Fchild'))).toBe(true)

  const dialog = document.querySelector('[role="dialog"]')!
  dialog.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
  await waitForUpdates()
  expect(browseButton.getAttribute('aria-expanded')).toBe('false')

  app.unmount()
  host.remove()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

test('shows directory errors returned by the server', async () => {
  const getComputedStyle = window.getComputedStyle.bind(window)
  vi.spyOn(window, 'getComputedStyle').mockImplementation((element) => getComputedStyle(element))
  vi.stubGlobal(
    'fetch',
    vi
      .fn()
      .mockResolvedValue(
        new Response(JSON.stringify({ detail: 'Permission denied' }), { status: 403 }),
      ),
  )
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(PathPicker, {
    modelValue: '/private',
    label: 'Root path',
    copy: translations.en,
  })
  app.use(VueQueryPlugin)
  app.mount(host)

  const browseButton = [...host.querySelectorAll('button')].find((button) =>
    button.textContent?.includes(translations.en.pathPicker.browse),
  )!
  browseButton.click()
  await waitForUpdates()
  expect(document.body.textContent).toContain('Permission denied')

  app.unmount()
  host.remove()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})
