<template>
  <Card size="small" class="governance-panels">
    <Space direction="vertical" size="middle" style="width: 100%">
      <Segmented
        v-model:value="activeSection"
        :options="sectionOptions"
        aria-label="Governance section"
      />
      <Card
        size="small"
        class="governance-section"
        :title="sectionLabel"
      >
        <Space direction="vertical" size="small" style="width: 100%">
          <Spin v-if="currentStatus === 'loading'" />
          <Alert
            v-if="currentStatus === 'error'"
            type="error"
            show-icon
            :message="`Failed to load ${sectionLabel}: ${currentError}`"
          >
            <template #action>
              <Button size="small" @click="retrySection">Retry</Button>
            </template>
          </Alert>
          <Alert
            v-if="currentStatus === 'ready' && isBlocked"
            type="warning"
            show-icon
            :message="`${sectionLabel}: some values are unavailable or blocked; no default is shown.`"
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
                <Tag :color="statusColors[String(record.status)] ?? 'default'">
                  {{ record.status }}
                </Tag>
                <span v-if="record.reason" class="governance-reason">
                  {{ record.reason }}
                </span>
              </template>
            </template>
          </Table>
          <Empty
            v-if="currentStatus === 'ready' && !hasRecordedData"
            :description="`${sectionLabel}: no data recorded`"
          />
          <Alert
            v-if="currentStatus === 'ready' && currentError"
            type="error"
            show-icon
            :message="`Refresh failed: ${currentError}`"
          />
          <template v-if="activeSection === 'golden'">
            <p v-if="goldenMetrics.length === 0" class="governance-hint">
              No golden metric is recorded; formal metrics stay unavailable.
            </p>
          </template>
          <template v-if="activeSection === 'model'">
            <Card size="small" title="Gate configuration" class="gate-config-panel">
              <Space direction="vertical" size="small" style="width: 100%">
                <Alert
                  v-if="gateConfigUnavailable"
                  type="warning"
                  show-icon
                  :message="`Gate configuration is unavailable: ${gateConfigReason}`"
                />
                <Descriptions
                  v-if="gateConfigCurrent"
                  bordered
                  size="small"
                  :column="1"
                  :items="gateConfigItems"
                />
                <Empty
                  v-else
                  description="No gate configuration version is recorded"
                />
                <Table
                  v-if="gateConfigHistory.length > 0"
                  size="small"
                  :pagination="false"
                  :columns="gateConfigColumns"
                  :data-source="gateConfigHistory"
                  row-key="version"
                />
              </Space>
              <Card size="small" title="Same-batch model comparison">
                <Space direction="vertical" size="small" style="width: 100%">
                  <Input
                    v-model:value="comparisonRunIdsText"
                    aria-label="Comparison run ids"
                    placeholder="run-id-1, run-id-2"
                  />
                  <Button size="small" :loading="comparisonLoading" @click="loadComparison">
                    Load comparison
                  </Button>
                  <Button size="small" :disabled="busy" @click="runMultiModelAction">
                    Run models on shared batch
                  </Button>
                  <Alert v-if="comparisonError" type="error" :title="comparisonError" />
                  <Descriptions
                    v-if="comparisonResult"
                    size="small"
                    bordered
                    :column="1"
                    :items="comparisonSummaryItems"
                  />
                  <Table
                    v-if="comparisonRows.length"
                    size="small"
                    :pagination="false"
                    :columns="comparisonColumns"
                    :data-source="comparisonRows"
                    row-key="key"
                  />
                  <Descriptions
                    v-if="multiModelResult"
                    size="small"
                    bordered
                    :column="1"
                    :items="multiModelSummaryItems"
                    title="Multi-model execution"
                  />
                  <Table
                    v-if="multiModelRows.length"
                    size="small"
                    :pagination="false"
                    :columns="multiModelColumns"
                    :data-source="multiModelRows"
                    row-key="key"
                  />
                  <Table
                    v-if="comparisonDifferences.length"
                    size="small"
                    :pagination="false"
                    :columns="comparisonDifferenceColumns"
                    :data-source="comparisonDifferences"
                    row-key="key"
                  />
                  <Alert
                    v-if="comparisonResult && !Array.isArray(comparisonResult.failures)"
                    type="warning"
                    title="Per-model failure and metric details were not returned by the comparison API"
                  />
                  <Alert
                    v-if="comparisonResult && !comparisonRows.length"
                    type="warning"
                    title="Per-model versions or costs were not returned by the comparison API"
                  />
                </Space>
              </Card>
            </Card>
            <Card size="small" title="Model result diff" class="model-diff-panel">
              <Space direction="vertical" size="small" style="width: 100%">
                <div v-if="modelRuns.length === 0" class="governance-hint">
                  No recorded model run is available for diff.
                </div>
                <template v-else>
                  <div class="governance-field diff-from">
                    <span>From run</span>
                    <RadioGroup
                      v-model:value="diffFrom"
                      :options="modelRunOptions"
                      aria-label="Diff from run"
                    />
                  </div>
                  <div class="governance-field diff-to">
                    <span>To run</span>
                    <RadioGroup
                      v-model:value="diffTo"
                      :options="modelRunOptions"
                      aria-label="Diff to run"
                    />
                  </div>
                  <Button
                    size="small"
                    :loading="diffLoading"
                    :disabled="!diffFrom || !diffTo"
                    @click="loadDiff"
                  >
                    View diff
                  </Button>
                  <Alert
                    v-if="diffError"
                    type="error"
                    show-icon
                    :message="`Diff unavailable: ${diffError}`"
                  />
                  <template v-if="diffResult">
                    <Alert
                      v-if="diffResult.status !== 'recorded'"
                      type="warning"
                      show-icon
                      :message="`Diff status: ${diffResult.status}${diffResult.reason ? ` — ${diffResult.reason}` : ''}`"
                    />
                    <Descriptions
                      v-if="diffSourcesItems.length"
                      size="small"
                      bordered
                      :column="1"
                      :items="diffSourcesItems"
                      title="Version sources"
                    />
                    <p>
                      Added:
                      <Tag v-for="item in diffResult.added" :key="`added-${item}`" color="green">
                        {{ item }}
                      </Tag>
                      <span v-if="diffResult.added.length === 0">none</span>
                    </p>
                    <p>
                      Removed:
                      <Tag v-for="item in diffResult.removed" :key="`removed-${item}`" color="red">
                        {{ item }}
                      </Tag>
                      <span v-if="diffResult.removed.length === 0">none</span>
                    </p>
                    <p>
                      Unchanged:
                      <Tag v-for="item in diffResult.unchanged" :key="`unchanged-${item}`">
                        {{ item }}
                      </Tag>
                      <span v-if="diffResult.unchanged.length === 0">none</span>
                    </p>
                    <Table
                      v-if="diffResult.changed.length > 0"
                      size="small"
                      :pagination="false"
                      :columns="diffColumns"
                      :data-source="diffRows"
                      row-key="key"
                    />
                    <p v-else class="governance-hint">No changed item.</p>
                  </template>
                </template>
              </Space>
            </Card>
          </template>
          <template v-if="activeSection === 'review'">
            <Table
              v-if="reviewQueueItems.length > 0"
              size="small"
              :pagination="false"
              :columns="queueColumns"
              :data-source="reviewQueueItems"
              row-key="item_id"
            >
              <template #title>Review queue items</template>
            </Table>
          </template>
          <template v-if="activeSection === 'multimodal'">
            <Descriptions
              v-if="multimodalItems.length > 0"
              bordered
              size="small"
              :column="1"
              :items="multimodalItems"
              title="Multimodal evidence state"
            />
          </template>
        </Space>
      </Card>

      <Card
        v-if="actionSection"
        size="small"
        :title="actionTitle"
        class="governance-actions-card"
      >
        <Space direction="vertical" size="small" style="width: 100%">
          <div class="governance-field">
            <span>Action reason</span>
            <Input
              v-model:value="form.reason"
              aria-label="Action reason"
              placeholder="Required reason recorded in the server audit"
            />
          </div>
          <Alert v-if="formError" type="error" show-icon :message="formError" />
          <Alert
            v-if="failedAction && !pendingConfirmation"
            type="error"
            show-icon
            :message="`Action failed: ${failedAction}`"
          />

          <template v-if="activeSection === 'review'">
            <Card size="small" title="Arbitration">
              <Space direction="vertical" size="small" style="width: 100%">
                <div class="governance-field">
                  <span>Reviews JSON</span>
                  <TextArea
                    v-model:value="form.arbitrationReviews"
                    aria-label="Arbitration reviews"
                    :rows="3"
                    placeholder='[{"reviewer":"alice","conclusion":"approve","basis_event_ids":[],"at":"2026-01-01T00:00:00Z"}]'
                  />
                </div>
                <Button size="small" :disabled="busy" @click="openArbitrationAction">
                  Open arbitration
                </Button>
                <div class="governance-field">
                  <span>Final conclusion</span>
                  <RadioGroup
                    v-model:value="form.finalConclusion"
                    :options="conclusionOptions"
                    aria-label="Final conclusion"
                  />
                </div>
                <Button size="small" :disabled="busy" @click="concludeArbitrationAction">
                  Conclude arbitration
                </Button>
              </Space>
            </Card>
            <Card size="small" title="Manual review queue">
              <Space direction="vertical" size="small" style="width: 100%">
                <div class="governance-field">
                  <span>Selection reason</span>
                  <Input
                    v-model:value="form.queueSelectionReason"
                    aria-label="Queue selection reason"
                  />
                </div>
                <div class="governance-field">
                  <span>Assignee</span>
                  <Input v-model:value="form.queueAssignee" aria-label="Queue assignee" />
                </div>
                <div class="governance-field">
                  <span>Item id (optional)</span>
                  <Input v-model:value="form.queueItemId" aria-label="Queue item id" />
                </div>
                <Button size="small" :disabled="busy" @click="createQueueItemAction">
                  Create queue item
                </Button>
                <div class="governance-field">
                  <span>Transition item id</span>
                  <Input
                    v-model:value="form.queueTransitionItemId"
                    aria-label="Transition item id"
                  />
                </div>
                <div class="governance-field">
                  <span>Transition status</span>
                  <RadioGroup
                    v-model:value="form.queueStatus"
                    :options="queueStatusOptions"
                    aria-label="Transition status"
                  />
                </div>
                <Button size="small" :disabled="busy" @click="transitionQueueAction">
                  Transition review item
                </Button>
              </Space>
            </Card>
            <Card size="small" title="Review sampling">
              <Space direction="vertical" size="small" style="width: 100%">
                <div class="governance-field">
                  <span>Sampling version</span>
                  <Input v-model:value="form.samplingVersion" aria-label="Sampling version" />
                </div>
                <div class="governance-field">
                  <span>Sampling ratio</span>
                  <Input v-model:value="form.samplingRatio" aria-label="Sampling ratio" />
                </div>
                <div class="governance-field">
                  <span>Minimum sample</span>
                  <Input
                    v-model:value="form.samplingMinimumSample"
                    aria-label="Sampling minimum sample"
                  />
                </div>
                <div class="governance-field">
                  <span>Month boundary day</span>
                  <Input
                    v-model:value="form.samplingBoundaryDay"
                    aria-label="Sampling boundary day"
                  />
                </div>
                <Button size="small" :disabled="busy" @click="saveSamplingVersionAction">
                  Save sampling version
                </Button>
                <div class="governance-field">
                  <span>Rollback sampling version</span>
                  <Input
                    v-model:value="form.samplingRollbackVersion"
                    aria-label="Rollback sampling version"
                  />
                </div>
                <Button size="small" :disabled="busy" @click="rollbackSamplingAction">
                  Rollback sampling
                </Button>
              </Space>
            </Card>
          </template>

          <template v-if="activeSection === 'model'">
            <Card size="small" title="Gate configuration changes">
              <Space direction="vertical" size="small" style="width: 100%">
                <div class="governance-field">
                  <span>New gate config version</span>
                  <Input
                    v-model:value="form.gateConfigVersion"
                    aria-label="Gate config version"
                  />
                </div>
                <div class="governance-field">
                  <span>Thresholds JSON</span>
                  <TextArea
                    v-model:value="form.gateConfigThresholds"
                    aria-label="Gate config thresholds"
                    :rows="2"
                    placeholder='{"subgoal_agreement": 0.9}'
                  />
                </div>
                <div class="governance-field">
                  <span>Review types (comma separated)</span>
                  <Input
                    v-model:value="form.gateConfigReviewTypes"
                    aria-label="Gate config review types"
                  />
                </div>
                <Button size="small" :disabled="busy" @click="saveGateConfigAction">
                  Save gate config
                </Button>
                <div class="governance-field">
                  <span>Rollback gate config version</span>
                  <Input
                    v-model:value="form.gateConfigRollbackVersion"
                    aria-label="Rollback gate config version"
                  />
                </div>
                <Button size="small" :disabled="busy" @click="rollbackGateConfigAction">
                  Rollback gate config
                </Button>
              </Space>
            </Card>
            <Card size="small" title="Model lifecycle and gate">
              <Space direction="vertical" size="small" style="width: 100%">
                <div class="governance-field">
                  <span>Rerun source run</span>
                  <Input v-model:value="form.rerunSource" aria-label="Rerun source run" />
                </div>
                <Button size="small" :disabled="busy" @click="rerunModelAction">
                  Rerun version
                </Button>
                <Descriptions
                  v-if="rerunResult"
                  size="small"
                  bordered
                  :column="1"
                  :items="rerunResultItems"
                  title="Recorded rerun response"
                />
                  <Alert
                    v-if="rerunResult && String(asRecord(rerunResult.run)?.cost_basis ?? '').includes('no execution cost')"
                    type="warning"
                    title="Rerun was recorded without a new execution or measured cost"
                  />
                <div class="governance-field">
                  <span>Register model</span>
                  <Input v-model:value="form.registerModel" aria-label="Register model" />
                </div>
                <div class="governance-field">
                  <span>Register version</span>
                  <Input v-model:value="form.registerVersion" aria-label="Register version" />
                </div>
                <Button size="small" :disabled="busy" @click="registerModelAction">
                  Register model version
                </Button>
                <div class="governance-field">
                  <span>Deprecate model</span>
                  <Input v-model:value="form.modelId" aria-label="Model id" />
                </div>
                <div class="governance-field">
                  <span>Model version</span>
                  <Input v-model:value="form.modelVersion" aria-label="Model version" />
                </div>
                <Button size="small" :disabled="busy" @click="deprecateModelAction">
                  Deprecate version
                </Button>
                <Button size="small" :disabled="busy" @click="rollbackModelAction">
                  Rollback model
                </Button>
                <div class="governance-field">
                  <span>Baseline run</span>
                  <Input v-model:value="form.gateBaselineRun" aria-label="Gate baseline run" />
                </div>
                <div class="governance-field">
                  <span>Candidate run</span>
                  <Input v-model:value="form.gateCandidateRun" aria-label="Gate candidate run" />
                </div>
                <Button size="small" :disabled="busy" @click="evaluateGateAction">
                  Evaluate gate
                </Button>
              </Space>
            </Card>
          </template>

          <template v-if="activeSection === 'batch'">
            <Space direction="vertical" size="small" style="width: 100%">
              <Space>
                <Button size="small" :loading="batchDetailLoading" @click="loadBatchDetail">
                  Load batch detail
                </Button>
                <Button size="small" :disabled="!batchDetail" @click="loadBatchDetail">
                  Refresh progress
                </Button>
              </Space>
              <Alert v-if="batchDetailError" type="error" :title="batchDetailError" />
              <div v-if="batchDetail" class="batch-progress">
                <Progress :percent="batchProgressPercent" size="small" />
                <span>{{ batchProgressText }}</span>
              </div>
              <Descriptions v-if="batchDetail" size="small" bordered :column="1" :items="batchDetailItems" />
              <Table
                v-if="batchRecords.length"
                size="small"
                :pagination="false"
                :columns="batchRecordColumns"
                :data-source="batchRecords"
                row-key="key"
              />
            </Space>
            <div class="governance-field">
              <span>Batch job id</span>
              <Input v-model:value="form.batchJobId" aria-label="Batch job id" />
            </div>
            <div class="governance-field">
              <span>Episode ids (comma separated)</span>
              <Input v-model:value="form.batchEpisodeIds" aria-label="Batch episode ids" />
            </div>
            <div class="governance-field">
              <span>Config version</span>
              <Input v-model:value="form.batchConfigVersion" aria-label="Batch config version" />
            </div>
            <div class="governance-field">
              <span>Accepted estimate</span>
              <Input
                v-model:value="form.batchAcceptedEstimate"
                aria-label="Batch accepted estimate"
              />
            </div>
            <Space wrap>
              <Button size="small" :disabled="busy" @click="createBatchJobAction">
                Create batch job
              </Button>
              <Button size="small" :disabled="busy" @click="resumeBatchJobAction">
                Resume batch
              </Button>
              <Button size="small" :disabled="busy" @click="continueBatchJobAction">
                Continue batch
              </Button>
              <Button size="small" danger :disabled="busy" @click="cancelBatchJobAction">
                Cancel batch
              </Button>
            </Space>
          </template>

          <template v-if="activeSection === 'delivery'">
            <div class="governance-field">
              <span>Authorization grade</span>
              <RadioGroup
                v-model:value="form.deliveryGrade"
                :options="gradeOptions"
                aria-label="Authorization grade"
              />
            </div>
            <Space wrap>
              <Button size="small" :disabled="busy" @click="changeAuthorizationAction">
                Change authorization
              </Button>
              <Button size="small" :disabled="busy" @click="assemblePackageAction">
                Assemble package
              </Button>
            </Space>
          </template>
        </Space>
      </Card>

      <Table
        v-if="audits.length > 0"
        :columns="auditColumns"
        :data-source="audits"
        :pagination="false"
        size="small"
        row-key="auditKey"
        class="governance-audits"
      >
        <template #title>Server audit</template>
      </Table>
    </Space>

    <Modal
      :open="pendingConfirmation !== null"
      :title="`Confirm ${pendingConfirmation?.action ?? 'action'}`"
      :ok-text="confirmText ?? 'Confirm'"
      :cancel-text="cancelText ?? 'Cancel'"
      :confirm-loading="submitting"
      :ok-button-props="{ disabled: submitting || pendingConfirmation === null }"
      :cancel-button-props="{ disabled: submitting }"
      @ok="confirmPending"
      @cancel="cancelConfirmation"
    >
      <Space v-if="pendingConfirmation" direction="vertical" size="small" style="width: 100%">
        <p><strong>Action:</strong> {{ pendingConfirmation.action }}</p>
        <p><strong>Target:</strong> {{ pendingConfirmation.target }}</p>
        <p><strong>Summary:</strong> {{ pendingConfirmation.summary }}</p>
        <p>
          <strong>Impact:</strong>
          {{ pendingConfirmation.impact || DEFAULT_IMPACT }}
        </p>
        <p v-if="pendingConfirmation.acceptedEstimate != null">
          <strong>Accepted estimate:</strong> {{ pendingConfirmation.acceptedEstimate }}
        </p>
        <p v-if="pendingConfirmation.reason">
          <strong>Reason:</strong> {{ pendingConfirmation.reason }}
        </p>
        <Alert
          v-if="failedAction"
          type="error"
          show-icon
          :message="`Action failed: ${failedAction}`"
        />
      </Space>
    </Modal>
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
  Modal,
  Progress,
  RadioGroup,
  Segmented,
  Space,
  Spin,
  Table,
  Tag,
  TextArea,
} from 'antdv-next'
import { computed, nextTick, reactive, ref, watch } from 'vue'
import type { DescriptionsItemType } from 'antdv-next'
import {
  buildWritePayload,
  concludeArbitration,
  continueBatchJob,
  createBatchJob,
  createReviewQueueItem,
  createSamplingVersion,
  deprecateModelVersion,
  evaluateModelGate,
  getModelDiff,
  getModelComparisons,
  runMultiModelBatch,
  getBatchJob,
  openArbitration,
  registerModelVersion,
  rerunModelVersion,
  rollbackGateConfig,
  rollbackModel,
  rollbackSamplingConfig,
  transitionReviewQueueItem,
  updateDeliveryAuthorization,
  assembleDeliveryPackage,
  cancelBatchJob,
  resumeBatchJob,
  gateConfigConfirmation,
  createGateConfigVersion,
} from '../../api/governance'
import {
  GOVERNANCE_SECTIONS,
  useGovernancePanels,
  type ConfirmationRequest,
  type GovernanceSection,
  type PanelRow,
} from '../../composables/useGovernancePanels'

