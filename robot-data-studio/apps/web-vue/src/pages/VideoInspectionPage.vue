<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useMutation, useQuery } from '@tanstack/vue-query'
import { Alert, Button, Drawer, Input, Popover, Progress, Table, Tag } from 'antdv-next'
import type { Translation } from '../i18n'
import VideoUploadDialog from '../components/video/VideoUploadDialog.vue'
import {
  archiveVideoItems,
  createVideoBatch,
  getVideoBatch,
  inspectVideoItem,
  listVideoBatches,
  listVideoMissions,
  listVideoProjects,
  uploadVideo,
  uploadVideoBatchItem,
  type VideoItem,
  type VideoBatchSummary,
  type VideoMissionOption,
  type VideoRun,
} from '../api'

type SelectedVideoFile = {
  uid: string
  name: string
  originFileObj?: File & { uid: string; lastModifiedDate: Date }
} & Partial<File>

type LocalRow = {
  key: string
  relativePath: string
  progress: number
  phase: 'queued' | 'uploading' | 'inspecting' | 'done' | 'failed'
  file?: File
  batchId?: string
  targetProjectUuid?: string
  targetMissionUuid?: string
  archiveStatus?: 'in_progress' | 'archived' | 'failed'
  item?: VideoItem
  error?: string
}

const props = defineProps<{ copy: Translation; projectUuid: string | null; projectName: string }>()
const singleFiles = ref<SelectedVideoFile[]>([])
const folderFiles = ref<SelectedVideoFile[]>([])
const rows = ref<LocalRow[]>([])
const uploadDialogOpen = ref(false)
const search = ref('')
const batchErrors = ref<string[]>([])
const selectedIds = ref<string[]>([])
const folderProgress = ref(0)
const busy = ref(false)
const selectedBatchId = ref<string | undefined>()
const batchSearch = ref('')
const missionsByProject = ref<Record<string, VideoMissionOption[]>>({})
const drawerSize = computed(() => typeof window === 'undefined' ? 1440 : Math.min(1440, window.innerWidth - 24))

const batchHistory = useQuery({
  queryKey: ['video-upload-batches'],
  queryFn: listVideoBatches,
  refetchInterval: (query) => {
    const batches = query.state.data?.batches as VideoBatchSummary[] | undefined
    if (!batches) return 5000
    const hasPendingWork = batches.some(({ inspection_counts: counts }) => counts.queued + counts.running > 0)
    return hasPendingWork ? 2500 : false
  },
})
const filteredBatches = computed(() => {
  const batches = batchHistory.data.value?.batches ?? []
  const term = batchSearch.value.trim().toLowerCase()
  if (!term) return batches
  return batches.filter(({ batch }) =>
    `${batch.display_name} ${batch.uploaded_by}`.toLowerCase().includes(term),
  )
})
const activeBatch = useQuery({
  queryKey: computed(() => ['video-upload-batch', selectedBatchId.value]),
  queryFn: () => getVideoBatch(selectedBatchId.value!),
  enabled: computed(() => Boolean(selectedBatchId.value)),
  refetchInterval: (query) => {
    const detail = query.state.data as Awaited<ReturnType<typeof getVideoBatch>> | undefined
    const hasPendingItems = detail?.items.some((item) => {
      const status = item.latest_run?.status
      return !status || status === 'queued' || status === 'running'
    })
    return hasPendingItems ? 1800 : false
  },
})

watch(
  () => activeBatch.data.value,
  (detail) => {
    if (!detail) return
    rows.value = detail.items.map((item) => {
      const runStatus = item.latest_run?.status
      const phase: LocalRow['phase'] = runStatus === 'failed'
        ? 'failed'
        : runStatus === 'completed'
          ? 'done'
          : 'inspecting'
      return {
        key: item.id,
        relativePath: item.relative_path,
        progress: 100,
        phase,
        batchId: detail.batch.id,
        item,
        error: item.latest_run?.error ?? undefined,
      }
    })
    const assignedProjects = [...new Set(detail.items
      .map((item) => item.archive_project_uuid)
      .filter((uuid): uuid is string => Boolean(uuid)))]
    void Promise.all(assignedProjects.map(loadMissions))
  },
)

