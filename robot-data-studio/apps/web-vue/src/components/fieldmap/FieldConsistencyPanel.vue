<template>
  <Card size="small" class="field-consistency-panel" title="Field consistency">
    <Space direction="vertical" size="small" style="width: 100%">
      <Spin v-if="loading" />
      <Alert
        v-else-if="error"
        type="error"
        show-icon
        :message="`Failed to load field consistency: ${error}`"
      >
        <template #action>
          <Button size="small" @click="loadConsistency">Retry</Button>
        </template>
      </Alert>
      <template v-else-if="data">
        <Alert
          v-if="data.status === 'unavailable'"
          type="warning"
          show-icon
          :message="`Field consistency unavailable: ${data.reason ?? 'no reason recorded'}`"
        >
          <template #action>
            <Button size="small" @click="loadConsistency">Retry</Button>
          </template>
        </Alert>
        <Alert
          v-else-if="data.status === 'consistent'"
          type="success"
          show-icon
          message="Field consistency is consistent across evaluated episodes"
        />
        <Alert
          v-else-if="data.status === 'inconsistent'"
          type="warning"
          show-icon
          :message="`Field consistency is inconsistent: ${mismatches.length} mismatch(es)`"
        />
        <Descriptions bordered size="small" :column="1" :items="summaryItems" />
        <Table
          v-if="mismatchRows.length > 0"
          size="small"
          :pagination="false"
          :columns="mismatchColumns"
          :data-source="mismatchRows"
          row-key="key"
        >
          <template #title>Mismatches by field</template>
        </Table>
        <Table
          v-if="episodeRows.length > 0"
          size="small"
          :pagination="false"
          :columns="episodeColumns"
          :data-source="episodeRows"
          row-key="episode_index"
        >
          <template #title>Mismatches by episode</template>
        </Table>
        <Empty
          v-if="mismatchRows.length === 0"
          description="No field inconsistency is recorded"
        />
        <p v-if="limitations.length > 0" class="consistency-limitation">
          Limitations: {{ limitations.join('; ') }}
        </p>
      </template>
      <Empty v-else description="No field consistency report is available" />
    </Space>
  </Card>
</template>

<script setup lang="ts">
import {
  Alert,
  Button,
  Card,
  Descriptions,
  Empty,
  Space,
  Spin,
  Table,
} from 'antdv-next'
import type { DescriptionsItemType } from 'antdv-next'
import { computed, onUnmounted, ref, watch } from 'vue'
import { getFieldConsistency, type FieldConsistencyResponse } from '../../api/governance'

const props = defineProps<{ projectId: string | null }>()
const loading = ref(false)
const error = ref<string | null>(null)
const data = ref<FieldConsistencyResponse | null>(null)

let sequence = 0
let controller: AbortController | null = null

function asRecord(value: unknown): Record<string, unknown> | null {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null
}

function display(value: unknown): string {
  if (value === null || value === undefined || value === '') return 'unavailable'
  if (typeof value === 'string') return value
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  try {
    return JSON.stringify(value)
  } catch {
    return String(value)
  }
}

const mismatches = computed<Array<Record<string, unknown>>>(() => {
  const raw = data.value?.mismatches
  return Array.isArray(raw)
    ? raw.filter((item): item is Record<string, unknown> => asRecord(item) !== null)
    : []
})

const mismatchRows = computed(() =>
  mismatches.value.map((item, index) => ({
    key: `${index}-${display(item.dimension)}-${display(item.code)}-${display(item.field_path)}`,
    dimension: display(item.dimension),
    code: display(item.code),
    field_path: display(item.field_path),
    expected: display(item.expected),
    observed: display(item.observed),
    episodes: Array.isArray(item.episode_indexes)
      ? item.episode_indexes.join(', ')
      : 'unavailable',
    dictionary_version: display(item.dictionary_version),
    message: display(item.message),
  })),
)

