<script setup lang="ts">
import { Button, Input } from 'antdv-next'
import type { FormatInfo } from '../../api'
import type { ExportScope } from '../../composables/useDatasetExport'
import type { Translation } from '../../i18n'

defineProps<{
  copy: Translation
  formats: FormatInfo[]
  format: string
  outputDir: string
  scope: ExportScope
  count: number
  checkedCount: number
  cleaningReady: boolean
  pending: boolean
  montagePending: boolean
  montageDisabled: boolean
  montageUrl: string | null
}>()
const emit = defineEmits<{
  'update:format': [value: string]
  'update:outputDir': [value: string]
  'update:scope': [value: ExportScope]
  export: []
  montage: []
}>()
</script>

<template>
  <section class="export-panel">
    <label>
      <span>{{ copy.exportPanel.format }}</span>
      <select
        :value="format"
        @change="emit('update:format', ($event.target as HTMLSelectElement).value)"
      >
        <option v-for="item in formats" :key="item.id" :value="item.id">{{ item.label }}</option>
      </select>
    </label>
    <label>
      <span>{{ copy.exportPanel.outputFolder }}</span>
      <Input
        :value="outputDir"
        :placeholder="copy.exportPanel.outputPlaceholder"
        @update:value="emit('update:outputDir', $event)"
      />
    </label>
    <label>
      <span>{{ copy.exportPanel.scope }}</span>
      <select
        :value="scope"
        @change="emit('update:scope', ($event.target as HTMLSelectElement).value as ExportScope)"
      >
        <option value="selected">{{ copy.exportPanel.selectedEpisode }}</option>
        <option value="all">{{ copy.exportPanel.allEpisodes }}</option>
        <option value="filtered">{{ copy.exportPanel.filteredEpisodes }}</option>
        <option value="checked">{{ copy.exportPanel.checkedEpisodes }}</option>
        <option value="status_passed" :disabled="!cleaningReady">
          {{ copy.exportPanel.passedEpisodes }}
        </option>
        <option value="status_review" :disabled="!cleaningReady">
          {{ copy.exportPanel.reviewEpisodes }}
        </option>
        <option value="status_excluded" :disabled="!cleaningReady">
          {{ copy.exportPanel.excludedEpisodes }}
        </option>
      </select>
    </label>
    <div aria-live="polite">
      <span>{{ copy.exportPanel.exportingCount }}: {{ count }}</span>
      <small>{{ copy.exportPanel.scopeCount(count, checkedCount) }}</small>
    </div>
    <Button type="primary" :disabled="!count" :loading="pending" @click="emit('export')">
      {{ copy.exportPanel.exportCount(count) }}
    </Button>
    <div>
      <Button :disabled="montageDisabled" :loading="montagePending" @click="emit('montage')">
        {{ copy.exportPanel.montage }}
      </Button>
      <small>{{ copy.exportPanel.montageHint }}</small>
    </div>
    <div v-if="montageUrl" class="montage">
      <span>{{ copy.exportPanel.montageReady }}</span>
      <video
        :src="montageUrl"
        :aria-label="copy.exportPanel.montageReady"
        controls
        preload="metadata"
      />
      <a :href="montageUrl" download>{{ copy.exportPanel.montageDownload }}</a>
    </div>
  </section>
</template>

<style scoped>
.export-panel {
  display: flex;
  flex-wrap: wrap;
  align-items: end;
  gap: 12px;
  padding: 16px;
}
label {
  display: grid;
  gap: 6px;
}
small {
  display: block;
}
.montage {
  width: 100%;
  display: grid;
  gap: 8px;
}
video {
  width: min(100%, 640px);
}
</style>
