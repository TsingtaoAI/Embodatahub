import { createApp, h, nextTick, ref } from 'vue'
import { VueQueryPlugin } from '@tanstack/vue-query'
import { useVlmSettings } from '../src/composables/useVlmSettings'
import type { Project } from '../src/api'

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
