import { ref, type Ref } from 'vue'
import { useMutation, useQuery, useQueryClient } from '@tanstack/vue-query'
import {
  createTrainingJob,
  deleteTrainingJob,
  listTrainingConfigs,
  listTrainingGpus,
  listTrainingJobs,
  stopTrainingJob,
} from '../api'

export function useTraining(projectId: Ref<string | null>) {
  const client = useQueryClient()
  const runName = ref('')
  const configId = ref('')
  const gpuCount = ref(1)
  const maxSteps = ref(20)
  const logJobId = ref<string | null>(null)
  const gpus = useQuery({ queryKey: ['training-gpus'], queryFn: listTrainingGpus })
  const configs = useQuery({ queryKey: ['training-configs'], queryFn: listTrainingConfigs })
  const jobs = useQuery({ queryKey: ['training-jobs'], queryFn: listTrainingJobs })

  function refresh() {
    void client.invalidateQueries({ queryKey: ['training-jobs'] })
    void client.invalidateQueries({ queryKey: ['training-gpus'] })
  }

  const create = useMutation({
    mutationFn: () =>
      createTrainingJob({
        config_id: configId.value || configs.data.value?.[0]?.config_id || '',
        run_name: runName.value.trim(),
        gpu_count: gpuCount.value,
        max_steps: maxSteps.value,
        ...(projectId.value ? { project_ids: [projectId.value] } : {}),
      }),
    onSuccess: () => {
      runName.value = ''
      refresh()
    },
  })
  const stop = useMutation({ mutationFn: stopTrainingJob, onSuccess: refresh })
  const remove = useMutation({
    mutationFn: deleteTrainingJob,
    onSuccess: (_result, jobId) => {
      if (logJobId.value === jobId) logJobId.value = null
      refresh()
    },
  })
  return {
    runName,
    configId,
    gpuCount,
    maxSteps,
    logJobId,
    gpus,
    configs,
    jobs,
    create,
    stop,
    remove,
    refresh,
  }
}
