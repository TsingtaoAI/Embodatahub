<template>
  <Card size="small" class="dense-annotation-panel" title="Dense annotation & long episodes">
    <Space direction="vertical" size="middle" style="width: 100%">
      <Card size="small" title="Object states and target frames">
        <Spin v-if="timelineLoading" />
        <Alert
          v-else-if="timelineError"
          type="error"
          show-icon
          :message="`Failed to load dense annotation: ${timelineError}`"
        >
          <template #action>
            <Button size="small" @click="loadAll">Retry</Button>
          </template>
        </Alert>
        <template v-else-if="dense">
          <Space wrap>
            <Tag :color="statusColor(dense.status)">{{ dense.status }}</Tag>
            <Tag>object_states: {{ dense.statuses?.object_states ?? 'unavailable' }}</Tag>
            <Tag>target_frames: {{ dense.statuses?.target_frames ?? 'unavailable' }}</Tag>
            <Tag>multimodal_evidence: {{ dense.statuses?.multimodal_evidence ?? 'unavailable' }}</Tag>
          </Space>
          <Table
            v-if="objectRows.length > 0"
            size="small"
            :pagination="false"
            :columns="objectColumns"
            :data-source="objectRows"
            row-key="object_id"
          />
          <Empty v-else description="No dense object state is recorded" />
        </template>
        <Empty v-else description="No label timeline is recorded" />
      </Card>

      <Card size="small" title="Long episode window plan and processing state">
        <Spin v-if="windowsLoading" />
        <Alert
          v-else-if="windowsError"
          type="error"
          show-icon
          :message="`Failed to load label windows: ${windowsError}`"
        >
          <template #action>
            <Button size="small" @click="loadAll">Retry</Button>
          </template>
        </Alert>
        <template v-else-if="windows">
          <Alert
            v-if="windows.status === 'unavailable'"
            type="warning"
            show-icon
            :message="`Window plan unavailable: ${windows.reason ?? 'no reason recorded'}`"
          />
          <Descriptions
            bordered
            size="small"
            :column="1"
            :items="windowSummaryItems"
          />
          <Table
            v-if="windowRows.length > 0"
            size="small"
            :pagination="false"
            :columns="windowColumns"
            :data-source="windowRows"
            row-key="window_id"
          >
            <template #bodyCell="{ column, record }">
              <template v-if="column.key === 'status'">
                <Tag :color="statusColor(String(record.status))">
                  {{ record.status }}
                </Tag>
                <span v-if="record.processingReason" class="dense-reason">
                  {{ record.processingReason }}
                </span>
              </template>
            </template>
          </Table>
          <Empty v-else description="No window plan is recorded" />
        </template>
        <Empty v-else description="No window plan is recorded" />
      </Card>

      <Card size="small" title="Subgoal report">
        <Spin v-if="subgoalsLoading" />
        <Alert
          v-else-if="subgoalsError"
          type="error"
          show-icon
          :message="`Failed to load subgoal report: ${subgoalsError}`"
        >
          <template #action>
            <Button size="small" @click="loadAll">Retry</Button>
          </template>
        </Alert>
        <template v-else-if="subgoals">
          <Alert
            v-if="subgoals.status === 'unavailable'"
            type="warning"
            show-icon
            :message="`Subgoal report unavailable: ${subgoals.reason ?? 'no reason recorded'}`"
          />
          <Descriptions
            bordered
            size="small"
            :column="1"
            :items="subgoalSummaryItems"
          />
          <Table
            v-if="subgoalRows.length > 0"
            size="small"
            :pagination="false"
            :columns="subgoalColumns"
            :data-source="subgoalRows"
            row-key="name"
          >
            <template #bodyCell="{ column, record }">
              <template v-if="column.key === 'completion_status'">
                <Tag :color="statusColor(String(record.completion_status))">
                  {{ record.completion_status }}
                </Tag>
              </template>
              <template v-if="column.key === 'evaluation_status'">
                <Tag :color="statusColor(String(record.evaluation_status))">
                  {{ record.evaluation_status }}
                </Tag>
              </template>
            </template>
          </Table>
          <Empty v-else description="No subgoal is recorded" />
        </template>
        <Empty v-else description="No subgoal report is recorded" />
      </Card>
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
  Tag,
} from 'antdv-next'
import type { DescriptionsItemType } from 'antdv-next'
import { computed, onUnmounted, reactive, ref, watch } from 'vue'
import {
  getLabelWindows,
  getSubgoalReport,
  type LabelWindowsResponse,
  type SubgoalReportResponse,
} from '../../api/governance'
import { getLabelTimeline } from '../../api/labelTimeline'

