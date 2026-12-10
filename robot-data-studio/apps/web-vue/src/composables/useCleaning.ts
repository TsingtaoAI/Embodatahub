import { ref, watch, type Ref } from 'vue'
import { useMutation } from '@tanstack/vue-query'
import {
  runPipelineStream,
  type CleaningSummary,
  type FilterStageId,
  type FilterSummary,
  type Project,
  type VlmSettings,
} from '../api'

export const defaultStages: FilterStageId[] = [
  'visual_quality',
  'sudden_change',
  'state_action_alignment',
  'extreme_value',
  'metadata_completeness',
  'multimodal_alignment',
]

const defaultWeights: Record<string, number> = {
  visual_quality: 1.5,
  sudden_change: 1.5,
  state_action_alignment: 1.5,
  extreme_value: 2,
  kinematic_consistency: 2,
  orientation_alignment: 1,
  metadata_completeness: 1,
  multimodal_alignment: 1.5,
  task_success: 2,
}

export function useCleaning(
  project: Ref<Project | null>,
  vlm: Ref<VlmSettings>,
  vlmDirty: Ref<boolean>,
) {
  const enabledStages = ref<FilterStageId[]>([...defaultStages])
  const weights = ref({ ...defaultWeights })
  const progress = ref(0)
  const summary = ref<CleaningSummary | null>(null)
  const filters = ref<FilterSummary | null>(null)

  const run = useMutation({
    mutationFn: (episodeIndexes?: number[]) => {
      if (!project.value) throw new Error('No dataset is open')
      const qualityWeights = Object.fromEntries(
        enabledStages.value.map((stage) => [stage, weights.value[stage] ?? 1]),
      )
      if (vlmDirty.value && vlm.value.enabled)
        qualityWeights.task_success = weights.value.task_success
      return runPipelineStream(
        project.value.id,
        vlmDirty.value ? vlm.value : undefined,
        episodeIndexes,
        { enabled_filter_stages: enabledStages.value, quality_weights: qualityWeights },
        (event) => {
          const ratio = event.total > 0 ? event.completed / event.total : 0
          const completed = event.phase === 'filters' ? ratio * 50 : 50 + ratio * 50
          progress.value = Math.min(100, Math.max(0, Math.round(completed)))
        },
      )
    },
    onMutate: () => {
      progress.value = 0
    },
    onSuccess: (result) => {
      summary.value = result.cleaning.summary
      filters.value = result.filters.summary
    },
    onSettled: () => {
      progress.value = 0
    },
  })

  watch(
    () => project.value,
    (currentProject) => {
      summary.value = null
      filters.value = null
      const kinematics = currentProject?.filter_config?.kinematics
      const configured = Boolean(
        kinematics?.urdf_path &&
        kinematics.end_effector_link &&
        kinematics.joint_names.length &&
        kinematics.eef_position_indices.length,
      )
      const savedStages = currentProject?.filter_config?.enabled_filter_stages ?? defaultStages
      enabledStages.value = Array.from(
        new Set(
          configured
            ? [...savedStages, 'kinematic_consistency']
            : savedStages.filter((stage) => stage !== 'kinematic_consistency'),
        ),
      ) as FilterStageId[]
      weights.value = { ...defaultWeights }
    },
    { immediate: true },
  )

  return { enabledStages, weights, progress, summary, filters, run }
}