const DEFAULT_IMPACT =
  'The server validates the confirmation target, reason and current state before changing recorded governance.'

const props = defineProps<{
  projectId: string | null
  episodeIndex: number | null
  confirmText?: string
  cancelText?: string
}>()

const projectRef = computed(() => props.projectId)
const episodeRef = computed(() => props.episodeIndex)
const governance = useGovernancePanels(projectRef, episodeRef)
const {
  sections,
  activeSection,
  pendingConfirmation,
  submitting,
  audits,
  failedAction,
  rows,
  loadSection,
  ensureSection,
  requestConfirmation,
  cancelConfirmation,
  confirm,
} = governance

const SECTION_LABELS: Record<GovernanceSection, string> = {
  golden: 'Golden & fidelity',
  model: 'Model lifecycle',
  batch: 'Batch & GPU',
  review: 'Review & sampling',
  delivery: 'Delivery',
  multimodal: 'Multimodal evidence',
}

const ACTION_LABELS: Record<string, string> = {
  resume: 'Resume',
  cancel: 'Cancel',
  publish: 'Publish',
  rollback: 'Rollback',
  authorization_change: 'Change authorization',
  package_assembly: 'Assemble package',
  open_arbitration: 'Open arbitration',
  conclude_arbitration: 'Conclude arbitration',
  create_review_queue_item: 'Create review queue item',
  transition_review_queue_item: 'Transition review queue item',
  create_sampling_version: 'Create sampling version',
  rollback_sampling_config: 'Rollback sampling configuration',
  rerun_model_version: 'Rerun model version',
  register_model_version: 'Register model version',
  deprecate_model_version: 'Deprecate model version',
  rollback_model_version: 'Rollback model version',
  evaluate_regression_gate: 'Evaluate regression gate',
  gate_config_update: 'Update gate configuration',
  gate_config_rollback: 'Rollback gate configuration',
  create_batch_job: 'Create batch job',
  resume_batch_job: 'Resume batch job',
  continue_batch_job: 'Continue batch job',
  cancel_batch_job: 'Cancel batch job',
  change_delivery_authorization: 'Change delivery authorization',
  assemble_delivery_package: 'Assemble delivery package',
}