const projects = useQuery({ queryKey: ['video-archive-projects'], queryFn: listVideoProjects })
const archiveMutation = useMutation({
  mutationFn: () => archiveVideoItems(selectedIds.value),
  onSuccess: (result) => {
    const byId = new Map(result.results.map((entry) => [entry.item_id, entry]))
    rows.value = rows.value.map((row) => {
      if (!row.item) return row
      const archived = byId.get(row.item.id)
      if (!archived) return row
      return {
        ...row,
        archiveStatus: archived.status,
        error: archived.status === 'failed' ? archived.error ?? props.copy.video.failed : undefined,
        item: {
          ...row.item,
          archive_records: archived.id
            ? [
                ...row.item.archive_records.filter((entry) => entry.id !== archived.id),
                archived as NonNullable<typeof row.item.archive_records>[number],
              ]
            : row.item.archive_records,
        },
      }
    })
    selectedIds.value = []
    void activeBatch.refetch()
    void batchHistory.refetch()
  },
})

const columns = computed(() => [
  { title: props.copy.video.name, dataIndex: 'relativePath', key: 'relativePath', width: 260, ellipsis: true },
  { title: props.copy.video.duration, key: 'duration', width: 90 },
  { title: props.copy.video.fileSize, key: 'fileSize', width: 100 },
  { title: props.copy.video.status, dataIndex: 'phase', key: 'phase', width: 96 },
  { title: props.copy.video.score, dataIndex: 'score', key: 'score', width: 76 },
  { title: props.copy.video.findings, dataIndex: 'findings', key: 'findings', width: 200 },
  { title: props.copy.video.archiveProject, key: 'archiveProject', width: 130 },
  { title: props.copy.video.archiveMission, key: 'archiveMission', width: 130 },
  { title: props.copy.video.archiveStatus, dataIndex: 'archive', key: 'archive', width: 100 },
  { title: props.copy.video.actions, key: 'actions', width: 76 },
])

const batchColumns = computed(() => [
  { title: props.copy.video.batchName, dataIndex: ['batch', 'display_name'], key: 'batchName' },
  { title: props.copy.video.uploadedBy, dataIndex: ['batch', 'uploaded_by'], key: 'uploadedBy', width: 140 },
  { title: props.copy.video.uploadedAt, dataIndex: ['batch', 'created_at'], key: 'uploadedAt', width: 180 },
  { title: props.copy.video.videoCount, dataIndex: 'item_count', key: 'itemCount', width: 100 },
  { title: props.copy.video.inspectionProgress, key: 'inspectionProgress', width: 180 },
  { title: props.copy.video.actions, key: 'openBatch', width: 130 },
])

function batchSummary(record: VideoBatchSummary) {
  const counts = record.inspection_counts
  const waiting = counts.queued + counts.running
  if (waiting) return `${waiting} ${props.copy.video.processing}`
  const outcomes = record.outcome_counts
  return `${outcomes.passed} ${props.copy.video.passed} · ${outcomes.review} ${props.copy.video.review} · ${outcomes.excluded} ${props.copy.video.excluded} · ${counts.failed} ${props.copy.video.failed}`
}