const props = defineProps<{
  projectId: string | null
  episodeIndex: number | null
}>()

interface DenseObject {
  object_id: string
  category?: string | null
  transitions: Array<Record<string, unknown>>
  first_target_frame?: Record<string, unknown>
  final_result_frame?: Record<string, unknown>
}

interface DenseFields {
  status: string
  statuses?: Record<string, string>
  objects?: DenseObject[]
}

const timelineLoading = ref(false)
const timelineError = ref<string | null>(null)
const dense = ref<DenseFields | null>(null)
const windowsLoading = ref(false)
const windowsError = ref<string | null>(null)
const windows = ref<LabelWindowsResponse | null>(null)
const subgoalsLoading = ref(false)
const subgoalsError = ref<string | null>(null)
const subgoals = ref<SubgoalReportResponse | null>(null)

let sequence = 0
let controller: AbortController | null = null

const statusColorMap: Record<string, string> = {
  recorded: 'green',
  confirmed: 'green',
  completed: 'green',
  pass: 'green',
  achieved: 'green',
  not_recorded: 'default',
  not_evaluated: 'default',
  pending: 'blue',
  indeterminate: 'orange',
  partial: 'orange',
  unavailable: 'red',
  blocked: 'red',
  failed: 'red',
  failed_status: 'red',
}

function statusColor(status: string): string {
  return statusColorMap[status] ?? 'default'
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null
}

function pretty(value: unknown, fallback = 'unavailable'): string {
  if (value === null || value === undefined || value === '') return fallback
  if (typeof value === 'string') return value
  try {
    return JSON.stringify(value)
  } catch {
    return String(value)
  }
}

function formatFrame(frame: unknown): string {
  const item = asRecord(frame)
  if (!item) return 'unavailable'
  const status = pretty(item.status)
  const value = item.frame
  const reason =
    typeof item.reason === 'string' && item.reason
      ? item.reason
      : typeof item.limitation === 'string' && item.limitation
        ? item.limitation
        : null
  const frameText = value === null || value === undefined ? 'frame unavailable' : `frame ${value}`
  return `${status} · ${frameText}${reason ? ` · ${reason}` : ''}`
}

function transitionText(transitions: Array<Record<string, unknown>>): string {
  if (transitions.length === 0) return 'not_recorded'
  return transitions
    .map((item) => {
      const status = pretty(item.status)
      const from = typeof item.from_state === 'string' ? item.from_state : 'unavailable'
      const to = typeof item.to_state === 'string' ? item.to_state : 'unavailable'
      const reason =
        typeof item.indeterminate_reason === 'string' && item.indeterminate_reason
          ? ` (${item.indeterminate_reason})`
          : typeof item.limitation === 'string' && item.limitation && status === 'indeterminate'
            ? ` (${item.limitation})`
            : ''
      return `${status}: ${from} -> ${to}${reason}`
    })
    .join('; ')
}

const objectColumns = [
  { title: 'Object', dataIndex: 'object_id', key: 'object_id' },
  { title: 'Category', dataIndex: 'category', key: 'category' },
  { title: 'Transitions', dataIndex: 'transitionsText', key: 'transitionsText' },
  { title: 'First target frame', dataIndex: 'firstFrameText', key: 'firstFrameText' },
  { title: 'Final result frame', dataIndex: 'finalFrameText', key: 'finalFrameText' },
]

const objectRows = computed(() =>
  (dense.value?.objects ?? []).map((item) => ({
    object_id: item.object_id,
    category: pretty(item.category, 'unavailable'),
    transitionsText: transitionText(item.transitions ?? []),
    firstFrameText: formatFrame(item.first_target_frame),
    finalFrameText: formatFrame(item.final_result_frame),
  })),
)