const statusColors: Record<string, string> = {
  recorded: 'green',
  not_recorded: 'default',
  unavailable: 'default',
  blocked: 'red',
  pending: 'blue',
  indeterminate: 'orange',
}

const conclusionOptions = [
  { label: 'approve', value: 'approve' },
  { label: 'reject', value: 'reject' },
]
const queueStatusOptions = ['pending', 'in_review', 'completed', 'returned'].map((value) => ({
  label: value,
  value,
}))
const gradeOptions = [
  { label: 'real_only', value: 'real_only' },
  { label: 'synthetic_only', value: 'synthetic_only' },
]

const sectionOptions = GOVERNANCE_SECTIONS.map((key) => ({
  label: SECTION_LABELS[key],
  value: key,
}))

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
  { title: 'Reason', dataIndex: 'reason', key: 'reason' },
]

const queueColumns = [
  { title: 'Item', dataIndex: 'item_id', key: 'item_id' },
  { title: 'Status', dataIndex: 'status', key: 'status' },
  { title: 'Assignee', dataIndex: 'assignee', key: 'assignee' },
  { title: 'Selection reason', dataIndex: 'selection_reason', key: 'selection_reason' },
]

const gateConfigColumns = [
  { title: 'Version', dataIndex: 'version', key: 'version' },
  { title: 'Thresholds', dataIndex: 'thresholdsText', key: 'thresholdsText' },
  { title: 'Review types', dataIndex: 'reviewTypesText', key: 'reviewTypesText' },
]