function formatDate(value: string) {
  return new Intl.DateTimeFormat('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  }).format(new Date(value))
}

const tableRows = computed(() => rows.value.map((row) => ({
  ...row,
  score: row.item?.latest_run?.score == null ? '—' : `${(row.item.latest_run.score * 100).toFixed(1)}%`,
  findings: summarizeFindings(row.item?.latest_run?.findings ?? []),
  archive: row.item?.archive_records.some((entry) => entry.status === 'archived')
    ? props.copy.video.archived
    : (row.archiveStatus ?? row.item?.archive_records.at(-1)?.status) === 'failed'
      ? props.copy.video.archiveFailed
      : props.copy.video.notArchived,
})))

const selectedCount = computed(() => selectedIds.value.length)
const selectedRowsHaveTargets = computed(() => {
  const selectedRows = rows.value.filter((row) => selectedIds.value.includes(row.key))
  return selectedRows.length > 0 && selectedRows.every((row) =>
    row.item?.archive_project_uuid && row.item.archive_mission_uuid,
  )
})

function summarizeFindings(findings: NonNullable<VideoItem['latest_run']>['findings']) {
  const grouped = new Map<string, VideoRun['findings']>()
  for (const finding of findings) {
    const details = grouped.get(finding.code) ?? []
    details.push(finding)
    grouped.set(finding.code, details)
  }
  return [...grouped.entries()].map(([code, details]) => ({
    code,
    count: details.length,
    details,
    label: props.copy.video.findingLabels[code as keyof typeof props.copy.video.findingLabels] ?? code,
  }))
}

function findingMetric(message: string, code: string, metric: 'value' | 'threshold') {
  const detail = message.startsWith(`${code}: `) ? message.slice(code.length + 2) : message
  const match = detail.match(/value=(.*?),\s*threshold=(.*)$/)
  if (!match) return metric === 'value' ? detail : '—'
  return metric === 'value' ? match[1] : match[2]
}

function formatSeconds(value: number) {
  const minutes = Math.floor(value / 60)
  const seconds = (value % 60).toFixed(1).padStart(4, '0')
  return `${minutes}:${seconds}`
}

function formatFindingTime(start: number, end?: number | null) {
  const startTime = formatSeconds(start)
  return end != null && end > start ? `${startTime}–${formatSeconds(end)}` : startTime
}

function formatVideoDuration(value: number | null | undefined) {
  if (value == null) return '—'
  const totalSeconds = Math.floor(value)
  const hours = Math.floor(totalSeconds / 3600)
  const minutes = Math.floor((totalSeconds % 3600) / 60)
  const seconds = totalSeconds % 60
  return hours > 0
    ? `${hours}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`
    : `${minutes}:${String(seconds).padStart(2, '0')}`
}

function formatFileSize(value: number) {
  if (value < 1024) return `${value} B`
  const units = ['KB', 'MB', 'GB', 'TB']
  let size = value / 1024
  let unitIndex = 0
  while (size >= 1024 && unitIndex < units.length - 1) {
    size /= 1024
    unitIndex += 1
  }
  return `${size.toFixed(1)} ${units[unitIndex]}`
}

const filteredRows = computed(() => {
  const term = search.value.trim().toLowerCase()
  return term ? tableRows.value.filter((row) => row.relativePath.toLowerCase().includes(term)) : tableRows.value
})

const rowSelection = computed(() => ({
  selectedRowKeys: selectedIds.value,
  onChange: (keys: Array<string | number>) => { selectedIds.value = keys.map(String) },
  getCheckboxProps: (record: LocalRow) => ({
    disabled: !record.item?.can_archive
      || !record.item.archive_project_uuid
      || !record.item.archive_mission_uuid
      || record.item.archive_records.some((entry) => entry.status === 'archived'),
  }),
}))

function rawFile(entry: SelectedVideoFile): File | undefined {
  return entry.originFileObj ?? (entry instanceof File ? entry : undefined)
}

async function loadMissions(projectUuid: string) {
  if (missionsByProject.value[projectUuid]) return missionsByProject.value[projectUuid]
  const result = await listVideoMissions(projectUuid)
  missionsByProject.value = { ...missionsByProject.value, [projectUuid]: result.missions }
  return result.missions
}

function projectLabel(projectUuid?: string | null) {
  if (!projectUuid) return props.copy.video.notBound
  return projects.data.value?.projects.find((project) => project.uuid === projectUuid)?.name || projectUuid
}

function missionLabel(projectUuid?: string | null, missionUuid?: string | null) {
  if (!projectUuid || !missionUuid) return props.copy.video.notBound
  return missionsByProject.value[projectUuid]?.find((mission) => mission.uuid === missionUuid)?.name || missionUuid
}

function startUpload(
  type: 'single' | 'folder',
  files: SelectedVideoFile[],
  assignments: Array<{ uid: string; project_uuid: string; mission_uuid: string }>,
) {
  const targetsByUid = new Map(assignments.map((assignment) => [assignment.uid, assignment]))
  if (type === 'single') {
    singleFiles.value = files
    void submitSingle(targetsByUid)
  } else {
    folderFiles.value = files
    void submitFolder(targetsByUid)
  }
}

function qualityLabel(row: LocalRow) {
  if (row.phase === 'failed') return props.copy.video.failed
  if (row.phase === 'uploading') return props.copy.video.uploading
  if (row.phase === 'inspecting') return props.copy.video.inspecting
  const outcome = row.item?.latest_run?.outcome
  if (outcome === 'passed') return props.copy.video.passed
  if (outcome === 'review') return props.copy.video.review
  if (outcome === 'excluded') return props.copy.video.excluded
  return props.copy.video.notInspected
}

async function uploadOne(
  file: File,
  relativePath: string,
  key: string,
  target: { project_uuid: string; mission_uuid: string },
  batchId?: string,
) {
  const update = (value: Partial<LocalRow>) => {
    rows.value = rows.value.map((row) => row.key === key ? { ...row, ...value } : row)
  }
  update({ phase: 'uploading', progress: 0, error: undefined, file, batchId })
  try {
    const response = batchId
      ? await uploadVideoBatchItem(batchId, file, relativePath, target, (progress) => update({ progress }))
      : await uploadVideo(file, target, (progress) => update({ progress }))
    const uploaded = 'item' in response ? response.item : response
    update({ item: uploaded, phase: 'inspecting', progress: 100 })
    if ('batch' in response) void batchHistory.refetch()
  } catch (error) {
    update({ phase: 'failed', error: error instanceof Error ? error.message : String(error) })
  }
}

async function retryRow(key: string) {
  const row = rows.value.find((item) => item.key === key)
  if (!row || busy.value) return
  busy.value = true
  if (row.item) {
    rows.value = rows.value.map((item) => item.key === key ? { ...item, phase: 'inspecting', error: undefined } : item)
    try {
      const inspected = await inspectVideoItem(row.item.id)
      rows.value = rows.value.map((item) => item.key === key ? {
        ...item,
        item: inspected,
        phase: inspected.latest_run?.status === 'failed' ? 'failed' : 'inspecting',
        error: inspected.latest_run?.error ?? undefined,
      } : item)
      void activeBatch.refetch()
    } catch (error) {
      rows.value = rows.value.map((item) => item.key === key ? { ...item, phase: 'failed', error: error instanceof Error ? error.message : String(error) } : item)
    }
  } else if (row.file) {
    if (!row.targetProjectUuid || !row.targetMissionUuid) {
      busy.value = false
      return
    }
    await uploadOne(row.file, row.relativePath, row.key, {
      project_uuid: row.targetProjectUuid,
      mission_uuid: row.targetMissionUuid,
    }, row.batchId)
  }
  busy.value = false
}

async function submitSingle(
  assignments: Map<string, { uid: string; project_uuid: string; mission_uuid: string }>,
) {
  const fileEntry = singleFiles.value[0]
  const file = fileEntry && rawFile(fileEntry)
  if (!file) return
  const assignment = assignments.get(fileEntry.uid)
  if (!assignment) return
  rows.value = [{
    key: fileEntry.uid,
    relativePath: file.name,
    progress: 0,
    phase: 'queued',
    file,
    targetProjectUuid: assignment.project_uuid,
    targetMissionUuid: assignment.mission_uuid,
  }]
  batchErrors.value = []
  busy.value = true
  await uploadOne(file, file.name, fileEntry.uid, assignment)
  busy.value = false
}

async function submitFolder(
  assignments: Map<string, { uid: string; project_uuid: string; mission_uuid: string }>,
) {
  const files = folderFiles.value.flatMap((entry) => {
    const file = rawFile(entry)
    return file ? [{ entry, file }] : []
  })
  if (!files.length) return
  const firstPath = (files[0].file as File & { webkitRelativePath?: string }).webkitRelativePath ?? files[0].file.name
  const folderName = firstPath.split('/')[0] || 'video-batch'
  const work = files.map(({ entry, file }) => {
    const browserPath = (file as File & { webkitRelativePath?: string }).webkitRelativePath
    const relativePath = browserPath?.startsWith(`${folderName}/`) ? browserPath.slice(folderName.length + 1) : file.name
    return { entry, file, relativePath }
  })
  rows.value = work.map(({ entry, file, relativePath }) => {
    const assignment = assignments.get(entry.uid)
    return {
      key: entry.uid,
      relativePath,
      progress: 0,
      phase: 'queued',
      file,
      targetProjectUuid: assignment?.project_uuid,
      targetMissionUuid: assignment?.mission_uuid,
    }
  })
  batchErrors.value = []
  folderProgress.value = 0
  busy.value = true
  try {
    const batch = await createVideoBatch(folderName)
    let cursor = 0
    let finishedBytes = 0
    const totalBytes = Math.max(1, work.reduce((sum, item) => sum + item.file.size, 0))
    const workers = Array.from({ length: Math.min(2, work.length) }, async () => {
      while (cursor < work.length) {
        const current = cursor++
        const item = work[current]
        const assignment = assignments.get(item.entry.uid)
        if (!assignment) {
          rows.value = rows.value.map((row) => row.key === item.entry.uid
            ? { ...row, phase: 'failed', error: props.copy.video.archiveTargetRequired }
            : row)
          continue
        }
        await uploadOne(item.file, item.relativePath, item.entry.uid, assignment, batch.id)
        finishedBytes += item.file.size
        folderProgress.value = Math.round(finishedBytes / totalBytes * 100)
      }
    })
    await Promise.all(workers)
    void batchHistory.refetch()
    const failed = rows.value.filter((row) => row.phase === 'failed')
    batchErrors.value = failed.map((row) => `${row.relativePath}: ${row.error ?? props.copy.video.failed}`)
  } catch (error) {
    batchErrors.value = [error instanceof Error ? error.message : String(error)]
  } finally {
    busy.value = false
  }
}

function openBatch(batchId: string) {
  selectedBatchId.value = batchId
  selectedIds.value = []
  batchErrors.value = []
  search.value = ''
}

function closeBatch() {
  selectedBatchId.value = undefined
  selectedIds.value = []
}
</script>

<template>
  <section class="video-inspection-page">
    <div class="batch-history-panel">
      <div class="batch-history-heading">
        <div>
          <h3>{{ copy.video.batchHistoryTitle }}</h3>
          <p>{{ copy.video.batchHistoryDescription }}</p>
        </div>
        <div class="history-actions">
          <Input
            v-model:value="batchSearch"
            class="search-input"
            :placeholder="copy.video.searchBatch"
            allow-clear
          />
          <Button type="primary" :disabled="busy" @click="uploadDialogOpen = true">
            {{ copy.video.uploadVideo }}
          </Button>
          <Button :loading="batchHistory.isFetching.value" @click="batchHistory.refetch()">
            {{ copy.video.refresh }}
          </Button>
        </div>
      </div>
      <Table
        v-if="filteredBatches.length"
        class="batch-history-table"
        size="small"
        :columns="batchColumns"
        :data-source="filteredBatches"
        :row-key="(record) => record.batch.id"
        :pagination="{ pageSize: 5, size: 'small' }"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.key === 'uploadedAt'">
            {{ formatDate(record.batch.created_at) }}
          </template>
          <template v-else-if="column.key === 'inspectionProgress'">
            {{ batchSummary(record) }}
          </template>
          <template v-else-if="column.key === 'itemCount'">
            {{ record.item_count }} {{ copy.video.videoCount }}
            <span v-if="record.file_issue_count" class="muted-value">
              · {{ record.file_issue_count }} {{ copy.video.fileIssues }}
            </span>
          </template>
          <template v-else-if="column.key === 'openBatch'">
            <Button type="link" size="small" @click="openBatch(record.batch.id)">
              {{ copy.video.viewResults }}
            </Button>
          </template>
        </template>
      </Table>
      <div v-else class="batch-history-empty">
        {{ batchSearch ? copy.video.noMatchingBatches : copy.video.noUploadHistory }}
      </div>
    </div>

    <Drawer
      :open="Boolean(selectedBatchId)"
      :title="copy.video.resultsTitle"
      :size="drawerSize"
      :destroy-on-hidden="false"
      @close="closeBatch"
    >
      <div class="results-panel">
        <div class="results-heading">
          <div>
            <p>
              {{ selectedBatchId ? activeBatch.data.value?.batch.display_name : copy.video.resultsDescription }}
              <span v-if="selectedBatchId && activeBatch.data.value">
                · {{ activeBatch.data.value.batch.uploaded_by }} · {{ formatDate(activeBatch.data.value.batch.created_at) }}
              </span>
            </p>
          </div>
          <div class="results-actions">
            <Input v-model:value="search" class="search-input" :placeholder="copy.video.searchVideo" allow-clear />
          </div>
        </div>

        <Alert class="workflow-hint" type="info" :show-icon="false">
          {{ copy.video.workflowHint }}
        </Alert>
        <Alert
          v-if="activeBatch.error.value"
          type="error"
          :title="activeBatch.error.value instanceof Error ? activeBatch.error.value.message : String(activeBatch.error.value)"
        />

        <div class="archive-section">
          <div class="archive-intro">
            <strong>{{ copy.video.archiveTargetTitle }}</strong>
            <span>{{ copy.video.archiveTargetDescription }}</span>
          </div>
          <div class="archive-controls">
            <Button
              type="primary"
              :disabled="!selectedRowsHaveTargets"
              :loading="archiveMutation.isPending.value"
              @click="archiveMutation.mutate()"
            >
              {{ copy.video.archive }} ({{ selectedCount }})
            </Button>
          </div>
        </div>
        <Alert v-if="archiveMutation.error.value" type="error" :title="archiveMutation.error.value.message" />
        <Alert v-if="batchErrors.length" type="warning" :title="batchErrors.join('；')" />
        <Alert
          v-for="issue in activeBatch.data.value?.batch.file_issues ?? []"
          :key="`${issue.relative_path}:${issue.created_at}`"
          type="warning"
          :title="`${issue.relative_path}: ${issue.message}`"
        />
        <Alert v-for="row in rows.filter((item) => item.error)" :key="row.key" type="error" :title="`${row.relativePath}: ${row.error}`" />

        <Progress v-if="busy && folderFiles.length" :percent="folderProgress" />
        <Table
          v-if="tableRows.length"
          class="results-table"
          :columns="columns"
          :data-source="filteredRows"
          :row-selection="rowSelection"
          :row-key="'key'"
          :scroll="{ x: 1306 }"
          :pagination="{ pageSize: 20 }"
        >
          <template #bodyCell="{ column, record }">
            <template v-if="column.key === 'relativePath'">
              <span class="video-path" :title="record.relativePath">{{ record.relativePath }}</span>
            </template>
            <template v-else-if="column.key === 'duration'">
              {{ formatVideoDuration(record.item?.duration_seconds) }}
            </template>
            <template v-else-if="column.key === 'fileSize'">
              {{ record.item ? formatFileSize(record.item.size_bytes) : '—' }}
            </template>
            <template v-if="column.key === 'phase'">
              <Tag :color="record.item?.latest_run?.outcome === 'passed' ? 'green' : record.item?.latest_run?.outcome === 'review' ? 'orange' : record.phase === 'failed' ? 'red' : 'default'">
                {{ qualityLabel(record) }}
              </Tag>
            </template>
            <template v-else-if="column.key === 'findings'">
              <span v-if="!record.findings.length" class="muted-value">—</span>
              <div v-else class="finding-list">
                <Popover
                  v-for="finding in record.findings"
                  :key="finding.code"
                  trigger="click"
                  placement="left"
                >
                  <template #content>
                    <div class="finding-popover">
                      <strong>{{ finding.label }} · {{ finding.count }}</strong>
                      <ol class="finding-details">
                        <li
                          v-for="(detail, index) in finding.details.slice(0, 8)"
                          :key="`${detail.frame}:${detail.start_seconds}:${index}`"
                        >
                          <div class="finding-location">
                            <span v-if="detail.start_seconds != null">
                              {{ copy.video.findingTime }} {{ formatFindingTime(detail.start_seconds, detail.end_seconds) }}
                            </span>
                            <span v-if="detail.frame != null">
                              {{ copy.video.findingFrame }} {{ detail.frame }}
                            </span>
                          </div>
                          <div>{{ copy.video.findingValue }}：{{ findingMetric(detail.message, detail.code, 'value') }}</div>
                          <div>{{ copy.video.findingThreshold }}：{{ findingMetric(detail.message, detail.code, 'threshold') }}</div>
                        </li>
                      </ol>
                      <p v-if="finding.count > 8" class="finding-more">
                        {{ copy.video.moreFindingDetails(finding.count - 8) }}
                      </p>
                    </div>
                  </template>
                  <Tag :color="finding.code === 'bad_frame' || finding.code === 'freeze' ? 'red' : 'orange'">
                    {{ finding.label }}<span v-if="finding.count > 1"> ×{{ finding.count }}</span>
                  </Tag>
                </Popover>
              </div>
            </template>
            <template v-else-if="column.key === 'archiveProject'">
              <span class="destination-label" :title="record.item?.archive_project_uuid ?? undefined">
                {{ projectLabel(record.item?.archive_project_uuid) }}
              </span>
            </template>
            <template v-else-if="column.key === 'archiveMission'">
              <span class="destination-label" :title="record.item?.archive_mission_uuid ?? undefined">
                {{ missionLabel(record.item?.archive_project_uuid, record.item?.archive_mission_uuid) }}
              </span>
            </template>
            <template v-else-if="column.key === 'progress'">
              <Progress :percent="record.progress" :show-info="true" />
            </template>
            <template v-else-if="column.key === 'actions'">
              <Button v-if="record.phase === 'failed'" size="small" :disabled="busy" @click="retryRow(record.key)">
                {{ copy.video.retry }}
              </Button>
            </template>
          </template>
        </Table>
        <div v-else class="empty-state">
          <strong>{{ activeBatch.isFetching.value ? copy.video.loadingBatch : copy.video.batchHasNoVideos }}</strong>
          <span>{{ activeBatch.isFetching.value ? copy.video.loadingBatchDescription : copy.video.batchEmptyDescription }}</span>
        </div>
        </div>
    </Drawer>
    <VideoUploadDialog v-model:open="uploadDialogOpen" :busy="busy" :copy="copy" @submit="startUpload" />
    <p v-if="props.projectUuid" class="host-context">{{ props.copy.video.project }}: {{ props.projectName || props.projectUuid }}</p>
  </section>
</template>

<style scoped>
.video-inspection-page {
  display: grid;
  gap: 12px;
  padding: 16px 20px 24px;
  color: #202124;
}

.archive-controls,
.results-heading,
.results-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}

