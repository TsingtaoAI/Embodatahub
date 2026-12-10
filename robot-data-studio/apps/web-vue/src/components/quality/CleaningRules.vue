<script setup lang="ts">
import type { FilterStageId } from '../../api'
import type { Translation } from '../../i18n'

defineProps<{
  copy: Translation
  enabled: FilterStageId[]
  weights: Record<string, number>
  kinematicsConfigured: boolean
}>()
const emit = defineEmits<{
  'update:enabled': [value: FilterStageId[]]
  'update:weight': [stage: FilterStageId, value: number]
}>()

const stages: FilterStageId[] = [
  'visual_quality',
  'sudden_change',
  'state_action_alignment',
  'extreme_value',
  'kinematic_consistency',
  'orientation_alignment',
  'metadata_completeness',
  'multimodal_alignment',
]

function updateStage(stage: FilterStageId, event: Event, enabled: FilterStageId[]) {
  const checked = (event.target as HTMLInputElement).checked
  emit('update:enabled', checked ? [...enabled, stage] : enabled.filter((item) => item !== stage))
}

function label(stage: FilterStageId, copy: Translation) {
  const labels: Record<FilterStageId, string> = {
    visual_quality: copy.filters.visualQuality,
    sudden_change: copy.filters.suddenChange,
    state_action_alignment: copy.filters.stateActionAlignment,
    extreme_value: copy.filters.extremeValue,
    kinematic_consistency: copy.filters.kinematicConsistency,
    orientation_alignment: copy.filters.orientationAlignment,
    metadata_completeness: copy.filters.metadataCompleteness,
    multimodal_alignment: copy.filters.multimodalAlignment,
  }
  return labels[stage]
}
</script>

<template>
  <fieldset class="rules">
    <legend>{{ copy.filters.filters }}</legend>
    <div v-for="stage in stages" :key="stage" class="rule">
      <label>
        <input
          type="checkbox"
          :checked="enabled.includes(stage)"
          :disabled="
            stage === 'orientation_alignment' ||
            (stage === 'kinematic_consistency' && !kinematicsConfigured)
          "
          @change="updateStage(stage, $event, enabled)"
        />
        {{ label(stage, copy) }}
      </label>
      <input
        type="range"
        min="0.25"
        max="3"
        step="0.25"
        :value="weights[stage]"
        :aria-label="label(stage, copy)"
        @input="emit('update:weight', stage, Number(($event.target as HTMLInputElement).value))"
      />
    </div>
  </fieldset>
</template>

<style scoped>
.rules {
  display: grid;
  gap: 8px;
}
.rule {
  display: grid;
  gap: 4px;
}
</style>
