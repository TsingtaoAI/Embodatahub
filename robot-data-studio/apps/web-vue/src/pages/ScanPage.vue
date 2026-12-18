<template>
  <section class="scan-page">
    <h2>{{ copy.scan.title }}</h2>
    <p>{{ copy.scan.description }}</p>
    <form @submit.prevent="submitScan">
      <PathPicker v-model="path" :copy="copy" :label="copy.scan.rootPath" />
      <Button
        html-type="submit"
        type="primary"
        :disabled="!path.trim()"
        :loading="scan.isPending.value"
      >
        {{ copy.scan.runScan }}
      </Button>
    </form>
    <Alert v-if="scan.error.value" type="error" :title="scan.error.value.message" />
    <template v-if="scan.data.value">
      <p>
        {{ copy.scan.datasets }}: {{ scan.data.value.dataset_count }} · {{ copy.scan.unmapped }}:
        {{ scan.data.value.unmapped_count }} · {{ copy.scan.totalSize }}:
        {{ formatBytes(scan.data.value.total_size_bytes) }} · {{ copy.scan.scannedAt }}:
        {{ scan.data.value.scanned_at }}
      </p>
      <Button :disabled="scan.data.value.datasets.length === 0" @click="download">
        {{ copy.scan.exportCsv }}
      </Button>
      <p v-if="scan.data.value.unmapped_count">{{ copy.scan.unmappedHint }}</p>
      <p v-if="scan.data.value.truncated">{{ copy.scan.truncated }}</p>
      <p v-if="scan.data.value.datasets.length === 0">{{ copy.scan.empty }}</p>
      <ScanResultsTable
        v-else
        :rows="scan.data.value.datasets"
        :copy="copy"
        @fieldmap="emit('fieldmap', $event)"
        @import="emit('import', $event)"
      />
    </template>
  </section>
</template>
<script setup lang="ts">
import { ref } from 'vue'
import { useMutation } from '@tanstack/vue-query'
import { Alert, Button } from 'antdv-next'
import { scanDatasets } from '../api'
import { downloadCsv, formatBytes, toCsv } from '../utils/scan'
import type { Translation } from '../i18n'
import PathPicker from '../components/PathPicker.vue'
import ScanResultsTable from '../components/scan/ScanResultsTable.vue'

defineProps<{ copy: Translation }>()
const emit = defineEmits<{ fieldmap: [path: string]; import: [path: string] }>()
const path = ref('')
const scan = useMutation({ mutationFn: (value: string) => scanDatasets(value) })
function submitScan() {
  if (path.value.trim()) {
    scan.mutate(path.value)
  }
}

function download() {
  const rows = scan.data.value?.datasets ?? []
  downloadCsv('robot-data-scan.csv', toCsv(rows))
}
</script>
<style scoped>
.scan-page {
  padding: 24px;
}
form {
  display: flex;
  align-items: end;
  gap: 10px;
}
form > div {
  flex: 1;
}
</style>
