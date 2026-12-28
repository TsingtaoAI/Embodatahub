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
      <Card size="small" title="Register and activate a field dictionary version">
        <Space direction="vertical" size="small" style="width: 100%">
          <Alert
            type="info"
            show-icon
            message="Each version is immutable. Registering a new version makes it the current project binding."
          />
          <Space wrap>
            <Input v-model:value="draftId" aria-label="New dictionary id" placeholder="Dictionary id" />
            <Input v-model:value="draftVersion" aria-label="New dictionary version" placeholder="Version, e.g. 1.0.0" />
          </Space>
          <Card v-for="(field, index) in draftFields" :key="index" size="small" :title="`Field ${index + 1}`">
            <Space direction="vertical" size="small" style="width: 100%">
              <Space wrap>
                <Input v-model:value="field.path" :aria-label="`Field ${index + 1} path`" placeholder="Path, e.g. observation.state" />
                <Input v-model:value="field.semantics" :aria-label="`Field ${index + 1} semantics`" placeholder="Semantics" />
                <Input v-model:value="field.unit" :aria-label="`Field ${index + 1} unit`" placeholder="Unit" />
                <Input v-model:value="field.axis" :aria-label="`Field ${index + 1} axis`" placeholder="Axis" />
              </Space>
              <Space wrap>
                <InputNumber v-model:value="field.sampling_rate_hz" :min="0.000001" aria-label="Sampling rate in Hz" placeholder="Sampling Hz" />
                <InputNumber v-model:value="field.range_min" aria-label="Minimum field value" placeholder="Range minimum" />
                <InputNumber v-model:value="field.range_max" aria-label="Maximum field value" placeholder="Range maximum" />
                <Switch v-model:checked="field.action_target" aria-label="Action target field" />
                <span>Action target</span>
                <Button v-if="draftFields.length > 1" danger size="small" @click="removeDraftField(index)">Remove field</Button>
              </Space>
            </Space>
          </Card>
          <Space wrap>
            <Button @click="addDraftField">Add field</Button>
            <Button type="primary" :loading="saving" :disabled="!props.projectId" @click="saveDictionary">
              Register and activate version
            </Button>
          </Space>
          <Alert v-if="saveError" type="error" show-icon :message="saveError" />
          <Alert v-if="saveNotice" type="success" show-icon :message="saveNotice" />
        </Space>
      </Card>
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
  InputNumber,
  Space,
  Spin,
  Switch,
  Table,
} from 'antdv-next'
import type { DescriptionsItemType } from 'antdv-next'
import { computed, onUnmounted, ref, watch } from 'vue'
import {
  getFieldDictionary,
  registerFieldDictionary,
  type FieldDictionaryDocument,
  type FieldDictionaryResponse,
} from '../../api/governance'

const props = defineProps<{ projectId: string | null }>()
const dictionaryId = ref('')
const version = ref('')
const loading = ref(false)
const error = ref<string | null>(null)
const data = ref<FieldDictionaryResponse | null>(null)
const draftId = ref('rds-fields')
const draftVersion = ref('1.0.0')
const draftFields = ref([newDraftField()])
const saving = ref(false)
const saveError = ref<string | null>(null)
const saveNotice = ref<string | null>(null)

function newDraftField() {
  return {
    path: '',
    semantics: '',
    unit: '',
    axis: '',
    sampling_rate_hz: 30,
    range_min: -1,
    range_max: 1,
    action_target: false,
  }
}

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

function addDraftField(): void {
  draftFields.value.push(newDraftField())
}

function removeDraftField(index: number): void {
  draftFields.value.splice(index, 1)
}

async function saveDictionary(): Promise<void> {
  const projectId = props.projectId
  if (!projectId || saving.value) return
  saveError.value = null
  saveNotice.value = null
  const document: FieldDictionaryDocument = {
    schema_version: '1.0',
    dictionary_id: draftId.value.trim(),
    version: draftVersion.value.trim(),
    fields: draftFields.value.map((field) => ({
      path: field.path.trim(),
      semantics: field.semantics.trim(),
      unit: field.unit.trim(),
      axis: field.axis.trim(),
      sampling_rate_hz: Number(field.sampling_rate_hz),
      range: { min: Number(field.range_min), max: Number(field.range_max) },
      action_target: field.action_target,
    })),
  }
  saving.value = true
  try {
    const registered = await registerFieldDictionary(projectId, document)
    dictionaryId.value = registered.dictionary_id
    version.value = registered.version
    saveNotice.value = `Activated ${registered.dictionary_id}@${registered.version} (${registered.field_count} fields)`
    await loadDictionary()
  } catch (caught) {
    saveError.value = failureMessage(caught)
  } finally {
    saving.value = false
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