const windowColumns = [
  { title: 'Window', dataIndex: 'window_id', key: 'window_id' },
  { title: 'Frames', dataIndex: 'framesText', key: 'framesText' },
  { title: 'Processing', key: 'status' },
  { title: 'Attempt', dataIndex: 'attemptText', key: 'attemptText' },
  { title: 'Cost', dataIndex: 'costText', key: 'costText' },
  { title: 'Cost status', dataIndex: 'costStatus', key: 'costStatus' },
]

const windowRows = computed(() =>
  (windows.value?.windows ?? []).map((item) => {
    const processing = asRecord(item.processing) ?? {}
    return {
      window_id: pretty(item.window_id),
      framesText: `${pretty(item.start_frame)}-${pretty(item.end_frame)} (${pretty(item.frame_count, 'unavailable')})`,
      status: pretty(processing.status),
      processingReason: pretty(processing.reason ?? processing.failure_reason, ''),
      attemptText:
        processing.attempt === null || processing.attempt === undefined
          ? 'unavailable'
          : String(processing.attempt),
      costText:
        processing.cost === null || processing.cost === undefined
          ? 'unavailable'
          : String(processing.cost),
      costStatus: pretty(processing.cost_status),
    }
  }),
)

const windowSummaryItems = computed<DescriptionsItemType[]>(() => {
  const value = windows.value
  if (!value) return []
  const stitching = asRecord(value.stitching) ?? {}
  const cost = asRecord(value.cost_records) ?? {}
  return [
    { key: 'status', label: 'Plan status', content: pretty(value.status) },
    ...(value.reason ? [{ key: 'reason', label: 'Reason', content: String(value.reason) }] : []),
    { key: 'planned', label: 'Planned windows', content: pretty(value.planned_windows) },
    { key: 'frame_count', label: 'Episode frames', content: pretty(value.frame_count) },
    { key: 'fps', label: 'FPS', content: pretty(value.fps) },
    {
      key: 'settings',
      label: 'Window / overlap (s)',
      content: `${pretty(value.window_seconds)} / ${pretty(value.overlap_seconds)}`,
    },
    {
      key: 'stitching',
      label: 'Stitching',
      content: `${pretty(stitching.status)} · contiguous: ${pretty(stitching.contiguous)} · gaps: ${pretty(stitching.gaps)} · overlaps: ${pretty(stitching.overlaps)}`,
    },
    {
      key: 'cost',
      label: 'Recorded window cost',
      content: `${pretty(cost.status)} · total: ${pretty(cost.total)}`,
    },
  ]
})

const subgoalColumns = [
  { title: 'Subgoal', dataIndex: 'name', key: 'name' },
  { title: 'Completion', key: 'completion_status' },
  { title: 'Evaluation', key: 'evaluation_status' },
  { title: 'Execution quality', dataIndex: 'qualityText', key: 'qualityText' },
  { title: 'Completion score', dataIndex: 'completionText', key: 'completionText' },
  { title: 'Limitation', dataIndex: 'limitation', key: 'limitation' },
]

const subgoalRows = computed(() =>
  (subgoals.value?.subgoals ?? []).map((item) => {
    const record = asRecord(item) ?? {}
    return {
      name: pretty(record.name),
      completion_status: pretty(record.completion_status),
      evaluation_status: pretty(record.execution_quality_status ?? 'not_evaluated'),
      qualityText:
        record.execution_quality === null || record.execution_quality === undefined
          ? 'not_evaluated'
          : String(record.execution_quality),
      completionText:
        record.completion === null || record.completion === undefined
          ? 'not_evaluated'
          : String(record.completion),
      limitation: pretty(
        record.evaluation_limitation ?? record.limitation,
        'unavailable',
      ),
    }
  }),
)

