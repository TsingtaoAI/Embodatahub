<template>
  <Empty v-if="!project" class="empty-state">
    <template #description>
      <h2>{{ copy.import.emptyTitle }}</h2>
      <p>{{ copy.import.emptyBody }}</p>
    </template>
  </Empty>
  <section v-else class="quality-page">
    <header>
      <strong>{{ project.dataset.path }}</strong>
      <span>{{ project.dataset.total_episodes }} {{ copy.dataset.episodes }}</span>
      <span>{{ project.dataset.total_frames }} {{ copy.dataset.frames }}</span>
      <span>{{ project.dataset.fps }} FPS</span>
      <Button
        type="primary"
        :loading="cleaning.run.isPending.value && cleaning.run.variables.value === undefined"
        :disabled="cleaning.run.isPending.value"
        @click="cleaning.run.mutate(undefined)"
      >
        {{ copy.viewer.runCleaning }}
      </Button>
      <Button v-if="cleaning.summary.value && !showReport" @click="showReport = true">
        {{ copy.report.viewReport }}
      </Button>
      <span v-if="cleaning.summary.value?.total_cost" class="cost-total">
        {{ copy.cost.total }}: {{ cleaning.summary.value.total_cost }}
      </span>
      <Button
        v-if="props.project"
        :loading="costTable.isPending.value && costTable.variables.value === 'json'"
        :disabled="costTable.isPending.value"
        @click="costTable.mutate('json')"
      >
        {{ copy.cost.exportTable }} (JSON)
      </Button>
      <Button
        v-if="props.project"
        :loading="costTable.isPending.value && costTable.variables.value === 'csv'"
        :disabled="costTable.isPending.value"
        @click="costTable.mutate('csv')"
      >
        {{ copy.cost.exportTable }} (CSV)
      </Button>
      <Progress v-if="cleaning.run.isPending.value" :percent="cleaning.progress.value" />
    </header>
    <Alert
      v-if="cleaning.run.error.value && !cleaning.budgetPause.value"
      type="error"
      :title="cleaning.run.error.value.message"
    />
    <Alert v-if="costTableUnavailable" type="error" :title="copy.cost.costTableUnavailable" />
    <Alert
      v-if="cleaning.budgetPause.value"
      type="warning"
      :title="copy.cost.budgetPaused"
      :description="`${copy.cost.estimated}: ${cleaning.budgetPause.value.estimated_cost} · ${copy.cost.budget}: ${cleaning.budgetPause.value.budget}`"
    />
    <Alert
      v-if="cleaning.continueError.value"
      type="error"
      :title="cleaning.continueError.value.message"
    />
    <Button
      v-if="cleaning.budgetPause.value"
      :loading="cleaning.continuePending.value"
      :disabled="cleaning.run.isPending.value || cleaning.continuePending.value"
      @click="cleaning.continueRun()"
    >
      {{ copy.cost.continue }}
    </Button>
    <ExportPanel
      :copy="copy"
      :formats="datasetExport.availableFormats.value"
      :format="datasetExport.format.value"
      :output-dir="datasetExport.outputDir.value"
      :scope="datasetExport.scope.value"
      :count="datasetExport.indexes.value.length"
      :checked-count="checkedIndexes.length"
      :cleaning-ready="Boolean(cleaning.summary.value)"
      :pending="datasetExport.exportMutation.isPending.value"
      :montage-pending="datasetExport.montage.isPending.value"
      :montage-disabled="selectedIndex === null"
      :montage-url="datasetExport.montageUrl.value"
      @update:format="datasetExport.format.value = $event"
      @update:output-dir="datasetExport.outputDir.value = $event"
      @update:scope="datasetExport.scope.value = $event"
      @export="datasetExport.exportMutation.mutate(undefined)"
      @montage="datasetExport.createMontageForSelected"
    />
    <ArchivePanel
      :copy="copy"
      :missions="archiveState.missions.data.value?.missions ?? []"
      :mission-uuid="archiveState.missionUuid.value"
      :loading="archiveState.missions.isLoading.value"
      :pending="archiveState.submit.isPending.value"
      :checked-count="checkedIndexes.length"
      :state="archiveState.archive.data.value ?? null"
      :results="archiveState.lastRun.value"
      :error="
        archiveState.missions.error.value?.message ??
        archiveState.missionUpdate.error.value?.message ??
        archiveState.submit.error.value?.message ??
        null
      "
      @mission="archiveState.chooseMission"
      @archive="archiveState.submit.mutate({ indexes: [...checkedIndexes] })"
    />
    <Alert
      v-if="datasetExport.exportMutation.error.value"
      type="error"
      :title="datasetExport.exportMutation.error.value.message"
    />
    <Alert
      v-if="datasetExport.montage.error.value"
      type="error"
      :title="datasetExport.montage.error.value.message"
    />
    <p v-if="datasetExport.exportMutation.data.value">
      {{ copy.viewer.exportedPrefix }} {{ datasetExport.exportMutation.data.value.episode_count }}
      {{ copy.viewer.episodeCountSuffix }}
      {{ datasetExport.exportMutation.data.value.output_path }} · {{ copy.viewer.report }}:
      {{ datasetExport.exportMutation.data.value.report_path }}
    </p>
    <Alert
      v-if="review.error.value"
      type="error"
      title="Review was not saved"
      :description="review.error.value.message"
    />
    <Alert
      v-if="reviewAlerts.isError.value"
      type="warning"
      title="Review refusal alerts unavailable"
      :description="reviewAlerts.error.value?.message"
    />
    <Alert
      v-else-if="reviewAlertSummary"
      type="warning"
      title="Review refusal alerts"
      :description="reviewAlertSummary"
    />
    <Alert v-if="replay.build.error.value" type="error" :title="replay.build.error.value.message" />
    <Alert v-if="episodes.error.value" type="error" :title="episodes.error.value.message" />
    <Spin v-if="episodes.isPending.value" />
    <CleaningReport
      v-else-if="showReport && cleaning.summary.value"
      :copy="copy"
      :project="project"
      :episodes="episodes.data.value ?? []"
      :summary="cleaning.summary.value"
      :filters="cleaning.filters.value"
      :export-pending="datasetExport.exportMutation.isPending.value"
      :export-error="datasetExport.exportMutation.error.value"
      @inspect="showReport = false"
      @select="selectReportEpisode"
      @export-clean="datasetExport.exportMutation.mutate($event)"
    />
    <div v-else class="workspace" :style="{ '--quality-panel-width': `${qualityPanelWidth}px` }">
      <aside>
        <FindingFilters
          v-model:selected="findingFilters"
          :copy="copy"
          :kinematics-configured="kinematicsConfigured"
          :vlm-enabled="vlm.enabled"
          @open="openFilter"
        />
        <CleaningRules
          :copy="copy"
          :enabled="cleaning.enabledStages.value"
          :weights="cleaning.weights.value"
          :execution-weights="cleaning.executionWeights.value"
          :kinematics-configured="kinematicsConfigured"
          @update:enabled="cleaning.enabledStages.value = $event"
          @update:weight="(stage, value) => (cleaning.weights.value[stage] = value)"
          @update:execution-weight="
            (factor, value) => (cleaning.executionWeights.value[factor] = value)
          "
        />
        <EpisodeNavigation
          :copy="copy"
          :episodes="filteredEpisodes"
          :summary="cleaning.summary.value"
          :archive-items="archiveState.archive.data.value?.items ?? []"
          :selected="selectedIndex"
          :checked="checkedIndexes"
          :search="search"
          @update:search="search = $event"
          @update:checked="checkedIndexes = $event"
          @select="selectedIndex = $event"
        />
      </aside>
      <article v-if="selectedEpisode">
        <h2>Episode {{ String(selectedEpisode.episode_index).padStart(6, '0') }}</h2>
        <p>{{ copy.viewer.length }}: {{ selectedEpisode.length }} {{ copy.viewer.frames }}</p>
        <p>{{ copy.viewer.duration }}: {{ selectedEpisode.duration_seconds.toFixed(1) }} s</p>
        <p>{{ copy.viewer.task }}: {{ selectedEpisode.tasks.join(', ') }}</p>
        <Button
          :loading="cleaning.run.isPending.value && Array.isArray(cleaning.run.variables.value)"
          :disabled="cleaning.run.isPending.value"
          @click="cleaning.run.mutate([selectedEpisode.episode_index])"
        >
          {{ copy.viewer.runSelected }}
        </Button>
        <Button :loading="replay.build.isPending.value" @click="startReplay">
          {{ copy.viewer.replay }}
        </Button>
        <LinkedAnnotationTimeline
          :project-id="project.id"
          :episode="selectedEpisode"
          :timeline="labelTimeline.data.value ?? null"
          :events="episodeNormalizedEvents.data.value ?? []"
          :report-signals="reportSignals.data.value ?? null"
          :selection="evidenceSelection"
          :clock="annotationClock"
          :copy="copy"
          @select="selectEvidence"
          @stage="openFilter"
        />
        <NormalizedEventList
          :copy="copy"
          :entries="normalizedEvents.data.value ?? []"
          :loading="normalizedEvents.isPending.value"
          :error="normalizedEvents.error.value?.message ?? null"
          :project-id="project.id"
          :episode-index="selectedEpisode.episode_index"
          :selected-key="evidenceSelection?.key ?? null"
          @select="selectEvidence"
        />
        <CheckRunsPanel
          :project-id="project.id"
          :episode-index="selectedEpisode.episode_index"
          :filter-summary="cleaning.filters.value"
          @select="selectEvidence"
        />
        <EvidencePanel
          v-if="evidenceSelection"
          :copy="copy"
          :project-id="project.id"
          :episode-index="selectedEpisode.episode_index"
          :selection="evidenceSelection"
          :detail="detail.data.value ?? null"
          :episode-duration-seconds="selectedEpisode.duration_seconds"
          :frame-count="selectedEpisode.length"
          :fps="project.dataset.fps"
        />
        <LabelTimelinePanel
          :copy="copy"
          :project-id="project.id"
          :episode-index="selectedEpisode.episode_index"
          :selected-key="evidenceSelection?.key ?? null"
          @select="selectEvidence"
        />
        <SidecarNotesPanel
          :copy="copy"
          :project-id="project.id"
          :episode-index="selectedEpisode.episode_index"
        />
        <GovernancePanels
          :project-id="project.id"
          :episode-index="selectedEpisode.episode_index"
        />
        <DenseAnnotationPanel
          :project-id="project.id"
          :episode-index="selectedEpisode.episode_index"
        />
        <OperatorMotionCorePanels
          :project-id="project.id"
          :episode-index="selectedEpisode.episode_index"
        />
        <div v-if="activeStage">
          <Alert v-if="detail.error.value" type="error" :title="detail.error.value.message" />
          <Spin v-if="detail.isLoading.value" />
          <KinematicsConfig
            v-if="detail.data.value?.stage_id === 'kinematic_consistency'"
            :copy="copy"
            :detail="detail.data.value"
            :saving="urdfUpload.isPending.value || configSave.isPending.value"
            @upload="urdfUpload.mutate($event)"
            @save="configSave.mutate($event)"
          />
          <Alert
            v-if="urdfUpload.error.value || configSave.error.value"
            type="error"
            :title="urdfUpload.error.value?.message ?? configSave.error.value?.message"
          />
          <FilterDetailView
            v-if="detail.data.value && !detail.isLoading.value"
            :copy="copy"
            :project-id="project.id"
            :detail="detail.data.value"
            :highlight="highlightBand"
            @select="selectEvidence"
          />
        </div>
        <div v-else-if="replay.recordingUrl.value" class="viewer">
          <RerunViewer :recording-url="replay.recordingUrl.value" />
        </div>
        <p v-else>{{ copy.viewer.placeholderBody }}</p>
      </article>
      <div
        class="quality-resizer"
        role="separator"
        tabindex="0"
        aria-orientation="vertical"
        :aria-label="copy.quality.resizePanel"
        aria-valuemin="220"
        aria-valuemax="520"
        :aria-valuenow="qualityPanelWidth"
        @pointerdown="startPanelResize"
        @keydown="resizeWithKeyboard"
      />
      <aside class="quality-side">
        <Button
          v-if="selectedResult"
          :disabled="!archiveState.missionUuid.value"
          :loading="archiveState.submit.isPending.value"
          @click="archiveSelectedEpisode"
        >
          {{ copy.archive.archiveEpisode }}
        </Button>
        <ReviewPanel
          v-if="selectedResult"
          :copy="copy"
          :quality="selectedResult"
          :pending="review.isPending.value || cleaning.run.isPending.value"
          :requires-rerun="cleaning.summary.value?.requires_rerun"
          :basis-events="episodeNormalizedEvents.data.value ?? []"
          :basis-event-ids="selectedBasisEventIds"
          :basis-loading="episodeNormalizedEvents.isPending.value"
          :basis-error="episodeNormalizedEvents.error.value?.message ?? null"
          :sync-warning="reviewSyncWarning"
          @update:basis-event-ids="selectedBasisEventIds = $event"
          @review="submitReview"
          @open="openFilter"
          @select="selectEvidence"
        />
      </aside>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, defineAsyncComponent, onUnmounted, ref, watch } from 'vue'
