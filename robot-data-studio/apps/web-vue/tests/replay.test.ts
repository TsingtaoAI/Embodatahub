import { createApp, h, nextTick, ref } from 'vue'
import { VueQueryPlugin } from '@tanstack/vue-query'
import { useEpisodeReplay } from '../src/composables/useEpisodeReplay'
import type { Project } from '../src/api'

const api = vi.hoisted(() => ({ warm: vi.fn(), create: vi.fn() }))
vi.mock('../src/api', async (original) => ({
  ...(await original<typeof import('../src/api')>()),
  warmRecording: api.warm,
  createRecording: api.create,
}))

test('warms selections and ignores a late recording from the previous episode', async () => {
  api.warm.mockResolvedValue({ status: 'warmed' })
  let resolveRecording!: (value: { recording_url: string }) => void
  api.create.mockReturnValue(
    new Promise((resolve) => {
      resolveRecording = resolve
    }),
  )
  const project = ref({ id: 'project' } as Project)
  const selected = ref<number | null>(null)
  let replay!: ReturnType<typeof useEpisodeReplay>
  const app = createApp({
    setup() {
      replay = useEpisodeReplay(project, selected)
      return () => h('div')
    },
  })
  app.use(VueQueryPlugin)
  app.mount(document.createElement('div'))
  selected.value = 1
  await nextTick()
  expect(api.warm).toHaveBeenCalledWith('project', 1)
  replay.start()
  await nextTick()
  selected.value = 2
  await nextTick()
  resolveRecording({ recording_url: '/first.rrd' })
  await new Promise((resolve) => setTimeout(resolve, 10))
  expect(replay.recordingUrl.value).toBeNull()
  expect(api.warm).toHaveBeenCalledWith('project', 2)
  app.unmount()
})
