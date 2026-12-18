import { createApp, h, ref } from 'vue'
import { VueQueryPlugin } from '@tanstack/vue-query'
import { useDatasetExport } from '../src/composables/useDatasetExport'
import type { CleaningSummary, Episode, Project } from '../src/api'

const api = vi.hoisted(() => ({
  exportDataset: vi.fn(),
  listFormats: vi.fn(),
  createMontage: vi.fn(),
}))
vi.mock('../src/api', async (original) => ({
  ...(await original<typeof import('../src/api')>()),
  exportDataset: api.exportDataset,
  listFormats: api.listFormats,
  createMontage: api.createMontage,
}))

test('resolves export scopes without changing the selected episode', () => {
  api.listFormats.mockResolvedValue([])
  const selected = ref<number | null>(1)
  const all = ref([{ episode_index: 1 }, { episode_index: 2 }, { episode_index: 3 }] as Episode[])
  const filtered = ref([{ episode_index: 2 }] as Episode[])
  const checked = ref([3, 1, 99, 1])
  const summary = ref({
    results: [
      { episode_index: 1, status: 'passed' },
      { episode_index: 2, status: 'review' },
      { episode_index: 3, status: 'excluded' },
    ],
  } as CleaningSummary)
  let state!: ReturnType<typeof useDatasetExport>
  const app = createApp({
    setup() {
      state = useDatasetExport(
        ref({ id: 'project' } as Project),
        all,
        filtered,
        selected,
        checked,
        summary,
      )
      return () => h('div')
    },
  })
  app.use(VueQueryPlugin)
  app.mount(document.createElement('div'))
  const cases = {
    selected: [1],
    all: [1, 2, 3],
    filtered: [2],
    checked: [1, 3],
    status_passed: [1],
    status_review: [2],
    status_excluded: [3],
  } as const
  for (const [scope, expected] of Object.entries(cases)) {
    state.scope.value = scope as keyof typeof cases
    expect(state.indexes.value).toEqual(expected)
  }
  expect(selected.value).toBe(1)
  app.unmount()
})

test('exports checked episodes with the selected format and output folder', async () => {
  api.listFormats.mockResolvedValue([])
  api.exportDataset.mockResolvedValue({
    episode_count: 2,
    output_path: '/output',
    report_path: '/report',
  })
  let state!: ReturnType<typeof useDatasetExport>
  const app = createApp({
    setup() {
      state = useDatasetExport(
        ref({ id: 'project' } as Project),
        ref([{ episode_index: 1 }, { episode_index: 2 }] as Episode[]),
        ref([]),
        ref(1),
        ref([2, 1]),
        ref(null),
      )
      return () => h('div')
    },
  })
  app.use(VueQueryPlugin)
  app.mount(document.createElement('div'))
  state.scope.value = 'checked'
  state.format.value = 'act_hdf5'
  state.outputDir.value = '/output'
  state.exportMutation.mutate(undefined)
  await new Promise((resolve) => setTimeout(resolve, 30))
  expect(api.exportDataset).toHaveBeenCalledWith('project', [1, 2], 'act_hdf5', '/output')
  expect(state.exportMutation.data.value?.report_path).toBe('/report')
  app.unmount()
})

test('exposes export errors to the caller', async () => {
  api.listFormats.mockResolvedValue([])
  api.exportDataset.mockRejectedValue(new Error('Export denied'))
  let state!: ReturnType<typeof useDatasetExport>
  const app = createApp({
    setup() {
      state = useDatasetExport(ref({ id: 'project' } as Project), ref([]), ref([]), ref(1), ref([]), ref(null))
      return () => h('div')
    },
  })
  app.use(VueQueryPlugin)
  app.mount(document.createElement('div'))
  state.exportMutation.mutate(undefined)
  await new Promise((resolve) => setTimeout(resolve, 30))
  expect(state.exportMutation.error.value?.message).toBe('Export denied')
  app.unmount()
})