.search-input {
  width: 240px;
}

.history-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
}

.results-panel {
  display: grid;
  align-content: start;
  gap: 12px;
  padding: 0;
}

.batch-history-panel {
  display: grid;
  gap: 10px;
}

.batch-history-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.batch-history-heading h3 {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
}

.batch-history-heading p {
  margin: 4px 0 0;
  color: #778092;
  font-size: 12px;
}

.batch-history-empty {
  padding: 16px 0 4px;
  color: #858b99;
  font-size: 13px;
  text-align: center;
}

.batch-history-table {
  overflow: hidden;
}

.results-heading {
  justify-content: space-between;
}

.results-heading h3 {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
}

.results-heading p {
  margin: 4px 0 0;
  color: #778092;
  font-size: 12px;
}

.results-actions {
  flex-wrap: nowrap;
}

.workflow-hint {
  margin: 0;
}

.archive-section {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px 24px;
  padding: 12px 14px;
  border: 1px solid #eceef3;
  border-radius: 6px;
  background: #fafbfc;
}

.archive-intro {
  display: grid;
  gap: 4px;
}

.archive-intro strong {
  font-size: 13px;
  font-weight: 600;
}

.archive-intro span,
.muted-value {
  color: #778092;
  font-size: 12px;
}

.archive-controls :deep(.ant-select) {
  min-width: 180px;
}

