<template>
  <Card size="small" class="governance-panels">
    <Segmented v-model:value="selectedSection" :options="sectionOptions" />
    <Card
      size="small"
      class="governance-section"
      :title="SECTION_LABELS[selectedSection]"
    >
      <Alert
        v-if="isBlocked"
        type="warning"
        show-icon
        :message="`${SECTION_LABELS[selectedSection]}: some values are unavailable or blocked; no default is shown.`"
      />
      <Table
        :columns="columns"
        :data-source="visibleRows"
        :pagination="false"
        size="small"
        row-key="key"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.key === 'status'">
            <Tag :color="statusColors[record.status] ?? 'default'">{{ record.status }}</Tag>
            <span v-if="record.reason" class="governance-reason">{{ record.reason }}</span>
          </template>
        </template>
      </Table>
      <Empty
        v-if="visibleRows.length === 0"
        :description="`${SECTION_LABELS[selectedSection]}: no data recorded`"
      />
      <div v-if="selectedSection === 'batch'" class="governance-actions">
        <Popconfirm
          :title="`${confirmText ?? 'Confirm'} resume?`"
          :ok-text="confirmText ?? 'Confirm'"
          :cancel-text="cancelText ?? 'Cancel'"
          @confirm="request('resume', 'batch')"
        >
          <Button size="small" :disabled="pendingConfirmation !== null">Resume</Button>
        </Popconfirm>
        <Popconfirm
          :title="`${confirmText ?? 'Confirm'} cancel?`"
          :ok-text="confirmText ?? 'Confirm'"
          :cancel-text="cancelText ?? 'Cancel'"
          @confirm="request('cancel', 'batch')"
        >
          <Button size="small" danger :disabled="pendingConfirmation !== null">Cancel</Button>
        </Popconfirm>
      </div>
      <div v-if="selectedSection === 'delivery'" class="governance-actions">
        <Popconfirm
          :title="`${confirmText ?? 'Confirm'} assemble package?`"
          :ok-text="confirmText ?? 'Confirm'"
          :cancel-text="cancelText ?? 'Cancel'"
          @confirm="request('package_assembly', 'delivery')"
        >
          <Button size="small" :disabled="pendingConfirmation !== null">Assemble</Button>
        </Popconfirm>
      </div>
    </Card>

    <Alert
      v-if="failedAction"
      type="error"
      show-icon
      :message="`Action failed: ${failedAction}`"
    />

    <Card v-if="pendingConfirmation" size="small" class="governance-confirmation">
      <p>
        {{ ACTION_LABELS[pendingConfirmation.action] }} · {{ pendingConfirmation.target }}:
        {{ pendingConfirmation.summary }}
      </p>
      <p v-if="pendingConfirmation.acceptedEstimate != null">
        Accepted estimate: {{ pendingConfirmation.acceptedEstimate }}
      </p>
      <Button type="primary" size="small" @click="emit('confirm')">
        {{ confirmText ?? 'Confirm' }}
      </Button>
      <Button size="small" class="governance-cancel" @click="emit('cancel-confirm')">
        {{ cancelText ?? 'Cancel' }}
      </Button>
    </Card>

    <Table
      v-if="audits.length > 0"
      :columns="auditColumns"
      :data-source="audits"
      :pagination="false"
      size="small"
      row-key="at"
      class="governance-audits"
    />
  </Card>
</template>

<script setup lang="ts">
import {
  Alert,
  Button,
  Card,
  Empty,
  Popconfirm,
  Segmented,
  Table,
  Tag,
} from 'antdv-next'
import { computed, ref } from 'vue'
import type {
  ConfirmationAction,
  ConfirmationRequest,
  GovernanceAuditEntry,
  GovernanceSection,
  GovernanceSnapshot,
  PanelRow,
} from '../../composables/useGovernancePanels'
import {
  GOVERNANCE_SECTIONS,
  buildPanelRows,
} from '../../composables/useGovernancePanels'

const props = defineProps<{
  snapshot: GovernanceSnapshot
  pendingConfirmation: ConfirmationRequest | null
  audits: GovernanceAuditEntry[]
  failedAction?: string | null
  confirmText?: string
  cancelText?: string
}>()

const emit = defineEmits<{
  'request-action': [action: ConfirmationAction, target: string]
  confirm: []
  'cancel-confirm': []
}>()

const SECTION_LABELS: Record<GovernanceSection, string> = {
  golden: 'Golden & fidelity',
  model: 'Model lifecycle',
  batch: 'Batch & GPU',
  review: 'Review & sampling',
  delivery: 'Delivery',
  multimodal: 'Multimodal evidence',
}

const ACTION_LABELS: Record<ConfirmationAction, string> = {
  resume: 'Resume',
  cancel: 'Cancel',
  publish: 'Publish',
  rollback: 'Rollback',
  authorization_change: 'Change authorization',
  package_assembly: 'Assemble package',
}

const statusColors: Record<string, string> = {
  recorded: 'green',
  not_recorded: 'default',
  unavailable: 'default',
  blocked: 'red',
  pending: 'blue',
  indeterminate: 'orange',
}

const selectedSection = ref<GovernanceSection>('golden')
const sectionOptions = GOVERNANCE_SECTIONS.map((key) => ({
  label: SECTION_LABELS[key],
  value: key,
}))

const visibleRows = computed<PanelRow[]>(() =>
  buildPanelRows(selectedSection.value, props.snapshot),
)

const isBlocked = computed(() =>
  visibleRows.value.some(
    (item) =>
      item.status === 'blocked' ||
      item.status === 'unavailable' ||
      item.status === 'indeterminate',
  ),
)

const columns = [
  { title: 'Field', dataIndex: 'label', key: 'label' },
  { title: 'Value', dataIndex: 'value', key: 'value' },
  { title: 'Status', key: 'status' },
]

const auditColumns = [
  { title: 'Action', dataIndex: 'action', key: 'action' },
  { title: 'Target', dataIndex: 'target', key: 'target' },
  { title: 'Actor', dataIndex: 'actor', key: 'actor' },
  { title: 'At', dataIndex: 'at', key: 'at' },
]

function request(action: ConfirmationAction, target: string): void {
  emit('request-action', action, target)
}
</script>
