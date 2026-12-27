<template>
  <Card size="small" title="Annotation operators and MotionCore">
    <Space direction="vertical" size="middle" style="width: 100%">
      <Card size="small" title="Operator registry">
        <Space direction="vertical" size="small" style="width: 100%">
          <Alert v-if="operators.error.value" type="error" :title="operators.error.value.message" />
          <Table
            :columns="operatorColumns"
            :data-source="operatorRows"
            :loading="operators.isPending.value"
            :pagination="false"
            row-key="key"
            size="small"
          >
            <template #bodyCell="{ column, record }">
              <template v-if="column.key === 'active'">
                <Tag :color="record.active ? 'green' : 'default'">{{ record.active ? 'active' : 'inactive' }}</Tag>
              </template>
              <template v-else-if="column.key === 'action'">
                <Button size="small" @click="operatorAction = record">
                  {{ record.active ? 'Deactivate' : 'Activate' }}
                </Button>
              </template>
              <template v-else-if="column.key === 'manifest_complete'">
                {{ record.manifest_complete ? 'complete' : 'incomplete' }}
              </template>
            </template>
          </Table>
          <Empty v-if="operators.data.value && operatorRows.length === 0" description="No registered operators" />
          <TextArea v-model:value="manifestJson" :rows="5" aria-label="Operator manifest JSON" />
          <Button :loading="registering" @click="registerOperator">Register operator manifest</Button>
          <Alert v-if="operatorError" type="error" :title="operatorError" />
          <Alert v-if="operatorNotice" type="success" :title="operatorNotice" />
        </Space>
      </Card>

      <Card size="small" title="MotionCore signals">
        <Space direction="vertical" size="small" style="width: 100%">
          <Descriptions bordered size="small" :column="1" :items="motioncoreItems" />
          <Alert
            v-if="motioncore.error.value || episodeMotioncore.error.value"
            type="error"
            :title="motioncore.error.value?.message ?? episodeMotioncore.error.value?.message"
          />
          <Table
            v-if="registeredSignals.length"
            :columns="signalColumns"
            :data-source="registeredSignals"
            :pagination="false"
            row-key="name"
            size="small"
          />
          <p>
            Episode import: {{ importedMode }} · {{ importedCount }} signals
            <Tag v-if="importedMode === 'mock'" color="gold">mock · non-production</Tag>
          </p>
          <Table
            v-if="importedLineageRows.length"
            :columns="lineageColumns"
            :data-source="importedLineageRows"
            :pagination="false"
            row-key="key"
            size="small"
          />
          <Alert v-if="motionError" type="error" :title="motionError" />
          <TextArea v-model:value="importJson" :rows="6" aria-label="MotionCore signal import JSON" />
          <Button :disabled="!props.episodeIndex && props.episodeIndex !== 0" @click="importOpen = true">
            Import mc.* signals
          </Button>
          <Alert v-if="importError" type="error" :title="importError" />
          <Alert v-if="importNotice" type="success" :title="importNotice" />
        </Space>
      </Card>
    </Space>
    <Modal
      :open="operatorAction !== null"
      :title="`${operatorAction?.active ? 'Deactivate' : 'Activate'} operator version`"
      :confirm-loading="operatorBusy"
      @ok="confirmOperatorAction"
      @cancel="operatorAction = null"
    >
      <p>{{ operatorAction?.operator_id }}@{{ operatorAction?.version }}</p>
    </Modal>
    <Modal :open="importOpen" title="Confirm MotionCore signal import" :confirm-loading="importing" @ok="confirmImport" @cancel="importOpen = false">
      <p>Import the provided signal values and lineage for episode {{ episodeIndex }}. Invalid or unregistered fields will be rejected by the API.</p>
    </Modal>
  </Card>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { Alert, Button, Card, Descriptions, Empty, Modal, Space, Table, Tag, TextArea } from 'antdv-next'
import {
  getArchiveEvidence,
  getEpisodeMotionCoreSignals,
  getMotionCoreRuntime,
  importMotionCoreSignals,
  listAnnotationOperators,
  listMotionCoreSignals,
  registerAnnotationOperator,
  setAnnotationOperatorActive,
} from '../../api'