import { useMutation, useQuery } from '@tanstack/vue-query'
import { Alert, Button, Empty, Progress, Spin } from 'antdv-next'
import {
  apiUrl,
  getCostTable,
  getReviewAlerts,
  listEpisodes,
  updateEpisodeDecision,
  type Project,
  type ReviewAction,
  type VlmSettings,
} from '../api'
import CleaningRules from '../components/quality/CleaningRules.vue'
import EpisodeNavigation from '../components/quality/EpisodeNavigation.vue'
import FindingFilters from '../components/quality/FindingFilters.vue'
import FilterDetailView from '../components/quality/FilterDetail.vue'
import KinematicsConfig from '../components/quality/KinematicsConfig.vue'
import LabelTimelinePanel from '../components/quality/LabelTimelinePanel.vue'
import SidecarNotesPanel from '../components/quality/SidecarNotesPanel.vue'
import GovernancePanels from '../components/quality/GovernancePanels.vue'
import DenseAnnotationPanel from '../components/quality/DenseAnnotationPanel.vue'
import LinkedAnnotationTimeline from '../components/quality/LinkedAnnotationTimeline.vue'
import NormalizedEventList from '../components/quality/NormalizedEventList.vue'
import CheckRunsPanel from '../components/quality/CheckRunsPanel.vue'
import OperatorMotionCorePanels from '../components/quality/OperatorMotionCorePanels.vue'
import EvidencePanel from '../components/quality/EvidencePanel.vue'
import type { EvidenceSelection } from '../components/quality/evidenceSelection'
import { buildSignalHighlightBand } from '../components/quality/signalInterval'
import {
  getEpisodeNormalizedEvents,
  getFilterDetail,
  getLabelTimeline,
  getNormalizedEvents,
  getReportSignals,
  saveFilterConfig,
  uploadKinematicsUrdf,
  type FilterConfig,
  type FilterStageId,
} from '../api'
import { defaultStages } from '../composables/useCleaning'
import ReviewPanel from '../components/quality/ReviewPanel.vue'
import CleaningReport from '../components/report/CleaningReport.vue'
import ExportPanel from '../components/quality/ExportPanel.vue'
import ArchivePanel from '../components/quality/ArchivePanel.vue'
import { useArchive } from '../composables/useArchive'
import { useDatasetExport } from '../composables/useDatasetExport'
import { useEpisodeReplay } from '../composables/useEpisodeReplay'
import { useAnnotationClock } from '../composables/useAnnotationClock'
import { useCleaning } from '../composables/useCleaning'
import type { Translation } from '../i18n'