const subgoalSummaryItems = computed<DescriptionsItemType[]>(() => {
  const value = subgoals.value
  if (!value) return []
  return [
    { key: 'status', label: 'Report status', content: pretty(value.status) },
    ...(value.reason ? [{ key: 'reason', label: 'Reason', content: String(value.reason) }] : []),
    { key: 'total', label: 'Total subgoals', content: pretty(value.total_subgoals) },
    { key: 'evaluated', label: 'Evaluated subgoals', content: pretty(value.evaluated_subgoals) },
    {
      key: 'unevaluated',
      label: 'Unevaluated subgoals',
      content:
        value.unevaluated_subgoals && value.unevaluated_subgoals.length > 0
          ? value.unevaluated_subgoals.join(', ')
          : 'none',
    },
    {
      key: 'counts',
      label: 'Completion status counts',
      content: pretty(value.completion_status_counts),
    },
    {
      key: 'quality',
      label: 'Aggregate execution quality',
      content: `${pretty(value.aggregate_execution_quality)}${value.aggregate_execution_quality_limitation ? ` · ${value.aggregate_execution_quality_limitation}` : ''}`,
    },
    {
      key: 'completion',
      label: 'Aggregate completion',
      content: `${pretty(value.aggregate_completion)}${value.aggregate_completion_limitation ? ` · ${value.aggregate_completion_limitation}` : ''}`,
    },
    {
      key: 'results',
      label: 'Subgoal results artifact',
      content: `${pretty(value.results_status)}${value.results_reason ? ` · ${value.results_reason}` : ''}`,
    },
  ]
})

function resetState(): void {
  timelineLoading.value = false
  timelineError.value = null
  dense.value = null
  windowsLoading.value = false
  windowsError.value = null
  windows.value = null
  subgoalsLoading.value = false
  subgoalsError.value = null
  subgoals.value = null
}

function failureMessage(error: unknown): string {
  return error instanceof Error && error.message ? error.message : String(error)
}

function isAborted(error: unknown): boolean {
  return (
    (error instanceof DOMException && error.name === 'AbortError') ||
    (error instanceof Error && error.name === 'AbortError')
  )
}

async function loadAll(): Promise<void> {
  const projectId = props.projectId
  const episodeIndex = props.episodeIndex
  const current = ++sequence
  controller?.abort()
  if (!projectId || episodeIndex === null) {
    controller = null
    timelineLoading.value = false
    windowsLoading.value = false
    subgoalsLoading.value = false
    timelineError.value = null
    windowsError.value = null
    subgoalsError.value = null
    dense.value = null
    windows.value = null
    subgoals.value = null
    return
  }
  controller = new AbortController()
  const signal = controller.signal
  timelineLoading.value = true
  timelineError.value = null
  windowsLoading.value = true
  windowsError.value = null
  subgoalsLoading.value = true
  subgoalsError.value = null

  const timelineTask = getLabelTimeline(projectId, episodeIndex, { signal })
    .then((timeline) => {
      if (current !== sequence) return
      const view = asRecord(timeline)
      dense.value = view ? (asRecord(view.dense_fields) as DenseFields | null) : null
    })
    .catch((error) => {
      if (current !== sequence || isAborted(error)) return
      timelineError.value = failureMessage(error)
    })
    .finally(() => {
      if (current === sequence) timelineLoading.value = false
    })

  const windowsTask = getLabelWindows(projectId, episodeIndex, { signal })
    .then((response) => {
      if (current !== sequence) return
      windows.value = response
    })
    .catch((error) => {
      if (current !== sequence || isAborted(error)) return
      windowsError.value = failureMessage(error)
    })
    .finally(() => {
      if (current === sequence) windowsLoading.value = false
    })

  const subgoalTask = getSubgoalReport(projectId, episodeIndex, { signal })
    .then((response) => {
      if (current !== sequence) return
      subgoals.value = response
    })
    .catch((error) => {
      if (current !== sequence || isAborted(error)) return
      subgoalsError.value = failureMessage(error)
    })
    .finally(() => {
      if (current === sequence) subgoalsLoading.value = false
    })

  await Promise.allSettled([timelineTask, windowsTask, subgoalTask])
}

watch(
  [() => props.projectId, () => props.episodeIndex],
  () => {
    resetState()
    void loadAll()
  },
  { immediate: true },
)

onUnmounted(() => {
  sequence += 1
  controller?.abort()
})
</script>

<style scoped>
.dense-reason {
  margin-left: 8px;
  color: #64748b;
  font-size: 12px;
}
</style>
