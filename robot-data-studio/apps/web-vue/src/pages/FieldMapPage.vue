<template>
  <section class="fieldmap-page">
    <h2>{{ copy.fieldMap.title }}</h2>
    <p>{{ copy.fieldMap.description }}</p>
    <form class="path-form" @submit.prevent="path.trim() && inspection.mutate(path)">
      <PathPicker v-model="path" :copy="copy" :label="copy.fieldMap.pathLabel" />
      <Button
        html-type="submit"
        type="primary"
        :loading="inspection.isPending.value"
        :disabled="!path.trim()"
      >
        {{ copy.fieldMap.inspect }}
      </Button>
    </form>
    <Alert v-if="inspection.error.value" type="error" :title="inspection.error.value.message" />
    <template v-if="inspection.data.value && mapping">
      <section class="panel">
        <h3>{{ copy.fieldMap.structure }}</h3>
        <p>{{ copy.fieldMap.fileCount(inspection.data.value.structure.file_count) }}</p>
        <p>{{ inspection.data.value.structure.inspected_file }}</p>
        <ul :aria-label="copy.fieldMap.structure">
          <li v-for="node in inspection.data.value.structure.nodes" :key="node.path">
            {{ node.path }} <span v-if="node.shape">[{{ node.shape.join(' × ') }}]</span>
            {{ node.dtype }}
          </li>
        </ul>
        <p v-if="inspection.data.value.structure.truncated">{{ copy.fieldMap.truncatedNodes }}</p>
      </section>
      <section class="panel">
        <fieldset>
          <legend>{{ copy.fieldMap.layout }}</legend>
          <label
            ><input v-model="layout" type="radio" value="glob" />
            {{ copy.fieldMap.oneFilePerEpisode }}</label
          >
          <label
            ><input v-model="layout" type="radio" value="group" />
            {{ copy.fieldMap.oneFileManyEpisodes }}</label
          >
        </fieldset>
        <label v-if="layout === 'glob'" class="field">
          {{ copy.fieldMap.episodeGlob }}
          <Input v-model:value="mapping.episode_glob" :aria-label="copy.fieldMap.episodeGlob" />
          <small>{{ copy.fieldMap.episodeGlobHint }}</small>
        </label>
        <label v-else class="field">
          {{ copy.fieldMap.episodeGroup }}
          <Input
            :value="mapping.episode_group ?? ''"
            :aria-label="copy.fieldMap.episodeGroup"
            @update:value="mapping.episode_group = $event"
          />
          <small>{{ copy.fieldMap.episodeGroupHint }}</small>
        </label>
        <p>{{ copy.fieldMap.suggestions }}</p>
        <div class="fields">
          <DatasetField
            :label="copy.fieldMap.actionDataset"
            :model-value="mapping.action_dataset"
            :options="datasets"
            @update:model-value="mapping.action_dataset = $event"
          />
          <DatasetField
            :label="`${copy.fieldMap.stateDataset} (${copy.fieldMap.optional})`"
            :model-value="mapping.state_dataset"
            :options="datasets"
            @update:model-value="mapping.state_dataset = $event || null"
          />
          <DatasetField
            :label="`${copy.fieldMap.timestampDataset} (${copy.fieldMap.optional})`"
            :model-value="mapping.timestamp_dataset"
            :options="datasets"
            @update:model-value="mapping.timestamp_dataset = $event || null"
          />
          <DatasetField
            :label="`${copy.fieldMap.imageDataset} (${copy.fieldMap.optional})`"
            :model-value="mapping.image_dataset"
            :options="datasets"
            @update:model-value="mapping.image_dataset = $event || null"
          />
          <label class="field"
            >{{ copy.fieldMap.fps }}
            <input v-model.number="mapping.fps" type="number" min="0.1" step="0.1"
          /></label>
          <label class="field"
            >{{ copy.fieldMap.robotType }} <Input v-model:value="mapping.robot_type"
          /></label>
        </div>
        <p v-if="!mapping.action_dataset.trim()">{{ copy.fieldMap.actionRequired }}</p>
        <Button
          type="primary"
          :disabled="!canSave"
          :loading="save.isPending.value"
          @click="saveMapping"
          >{{ copy.fieldMap.save }}</Button
        >
        <Alert v-if="save.error.value" type="error" :title="save.error.value.message" />
        <template v-if="save.data.value">
          <span>{{ copy.fieldMap.saved(save.data.value.episode_count) }}</span>
          <Button type="link" @click="emit('import', path)">{{
            copy.fieldMap.importDataset
          }}</Button>
        </template>
        <p>{{ copy.fieldMap.fieldmapPath }}: {{ inspection.data.value.structure.fieldmap_path }}</p>
      </section>
    </template>
    <FieldDictionaryPanel :project-id="projectId" />
    <FieldConsistencyPanel :project-id="projectId" />
    <AdapterCapabilitiesPanel />
  </section>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useMutation } from '@tanstack/vue-query'
import { Alert, Button, Input } from 'antdv-next'
import { inspectDataset, readFieldMap, saveFieldMap, type HDF5FieldMapping } from '../api'
import PathPicker from '../components/PathPicker.vue'
import DatasetField from '../components/fieldmap/DatasetField.vue'
import FieldDictionaryPanel from '../components/fieldmap/FieldDictionaryPanel.vue'
import FieldConsistencyPanel from '../components/fieldmap/FieldConsistencyPanel.vue'
import AdapterCapabilitiesPanel from '../components/fieldmap/AdapterCapabilitiesPanel.vue'
import type { Translation } from '../i18n'

const props = withDefaults(
  defineProps<{ copy: Translation; initialPath: string; projectId?: string | null }>(),
  { projectId: null },
)
const emit = defineEmits<{ import: [path: string] }>()
const path = ref(props.initialPath)
const mapping = ref<HDF5FieldMapping | null>(null)
const layout = ref<'glob' | 'group'>('glob')
const inspection = useMutation({
  mutationFn: async (target: string) => {
    const structure = await inspectDataset(target)
    const existing = await readFieldMap(target).catch(() => null)
    return { structure, existing }
  },
  onSuccess: ({ structure, existing }) => {
    mapping.value = { ...(existing ?? structure.suggested_fieldmap) }
    layout.value = mapping.value.episode_group ? 'group' : 'glob'
    save.reset()
  },
})
const save = useMutation({
  mutationFn: (value: HDF5FieldMapping) => saveFieldMap(path.value, value),
})
const datasets = computed(() =>
  (inspection.data.value?.structure.nodes ?? [])
    .filter((node) => node.kind === 'dataset')
    .map((node) => node.path),
)
const canSave = computed(() => {
  const value = mapping.value
  if (!value || !path.value.trim() || !value.action_dataset.trim()) return false
  return layout.value === 'glob'
    ? Boolean(value.episode_glob.trim())
    : Boolean(value.episode_group?.trim())
})
function saveMapping() {
  if (!mapping.value || !canSave.value) return
  save.mutate({
    ...mapping.value,
    episode_group: layout.value === 'group' ? mapping.value.episode_group : null,
  })
}
</script>

<style scoped>
.fieldmap-page {
  padding: 24px;
}
.path-form {
  display: flex;
  align-items: end;
  gap: 10px;
}
.path-form > div {
  flex: 1;
}
.panel {
  margin-top: 20px;
  padding: 16px;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
}
.fields {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}
.field {
  display: grid;
  gap: 6px;
  margin-top: 12px;
}
fieldset {
  display: flex;
  gap: 16px;
}
</style>