const props = defineProps<{
  project: Project | null
  copy: Translation
  vlm: VlmSettings
  vlmDirty: boolean
  projectUuid?: string | null
}>()
const emit = defineEmits<{ 'running-change': [running: boolean] }>()
const cleaning = useCleaning(
  computed(() => props.project),
  computed(() => props.vlm),
  computed(() => props.vlmDirty),
)
watch(
  () => cleaning.run.isPending.value,
  (running) => { emit('running-change', running); },
)
const RerunViewer = defineAsyncComponent(() => import('../components/RerunViewer.vue'))
const qualityPanelWidth = ref(300)
let stopResizing: (() => void) | null = null

function setPanelWidth(width: number) {
  qualityPanelWidth.value = Math.max(220, Math.min(520, width))
}

function startPanelResize(event: PointerEvent) {
  event.preventDefault()
  stopResizing?.()
  const startX = event.clientX
  const startWidth = qualityPanelWidth.value
  const onMove = (moveEvent: PointerEvent) => { setPanelWidth(startWidth + startX - moveEvent.clientX); }
  const onStop = () => {
    document.removeEventListener('pointermove', onMove)
    document.removeEventListener('pointerup', onStop)
    document.removeEventListener('pointercancel', onStop)
    stopResizing = null
  }
  stopResizing = onStop
  document.addEventListener('pointermove', onMove)
  document.addEventListener('pointerup', onStop)
  document.addEventListener('pointercancel', onStop)
}

