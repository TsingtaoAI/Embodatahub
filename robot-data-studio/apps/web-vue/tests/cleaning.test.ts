import { createApp, h, ref } from 'vue'
import { VueQueryPlugin } from '@tanstack/vue-query'
import { useCleaning } from '../src/composables/useCleaning'
import type { Project, VlmSettings } from '../src/api'

const pipeline = vi.hoisted(() => vi.fn())
vi.mock('../src/api', async (loadOriginal) => ({
  ...(await loadOriginal<typeof import('../src/api')>()),
  runPipelineStream: pipeline,
}))

async function waitForUpdates() {
  for (let index = 0; index < 15; index += 1) {
    await new Promise((resolve) => setTimeout(resolve, 10))
  }
}

test('sends selected rules and scoped episode while preserving saved VLM settings', async () => {
  const summary = { results: [{ episode_index: 2, status: 'passed' }] }
  pipeline.mockResolvedValue({ cleaning: { summary }, filters: { summary: { stages: [] } } })
  const project = ref({ id: 'project' } as Project)
  const vlm = ref({ enabled: true } as VlmSettings)
  const dirty = ref(false)
  let state!: ReturnType<typeof useCleaning>
  const app = createApp({
    setup() {
      state = useCleaning(project, vlm, dirty)
      return () => h('div')
    },
  })
  app.use(VueQueryPlugin)
  app.mount(document.createElement('div'))
  state.enabledStages.value = ['visual_quality']
  state.weights.value.visual_quality = 2
  state.run.mutate([2])
  await waitForUpdates()
  expect(pipeline).toHaveBeenCalledWith(
    'project',
    undefined,
    [2],
    { enabled_filter_stages: ['visual_quality'], quality_weights: { visual_quality: 2 } },
    expect.any(Function),
  )
  expect(state.summary.value).toEqual(summary)
  app.unmount()
})

test('clears progress and exposes an error when the stream fails', async () => {
  pipeline.mockImplementation((_project, _vlm, _indexes, _rules, onProgress) => {
    onProgress({ phase: 'cleaning', completed: 1, total: 2 })
    return Promise.reject(new Error('stream failed'))
  })
  let state!: ReturnType<typeof useCleaning>
  const app = createApp({
    setup() {
      state = useCleaning(ref({ id: 'project' } as Project), ref({ enabled: false } as VlmSettings), ref(false))
      return () => h('div')
    },
  })
  app.use(VueQueryPlugin)
  app.mount(document.createElement('div'))
  state.run.mutate(undefined)
  await waitForUpdates()
  expect(state.progress.value).toBe(0)
  expect(state.run.error.value?.message).toBe('stream failed')
  expect(state.summary.value).toBeNull()
  app.unmount()
})