const diffColumns = [
  { title: 'Item', dataIndex: 'item_id', key: 'item_id' },
  { title: 'Field', dataIndex: 'field', key: 'field' },
  { title: 'Before', dataIndex: 'beforeText', key: 'beforeText' },
  { title: 'After', dataIndex: 'afterText', key: 'afterText' },
  { title: 'Before evidence', dataIndex: 'beforeEvidenceText', key: 'beforeEvidenceText' },
  { title: 'After evidence', dataIndex: 'afterEvidenceText', key: 'afterEvidenceText' },
  { title: 'Before binding', dataIndex: 'beforeBindingText', key: 'beforeBindingText' },
  { title: 'After binding', dataIndex: 'afterBindingText', key: 'afterBindingText' },
]

const form = reactive({
  reason: '',
  arbitrationReviews: '',
  finalConclusion: 'approve',
  queueItemId: '',
  queueSelectionReason: '',
  queueAssignee: '',
  queueTransitionItemId: '',
  queueStatus: 'in_review',
  samplingVersion: '',
  samplingRatio: '',
  samplingMinimumSample: '',
  samplingBoundaryDay: '',
  samplingRollbackVersion: '',
  rerunSource: '',
  registerModel: '',
  registerVersion: '',
  modelId: '',
  modelVersion: '',
  gateBaselineRun: '',
  gateCandidateRun: '',
  gateConfigVersion: '',
  gateConfigThresholds: '',
  gateConfigReviewTypes: '',
  gateConfigRollbackVersion: '',
  batchJobId: '',
  batchEpisodeIds: '',
  batchConfigVersion: '',
  batchAcceptedEstimate: '',
  deliveryGrade: 'real_only',
})
const formError = ref<string | null>(null)

const diffFrom = ref<string | null>(null)
const diffTo = ref<string | null>(null)
const diffLoading = ref(false)
const diffError = ref<string | null>(null)
const diffResult = ref<Awaited<ReturnType<typeof getModelDiff>> | null>(null)
const comparisonRunIdsText = ref('')
const comparisonLoading = ref(false)
const comparisonError = ref<string | null>(null)
const comparisonResult = ref<Record<string, unknown> | null>(null)
const multiModelResult = ref<Record<string, unknown> | null>(null)
const rerunResult = ref<Record<string, unknown> | null>(null)
const batchDetailLoading = ref(false)
const batchDetailError = ref<string | null>(null)
const batchDetail = ref<Record<string, unknown> | null>(null)

const batchRecords = computed(() => {
  const records = batchDetail.value?.records
  return Array.isArray(records)
    ? records.map((item, index) => ({
        ...(asRecord(item) ?? {}),
        key: `${String(asRecord(item)?.episode_id ?? 'episode')}-${index}`,
        cost: pretty(asRecord(item)?.cost_entry ?? asRecord(item)?.cost),
        error: pretty(asRecord(item)?.error_context ?? asRecord(item)?.error),
      }))
    : []
})
const batchProgressPercent = computed(() => {
  const total = Array.isArray(batchDetail.value?.episode_ids)
    ? batchDetail.value.episode_ids.length
    : 0
  const completed = Array.isArray(batchDetail.value?.completed_episode_ids)
    ? batchDetail.value.completed_episode_ids.length
    : 0
  return total === 0 ? 0 : Math.round((completed / total) * 100)
})
const batchProgressText = computed(() => {
  const total = Array.isArray(batchDetail.value?.episode_ids)
    ? batchDetail.value.episode_ids.length
    : 0
  const completed = Array.isArray(batchDetail.value?.completed_episode_ids)
    ? batchDetail.value.completed_episode_ids.length
    : 0
  const pending = Array.isArray(batchDetail.value?.pending_episode_ids)
    ? batchDetail.value.pending_episode_ids.length
    : 0
  return `${completed}/${total} completed · ${pending} pending`
})
const batchDetailItems = computed(() => {
  const job = asRecord(batchDetail.value?.job) ?? {}
  return [
    { key: 'job', label: 'Job', content: textValue(batchDetail.value?.job_id ?? job.job_id) },
    { key: 'state', label: 'State', content: textValue(job.status ?? batchDetail.value?.status) },
    { key: 'mode', label: 'Executor mode', content: textValue(batchDetail.value?.executor_state ?? job.executor_mode) },
    { key: 'cost', label: 'Cost total', content: pretty(batchDetail.value?.cost_total) },
    { key: 'executor', label: 'Execution boundary', content: pretty(batchDetail.value?.execution_boundary) },
    { key: 'budget', label: 'Budget reason', content: pretty(batchDetail.value?.budget_pause) },
    { key: 'gpu', label: 'GPU admission', content: pretty(batchDetail.value?.gpu_decision) },
  ]
})
const batchRecordColumns = [
  { title: 'Episode', dataIndex: 'episode_id', key: 'episode_id' },
  { title: 'Status', dataIndex: 'status', key: 'status' },
  { title: 'Mode', dataIndex: 'executor_mode', key: 'executor_mode' },
  { title: 'Attempts', dataIndex: 'attempt', key: 'attempt' },
  { title: 'Failure stage', dataIndex: 'failure_stage', key: 'failure_stage' },
  { title: 'Cost', dataIndex: 'cost', key: 'cost' },
  { title: 'Error context', dataIndex: 'error', key: 'error' },
]
const rerunResultItems = computed(() =>
  Object.entries(rerunResult.value ?? {}).map(([key, value]) => ({
    key,
    label: key.replaceAll('_', ' '),
    content: pretty(value),
  })),
)
const comparisonRows = computed(() => {
  const bindings = asRecord(comparisonResult.value?.bindings) ?? {}
  const costs = asRecord(comparisonResult.value?.costs) ?? {}
  const runIds = Array.isArray(comparisonResult.value?.run_ids)
    ? comparisonResult.value.run_ids
    : []
  return Object.entries(bindings).map(([label, value], index) => {
    const binding = asRecord(value) ?? {}
    return {
      key: label,
      model: textValue(binding.model, label),
      version: textValue(binding.model_version ?? binding.version),
      run_id: textValue(runIds[index]),
      cost: pretty(costs[label]),
    }
  })
})
const comparisonSummaryItems = computed(() => [
  { key: 'status', label: 'Status', content: pretty(comparisonResult.value?.status) },
  { key: 'agreement', label: 'Agreement', content: pretty(comparisonResult.value?.agreement) },
  { key: 'compared', label: 'Compared items', content: pretty(comparisonResult.value?.compared_items) },
  { key: 'differences', label: 'Differences', content: pretty(comparisonResult.value?.difference_count) },
])
const comparisonColumns = [
  { title: 'Model', dataIndex: 'model', key: 'model' },
  { title: 'Version', dataIndex: 'version', key: 'version' },
  { title: 'Result run', dataIndex: 'run_id', key: 'run_id' },
  { title: 'Cost', dataIndex: 'cost', key: 'cost' },
]
const comparisonDifferences = computed(() => {
  const differences = comparisonResult.value?.differences
  return Array.isArray(differences)
    ? differences.map((item, index) => ({ ...(asRecord(item) ?? {}), key: `difference-${index}` }))
    : []
})
const comparisonDifferenceColumns = [
  { title: 'Episode / item', dataIndex: 'item_id', key: 'item_id' },
  { title: 'Field', dataIndex: 'field', key: 'field' },
  { title: 'Before', dataIndex: 'before', key: 'before' },
  { title: 'After', dataIndex: 'after', key: 'after' },
]
const multiModelRows = computed(() => {
  const results = multiModelResult.value?.model_results
  return Array.isArray(results)
    ? results.map((item, index) => {
        const result = asRecord(item) ?? {}
        const binding = asRecord(result.binding) ?? {}
        return {
          ...result,
          key: `${textValue(result.source_run_id)}-${index}`,
          run_id: textValue(result.run_id, 'not recorded'),
          model: textValue(binding.model),
          version: textValue(binding.model_version),
          metrics: pretty(result.metrics),
          errors: pretty(result.errors),
        }
      })
    : []
})
const multiModelSummaryItems = computed(() => {
  const snapshot = asRecord(multiModelResult.value?.input_snapshot)
  return [
    { key: 'snapshot', label: 'Shared input snapshot', content: textValue(snapshot?.snapshot_id) },
    { key: 'episodes', label: 'Episodes', content: pretty(snapshot?.episode_ids) },
    { key: 'comparison', label: 'Comparison', content: pretty(multiModelResult.value?.comparison) },
  ]
})
const multiModelColumns = [
  { title: 'Model', dataIndex: 'model', key: 'model' },
  { title: 'Version', dataIndex: 'version', key: 'version' },
  { title: 'Result run', dataIndex: 'run_id', key: 'run_id' },
  { title: 'Status', dataIndex: 'status', key: 'status' },
  { title: 'Metrics', dataIndex: 'metrics', key: 'metrics' },
  { title: 'Cost', dataIndex: 'cost', key: 'cost' },
  { title: 'Failure details', dataIndex: 'errors', key: 'errors' },
]