.results-table {
  overflow: hidden;
  border: 1px solid #eceef3;
  border-radius: 6px;
}

.results-table :deep(.ant-table-cell) {
  overflow-wrap: anywhere;
}

.empty-state {
  display: flex;
  min-height: 220px;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  color: #858b99;
  font-size: 13px;
}

.empty-state strong {
  color: #333b49;
  font-size: 15px;
}

.finding-list {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.finding-list :deep(.ant-tag) {
  margin-inline-end: 0;
  cursor: pointer;
}

.finding-popover {
  max-width: 420px;
  font-size: 12px;
}

.finding-details {
  display: grid;
  gap: 10px;
  max-height: 320px;
  overflow-y: auto;
  margin: 10px 0 0;
  padding-left: 20px;
}

.finding-details li {
  padding-left: 2px;
}

.finding-location {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 12px;
  margin-bottom: 3px;
  color: #778092;
}

.finding-more {
  margin: 8px 0 0;
  color: #778092;
}

.video-path {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.destination-label {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.host-context {
  margin: 0;
  color: #6b7280;
  font-size: 12px;
}

@media (max-width: 760px) {
  .video-inspection-page {
    padding: 12px;
  }

  .results-actions {
    width: 100%;
  }

  .batch-history-heading {
    align-items: flex-start;
    flex-direction: column;
  }

  .history-actions {
    width: 100%;
    justify-content: flex-start;
  }

  .search-input {
    min-width: 0;
    flex: 1;
  }
}
</style>