const episodeRows = computed(() => {
  const groups = new Map<number, Array<string>>()
  for (const item of mismatches.value) {
    const indexes = Array.isArray(item.episode_indexes) ? item.episode_indexes : []
    for (const raw of indexes) {
      const index = Number(raw)
      if (!Number.isInteger(index)) continue
      const entry = `${display(item.field_path)} (${display(item.dimension)}/${display(item.code)})`
      const list = groups.get(index) ?? []
      list.push(entry)
      groups.set(index, list)
    }
  }
  return [...groups.entries()]
    .sort(([left], [right]) => left - right)
    .map(([episodeIndex, items]) => ({
      episode_index: episodeIndex,
      count: items.length,
      fields: items.join('; '),
    }))
})

const limitations = computed(() =>
  Array.isArray(data.value?.limitations)
    ? (data.value?.limitations ?? []).filter((item): item is string => typeof item === 'string')
    : [],
)

const mismatchColumns = [
  { title: 'Field', dataIndex: 'field_path', key: 'field_path' },
  { title: 'Dimension', dataIndex: 'dimension', key: 'dimension' },
  { title: 'Code', dataIndex: 'code', key: 'code' },
  { title: 'Expected', dataIndex: 'expected', key: 'expected' },
  { title: 'Observed', dataIndex: 'observed', key: 'observed' },
  { title: 'Episodes', dataIndex: 'episodes', key: 'episodes' },
  { title: 'Dictionary version', dataIndex: 'dictionary_version', key: 'dictionary_version' },
  { title: 'Message', dataIndex: 'message', key: 'message' },
]

const episodeColumns = [
  { title: 'Episode', dataIndex: 'episode_index', key: 'episode_index' },
  { title: 'Mismatch count', dataIndex: 'count', key: 'count' },
  { title: 'Fields', dataIndex: 'fields', key: 'fields' },
]

const summaryItems = computed<DescriptionsItemType[]>(() => {
  const value = data.value
  if (!value) return []
  const selection = asRecord(value.selection)
  return [
    { key: 'status', label: 'Status', content: display(value.status) },
    ...(value.reason ? [{ key: 'reason', label: 'Reason', content: String(value.reason) }] : []),
    { key: 'dictionary', label: 'Dictionary', content: display(value.dictionary_id) },
    { key: 'version', label: 'Dictionary version', content: display(value.dictionary_version) },
    {
      key: 'evaluated',
      label: 'Evaluated episodes',
      content: display(value.evaluated_episodes),
    },
    { key: 'source', label: 'Observations source', content: display(value.source) },
    {
      key: 'selection',
      label: 'Selection source',
      content: selection ? display(selection.source) : 'unavailable',
    },
  ]
})

function failureMessage(caught: unknown): string {
  return caught instanceof Error && caught.message ? caught.message : String(caught)
}

function isAborted(caught: unknown): boolean {
  return (
    (caught instanceof DOMException && caught.name === 'AbortError') ||
    (caught instanceof Error && caught.name === 'AbortError')
  )
}

async function loadConsistency(): Promise<void> {
  const projectId = props.projectId
  const current = ++sequence
  controller?.abort()
  if (!projectId) {
    controller = null
    loading.value = false
    error.value = null
    data.value = null
    return
  }
  controller = new AbortController()
  loading.value = true
  error.value = null
  try {
    const response = await getFieldConsistency(projectId, { signal: controller.signal })
    if (current !== sequence) return
    data.value = response
  } catch (caught) {
    if (current !== sequence || isAborted(caught)) return
    error.value = failureMessage(caught)
  } finally {
    if (current === sequence) loading.value = false
  }
}

watch(
  () => props.projectId,
  () => {
    data.value = null
    error.value = null
    void loadConsistency()
  },
  { immediate: true },
)

onUnmounted(() => {
  sequence += 1
  controller?.abort()
})
</script>

<style scoped>
.consistency-limitation {
  color: #64748b;
  font-size: 12px;
}
</style>