const sectionLabel = computed(() => SECTION_LABELS[activeSection.value])
const currentState = computed(() => sections[activeSection.value])
const currentStatus = computed(() => currentState.value.status)
const currentError = computed(() => currentState.value.error)
const currentData = computed(() => currentState.value.data)
const visibleRows = computed<PanelRow[]>(() => rows.value[activeSection.value] ?? [])
const isBlocked = computed(() =>
  visibleRows.value.some(
    (item) =>
      item.status === 'blocked' ||
      item.status === 'unavailable' ||
      item.status === 'indeterminate',
  ),
)
const hasRecordedData = computed(() =>
  visibleRows.value.some(
    (item) => item.status !== 'unavailable' && item.status !== 'not_recorded',
  ),
)
const busy = computed(
  () => pendingConfirmation.value !== null || submitting.value,
)
const actionSection = computed(() =>
  ['review', 'model', 'batch', 'delivery'].includes(activeSection.value),
)
const actionTitle = computed(() => `${sectionLabel.value} actions`)

function asRecord(value: unknown): Record<string, unknown> | null {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null
}

function pretty(value: unknown): string {
  if (value === null || value === undefined) return 'unavailable'
  if (typeof value === 'string') return value
  try {
    return JSON.stringify(value)
  } catch {
    return String(value)
  }
}

function textValue(value: unknown, fallback = 'unavailable'): string {
  return typeof value === 'string' && value.trim() ? value : fallback
}

async function loadComparison() {
  const projectId = props.projectId
  if (!projectId) return
  const runIds = comparisonRunIdsText.value.split(',').map((value) => value.trim()).filter(Boolean)
  comparisonLoading.value = true
  comparisonError.value = null
  try {
    comparisonResult.value = await getModelComparisons(projectId, runIds)
  } catch (error) {
    comparisonError.value = error instanceof Error ? error.message : String(error)
  } finally {
    comparisonLoading.value = false
  }
}

async function loadBatchDetail() {
  const projectId = props.projectId
  const jobId = form.batchJobId.trim()
  if (!projectId || !jobId) {
    batchDetailError.value = 'Enter a batch job id first.'
    return
  }
  batchDetailLoading.value = true
  batchDetailError.value = null
  try {
    batchDetail.value = await getBatchJob(projectId, jobId)
  } catch (error) {
    batchDetailError.value = error instanceof Error ? error.message : String(error)
    batchDetail.value = null
  } finally {
    batchDetailLoading.value = false
  }
}

const goldenMetrics = computed(() => {
  const golden = asRecord(asRecord(currentData.value)?.golden)
  return Array.isArray(golden?.metrics) ? golden.metrics : []
})

const modelData = computed(() => asRecord(currentData.value) ?? {})
const modelRuns = computed<Array<Record<string, unknown>>>(() => {
  const runs = asRecord(modelData.value.runs)?.runs
  return Array.isArray(runs)
    ? runs.filter((item): item is Record<string, unknown> => asRecord(item) !== null)
    : []
})
const modelRunOptions = computed(() =>
  modelRuns.value.map((run) => ({
    label: textValue(run.run_id, 'unknown'),
    value: textValue(run.run_id, 'unknown'),
  })),
)

watch(
  modelRunOptions,
  (options) => {
    const values = options.map((option) => option.value)
    if (!diffFrom.value || !values.includes(diffFrom.value)) {
      diffFrom.value = values[0] ?? null
    }
    if (!diffTo.value || !values.includes(diffTo.value)) {
      diffTo.value = values[1] ?? values[0] ?? null
    }
  },
  { immediate: true },
)

const gateConfig = computed(() => asRecord(modelData.value.gateConfig))
const gateConfigCurrent = computed(() => asRecord(gateConfig.value?.current))
const gateConfigUnavailable = computed(
  () => gateConfig.value?.status === 'unavailable',
)
const gateConfigReason = computed(() =>
  textValue(gateConfig.value?.reason, 'no reason recorded'),
)
const gateConfigHistory = computed(() => {
  const history = gateConfig.value?.history
  if (!Array.isArray(history)) return []
  return history
    .filter((entry): entry is Record<string, unknown> => asRecord(entry) !== null)
    .map((entry) => ({
      ...entry,
      thresholdsText: pretty(entry.thresholds),
      reviewTypesText: Array.isArray(entry.review_types)
        ? entry.review_types.join(', ')
        : pretty(entry.review_types),
    }))
})
const gateConfigItems = computed<DescriptionsItemType[]>(() => {
  const current = gateConfigCurrent.value
  if (!current) return []
  return [
    { key: 'status', label: 'Status', content: textValue(gateConfig.value?.status) },
    { key: 'version', label: 'Current version', content: textValue(current.version) },
    { key: 'thresholds', label: 'Thresholds', content: pretty(current.thresholds) },
    {
      key: 'review_types',
      label: 'Review types',
      content: Array.isArray(current.review_types)
        ? current.review_types.join(', ')
        : pretty(current.review_types),
    },
    {
      key: 'target',
      label: 'Confirmation target',
      content: textValue(gateConfig.value?.confirmation_target, 'unavailable'),
    },
  ]
})

const diffRows = computed(() => {
  const changed = diffResult.value?.changed ?? []
  return changed.map((item, index) => {
    const record = asRecord(item) ?? {}
    return {
      key: `${pretty(record.item_id)}-${pretty(record.field)}-${index}`,
      item_id: pretty(record.item_id),
      field: pretty(record.field),
      beforeText: pretty(record.before),
      afterText: pretty(record.after),
      beforeEvidenceText: pretty(record.before_evidence),
      afterEvidenceText: pretty(record.after_evidence),
      beforeBindingText: pretty(record.before_binding),
      afterBindingText: pretty(record.after_binding),
    }
  })
})