function resizeWithKeyboard(event: KeyboardEvent) {
  if (event.key === 'ArrowLeft') setPanelWidth(qualityPanelWidth.value + 10)
  else if (event.key === 'ArrowRight') setPanelWidth(qualityPanelWidth.value - 10)
  else return
  event.preventDefault()
}

onUnmounted(() => stopResizing?.())
const activeStage = ref<FilterStageId | null>(null)
const showReport = ref(false)
const updatedKinematics = ref<FilterConfig['kinematics'] | null>(null)
const search = ref('')
const findingFilters = ref<string[]>([...defaultStages])
watch(() => props.vlm.enabled, (enabled) => {
  findingFilters.value = findingFilters.value.filter((filter) => filter !== 'vlm_failed')
  if (enabled) findingFilters.value.push('vlm_failed')
})
const selectedIndex = ref<number | null>(null)

const reviewAlerts = useQuery({
  queryKey: computed(() => ['review-alerts', props.project?.id]),
  queryFn: () => getReviewAlerts(props.project!.id),
  enabled: computed(() => Boolean(props.project)),
})
const reviewAlertSummary = computed(() =>
  reviewAlerts.data.value?.items
    .map(
      (alert) =>
        `Episode ${alert.episode_index + 1}: ${alert.attempted_action} — ${alert.reason} (${alert.at})`,
    )
    .join('; ') ?? '',
)

