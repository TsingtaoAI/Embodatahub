import { createApp, h, ref } from 'vue'
import { VueQueryPlugin } from '@tanstack/vue-query'
import { useArchive } from '../src/composables/useArchive'
import type { Project } from '../src/api'

const api = vi.hoisted(() => ({
  archiveEpisodes: vi.fn(),
  getArchiveState: vi.fn(),
  listProjectMissions: vi.fn(),
  setArchiveMission: vi.fn(),
}))
vi.mock('../src/api', async (original) => ({
  ...(await original<typeof import('../src/api')>()),
  ...api,
}))

async function waitForUpdates() {
  for (let index = 0; index < 15; index += 1)
    await new Promise((resolve) => setTimeout(resolve, 10))
}

test('restores mission and archives selected episodes with project context', async () => {
  api.getArchiveState.mockResolvedValue({
    mission_uuid: 'mission',
    items: [],
    summary: { passed: 0, archived: 0, failed: 0 },
  })
  api.listProjectMissions.mockResolvedValue({ missions: [{ uuid: 'mission', name: 'Mission' }] })
  api.archiveEpisodes.mockResolvedValue({
    results: [{ episode_index: 2, status: 'failed', error: 'failed' }],
  })
  let archive!: ReturnType<typeof useArchive>
  const app = createApp({
    setup() {
      archive = useArchive(ref({ id: 'project' } as Project), ref('parent'), ref(null))
      return () => h('div')
    },
  })
  app.use(VueQueryPlugin)
  app.mount(document.createElement('div'))
  await waitForUpdates()
  expect(archive.missionUuid.value).toBe('mission')
  archive.submit.mutate({ indexes: [2], force: true })
  await waitForUpdates()
  expect(api.archiveEpisodes).toHaveBeenCalledWith('project', [2], 'mission', {
    projectUuid: 'parent',
    force: true,
  })
  expect(archive.lastRun.value?.[0].error).toBe('failed')
  app.unmount()
})