const diffSourcesItems = computed<DescriptionsItemType[]>(() => {
  const sources = asRecord(diffResult.value?.version_sources)
  if (!sources) return []
  const items: DescriptionsItemType[] = []
  for (const side of ['from', 'to']) {
    const source = asRecord(sources[side])
    if (!source) continue
    items.push({
      key: `${side}-run`,
      label: `${side === 'from' ? 'From' : 'To'} run`,
      content: `${textValue(source.run_id)} · ${pretty(source.binding)}`,
    })
  }
  return items
})

const reviewData = computed(() => asRecord(currentData.value) ?? {})
const reviewQueueItems = computed<Array<Record<string, unknown>>>(() => {
  const items = asRecord(reviewData.value.queue)?.items
  return Array.isArray(items)
    ? items
        .filter((item): item is Record<string, unknown> => asRecord(item) !== null)
        .map((item) => ({ ...item, item_id: textValue(item.item_id ?? item.id) }))
    : []
})

const multimodalItems = computed<DescriptionsItemType[]>(() => {
  const evidence = asRecord(asRecord(currentData.value)?.evidence)
  if (!evidence) return []
  const adapter = asRecord(evidence.adapter)
  const thresholds = asRecord(evidence.thresholds)
  const alignment = asRecord(evidence.alignment)
  return [
    { key: 'status', label: 'Overall status', content: textValue(evidence.status) },
    {
      key: 'adapter',
      label: 'Adapter',
      content: adapter
        ? `${textValue(adapter.status)} · ${textValue(adapter.adapter_id)}@${textValue(adapter.version)}`
        : 'unavailable',
    },
    {
      key: 'thresholds',
      label: 'Thresholds',
      content: thresholds
        ? `${textValue(thresholds.status)} · ${textValue(thresholds.version)}`
        : 'unavailable',
    },
    {
      key: 'alignment',
      label: 'Alignment',
      content: alignment
        ? `${textValue(alignment.status, textValue(alignment.recorded_status))}`
        : 'unavailable',
    },
    {
      key: 'decision',
      label: 'Contact / slip',
      content: `contact: ${pretty(evidence.contact)} · slip: ${pretty(evidence.slip)}`,
    },
  ]
})

function retrySection(): void {
  void loadSection(activeSection.value)
}

async function confirmPending(): Promise<void> {
  await confirm()
}

async function loadDiff(): Promise<void> {
  if (!props.projectId || !diffFrom.value || !diffTo.value) return
  diffLoading.value = true
  diffError.value = null
  diffResult.value = null
  try {
    diffResult.value = await getModelDiff(props.projectId, diffFrom.value, diffTo.value)
  } catch (error) {
    diffError.value = error instanceof Error ? error.message : String(error)
  } finally {
    diffLoading.value = false
  }
}

function requireReason(): string | null {
  const reason = form.reason.trim()
  if (!reason) {
    formError.value = 'reason is required before confirmation'
    return null
  }
  formError.value = null
  return reason
}

function failForm(message: string): void {
  formError.value = message
}

function validNumber(value: string, field: string, integerOnly = false): number | null {
  const parsed = Number(value)
  if (!value.trim() || !Number.isFinite(parsed)) {
    failForm(`${field} must be a number`)
    return null
  }
  if (integerOnly && (!Number.isInteger(parsed) || parsed < 0)) {
    failForm(`${field} must be a non-negative integer`)
    return null
  }
  return parsed
}

function requestAction(
  request: Omit<ConfirmationRequest, 'execute'> & { execute: () => Promise<unknown> },
): void {
  if (pendingConfirmation.value) return
  requestConfirmation({ ...request, execute: async () => request.execute() })
}

function openArbitrationAction(): void {
  const reason = requireReason()
  if (!reason) return
  const projectId = props.projectId
  if (!projectId || props.episodeIndex === null) return
  const episode = props.episodeIndex
  const target = textValue(
    asRecord(reviewData.value.arbitration)?.confirmation_target,
    `${projectId}/episodes/${episode}/arbitration`,
  )
  let reviews: unknown
  try {
    reviews = JSON.parse(form.arbitrationReviews)
  } catch {
    failForm('Arbitration reviews must be valid JSON')
    return
  }
  if (!Array.isArray(reviews)) {
    failForm('Arbitration reviews must be a JSON array')
    return
  }
  requestAction({
    action: 'open_arbitration',
    target,
    summary: 'Open arbitration for conflicting reviews',
    impact: 'The episode review state becomes pending/arbitrating until an explicit conclusion is recorded.',
    reason,
    refresh: ['review'],
    execute: () =>
      openArbitration(
        projectId,
        episode,
        buildWritePayload('open_arbitration', target, { reason, extra: { reviews } }),
      ),
  })
}

function concludeArbitrationAction(): void {
  const reason = requireReason()
  if (!reason) return
  const projectId = props.projectId
  if (!projectId || props.episodeIndex === null) return
  const episode = props.episodeIndex
  const target = textValue(
    asRecord(reviewData.value.arbitration)?.confirmation_target,
    `${projectId}/episodes/${episode}/arbitration`,
  )
  requestAction({
    action: 'conclude_arbitration',
    target,
    summary: `Conclude arbitration with final conclusion ${form.finalConclusion}`,
    impact: 'The effective review state changes to the final conclusion; the recorded conclusion cannot be replaced.',
    reason,
    refresh: ['review'],
    execute: () =>
      concludeArbitration(
        projectId,
        episode,
        buildWritePayload('conclude_arbitration', target, {
          reason,
          extra: { final_conclusion: form.finalConclusion },
        }),
      ),
  })
}

function createQueueItemAction(): void {
  const reason = requireReason()
  if (!reason) return
  const projectId = props.projectId
  if (!projectId) return
  const episode = props.episodeIndex ?? 0
  const selectionReason = form.queueSelectionReason.trim()
  const assignee = form.queueAssignee.trim()
  if (!selectionReason) {
    failForm('selection reason is required')
    return
  }
  if (!assignee) {
    failForm('assignee is required')
    return
  }
  const target = textValue(
    asRecord(reviewData.value.queue)?.confirmation_target,
    `${projectId}/review-queue`,
  )
  const extra: Record<string, unknown> = {
    episode_index: episode,
    selection_reason: selectionReason,
    assignee,
  }
  if (form.queueItemId.trim()) extra.item_id = form.queueItemId.trim()
  requestAction({
    action: 'create_review_queue_item',
    target,
    summary: `Add a manual review queue item for episode ${episode}`,
    impact: 'The queue item is recorded without changing the review gate or episode status.',
    reason,
    refresh: ['review'],
    execute: () =>
      createReviewQueueItem(
        projectId,
        buildWritePayload('create_review_queue_item', target, { reason, extra }),
      ),
  })
}

function transitionQueueAction(): void {
  const reason = requireReason()
  if (!reason) return
  const projectId = props.projectId
  if (!projectId) return
  const itemId = form.queueTransitionItemId.trim()
  if (!itemId) {
    failForm('transition item id is required')
    return
  }
  const target = `${projectId}/review-queue/${itemId}`
  requestAction({
    action: 'transition_review_queue_item',
    target,
    summary: `Transition review item ${itemId} to ${form.queueStatus}`,
    impact: 'The queue item changes state with an actor/time/reason transition history entry; the review gate is unchanged.',
    reason,
    refresh: ['review'],
    execute: () =>
      transitionReviewQueueItem(
        projectId,
        itemId,
        buildWritePayload('transition_review_queue_item', target, {
          reason,
          extra: { status: form.queueStatus },
        }),
      ),
  })
}