const checkedIndexes = ref<number[]>([])
const replay = useEpisodeReplay(
  computed(() => props.project),
  selectedIndex,
)
const selectedBasisEventIds = ref<string[]>([])
const reviewSyncWarning = ref<string | null>(null)
const review = useMutation({
  mutationFn: ({
    projectId,
    episodeIndex,
    action,
    basisEventIds,
  }: {
    projectId: string
    episodeIndex: number
    action: ReviewAction
    basisEventIds: string[]
  }) =>
    updateEpisodeDecision(projectId, episodeIndex, {
      action,
      basis_event_ids: basisEventIds.length > 0 ? basisEventIds : undefined,
    }),
  onSuccess: (updated, variables) => {
    reviewSyncWarning.value =
      updated.review_sync?.status === 'failed'
        ? updated.review_sync.error ||
          updated.review_sync.reason ||
          props.copy.review.syncFailedTitle
        : null
    selectedBasisEventIds.value = []
    if (props.project?.id !== variables.projectId || !cleaning.summary.value) return
    const summary = cleaning.summary.value
    const previous = summary.results.find((item) => item.episode_index === updated.episode_index)
    const results = summary.results.map((item) =>
      item.episode_index === updated.episode_index ? updated : item,
    )
    cleaning.summary.value = {
      ...summary,
      results,
      passed_count: results.filter((item) => item.status === 'passed').length,
      review_count: results.filter((item) => item.status === 'review').length,
      excluded_count: results.filter((item) => item.status === 'excluded').length,
      unscored_count: results.filter((item) => item.status === 'unscored').length,
    }
    if (variables.action === 'verify' || !previous) return
    const remaining = results
      .filter((item) => item.status === previous.status)
      .sort((left, right) => left.episode_index - right.episode_index)
    selectedIndex.value =
      (remaining.find((item) => item.episode_index > updated.episode_index) ?? remaining[0])
        ?.episode_index ?? selectedIndex.value
  },
})

function selectReportEpisode(index: number) {
  selectedIndex.value = index
  showReport.value = false
}

function openFilter(stage: FilterStageId) {
  activeStage.value = stage
  showReport.value = false
}

const evidenceSelection = ref<EvidenceSelection | null>(null)

function selectEvidence(selection: EvidenceSelection) {
  evidenceSelection.value = selection
  if (selection.stageId) openFilter(selection.stageId)
}

function startReplay() {
  showReport.value = false
  activeStage.value = null
  replay.start()
}

function archiveSelectedEpisode() {
  if (selectedIndex.value === null) return
  archiveState.submit.mutate({ indexes: [selectedIndex.value], force: true })
}

const costTableUnavailable = ref(false)

function openSignedDownload(url: string, filename: string) {
  const anchor = document.createElement('a')
  anchor.href = /^https?:\/\//i.test(url) ? url : apiUrl(url)
  anchor.download = filename
  document.body.append(anchor)
  anchor.click()
  anchor.remove()
}

