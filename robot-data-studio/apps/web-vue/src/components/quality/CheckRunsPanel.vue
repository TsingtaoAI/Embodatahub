<template>
  <Card size="small" title="Deterministic checks and evidence" class="check-runs-panel">
    <Space direction="vertical" size="small" style="width: 100%">
      <Spin v-if="query.isPending.value" />
      <Alert v-if="query.error.value" type="error" :title="query.error.value.message" />
      <template v-if="query.data.value">
        <Alert
          v-for="(issue, index) in contradictions"
          :key="`${issue.stage_id}-${index}`"
          type="warning"
          show-icon
          :message="`${issue.stage_id}: aggregate ${issue.stored_status}, expected ${issue.expected_status}`"
          :description="`Counts: ${JSON.stringify(issue.status_counts)}. Reasons: ${(issue.reasons ?? []).join(', ') || 'not recorded'}`"
        />
        <template v-for="run in query.data.value.runs" :key="run.run_id">
          <Card size="small" :title="`Run ${run.run_id}`">
            <Alert
              v-if="run.status !== 'available'"
              type="warning"
              show-icon
              :message="run.status"
              :description="run.reason || 'No reason recorded'"
            />
            <template v-else>
              <Table
                v-if="run.checks.length"
                size="small"
                :pagination="false"
                :columns="checkColumns"
                :data-source="checkRows(run.checks)"
                row-key="key"
              />
              <Empty v-else description="No checks recorded" />
              <Table
                v-if="run.events.length"
                size="small"
                :pagination="false"
                :columns="eventColumns"
                :data-source="eventRows(run.events)"
                row-key="key"
              >
                <template #bodyCell="{ column, record }">
                  <template v-if="column.key === 'evidence'">
                    <Button type="link" size="small" @click="emit('select', record.selection)">
                      {{ record.summary }}
                    </Button>
                  </template>
                </template>
              </Table>
              <Empty v-else description="No events recorded" />
            </template>
          </Card>
        </template>
        <Empty v-if="query.data.value.runs.length === 0" description="No check runs recorded" />
      </template>
    </Space>
  </Card>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { Alert, Button, Card, Empty, Space, Spin, Table } from 'antdv-next'
import { getEpisodeCheckRuns, type FilterSummary } from '../../api'
import type { EvidenceSelection } from './evidenceSelection'
import { selectionFromNormalizedEvent } from './evidenceSelection'
import type { NormalizedEventEntry } from '../../api'

const props = defineProps<{
  projectId: string
  episodeIndex: number
  filterSummary?: FilterSummary | null
}>()
const emit = defineEmits<{ select: [selection: EvidenceSelection] }>()

const query = useQuery({
  queryKey: computed(() => ['check-runs', props.projectId, props.episodeIndex]),
  queryFn: ({ signal }) => getEpisodeCheckRuns(props.projectId, props.episodeIndex, signal),
})

const contradictions = computed(() =>
  (props.filterSummary?.consistency?.inconsistencies ?? []) as Array<{
    stage_id: string
    stored_status: string
    expected_status: string
    status_counts: Record<string, number>
    reasons?: string[]
  }>,
)

const checkColumns = [
  { title: 'Check', dataIndex: 'check_id', key: 'check_id' },
  { title: 'Status', dataIndex: 'status', key: 'status' },
  { title: 'Confidence', dataIndex: 'confidence', key: 'confidence' },
  { title: 'Reason', dataIndex: 'reason', key: 'reason' },
  { title: 'Limitations', dataIndex: 'limitations', key: 'limitations' },
]
const eventColumns = [
  { title: 'Event', dataIndex: 'summary', key: 'evidence' },
  { title: 'Code', dataIndex: 'code', key: 'code' },
  { title: 'Severity', dataIndex: 'severity', key: 'severity' },
  { title: 'Confidence', dataIndex: 'confidence', key: 'confidence' },
  { title: 'Limitations', dataIndex: 'limitation', key: 'limitation' },
  { title: 'Location', dataIndex: 'location', key: 'location' },
]

function checkRows(checks: Array<Record<string, unknown>>) {
  return checks.map((check, index) => ({
    ...check,
    key: `${String(check.check_id ?? 'check')}-${index}`,
    confidence: check.confidence ?? 'not recorded',
    reason: check.reason ?? 'not recorded',
    limitations: Array.isArray(check.limitations) ? check.limitations.join(', ') : 'none recorded',
  }))
}

function eventRows(events: Array<Record<string, unknown>>) {
  return events.map((event, index) => {
    const entry = {
      event,
      original: event,
      notes: [],
    } as unknown as NormalizedEventEntry
    const selection = selectionFromNormalizedEvent(entry)
    selection.original = event
    selection.detail = typeof event.detail === 'string' ? event.detail : null
    const frameEvidence = Array.isArray(event.evidence)
      ? event.evidence.find((item) => item && typeof item === 'object' && 'frame' in item) as Record<string, unknown> | undefined
      : undefined
    const intervalEvidence = Array.isArray(event.evidence)
      ? event.evidence.find((item) => item && typeof item === 'object' && 'start_seconds' in item) as Record<string, unknown> | undefined
      : undefined
    const frame = typeof event.frame === 'number' ? event.frame : frameEvidence?.frame
    const location = typeof frame === 'number'
      ? `frame ${frame}`
      : typeof event.start_seconds === 'number' && typeof event.end_seconds === 'number'
        ? `${event.start_seconds}–${event.end_seconds}s`
        : typeof intervalEvidence?.start_seconds === 'number' && typeof intervalEvidence.end_seconds === 'number'
          ? `${intervalEvidence.start_seconds}–${intervalEvidence.end_seconds}s`
          : 'details only'
    return {
      key: String(event.event_id ?? `${event.code ?? 'event'}-${index}`),
      summary: String(event.summary ?? event.message ?? event.code ?? 'Event'),
      code: String(event.code ?? 'unavailable'),
      severity: String(event.severity ?? 'unavailable'),
      confidence: event.confidence == null ? 'not recorded' : String(event.confidence),
      limitation: String(event.limitation ?? 'none recorded'),
      location,
      selection,
    }
  })
}
</script>