function saveSamplingVersionAction(): void {
  const reason = requireReason()
  if (!reason) return
  const projectId = props.projectId
  if (!projectId) return
  if (!form.samplingVersion.trim()) {
    failForm('sampling version is required')
    return
  }
  const ratio = validNumber(form.samplingRatio, 'sampling ratio')
  if (ratio === null) return
  const minimumSample = validNumber(form.samplingMinimumSample, 'minimum sample', true)
  if (minimumSample === null) return
  const boundaryDay = validNumber(form.samplingBoundaryDay, 'month boundary day', true)
  if (boundaryDay === null) return
  const target = textValue(
    asRecord(reviewData.value.sampling)?.confirmation_target,
    `${projectId}/review-sampling/config`,
  )
  requestAction({
    action: 'create_sampling_version',
    target,
    summary: `Append sampling configuration version ${form.samplingVersion.trim()}`,
    impact: 'A new sampling version becomes current; historical versions and audits remain recorded.',
    reason,
    refresh: ['review'],
    execute: () =>
      createSamplingVersion(
        projectId,
        buildWritePayload('create_sampling_version', target, {
          reason,
          extra: {
            version: form.samplingVersion.trim(),
            ratio,
            minimum_sample: minimumSample,
            month_boundary_day: boundaryDay,
          },
        }),
      ),
  })
}

function rollbackSamplingAction(): void {
  const reason = requireReason()
  if (!reason) return
  const projectId = props.projectId
  if (!projectId) return
  const version = form.samplingRollbackVersion.trim()
  if (!version) {
    failForm('rollback sampling version is required')
    return
  }
  const target = textValue(
    asRecord(reviewData.value.sampling)?.confirmation_target,
    `${projectId}/review-sampling/config`,
  )
  requestAction({
    action: 'rollback_sampling_config',
    target,
    summary: `Roll back sampling configuration to version ${version}`,
    impact: 'The current sampling configuration returns to the selected historical version; history is preserved.',
    reason,
    refresh: ['review'],
    execute: () =>
      rollbackSamplingConfig(
        projectId,
        buildWritePayload('rollback_sampling_config', target, {
          reason,
          extra: { version },
        }),
      ),
  })
}

function rerunModelAction(): void {
  const reason = requireReason()
  if (!reason) return
  const projectId = props.projectId
  if (!projectId) return
  const source = form.rerunSource.trim()
  if (!source) {
    failForm('rerun source run is required')
    return
  }
  const target = `${projectId}/model-governance/reruns`
  requestAction({
    action: 'rerun_model_version',
    target,
    summary: `Create a recorded-version rerun from ${source}`,
    impact: 'A new run is recorded using the recorded source run version; prior runs remain unchanged.',
    reason,
    refresh: ['model'],
    execute: async () => {
      const result = await rerunModelVersion(
        projectId,
        buildWritePayload('rerun_model_version', target, {
          reason,
          extra: { source_run_id: source },
        }),
      )
      rerunResult.value = result
      return result
    },
  })
}

function runMultiModelAction(): void {
  const reason = requireReason()
  if (!reason) return
  const projectId = props.projectId
  if (!projectId) return
  const sourceRunIds = comparisonRunIdsText.value
    .split(',')
    .map((value) => value.trim())
    .filter(Boolean)
  if (sourceRunIds.length < 2) {
    failForm('at least two source run ids are required')
    return
  }
  const target = `${projectId}/model-governance/multi-model-runs`
  requestAction({
    action: 'run_multi_model_batch',
    target,
    summary: `Run ${sourceRunIds.length} model versions on one shared episode batch`,
    impact: 'Creates new result runs for the selected recorded versions and records each model failure independently.',
    reason,
    refresh: ['model'],
    execute: async () => {
      const result = await runMultiModelBatch(
        projectId,
        buildWritePayload('run_multi_model_batch', target, {
          reason,
          extra: { source_run_ids: sourceRunIds },
        }),
      )
      multiModelResult.value = result
      return result
    },
  })
}

function registerModelAction(): void {
  const reason = requireReason()
  if (!reason) return
  const projectId = props.projectId
  if (!projectId) return
  const model = form.registerModel.trim()
  const version = form.registerVersion.trim()
  if (!model || !version) {
    failForm('model and version are required')
    return
  }
  const target = `${projectId}/model-governance/models`
  requestAction({
    action: 'register_model_version',
    target,
    summary: `Register model version ${model}@${version}`,
    impact: 'The model lifecycle records the new version and keeps every earlier version and audit.',
    reason,
    refresh: ['model'],
    execute: () =>
      registerModelVersion(
        projectId,
        buildWritePayload('register_model_version', target, {
          reason,
          extra: { model, version },
        }),
      ),
  })
}

function deprecateModelAction(): void {
  const reason = requireReason()
  if (!reason) return
  const projectId = props.projectId
  if (!projectId) return
  const model = form.modelId.trim()
  const version = form.modelVersion.trim()
  if (!model || !version) {
    failForm('model and version are required')
    return
  }
  const target = `${projectId}/model-governance/models/${model}/versions/${version}`
  requestAction({
    action: 'deprecate_model_version',
    target,
    summary: `Deprecate ${model}@${version}`,
    impact: 'The version becomes non-retained for new reruns/gates but remains in lifecycle history.',
    reason,
    refresh: ['model'],
    execute: () =>
      deprecateModelVersion(
        projectId,
        model,
        version,
        buildWritePayload('deprecate_model_version', target, { reason }),
      ),
  })
}

function rollbackModelAction(): void {
  const reason = requireReason()
  if (!reason) return
  const projectId = props.projectId
  if (!projectId) return
  const model = form.modelId.trim()
  const version = form.modelVersion.trim()
  if (!model || !version) {
    failForm('model and version are required')
    return
  }
  const target = `${projectId}/model-governance/models/${model}`
  requestAction({
    action: 'rollback_model_version',
    target,
    summary: `Roll back ${model} to retained version ${version}`,
    impact: 'The active model version changes to the selected retained version; earlier lifecycle audit entries stay recorded.',
    reason,
    refresh: ['model'],
    execute: () =>
      rollbackModel(
        projectId,
        model,
        buildWritePayload('rollback_model_version', target, {
          reason,
          extra: { version },
        }),
      ),
  })
}

function evaluateGateAction(): void {
  const reason = requireReason()
  if (!reason) return
  const projectId = props.projectId
  if (!projectId) return
  const baseline = form.gateBaselineRun.trim()
  const candidate = form.gateCandidateRun.trim()
  if (!baseline || !candidate) {
    failForm('baseline and candidate runs are required')
    return
  }
  const target = `${projectId}/model-governance/gate`
  requestAction({
    action: 'evaluate_regression_gate',
    target,
    summary: `Evaluate regression gate for baseline ${baseline} and candidate ${candidate}`,
    impact: 'A gate result is recorded with the current gate configuration version; blocked or unavailable gates produce no release permission.',
    reason,
    refresh: ['model'],
    execute: () =>
      evaluateModelGate(
        projectId,
        buildWritePayload('evaluate_regression_gate', target, {
          reason,
          extra: { baseline_run_id: baseline, candidate_run_id: candidate },
        }),
      ),
  })
}

