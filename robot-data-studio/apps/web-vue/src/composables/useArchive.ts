import { computed, ref, watch, type Ref } from 'vue'
import { useMutation, useQuery, useQueryClient } from '@tanstack/vue-query'
import {
  archiveEpisodes,
  getArchiveState,
  listProjectMissions,
  setArchiveMission,
  type ArchiveItem,
  type CleaningSummary,
  type Project,
} from '../api'

export function useArchive(
  project: Ref<Project | null>,
  projectUuid: Ref<string | null>,
  summary: Ref<CleaningSummary | null>,
) {
  const client = useQueryClient()
  const missionUuid = ref<string | null>(null)
  const lastRun = ref<ArchiveItem[] | null>(null)
  const archive = useQuery({
    queryKey: computed(() => ['archive', project.value?.id]),
    queryFn: () => getArchiveState(project.value!.id),
    enabled: computed(() => Boolean(project.value)),
    refetchInterval: (query) => {
      const accounted = new Set((query.state.data?.items ?? []).map((item) => item.episode_index))
      return (summary.value?.results ?? []).some(
        (item) => item.status === 'passed' && !accounted.has(item.episode_index),
      )
        ? 4000
        : false
    },
  })
  const missions = useQuery({
    queryKey: computed(() => ['missions', project.value?.id, projectUuid.value]),
    queryFn: () => listProjectMissions(project.value!.id, projectUuid.value),
    enabled: computed(() => Boolean(project.value)),
    staleTime: 300_000,
  })
  const missionUpdate = useMutation({
    mutationFn: (mission: string) => setArchiveMission(project.value!.id, mission),
    onSuccess: () => client.invalidateQueries({ queryKey: ['archive', project.value?.id] }),
  })
  const submit = useMutation({
    mutationFn: ({ indexes, force }: { indexes: number[]; force?: boolean }) => {
      if (!project.value || !missionUuid.value) throw new Error('Choose a mission')
      return archiveEpisodes(project.value.id, indexes, missionUuid.value, {
        projectUuid: projectUuid.value,
        force,
      })
    },
    onMutate: () => {
      lastRun.value = null
    },
    onSuccess: (result) => {
      lastRun.value = result.results
      void client.invalidateQueries({ queryKey: ['archive', project.value?.id] })
    },
  })
  watch(
    () => archive.data.value,
    (value) => {
      if (value) missionUuid.value = value.mission_uuid
    },
  )
  watch(
    () => project.value?.id,
    () => {
      missionUuid.value = null
      lastRun.value = null
    },
  )

  function chooseMission(value: string) {
    missionUuid.value = value || null
    if (value) missionUpdate.mutate(value)
  }
  return { missionUuid, lastRun, archive, missions, missionUpdate, submit, chooseMission }
}
