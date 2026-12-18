<template>
  <fieldset>
    <legend>{{ copy.filters.filters }}</legend>
    <div v-for="filter in filters" :key="filter.code" class="filter-row">
      <input
        type="checkbox"
        :aria-label="copy.filters[filter.label]"
        :checked="selected.includes(filter.code)"
        :disabled="!configured(filter.code)"
        @change="toggle(filter.code, $event)"
      />
      <button v-if="filter.stage" type="button" class="filter-link" @click="emit('open', filter.stage!)">
        {{ copy.filters[filter.label] }}
      </button>
      <span v-else>{{ copy.filters[filter.label] }}</span>
      <small v-if="!configured(filter.code)">{{ copy.filters.notConfigured }}</small>
    </div>
  </fieldset>
</template>

<script setup lang="ts">
import type { FilterStageId } from '../../api'
import type { Translation } from '../../i18n'

interface FindingFilter {
  code: string
  label: keyof Translation['filters']
  stage?: FilterStageId
}

const props = defineProps<{
  copy: Translation
  selected: string[]
  kinematicsConfigured: boolean
  vlmEnabled: boolean
}>()
const emit = defineEmits<{ 'update:selected': [value: string[]]; open: [stage: FilterStageId] }>()

const filters: FindingFilter[] = [
  { code: 'visual_quality', label: 'visualQuality', stage: 'visual_quality' },
  { code: 'sudden_change', label: 'suddenChange', stage: 'sudden_change' },
  { code: 'state_action_alignment', label: 'stateActionAlignment', stage: 'state_action_alignment' },
  { code: 'extreme_value', label: 'extremeValue', stage: 'extreme_value' },
  { code: 'metadata_completeness', label: 'metadataCompleteness', stage: 'metadata_completeness' },
  { code: 'kinematic_consistency', label: 'kinematicConsistency', stage: 'kinematic_consistency' },
  { code: 'vlm_failed', label: 'taskVlmValidity' },
  { code: 'orientation_alignment', label: 'orientationAlignment', stage: 'orientation_alignment' },
  { code: 'multimodal_alignment', label: 'multimodalAlignment', stage: 'multimodal_alignment' },
]

function configured(code: string) {
  if (code === 'kinematic_consistency') return props.kinematicsConfigured
  if (code === 'orientation_alignment') return false
  if (code === 'vlm_failed') return props.vlmEnabled
  return true
}

function toggle(code: string, event: Event) {
  const checked = (event.target as HTMLInputElement).checked
  emit('update:selected', checked ? [...props.selected, code] : props.selected.filter((item) => item !== code))
}
</script>

<style scoped>
fieldset { display: grid; gap: 6px; }
.filter-row { display: flex; align-items: center; gap: 4px; }
.filter-link { border: 0; background: transparent; color: #1677ff; cursor: pointer; text-align: left; }
small { color: #888; }
</style>
