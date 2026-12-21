<template>
  <Card size="small" class="adapter-capabilities-panel" title="Dataset adapter capabilities">
    <Space direction="vertical" size="small" style="width: 100%">
      <Space wrap>
        <Input
          v-model:value="formatId"
          aria-label="Adapter format id"
          placeholder="Format id (e.g. robodojo_demo)"
        />
        <Button :loading="singleLoading" @click="loadSingleAdapter">Load adapter</Button>
        <Button :loading="loading" @click="loadCatalog">Refresh catalog</Button>
      </Space>
      <Spin v-if="loading" />
      <Alert
        v-else-if="error"
        type="error"
        show-icon
        :message="`Failed to load adapter catalog: ${error}`"
      >
        <template #action>
          <Button size="small" @click="loadCatalog">Retry</Button>
        </template>
      </Alert>
      <template v-else-if="catalog">
        <Descriptions bordered size="small" :column="1" :items="catalogSummary" />
        <Table
          v-if="adapterRows.length > 0"
          size="small"
          :pagination="false"
          :columns="adapterColumns"
          :data-source="adapterRows"
          row-key="format_id"
        />
        <Empty v-else description="No adapter capability is registered" />
      </template>
      <Empty v-else description="No adapter capability is available" />

      <Spin v-if="singleLoading" />
      <Alert
        v-else-if="singleError"
        type="error"
        show-icon
        :message="`Adapter lookup failed: ${singleError}`"
      >
        <template #action>
          <Button size="small" @click="loadSingleAdapter">Retry</Button>
        </template>
      </Alert>
      <template v-else-if="single">
        <Alert
          v-if="!single.adapter.can_import && !single.adapter.can_export"
          type="warning"
          show-icon
          :message="`Adapter ${single.adapter.format_id} is incompatible: neither import nor export is supported`"
        />
        <Alert
          v-if="single.adapter.fixture?.available === false"
          type="warning"
          show-icon
          :message="`Demonstration fixture is unavailable: ${single.adapter.fixture.reason ?? 'no reason recorded'}`"
        />
        <Descriptions bordered size="small" :column="1" :items="singleSummary" />
      </template>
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
import { computed, onMounted, ref } from 'vue'
import {
  getAdapter,
  listAdapters,
  type AdapterCapabilityEntry,
  type AdapterCatalogResponse,
  type AdapterSingleResponse,
} from '../../api/governance'

const loading = ref(false)
const error = ref<string | null>(null)
const catalog = ref<AdapterCatalogResponse | null>(null)
const formatId = ref('')
const singleLoading = ref(false)
const singleError = ref<string | null>(null)
const single = ref<AdapterSingleResponse | null>(null)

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

function capabilitiesText(entry: AdapterCapabilityEntry): string {
  const capabilities = asRecord(entry.capabilities) ?? {}
  const entries = Object.entries(capabilities)
  if (entries.length === 0) return 'unavailable'
  return entries.map(([key, value]) => `${key}: ${display(value)}`).join(', ')
}

function rulesText(entry: AdapterCapabilityEntry): string {
  const rules = Array.isArray(entry.validation_rules) ? entry.validation_rules : []
  if (rules.length === 0) return 'unavailable'
  return rules
    .map((rule) => {
      if (typeof rule === 'string') return rule
      const record = asRecord(rule) ?? {}
      return `${display(record.rule_id)} (${display(record.severity)})`
    })
    .join(', ')
}

function sidecarText(entry: AdapterCapabilityEntry): string {
  const sidecars = Array.isArray(entry.sidecar_requirements)
    ? entry.sidecar_requirements
    : []
  if (sidecars.length === 0) return 'none'
  return sidecars
    .map((sidecar) => {
      const record = asRecord(sidecar) ?? {}
      return `${display(record.name)}: ${display(record.path)} (required: ${display(record.required)})`
    })
    .join('; ')
}

function fixtureSummary(entry: AdapterCapabilityEntry | Record<string, unknown>) {
  const fixture = asRecord(
    (entry as AdapterCapabilityEntry).fixture ?? (entry as Record<string, unknown>).fixture,
  )
  if (!fixture) return null
  return {
    status: display(fixture.status),
    available: fixture.available === true,
    fixture_id: display(fixture.fixture_id),
    path: display(fixture.path),
    reason: display(fixture.reason),
    production_claim: fixture.production_claim === true,
  }
}

const adapterRows = computed(() => {
  const adapters = Array.isArray(catalog.value?.adapters) ? catalog.value?.adapters ?? [] : []
  return adapters.map((entry) => {
    const fixture = fixtureSummary(entry)
    return {
      format_id: entry.format_id,
      version: `format ${display(entry.format_version)} / contract ${display(entry.contract_version)}`,
      compatibility:
        entry.can_import || entry.can_export
          ? `import: ${entry.can_import ? 'yes' : 'no'}, export: ${entry.can_export ? 'yes' : 'no'}`
          : 'incompatible',
      capabilities: capabilitiesText(entry),
      validation_rules: rulesText(entry),
      metadata_output: display(entry.metadata_output),
      sidecar_requirements: sidecarText(entry),
      fixture_status: fixture?.status ?? 'unavailable',
      fixture_available: fixture?.available ? 'available' : 'unavailable',
      fixture_reason: fixture?.reason ?? 'unavailable',
    }
  })
})

