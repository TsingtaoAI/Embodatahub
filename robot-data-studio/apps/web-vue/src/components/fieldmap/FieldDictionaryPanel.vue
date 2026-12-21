<template>
  <Card size="small" class="field-dictionary-panel" title="Field dictionary">
    <Space direction="vertical" size="small" style="width: 100%">
      <Space wrap>
        <Input
          v-model:value="dictionaryId"
          aria-label="Dictionary id selector"
          placeholder="Dictionary id (current binding when empty)"
        />
        <Input
          v-model:value="version"
          aria-label="Dictionary version selector"
          placeholder="Version (current binding when empty)"
        />
        <Button :loading="loading" @click="loadDictionary">Load dictionary version</Button>
      </Space>
      <Spin v-if="loading" />
      <Alert
        v-else-if="error"
        type="error"
        show-icon
        :message="`Failed to load field dictionary: ${error}`"
      >
        <template #action>
          <Button size="small" @click="loadDictionary">Retry</Button>
        </template>
      </Alert>
      <template v-else-if="data">
        <Alert
          v-if="data.status !== 'recorded'"
          type="warning"
          show-icon
          :message="`Field dictionary ${data.status}: ${data.reason ?? 'no reason recorded'}`"
        >
          <template #action>
            <Button size="small" @click="loadDictionary">Retry</Button>
          </template>
        </Alert>
        <Descriptions bordered size="small" :column="1" :items="summaryItems" />
        <p v-if="candidates.length > 0">
          Candidates: {{ candidates.map((item) => candidateText(item)).join('; ') }}
        </p>
        <Table
          v-if="fieldRows.length > 0"
          size="small"
          :pagination="false"
          :columns="fieldColumns"
          :data-source="fieldRows"
          row-key="path"
        />
        <Empty
          v-else
          description="No field declaration is available for the selected dictionary version"
        />
      </template>
      <Empty v-else description="No field dictionary is available" />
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
  Input,
  Space,
  Spin,
  Table,
} from 'antdv-next'
import type { DescriptionsItemType } from 'antdv-next'
import { computed, onUnmounted, ref, watch } from 'vue'
import { getFieldDictionary, type FieldDictionaryResponse } from '../../api/governance'

const props = defineProps<{ projectId: string | null }>()
const dictionaryId = ref('')
const version = ref('')
const loading = ref(false)
const error = ref<string | null>(null)
const data = ref<FieldDictionaryResponse | null>(null)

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

function candidateText(item: unknown): string {
  const record = asRecord(item) ?? {}
  return `${display(record.dictionary_id)}@${display(record.version)}`
}

const candidates = computed(() =>
  Array.isArray(data.value?.candidates) ? (data.value?.candidates ?? []) : [],
)

const fieldColumns = [
  { title: 'Path', dataIndex: 'path', key: 'path' },
  { title: 'Semantics', dataIndex: 'semantics', key: 'semantics' },
  { title: 'Unit', dataIndex: 'unit', key: 'unit' },
  { title: 'Axis', dataIndex: 'axis', key: 'axis' },
  { title: 'Sampling (Hz)', dataIndex: 'sampling_rate', key: 'sampling_rate' },
  { title: 'Range', dataIndex: 'range', key: 'range' },
  { title: 'Action target', dataIndex: 'action_target', key: 'action_target' },
  { title: 'Version ref', dataIndex: 'version_ref', key: 'version_ref' },
  { title: 'Declaration ref', dataIndex: 'declaration_ref', key: 'declaration_ref' },
]

const fieldRows = computed(() => {
  const fields = Array.isArray(data.value?.fields) ? data.value?.fields ?? [] : []
  return fields
    .map((raw) => asRecord(raw) ?? {})
    .map((field) => ({
      path: display(field.path),
      semantics: display(field.semantics),
      unit: display(field.unit),
      axis: display(field.axis),
      sampling_rate: display(field.sampling_rate_hz ?? field.sampling_rate),
      range: display(field.range),
      action_target:
        field.action_target === true
          ? 'yes'
          : field.action_target === false
            ? 'no'
            : 'unavailable',
      version_ref: display(field.version_ref),
      declaration_ref: display(field.declaration_ref),
    }))
})

const summaryItems = computed<DescriptionsItemType[]>(() => {
  const value = data.value
  if (!value) return []
  const selection = asRecord(value.selection)
  return [
    { key: 'status', label: 'Status', content: display(value.status) },
    { key: 'dictionary', label: 'Dictionary', content: display(value.dictionary_id) },
    { key: 'version', label: 'Version', content: display(value.version ?? value.dictionary_version) },
    {
      key: 'binding',
      label: 'Binding position',
      content: value.historical
        ? 'historical selection'
        : value.is_current === true
          ? 'current binding'
          : 'unavailable',
    },
    { key: 'count', label: 'Declared fields', content: display(value.field_count) },
    {
      key: 'paths',
      label: 'Declared paths',
      content: Array.isArray(value.declared_paths)
        ? value.declared_paths.join(', ')
        : 'unavailable',
    },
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

async function loadDictionary(): Promise<void> {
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
    const response = await getFieldDictionary(projectId, {
      dictionaryId: dictionaryId.value.trim() || undefined,
      version: version.value.trim() || undefined,
      signal: controller.signal,
    })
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
    dictionaryId.value = ''
    version.value = ''
    data.value = null
    error.value = null
    void loadDictionary()
  },
  { immediate: true },
)

onUnmounted(() => {
  sequence += 1
  controller?.abort()
})
</script>