const props = defineProps<{ projectId: string; episodeIndex: number }>()
const queryClient = useQueryClient()
const operators = useQuery({
  queryKey: computed(() => ['annotation-operators', props.projectId]),
  queryFn: ({ signal }) => listAnnotationOperators(props.projectId, signal),
})
const motioncore = useQuery({
  queryKey: computed(() => ['motioncore-signals', props.projectId]),
  queryFn: ({ signal }) => listMotionCoreSignals(props.projectId, signal),
})
const motioncoreRuntime = useQuery({
  queryKey: computed(() => ['motioncore-runtime', props.projectId]),
  queryFn: ({ signal }) => getMotionCoreRuntime(props.projectId, signal),
})
const archiveEvidence = useQuery({
  queryKey: computed(() => ['archive-evidence', props.projectId, props.episodeIndex]),
  queryFn: ({ signal }) => getArchiveEvidence(props.projectId, props.episodeIndex, signal),
})
const episodeMotioncore = useQuery({
  queryKey: computed(() => ['motioncore-episode', props.projectId, props.episodeIndex]),
  queryFn: ({ signal }) => getEpisodeMotionCoreSignals(props.projectId, props.episodeIndex, signal),
})
const manifestJson = ref('')
const importJson = ref('')
const operatorError = ref<string | null>(null)
const operatorNotice = ref<string | null>(null)
const motionError = ref<string | null>(null)
const importError = ref<string | null>(null)
const importNotice = ref<string | null>(null)
const operatorAction = ref<Record<string, any> | null>(null)
const operatorBusy = ref(false)
const registering = ref(false)
const importOpen = ref(false)
const importing = ref(false)

const operatorRows = computed(() => {
  const groups = operators.data.value?.operators ?? []
  return groups.flatMap((group) =>
    Object.entries((group.versions ?? {}) as Record<string, Record<string, any>>).map(([version, item]) => ({
      key: `${group.operator_id}@${version}`,
      operator_id: group.operator_id,
      version,
      active: Boolean(item.active),
      manifest_complete: Boolean(item.manifest_complete),
      capabilities: JSON.stringify(item.capabilities ?? item.manifest?.capabilities ?? {}),
      manifest: JSON.stringify(item.manifest ?? {}),
    })),
  )
})
const registeredSignals = computed(() => motioncore.data.value?.signals ?? [])
const importedSignals = computed(() => episodeMotioncore.data.value?.signals ?? {})
const importedMode = computed(() => String(episodeMotioncore.data.value?.mode ?? 'not recorded'))
const importedCount = computed(() => Object.keys(importedSignals.value).length)
const importedLineageRows = computed(() => {
  const lineage = episodeMotioncore.data.value?.lineage ?? {}
  return [
    ['Remote task', lineage.remote_task_id],
    ['Artifact', lineage.artifact_id],
    ['Provenance reference', lineage.provenance_ref],
    ['Provenance SHA-256', lineage.provenance_hash],
  ]
    .filter(([, value]) => typeof value === 'string' && value.length > 0)
    .map(([label, value]) => ({ key: label, label, value }))
})
const runtimeSummary = computed(() => {
  if (motioncoreRuntime.isPending.value) return 'checking'
  if (motioncoreRuntime.error.value) return `unavailable: ${motioncoreRuntime.error.value.message}`
  const data = motioncoreRuntime.data.value
  if (!data) return 'unavailable: no runtime response'
  const reason = data.reason ? ` (${data.reason})` : ''
  return `${data.mode ?? 'unavailable'} · ${data.status ?? 'unavailable'}${reason}`
})
const endpointSummary = computed(() => {
  if (motioncoreRuntime.isPending.value) return 'checking'
  if (motioncoreRuntime.error.value) return 'unavailable'
  const data = motioncoreRuntime.data.value
  if (!data) return 'unavailable: no runtime response'
  return [
    data.endpoint_configured ? 'endpoint configured' : 'endpoint not configured',
    data.credential_configured ? 'credential configured' : 'credential not configured',
    data.protocol_confirmed ? 'protocol confirmed' : 'protocol unconfirmed',
  ].join(' · ')
})
const taskSummary = computed(() => {
  if (motioncoreRuntime.isPending.value) return 'checking'
  if (motioncoreRuntime.error.value) {
    return `unavailable: ${motioncoreRuntime.error.value.message}`
  }
  const tasks = motioncoreRuntime.data.value?.tasks ?? []
  if (!tasks.length) return 'no recorded tasks'
  return tasks
    .map((task) => {
      const transport = task.transport_error
      const failure = transport ?? task.error
      const failureLabel =
        failure && typeof failure === 'object'
          ? ` failure=${String(failure.kind ?? failure.message ?? 'recorded')}`
          : ''
      const cancellation = task.cancellation
      const cancellationLabel =
        cancellation && typeof cancellation === 'object'
          ? ` cancelled_by=${String(cancellation.actor ?? 'recorded')}:${String(cancellation.reason ?? '')}`
          : ''
      return `${task.client_task_id} ${task.state ?? 'unavailable'}${failureLabel}${cancellationLabel}`
    })
    .join('; ')
})
const archiveSummary = computed(() => {
  if (archiveEvidence.isPending.value) return 'checking'
  if (archiveEvidence.error.value) {
    return `unavailable: ${archiveEvidence.error.value.message}`
  }
  const data = archiveEvidence.data.value
  if (!data) return 'unavailable'
  const motioncoreMember = (data.members ?? []).find((member) => member.role === 'motioncore')
  return motioncoreMember
    ? `${data.bundle_status ?? 'unavailable'} · motioncore member ${motioncoreMember.valid ? 'verified' : 'invalid'}`
    : `${data.bundle_status ?? 'unavailable'} · no motioncore member`
})
const motioncoreItems = computed(() => [
  { key: 'mode', label: 'Resolved mode', content: runtimeSummary.value },
  { key: 'endpoint', label: 'Endpoint availability', content: endpointSummary.value },
  { key: 'recorded-mode', label: 'Recorded signal mode', content: importedMode.value },
  { key: 'task', label: 'Task status / failure / cancellation', content: taskSummary.value },
  { key: 'archive', label: 'Production archive state', content: archiveSummary.value },
])
const operatorColumns = [
  { title: 'Operator', dataIndex: 'operator_id', key: 'operator_id' },
  { title: 'Version', dataIndex: 'version', key: 'version' },
  { title: 'Active', dataIndex: 'active', key: 'active' },
  { title: 'Manifest', dataIndex: 'manifest_complete', key: 'manifest_complete' },
  { title: 'Capabilities', dataIndex: 'capabilities', key: 'capabilities' },
  { title: 'Action', key: 'action' },
]
const signalColumns = [
  { title: 'Signal', dataIndex: 'name', key: 'name' },
  { title: 'Type', dataIndex: 'value_type', key: 'value_type' },
  { title: 'Derivation', dataIndex: 'derivation', key: 'derivation' },
]
const lineageColumns = [
  { title: 'Import evidence', dataIndex: 'label', key: 'label' },
  { title: 'Value', dataIndex: 'value', key: 'value' },
]