const adapterColumns = [
  { title: 'Format', dataIndex: 'format_id', key: 'format_id' },
  { title: 'Version', dataIndex: 'version', key: 'version' },
  { title: 'Import / export', dataIndex: 'compatibility', key: 'compatibility' },
  { title: 'Capabilities', dataIndex: 'capabilities', key: 'capabilities' },
  { title: 'Validation rules', dataIndex: 'validation_rules', key: 'validation_rules' },
  { title: 'Metadata output', dataIndex: 'metadata_output', key: 'metadata_output' },
  { title: 'Sidecar requirements', dataIndex: 'sidecar_requirements', key: 'sidecar_requirements' },
  { title: 'Fixture status', dataIndex: 'fixture_status', key: 'fixture_status' },
  { title: 'Fixture availability', dataIndex: 'fixture_available', key: 'fixture_available' },
  { title: 'Fixture reason', dataIndex: 'fixture_reason', key: 'fixture_reason' },
]

const catalogSummary = computed<DescriptionsItemType[]>(() => {
  const value = catalog.value
  if (!value) return []
  return [
    { key: 'status', label: 'Catalog status', content: display(value.status) },
    { key: 'count', label: 'Adapter count', content: display(value.count) },
    {
      key: 'formats',
      label: 'Registered formats',
      content: Array.isArray(value.registered_formats)
        ? value.registered_formats.join(', ')
        : 'unavailable',
    },
  ]
})

const singleSummary = computed<DescriptionsItemType[]>(() => {
  const value = single.value
  if (!value) return []
  const entry = value.adapter
  const fixture = fixtureSummary(entry)
  return [
    { key: 'format', label: 'Format', content: display(entry.format_id) },
    {
      key: 'version',
      label: 'Versions',
      content: `format ${display(entry.format_version)} / contract ${display(entry.contract_version)}`,
    },
    {
      key: 'compatibility',
      label: 'Import / export',
      content: `import: ${entry.can_import ? 'yes' : 'no'}, export: ${entry.can_export ? 'yes' : 'no'}`,
    },
    { key: 'capabilities', label: 'Capabilities', content: capabilitiesText(entry) },
    { key: 'rules', label: 'Validation rules', content: rulesText(entry) },
    { key: 'metadata', label: 'Metadata output', content: display(entry.metadata_output) },
    { key: 'sidecar', label: 'Sidecar requirements', content: sidecarText(entry) },
    {
      key: 'fixture',
      label: 'Fixture',
      content: fixture
        ? `${fixture.status} · available: ${fixture.available ? 'yes' : 'no'}${fixture.reason !== 'unavailable' ? ` · ${fixture.reason}` : ''}${fixture.path !== 'unavailable' ? ` · ${fixture.path}` : ''}`
        : 'unavailable',
    },
  ]
})

function failureMessage(caught: unknown): string {
  if (caught && typeof caught === 'object') {
    const error = caught as {
      message?: unknown
      status?: unknown
      field?: unknown
      missing?: unknown
      registeredFormats?: unknown
    }
    const base = typeof error.message === 'string' && error.message ? error.message : 'request failed'
    const details: string[] = []
    if (typeof error.status === 'number') details.push(`HTTP ${error.status}`)
    if (typeof error.field === 'string') details.push(`field: ${error.field}`)
    if (Array.isArray(error.missing) && error.missing.length > 0) {
      details.push(`missing: ${error.missing.join(', ')}`)
    }
    if (Array.isArray(error.registeredFormats) && error.registeredFormats.length > 0) {
      details.push(`registered formats: ${error.registeredFormats.join(', ')}`)
    }
    return details.length > 0 ? `${base} (${details.join('; ')})` : base
  }
  return String(caught)
}

async function loadCatalog(): Promise<void> {
  loading.value = true
  error.value = null
  try {
    catalog.value = await listAdapters()
  } catch (caught) {
    error.value = failureMessage(caught)
  } finally {
    loading.value = false
  }
}

async function loadSingleAdapter(): Promise<void> {
  const requested = formatId.value.trim()
  if (!requested) {
    singleError.value = 'format id is required'
    single.value = null
    return
  }
  singleLoading.value = true
  singleError.value = null
  single.value = null
  try {
    single.value = await getAdapter(requested)
  } catch (caught) {
    singleError.value = failureMessage(caught)
  } finally {
    singleLoading.value = false
  }
}

onMounted(() => {
  void loadCatalog()
})
</script>
