import { createApp, h, ref } from 'vue'
import { VueQueryPlugin } from '@tanstack/vue-query'
import { useCleaning } from '../src/composables/useCleaning'
import type { Project, VlmSettings } from '../src/api'

const pipeline = vi.hoisted(() => vi.fn())
const continueBudget = vi.hoisted(() => vi.fn())
vi.mock('../src/api', async (loadOriginal) => ({
  ...(await loadOriginal<typeof import('../src/api')>()),
  runPipelineStream: pipeline,
  continueBudget,
}))

beforeEach(() => {
  pipeline.mockReset()
  continueBudget.mockReset()
})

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
  expect(state.executionWeights.value).toEqual({
    cleanliness: 1,
    steadiness: 1,
    efficiency: 1,
  })
  state.executionWeights.value.steadiness = 2
  state.run.mutate([2])
  await waitForUpdates()
  expect(pipeline).toHaveBeenCalledWith(
    'project',
    undefined,
    [2],
    {
      enabled_filter_stages: ['visual_quality'],
      quality_weights: { visual_quality: 2 },
      execution_weights: { cleanliness: 1, steadiness: 2, efficiency: 1 },
    },
    expect.any(Function),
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

test('uses the budget paused callback and keeps stream errors as fallback state', async () => {
  const pause = { message: 'over budget', estimated_cost: 12.5, budget: 10 }
  pipeline.mockImplementation((_projectId, _vlm, _indexes, _rules, _onProgress, onBudgetPaused) => {
    onBudgetPaused(pause)
    return Promise.reject(new Error('stream failed'))
  })
  let state!: ReturnType<typeof useCleaning>
  const app = createApp({
    setup() {
      state = useCleaning(
        ref({ id: 'project' } as Project),
        ref({ enabled: false } as VlmSettings),
        ref(false),
      )
      return () => h('div')
    },
  })
  app.use(VueQueryPlugin)
  app.mount(document.createElement('div'))
  state.run.mutate(undefined)
  await waitForUpdates()
  expect(state.budgetPause.value).toMatchObject(pause)
  expect(state.run.error.value?.message).toBe('stream failed')
  app.unmount()
})

test('replays paused run variables and exposes continue-budget failures', async () => {
  const pause = { message: 'over budget', estimated_cost: 12.5, budget: 10 }
  const pausedError = Object.assign(new Error(pause.message), { budgetPaused: pause })
  pipeline
    .mockRejectedValueOnce(pausedError)
    .mockResolvedValueOnce({ cleaning: { summary: { results: [] } }, filters: { summary: { stages: [] } } })
  continueBudget.mockResolvedValue({ status: 'continuation_recorded', estimate: 12.5 })
  let state!: ReturnType<typeof useCleaning>
  const app = createApp({
    setup() {
      state = useCleaning(
        ref({ id: 'project' } as Project),
        ref({ enabled: false } as VlmSettings),
        ref(false),
      )
      return () => h('div')
    },
  })
  app.use(VueQueryPlugin)
  app.mount(document.createElement('div'))
  state.run.mutate([2])
  await waitForUpdates()
  expect(state.budgetPause.value?.estimated_cost).toBe(12.5)
  await state.continueRun()
  await waitForUpdates()
  expect(continueBudget).toHaveBeenCalledWith('project', 12.5)
  expect(pipeline).toHaveBeenCalledTimes(2)
  expect(pipeline.mock.calls[1][2]).toEqual([2])

  continueBudget.mockRejectedValueOnce(new Error('continue denied'))
  state.weights.value.visual_quality = 3
  const pauseAgain = { message: 'over budget again', estimated_cost: 14, budget: 10 }
  const pausedAgain = Object.assign(new Error(pauseAgain.message), { budgetPaused: pauseAgain })
  pipeline.mockRejectedValueOnce(pausedAgain)
  state.run.mutate([3])
  await waitForUpdates()
  await state.continueRun()
  await waitForUpdates()
  expect(state.continueError.value?.message).toBe('continue denied')
  app.unmount()
})

test('clears paused state and saved run variables when the project changes', async () => {
  const pause = { message: 'over budget', estimated_cost: 12.5, budget: 10 }
  pipeline.mockRejectedValue(Object.assign(new Error(pause.message), { budgetPaused: pause }))
  continueBudget.mockResolvedValue({ status: 'continuation_recorded', estimate: 12.5 })
  const project = ref({ id: 'project' } as Project)
  let state!: ReturnType<typeof useCleaning>
  const app = createApp({
    setup() {
      state = useCleaning(project, ref({ enabled: false } as VlmSettings), ref(false))
      return () => h('div')
    },
  })
  app.use(VueQueryPlugin)
  app.mount(document.createElement('div'))
  state.weights.value.visual_quality = 4
  state.executionWeights.value.efficiency = 3
  state.run.mutate([5])
  await waitForUpdates()
  expect(state.budgetPause.value).not.toBeNull()
  expect(state.weights.value.visual_quality).toBe(4)
  expect(state.executionWeights.value.efficiency).toBe(3)
  project.value = { id: 'other-project' } as Project
  await waitForUpdates()
  expect(state.budgetPause.value).toBeNull()
  expect(state.weights.value.visual_quality).toBe(1.5)
  expect(state.executionWeights.value).toEqual({
    cleanliness: 1,
    steadiness: 1,
    efficiency: 1,
  })
  await state.continueRun()
  expect(continueBudget).not.toHaveBeenCalled()
  expect(pipeline).toHaveBeenCalledTimes(1)
  app.unmount()
})