async function registerOperator() {
  operatorError.value = null
  operatorNotice.value = null
  registering.value = true
  try {
    await registerAnnotationOperator(props.projectId, JSON.parse(manifestJson.value))
    manifestJson.value = ''
    operatorNotice.value = 'Operator manifest registered.'
    await queryClient.invalidateQueries({ queryKey: ['annotation-operators', props.projectId] })
  } catch (error) {
    operatorError.value = error instanceof Error ? error.message : String(error)
  } finally {
    registering.value = false
  }
}

async function confirmOperatorAction() {
  const target = operatorAction.value
  if (!target) return
  operatorBusy.value = true
  operatorError.value = null
  try {
    await setAnnotationOperatorActive(props.projectId, target.operator_id, target.version, !target.active)
    operatorNotice.value = `${target.operator_id}@${target.version} updated.`
    operatorAction.value = null
    await queryClient.invalidateQueries({ queryKey: ['annotation-operators', props.projectId] })
  } catch (error) {
    operatorError.value = error instanceof Error ? error.message : String(error)
  } finally {
    operatorBusy.value = false
  }
}

async function confirmImport() {
  importing.value = true
  importError.value = null
  importNotice.value = null
  try {
    const payload = JSON.parse(importJson.value) as Record<string, unknown>
    await importMotionCoreSignals(props.projectId, { ...payload, episode_index: props.episodeIndex })
    importJson.value = ''
    importOpen.value = false
    importNotice.value = 'MotionCore signals imported.'
    await queryClient.invalidateQueries({ queryKey: ['motioncore-episode', props.projectId, props.episodeIndex] })
  } catch (error) {
    importError.value = error instanceof Error ? error.message : String(error)
  } finally {
    importing.value = false
  }
}
</script>
