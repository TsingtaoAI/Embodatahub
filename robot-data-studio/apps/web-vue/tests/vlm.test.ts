import { createApp, h, nextTick, ref } from 'vue'
import { VueQueryPlugin } from '@tanstack/vue-query'
import { useVlmSettings } from '../src/composables/useVlmSettings'
import { usePromptTemplates } from '../src/composables/usePromptTemplates'
import VlmPage from '../src/pages/VlmPage.vue'
import { translations } from '../src/i18n'
import type { Project } from '../src/api'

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

test('loads and saves VLM settings without displaying a returned key', async () => {
  const saved = {
    enabled: true, provider: 'OpenAI', model: 'original', api_base_url: null,
    api_key: 'sensitive', api_key_configured: true, prompt: 'prompt', sample_frames: 4,
  }
  const fetchMock = vi.fn().mockImplementation((_url: string, options?: RequestInit) => {
    if (options?.method === 'PATCH') {
      return Promise.resolve(new Response(JSON.stringify({ ...saved, model: 'updated' })))
    }
    return Promise.resolve(new Response(JSON.stringify(saved)))
  })
  vi.stubGlobal('fetch', fetchMock)
  let state!: ReturnType<typeof useVlmSettings>
  const app = createApp({
    setup() {
      state = useVlmSettings(ref({ id: 'project' } as Project), ref(true))
      return () => h('div')
    },
  })
  app.use(VueQueryPlugin)
  app.mount(document.createElement('div'))
  await waitForUpdates()
  expect(state.settings.value.model).toBe('original')
  expect(state.settings.value.api_key).toBeNull()
  state.update({ model: 'updated' })
  state.saveChanges()
  await waitForUpdates()
  const patch = fetchMock.mock.calls.find(([, options]) => options?.method === 'PATCH')!
  expect(JSON.parse(patch[1].body).model).toBe('updated')
  expect(state.settings.value.api_key).toBeNull()
  expect(state.dirty.value).toBe(false)
  app.unmount()
  vi.unstubAllGlobals()
})

test('keeps local settings dirty and exposes a save failure', async () => {
  const fetchMock = vi.fn().mockImplementation((_url: string, options?: RequestInit) => {
    if (options?.method === 'PATCH') {
      return Promise.resolve(new Response(JSON.stringify({ detail: 'Save denied' }), { status: 403 }))
    }
    return Promise.resolve(new Response(JSON.stringify({
      enabled: true, provider: 'OpenAI', model: 'original', api_base_url: null,
      api_key_configured: false, prompt: 'prompt', sample_frames: 4,
    })))
  })
  vi.stubGlobal('fetch', fetchMock)
  let state!: ReturnType<typeof useVlmSettings>
  const app = createApp({
    setup() {
      state = useVlmSettings(ref({ id: 'project' } as Project), ref(true))
      return () => h('div')
    },
  })
  app.use(VueQueryPlugin)
  app.mount(document.createElement('div'))
  await waitForUpdates()
  state.update({ model: 'local-edit' })
  state.saveChanges()
  await waitForUpdates()
  expect(state.save.error.value?.message).toBe('Save denied')
  expect(state.settings.value.model).toBe('local-edit')
  expect(state.dirty.value).toBe(true)
  app.unmount()
  vi.unstubAllGlobals()
})

test('registers and activates an immutable label timeline prompt version', async () => {
  const content = 'Describe the episode with the registered prompt.'
  let revision: Record<string, unknown> | null = null
  const fetchMock = vi.fn().mockImplementation((url: string, options?: RequestInit) => {
    if (options?.method === 'POST' && url.endsWith('/prompt-templates')) {
      revision = {
        template_id: 'label-timeline-vlm',
        version: '1.0.0',
        content,
        content_hash: 'a'.repeat(64),
        status: 'registered',
        created_by: 'alice',
        created_at: '2026-01-01T00:00:00Z',
      }
      return Promise.resolve(new Response(JSON.stringify(revision)))
    }
    if (options?.method === 'POST' && url.endsWith('/activate')) {
      revision = { ...revision, status: 'active' }
      return Promise.resolve(new Response(JSON.stringify(revision)))
    }
    return Promise.resolve(new Response(JSON.stringify({
      templates: revision
        ? [{
            template_id: 'label-timeline-vlm',
            versions: { '1.0.0': revision },
          }]
        : [],
      audits: [],
    })))
  })
  vi.stubGlobal('fetch', fetchMock)
  let state!: ReturnType<typeof usePromptTemplates>
  const app = createApp({
    setup() {
      state = usePromptTemplates(ref({ id: 'project' } as Project), ref(true))
      return () => h('div')
    },
  })
  app.use(VueQueryPlugin)
  app.mount(document.createElement('div'))
  await waitForUpdates()
  expect(state.versions.value).toEqual([])

  state.register('1.0.0', content)
  await waitForUpdates()
  expect(state.versions.value[0].status).toBe('registered')
  const registration = fetchMock.mock.calls.find(
    ([url, options]) => String(url).endsWith('/prompt-templates') && options?.method === 'POST',
  )
  expect(JSON.parse(registration?.[1]?.body as string)).toEqual({
    template_id: 'label-timeline-vlm',
    version: '1.0.0',
    content,
  })

  state.setActive('1.0.0', true)
  await waitForUpdates()
  expect(state.versions.value[0].status).toBe('active')
  expect(fetchMock.mock.calls.some(([url]) => String(url).endsWith('/versions/1.0.0/activate'))).toBe(true)
  app.unmount()
  vi.unstubAllGlobals()
})

test('shows the active prompt version and offers lifecycle controls', async () => {
  const setPromptActive = vi.fn()
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(VlmPage, {
    copy: translations.en,
    settings: {
      enabled: true,
      provider: 'OpenAI',
      model: 'model-v1',
      api_base_url: null,
      prompt: 'evaluation prompt',
      sample_frames: 4,
    },
    projectId: 'project',
    loading: false,
    saving: false,
    dirty: false,
    error: null,
    promptVersions: [{
      template_id: 'label-timeline-vlm',
      version: '1.0.0',
      content: 'timeline prompt',
      content_hash: 'b'.repeat(64),
      status: 'active',
      created_by: 'alice',
      created_at: '2026-01-01T00:00:00Z',
    }],
    promptLoading: false,
    promptBusy: false,
    promptError: null,
    onSetPromptActive: setPromptActive,
  })
  app.mount(host)
  await nextTick()
  expect(host.textContent).toContain('Label timeline prompt versions')
  expect(host.textContent).toContain('1.0.0')
  expect(host.textContent).toContain('active')
  const deactivate = Array.from(host.querySelectorAll('button')).find(
    (button) => button.textContent?.includes('Deactivate'),
  )
  expect(deactivate).toBeTruthy()
  deactivate?.click()
  await nextTick()
  expect(setPromptActive).toHaveBeenCalledWith('1.0.0', false)
  app.unmount()
  host.remove()
})