function saveGateConfigAction(): void {
  const reason = requireReason()
  if (!reason) return
  const projectId = props.projectId
  if (!projectId) return
  const version = form.gateConfigVersion.trim()
  if (!version) {
    failForm('gate config version is required')
    return
  }
  let thresholds: unknown
  try {
    thresholds = JSON.parse(form.gateConfigThresholds)
  } catch {
    failForm('thresholds must be valid JSON')
    return
  }
  if (!asRecord(thresholds) || Object.keys(asRecord(thresholds) ?? {}).length === 0) {
    failForm('thresholds must be a non-empty JSON object')
    return
  }
  const reviewTypes = form.gateConfigReviewTypes
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean)
  if (reviewTypes.length === 0) {
    failForm('review types must declare at least one type')
    return
  }
  const target = textValue(
    gateConfig.value?.confirmation_target,
    `${projectId}/model-governance/gate-config`,
  )
  const currentVersion = textValue(gateConfigCurrent.value?.version, 'not_recorded')
  requestAction({
    action: 'gate_config_update',
    target,
    summary: `Record gate configuration version ${version}`,
    impact: `Current gate configuration ${currentVersion} is replaced by version ${version}; historical gate results keep their recorded config version.`,
    reason,
    refresh: ['model'],
    execute: () =>
      createGateConfigVersion(projectId, {
        ...buildWritePayload('gate_config_update', target, {
          reason,
          extra: { version, thresholds, review_types: reviewTypes },
        }),
      }),
  })
}

function rollbackGateConfigAction(): void {
  const reason = requireReason()
  if (!reason) return
  const projectId = props.projectId
  if (!projectId) return
  const version = form.gateConfigRollbackVersion.trim()
  if (!version) {
    failForm('rollback gate config version is required')
    return
  }
  const target = textValue(
    gateConfig.value?.confirmation_target,
    `${projectId}/model-governance/gate-config`,
  )
  requestAction({
    action: 'gate_config_rollback',
    target,
    summary: `Roll back gate configuration to version ${version}`,
    impact: 'The current gate configuration returns to the selected historical version; history and recorded gate results are not rewritten.',
    reason,
    refresh: ['model'],
    execute: () =>
      rollbackGateConfig(projectId, {
        reason,
        confirmation: gateConfigConfirmation('gate_config_rollback', target),
        version,
      }),
  })
}

function batchCollectionTarget(): string {
  return textValue(
    asRecord(currentData.value)?.jobs
      ? asRecord(asRecord(currentData.value)?.jobs)?.confirmation_target
      : undefined,
    `${props.projectId}/batch-jobs`,
  )
}

function createBatchJobAction(): void {
  const reason = requireReason()
  if (!reason) return
  const projectId = props.projectId
  if (!projectId) return
  const episodeIds = form.batchEpisodeIds
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean)
  if (episodeIds.length === 0) {
    failForm('episode ids are required')
    return
  }
  const configVersion = form.batchConfigVersion.trim()
  if (!configVersion) {
    failForm('batch config version is required')
    return
  }
  const target = batchCollectionTarget()
  const extra: Record<string, unknown> = {
    episode_ids: episodeIds,
    config_version: configVersion,
  }
  if (form.batchJobId.trim()) extra.job_id = form.batchJobId.trim()
  requestAction({
    action: 'create_batch_job',
    target,
    summary: `Create batch job for ${episodeIds.length} episode(s)`,
    impact: 'The batch job is queued or paused according to recorded budget and GPU admission; no executor result is fabricated.',
    reason,
    refresh: ['batch'],
    execute: () =>
      createBatchJob(
        projectId,
        buildWritePayload('create_batch_job', target, { reason, extra }),
      ),
  })
}

function batchJobTarget(action: string): string | null {
  const jobId = form.batchJobId.trim()
  if (!jobId) {
    failForm('batch job id is required')
    return null
  }
  return `${props.projectId}/batch-jobs/${jobId}`
}

function resumeBatchJobAction(): void {
  const reason = requireReason()
  if (!reason) return
  const projectId = props.projectId
  if (!projectId) return
  const target = batchJobTarget('resume_batch_job')
  if (!target) return
  requestAction({
    action: 'resume_batch_job',
    target,
    summary: `Resume batch job ${form.batchJobId.trim()}`,
    impact: 'Unfinished episodes resume while completed items are skipped; duplicate billing is prevented.',
    reason,
    refresh: ['batch'],
    execute: () =>
      resumeBatchJob(
        projectId,
        form.batchJobId.trim(),
        buildWritePayload('resume_batch_job', target, { reason }),
      ),
  })
}

function continueBatchJobAction(): void {
  const reason = requireReason()
  if (!reason) return
  const projectId = props.projectId
  if (!projectId) return
  const target = batchJobTarget('continue_batch_job')
  if (!target) return
  let estimate: number | null = null
  if (form.batchAcceptedEstimate.trim()) {
    estimate = validNumber(form.batchAcceptedEstimate, 'accepted estimate')
    if (estimate === null) return
  }
  if (estimate === null) {
    failForm('accepted estimate is required before continuing a paused batch')
    return
  }
  requestAction({
    action: 'continue_batch_job',
    target,
    summary: `Continue paused batch job ${form.batchJobId.trim()} with accepted estimate ${estimate}`,
    impact: 'The explicit accepted estimate is recorded in the audit and checked before remaining episodes continue.',
    reason,
    acceptedEstimate: estimate,
    refresh: ['batch'],
    execute: () =>
      continueBatchJob(
        projectId,
        form.batchJobId.trim(),
        buildWritePayload('continue_batch_job', target, {
          reason,
          acceptedEstimate: estimate,
        }),
      ),
  })
}

function cancelBatchJobAction(): void {
  const reason = requireReason()
  if (!reason) return
  const projectId = props.projectId
  if (!projectId) return
  const target = batchJobTarget('cancel_batch_job')
  if (!target) return
  requestAction({
    action: 'cancel_batch_job',
    target,
    summary: `Cancel batch job ${form.batchJobId.trim()}`,
    impact: 'The batch job reaches a cancelled terminal state and in-flight recorded results are retained.',
    reason,
    refresh: ['batch'],
    execute: () =>
      cancelBatchJob(
        projectId,
        form.batchJobId.trim(),
        buildWritePayload('cancel_batch_job', target, { reason }),
      ),
  })
}

function changeAuthorizationAction(): void {
  const reason = requireReason()
  if (!reason) return
  const projectId = props.projectId
  if (!projectId) return
  const delivery = asRecord(currentData.value) ?? {}
  const target = textValue(
    asRecord(delivery.authorization)?.confirmation_target,
    `${projectId}/delivery/authorization`,
  )
  requestAction({
    action: 'change_delivery_authorization',
    target,
    summary: `Set graded delivery authorization to ${form.deliveryGrade}`,
    impact: 'Only administrators can change the grade; the previous and new grade are recorded in the server audit and graded access applies immediately.',
    reason,
    refresh: ['delivery'],
    execute: () =>
      updateDeliveryAuthorization(projectId, {
        ...buildWritePayload('change_delivery_authorization', target, {
          reason,
          extra: { grade: form.deliveryGrade },
        }),
        grade: form.deliveryGrade,
      }),
  })
}

function assemblePackageAction(): void {
  const reason = requireReason()
  if (!reason) return
  const projectId = props.projectId
  if (!projectId) return
  const delivery = asRecord(currentData.value) ?? {}
  const target = textValue(
    asRecord(delivery.package)?.confirmation_target,
    `${projectId}/delivery/package`,
  )
  requestAction({
    action: 'assemble_delivery_package',
    target,
    summary: 'Assemble the delivery package from recorded required members',
    impact: 'Missing required members keep the package blocked with HTTP 409; a complete package records its manifest digest and server audit.',
    reason,
    refresh: ['delivery'],
    execute: () =>
      assembleDeliveryPackage(
        projectId,
        buildWritePayload('assemble_delivery_package', target, { reason }),
      ),
  })
}

watch(
  [() => props.projectId, () => props.episodeIndex],
  async () => {
    await nextTick()
    await loadSection(activeSection.value)
  },
  { immediate: true },
)

watch(activeSection, (section) => {
  void ensureSection(section)
})
</script>

<style scoped>
.governance-reason {
  margin-left: 8px;
  color: #64748b;
  font-size: 12px;
}
.governance-field {
  display: grid;
  gap: 4px;
}
.governance-hint {
  color: #64748b;
}
</style>