const costTable = useMutation({
  mutationFn: async (format: 'json' | 'csv') => {
    const projectId = props.project?.id
    if (!projectId) throw new Error('No dataset is open')
    const result = await getCostTable(projectId, format)
    if (!result?.url) throw new Error('Cost table URL missing')
    return { projectId, ...result }
  },
  onMutate: () => {
    costTableUnavailable.value = false
  },
  onError: () => {
    costTableUnavailable.value = true
  },
  onSuccess: ({ projectId, format, url }) => {
    openSignedDownload(url, `cost-table-${projectId}.${format}`)
  },
})

function submitReview(action: ReviewAction) {
  if (!props.project || selectedIndex.value === null) return
  reviewSyncWarning.value = null
  review.mutate({
    projectId: props.project.id,
    episodeIndex: selectedIndex.value,
    action,
    basisEventIds: [...selectedBasisEventIds.value],
  })
}
const episodes = useQuery({
  queryKey: computed(() => ['episodes', props.project?.id]),
  queryFn: () => listEpisodes(props.project!.id),
  enabled: computed(() => Boolean(props.project)),
})
watch(
  () => cleaning.run.data.value,
  (run) => {
    if (!run) return
    showReport.value =
      cleaning.run.variables.value === undefined &&
      run.cleaning.summary.total === props.project?.dataset.total_episodes
    const results = run.cleaning.summary.results
    const review = results.find((result) => result.status === 'review')
    const scored = results
      .filter((result) => result.score !== null)
      .sort((left, right) => (left.score ?? 1) - (right.score ?? 1))
    selectedIndex.value =
      review?.episode_index ?? scored[0]?.episode_index ?? results[0]?.episode_index ?? null
  },
)
const detail = useQuery({
  queryKey: computed(() => [
    'filter-detail',
    props.project?.id,
    activeStage.value,
    selectedIndex.value,
  ]),
  queryFn: () => getFilterDetail(props.project!.id, activeStage.value!, selectedIndex.value!),
  enabled: computed(() =>
    Boolean(props.project && activeStage.value && selectedIndex.value !== null),
  ),
})
const normalizedEvents = useQuery({
  queryKey: computed(() => ['normalized-events', props.project?.id]),
  queryFn: () => getNormalizedEvents(props.project!.id),
  enabled: computed(() => Boolean(props.project)),
})
const episodeNormalizedEvents = useQuery({
  queryKey: computed(() => [
    'episode-normalized-events',
    props.project?.id,
    selectedIndex.value,
  ]),
  queryFn: () => getEpisodeNormalizedEvents(props.project!.id, selectedIndex.value!),
  enabled: computed(() => Boolean(props.project && selectedIndex.value !== null)),
})
const urdfUpload = useMutation({
  mutationFn: (file: File) => uploadKinematicsUrdf(props.project!.id, file),
  onSuccess: () => detail.refetch(),
})
const configSave = useMutation({
  mutationFn: (config: Partial<FilterConfig>) => saveFilterConfig(props.project!.id, config),
  onSuccess: (config) => {
    updatedKinematics.value = config.kinematics
    const stages: FilterStageId[] = cleaning.enabledStages.value.filter(
      (stage) => stage !== 'kinematic_consistency',
    )
    if (kinematicsConfigured.value) stages.push('kinematic_consistency')
    cleaning.enabledStages.value = stages
    findingFilters.value = findingFilters.value.filter((filter) => filter !== 'kinematic_consistency')
    if (kinematicsConfigured.value) findingFilters.value.push('kinematic_consistency')
    void detail.refetch()
  },
})
watch(selectedIndex, () => {
  activeStage.value = null
})
watch([() => props.project?.id, selectedIndex], () => {
  evidenceSelection.value = null
  selectedBasisEventIds.value = []
  reviewSyncWarning.value = null
})
const filteredEpisodes = computed(() => {
  const term = search.value.trim().toLowerCase()
  return (episodes.data.value ?? []).filter((episode) => {
    const text = [
      `#${String(episode.episode_index).padStart(6, '0')}`,
      `Episode ${String(episode.episode_index).padStart(6, '0')}`,
      ...episode.tasks,
      ...(episode.subtasks ?? []).flatMap((item) => [item.prompt, item.skill ?? '']),
    ]
      .join(' ')
      .toLowerCase()
    if (!text.includes(term)) return false
    const selectedFilters = findingFilters.value
    const usingDefaults =
      selectedFilters.length === defaultStages.length &&
      defaultStages.every((stage) => selectedFilters.includes(stage))
    if (
      usingDefaults ||
      selectedFilters.length === 0 ||
      (!cleaning.summary.value && !cleaning.filters.value)
    )
      return true
    const filterEpisode = cleaning.filters.value?.episodes.find(
      (item) => item.episode_index === episode.episode_index,
    )
    const quality = cleaning.summary.value?.results.find(
      (item) => item.episode_index === episode.episode_index,
    )
    return selectedFilters.every((filter) => {
      if (filter === 'vlm_failed') return Boolean(quality?.findings.some((finding) => finding.code === filter))
      const result = filterEpisode?.stage_status[filter as keyof typeof filterEpisode.stage_status]
      return Boolean(result && !result.skipped_reason && result.count > 0)
    })
  })
})
const datasetExport = useDatasetExport(
  computed(() => props.project),
  computed(() => episodes.data.value ?? []),
  filteredEpisodes,
  selectedIndex,
  checkedIndexes,
  cleaning.summary,
)
const archiveState = useArchive(
  computed(() => props.project),
  computed(() => props.projectUuid ?? null),
  cleaning.summary,
)
const selectedEpisode = computed(() =>
  (episodes.data.value ?? []).find((episode) => episode.episode_index === selectedIndex.value),
)
const annotationClock = useAnnotationClock({
  durationSeconds: computed(() => selectedEpisode.value?.duration_seconds ?? null),
  frameCount: computed(() => selectedEpisode.value?.length ?? null),
  fps: computed(() => props.project?.dataset.fps ?? null),
})
const labelTimeline = useQuery({
  queryKey: computed(() => ['label-timeline', props.project?.id, selectedIndex.value]),
  queryFn: () => getLabelTimeline(props.project!.id, selectedIndex.value!),
  enabled: computed(() => Boolean(props.project && selectedIndex.value !== null)),
  retry: false,
})
const reportSignals = useQuery({
  queryKey: computed(() => ['report-signals', props.project?.id, selectedIndex.value]),
  queryFn: () => getReportSignals(props.project!.id, selectedIndex.value!),
  enabled: computed(() => Boolean(props.project && selectedIndex.value !== null)),
  retry: false,
})
watch([() => props.project?.id, selectedIndex], () => { annotationClock.reset(); })
const highlightBand = computed(() =>
  buildSignalHighlightBand(evidenceSelection.value, {
    episodeDurationSeconds: selectedEpisode.value?.duration_seconds ?? null,
    frameCount: selectedEpisode.value?.length ?? null,
    fps: props.project?.dataset.fps ?? null,
  }),
)
const kinematicsConfigured = computed(() => {
  const config = updatedKinematics.value ?? props.project?.filter_config?.kinematics
  return Boolean(
    config?.urdf_path &&
    config.end_effector_link &&
    config.joint_names.length > 0 &&
    config.eef_position_indices.length > 0,
  )
})
const selectedResult = computed(() =>
  cleaning.summary.value?.results.find((item) => item.episode_index === selectedIndex.value),
)
watch(
  () => props.project?.id,
  (projectId) => {
    selectedIndex.value = projectId ? 0 : null
    checkedIndexes.value = []
    search.value = ''
    findingFilters.value = [...defaultStages]
    const config = props.project?.filter_config?.kinematics
    if (config?.urdf_path && config.end_effector_link && config.joint_names.length > 0 && config.eef_position_indices.length > 0) {
      findingFilters.value.push('kinematic_consistency')
    }
    if (props.vlm.enabled) findingFilters.value.push('vlm_failed')
    updatedKinematics.value = null
    showReport.value = false
    costTableUnavailable.value = false
  },
)
</script>

<style scoped>
.empty-state {
  padding: 24px;
}
.quality-page header {
  display: flex;
  flex-wrap: wrap;
  gap: 24px;
  padding: 16px;
}
.workspace {
  display: grid;
  grid-template-columns: 280px minmax(0, 1fr) 8px var(--quality-panel-width);
  min-height: 400px;
}
aside {
  padding: 12px;
  border-right: 1px solid #eee;
}
ul {
  list-style: none;
  margin: 12px 0;
  padding: 0;
}
article {
  padding: 16px;
}
.quality-resizer {
  cursor: col-resize;
  background: #e2e8f0;
  touch-action: none;
}
.quality-side {
  border-right: 0;
  min-width: 0;
}
.viewer {
  height: 500px;
  min-width: 0;
}
</style>
