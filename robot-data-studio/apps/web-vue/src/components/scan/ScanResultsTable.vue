<template>
  <Table :columns="columns" :data-source="rows" :pagination="false" row-key="path" size="small">
    <template #bodyCell="{ column, record }">
      <template v-if="column.key === 'name'">
        <strong>{{ record.name }}</strong>
        <small>{{ record.path }}</small>
      </template>
      <template v-else-if="column.key === 'format'">
        {{ record.kind === 'dataset' ? (record.format_label ?? record.format) : copy.scan.unmapped }}
      </template>
      <template v-else-if="column.key === 'size'">{{ formatBytes(record.size_bytes) }}</template>
      <template v-else-if="column.key === 'episodes'">{{ record.total_episodes ?? '—' }}</template>
      <template v-else-if="column.key === 'frames'">{{ record.total_frames ?? '—' }}</template>
      <template v-else-if="column.key === 'duration'">
        {{ record.duration_seconds == null ? '—' : `${record.duration_seconds}s` }}
      </template>
      <template v-else-if="column.key === 'fps'">{{ record.fps ?? '—' }}</template>
      <template v-else-if="column.key === 'cameras'">{{ record.video_keys.join(', ') || '—' }}</template>
      <template v-else-if="column.key === 'actions'">
        <Button type="link" @click="() => openRow(record)">
          {{ record.kind === 'dataset' ? copy.scan.importDataset : copy.scan.configureFieldMap }}
        </Button>
      </template>
    </template>
  </Table>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Button, Table } from 'antdv-next'
import type { ScannedDataset } from '../../api'
import type { Translation } from '../../i18n'
import { formatBytes } from '../../utils/scan'

const props = defineProps<{ rows: ScannedDataset[]; copy: Translation }>()
const emit = defineEmits<{ fieldmap: [path: string]; import: [path: string] }>()

const columns = computed(() => {
  const labels = props.copy.scan
  return [
    { title: labels.name, key: 'name' },
    { title: labels.format, key: 'format' },
    { title: labels.size, key: 'size' },
    { title: labels.episodes, key: 'episodes' },
    { title: labels.frames, key: 'frames' },
    { title: labels.duration, key: 'duration' },
    { title: labels.fps, key: 'fps' },
    { title: labels.cameras, key: 'cameras' },
    { title: labels.actions, key: 'actions' },
  ]
})

function openRow(row: ScannedDataset) {
  if (row.kind === 'dataset') {
    emit('import', row.path)
  } else {
    emit('fieldmap', row.path)
  }
}
</script>

<style scoped>
small {
  display: block;
  color: #888;
}
</style>
