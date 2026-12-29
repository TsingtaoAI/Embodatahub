<template>
    <Empty v-if="!project" class="empty-state">
        <template #description>
            <h2>{{ copy.import.emptyTitle }}</h2>
            <p>{{ copy.import.emptyBody }}</p>
        </template>
    </Empty>
    <section v-else class="quality-page">
        <section class="dataset-strip">
            <div>
                <span>{{ copy.dataset.format }}</span>
                <strong
                    >{{ project.dataset.format }} ·
                    {{ project.dataset.version }}</strong
                >
            </div>
            <div>
                <span>{{ copy.dataset.dataset }}</span>
                <strong
                    >{{ project.dataset.total_episodes }}
                    {{ copy.dataset.episodes }}</strong
                >
            </div>
            <div>
                <span>{{ copy.dataset.frames }}</span>
                <strong>{{
                    project.dataset.total_frames.toLocaleString()
                }}</strong>
            </div>
            <div>
                <span>{{ copy.dataset.rate }}</span>
                <strong>{{ project.dataset.fps }} Hz</strong>
            </div>
            <div>
                <span>{{ copy.dataset.cleaning }}</span>
                <strong v-if="cleaning.run.isPending.value">
                    {{ copy.dataset.cleaningProgress(cleaning.progress.value) }}
                </strong>
                <strong v-else-if="cleaning.summary.value">
                    {{ cleaning.summary.value.review_count }}
                    {{ copy.dataset.review }}
                </strong>
                <strong v-else>{{ copy.dataset.notRun }}</strong>
            </div>
        </section>
        <Progress
            v-if="cleaning.run.isPending.value"
            :percent="cleaning.progress.value"
        />

        <div class="quality-alerts">
            <Alert
                v-if="cleaning.run.error.value && !cleaning.budgetPause.value"
                type="error"
                :title="cleaning.run.error.value.message"
            />
            <Alert
                v-if="costTableUnavailable"
                type="error"
                :title="copy.cost.costTableUnavailable"
            />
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
                :disabled="
                    cleaning.run.isPending.value ||
                    cleaning.continuePending.value
                "
                @click="cleaning.continueRun()"
            >
                {{ copy.cost.continue }}
            </Button>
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
            <Alert
                v-if="review.error.value"
                type="error"
                :title="copy.quality.reviewNotSaved"
                :description="review.error.value.message"
            />
            <Alert
                v-if="reviewAlerts.isError.value"
                type="warning"
                :title="copy.quality.reviewAlertsUnavailable"
                :description="reviewAlerts.error.value?.message"
            />
            <Alert
                v-else-if="reviewAlertSummary"
                type="warning"
                :title="copy.quality.reviewAlertsTitle"
                :description="reviewAlertSummary"
            />
            <Alert
                v-if="replay.build.error.value"
                type="error"
                :title="replay.build.error.value.message"
            />
            <Alert
                v-if="episodes.error.value"
                type="error"
                :title="episodes.error.value.message"
            />
        </div>

        <div
            class="workspace"
            :class="{ 'report-mode': reportOpen }"
            :style="{ '--quality-panel-width': `${qualityPanelWidth}px` }"
        >
            <aside class="episode-panel">
                <div class="panel-heading">
                    <span>{{ copy.quality.episodeListTitle }}</span>
                    <small
                        >{{ (episodes.data.value ?? []).length }}
                        {{ copy.dataset.indexed }}</small
                    >
                </div>
                <div class="sidebar-scroll">
                    <label class="search-box">
                        <span>{{ copy.filters.search }}</span>
                        <Input
                            :value="search"
                            :placeholder="copy.filters.search"
                            :aria-label="copy.filters.search"
                            allow-clear
                            @update:value="search = $event"
                        />
                    </label>
                    <FindingFilters
                        v-model:selected="findingFilters"
                        :copy="copy"
                        :kinematics-configured="kinematicsConfigured"
                        :vlm-enabled="vlm.enabled"
                        :cleaning-ready="cleaning.hasRun.value"
                        :counts="findingCounts"
                        @open="openFilter"
                    />
                    <CleaningRules
                        :copy="copy"
                        :enabled="cleaning.enabledStages.value"
                        :weights="cleaning.weights.value"
                        :execution-weights="cleaning.executionWeights.value"
                        :kinematics-configured="kinematicsConfigured"
                        @update:enabled="cleaning.enabledStages.value = $event"
                        @update:weight="
                            (stage, value) =>
                                (cleaning.weights.value[stage] = value)
                        "
                        @update:execution-weight="
                            (factor, value) =>
                                (cleaning.executionWeights.value[factor] =
                                    value)
                        "
                    />
                    <EpisodeNavigation
                        :copy="copy"
                        :episodes="filteredEpisodes"
                        :summary="cleaning.summary.value"
                        :archive-items="
                            archiveState.archive.data.value?.items ?? []
                        "
                        :selected="selectedIndex"
                        :checked="checkedIndexes"
                        @update:checked="checkedIndexes = $event"
                        @select="selectedIndex = $event"
                    />
                </div>
            </aside>

            <article class="viewer-panel">
                <header class="viewer-toolbar">
                    <div class="viewer-heading">
                        <span class="eyebrow">{{ copy.viewer.inspect }}</span>
                        <h2>
                            {{
                                selectedEpisode
                                    ? `Episode ${String(selectedEpisode.episode_index).padStart(6, '0')}`
                                    : copy.viewer.fallbackEpisode
                            }}
                        </h2>
                    </div>
                    <div class="actions">
                        <Button
                            :loading="
                                cleaning.run.isPending.value &&
                                !Array.isArray(cleaning.run.variables.value)
                            "
                            :disabled="cleaning.run.isPending.value"
                            @click="cleaning.run.mutate(undefined)"
                        >
                            {{ copy.viewer.runCleaning }}
                        </Button>
                        <Button
                            :loading="
                                cleaning.run.isPending.value &&
                                Array.isArray(cleaning.run.variables.value)
                            "
                            :disabled="
                                cleaning.run.isPending.value || !selectedEpisode
                            "
                            @click="runSelectedEpisode"
                        >
                            {{ copy.viewer.runSelected }}
                        </Button>
                        <Button
                            :loading="replay.build.isPending.value"
                            :disabled="selectedIndex === null"
                            @click="startReplay"
                        >
                            {{ copy.viewer.replay }}
                        </Button>
                        <Button
                            v-if="cleaning.summary.value && !reportOpen"
                            @click="showReport = true"
                        >
                            {{ copy.report.viewReport }}
                        </Button>
                        <span class="toolbar-cost">
                            <Button
                                size="small"
                                :loading="
                                    costTable.isPending.value &&
                                    costTable.variables.value === 'json'
                                "
                                :disabled="costTable.isPending.value"
                                @click="costTable.mutate('json')"
                            >
                                {{ copy.cost.exportTable }} (JSON)
                            </Button>
                            <Button
                                size="small"
                                :loading="
                                    costTable.isPending.value &&
                                    costTable.variables.value === 'csv'
                                "
                                :disabled="costTable.isPending.value"
                                @click="costTable.mutate('csv')"
                            >
                                {{ copy.cost.exportTable }} (CSV)
                            </Button>
                        </span>
                    </div>
                </header>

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
                    :mission-uuid="archiveState.missionUuid.value"
                    :pending="archiveState.submit.isPending.value"
                    :checked-count="checkedIndexes.length"
                    :state="archiveState.archive.data.value ?? null"
                    :results="archiveState.lastRun.value"
                    :error="
                        archiveState.archive.error.value?.message ??
                        archiveState.submit.error.value?.message ??
                        null
                    "
                    @archive="
                        archiveState.submit.mutate({
                            indexes: [...checkedIndexes],
                        })
                    "
                />
                <p
                    v-if="datasetExport.exportMutation.data.value"
                    class="export-result"
                >
                    {{ copy.viewer.exportedPrefix }}
                    {{ datasetExport.exportMutation.data.value.episode_count }}
                    {{ copy.viewer.episodeCountSuffix }}
                    {{ datasetExport.exportMutation.data.value.output_path }} ·
                    {{ copy.viewer.report }}:
                    {{ datasetExport.exportMutation.data.value.report_path }}
                </p>

                <div v-if="episodes.isPending.value" class="quality-loading">
                    <Spin />
                </div>
                <div v-else class="viewer-stage">
                    <CleaningReport
                        v-if="reportOpen"
                        :copy="copy"
                        :project="project"
                        :episodes="episodes.data.value ?? []"
                        :summary="cleaning.summary.value!"
                        :filters="cleaning.filters.value"
                        :export-pending="
                            datasetExport.exportMutation.isPending.value
                        "
                        :export-error="datasetExport.exportMutation.error.value"
                        @inspect="showReport = false"
                        @select="selectReportEpisode"
                        @export-clean="
                            datasetExport.exportMutation.mutate($event)
                        "
                    />
                    <div v-else-if="selectedEpisode" class="episode-body">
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
                            :error="
                                normalizedEvents.error.value?.message ?? null
                            "
                            :project-id="project.id"
                            :episode-index="selectedEpisode.episode_index"
                            :selected-key="evidenceSelection?.key ?? null"
                            @select="selectEvidence"
                        />
                        <CheckRunsPanel
                            :copy="copy"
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
                            :episode-duration-seconds="
                                selectedEpisode.duration_seconds
                            "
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
                            :copy="copy"
                            :project-id="project.id"
                            :episode-index="selectedEpisode.episode_index"
                        />
                        <DenseAnnotationPanel
                            :copy="copy"
                            :project-id="project.id"
                            :episode-index="selectedEpisode.episode_index"
                        />
                        <OperatorMotionCorePanels
                            :copy="copy"
                            :project-id="project.id"
                            :episode-index="selectedEpisode.episode_index"
                        />
                        <div v-if="activeStage" class="stage-panel">
                            <Alert
                                v-if="detail.error.value"
                                type="error"
                                :title="detail.error.value.message"
                            />
                            <Spin v-if="detail.isLoading.value" />
                            <KinematicsConfig
                                v-if="
                                    detail.data.value?.stage_id ===
                                    'kinematic_consistency'
                                "
                                :copy="copy"
                                :detail="detail.data.value"
                                :saving="
                                    urdfUpload.isPending.value ||
                                    configSave.isPending.value
                                "
                                @upload="urdfUpload.mutate($event)"
                                @save="configSave.mutate($event)"
                            />
                            <Alert
                                v-if="
                                    urdfUpload.error.value ||
                                    configSave.error.value
                                "
                                type="error"
                                :title="
                                    urdfUpload.error.value?.message ??
                                    configSave.error.value?.message
                                "
                            />
                            <FilterDetailView
                                v-if="
                                    detail.data.value && !detail.isLoading.value
                                "
                                :copy="copy"
                                :project-id="project.id"
                                :detail="detail.data.value"
                                :highlight="highlightBand"
                                @select="selectEvidence"
                            />
                        </div>
                        <div
                            v-else-if="replay.recordingUrl.value"
                            class="viewer"
                        >
                            <RerunViewer
                                :recording-url="replay.recordingUrl.value"
                            />
                        </div>
                        <p v-else class="replay-placeholder">
                            {{ copy.viewer.placeholderBody }}
                        </p>
                    </div>
                    <div v-else class="episode-empty">
                        <Empty>
                            <template #description>
                                <h3>{{ copy.quality.selectEpisodeTitle }}</h3>
                                <p>{{ copy.quality.selectEpisodeBody }}</p>
                            </template>
                        </Empty>
                    </div>
                </div>
                <footer v-if="selectedEpisode" class="episode-detail">
                    <div>
                        <span>{{ copy.viewer.length }}</span>
                        <strong
                            >{{ selectedEpisode.length }}
                            {{ copy.viewer.frames }}</strong
                        >
                    </div>
                    <div>
                        <span>{{ copy.viewer.duration }}</span>
                        <strong
                            >{{
                                selectedEpisode.duration_seconds.toFixed(1)
                            }}
                            s</strong
                        >
                    </div>
                    <div class="task">
                        <span>{{ copy.viewer.task }}</span>
                        <strong>{{
                            selectedEpisode.tasks.join(', ') || '—'
                        }}</strong>
                    </div>
                </footer>
            </article>

            <template v-if="!reportOpen">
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
                <aside class="quality-panel quality-side">
                    <div class="panel-heading">
                        <span>{{ copy.quality.report }}</span>
                    </div>
                    <div class="quality-body">
                        <section class="side-card">
                            <header class="side-head">
                                <h3>{{ copy.quality.reviewSideTitle }}</h3>
                                <p>{{ copy.quality.reviewSideHint }}</p>
                            </header>
                            <template v-if="selectedResult">
                                <div class="side-archive">
                                    <Button
                                        :disabled="
                                            !archiveState.missionUuid.value
                                        "
                                        :loading="
                                            archiveState.submit.isPending.value
                                        "
                                        @click="archiveSelectedEpisode"
                                    >
                                        {{ copy.archive.archiveEpisode }}
                                    </Button>
                                </div>
                                <ReviewPanel
                                    :copy="copy"
                                    :quality="selectedResult"
                                    :pending="
                                        review.isPending.value ||
                                        cleaning.run.isPending.value
                                    "
                                    :requires-rerun="
                                        cleaning.summary.value
                                            ?.requires_rerun ?? false
                                    "
                                    :basis-events="
                                        episodeNormalizedEvents.data.value ?? []
                                    "
                                    :basis-event-ids="selectedBasisEventIds"
                                    :basis-loading="
                                        episodeNormalizedEvents.isPending.value
                                    "
                                    :basis-error="
                                        episodeNormalizedEvents.error.value
                                            ?.message ?? null
                                    "
                                    :sync-warning="reviewSyncWarning"
                                    @update:basis-event-ids="
                                        selectedBasisEventIds = $event
                                    "
                                    @review="submitReview"
                                    @open="openFilter"
                                    @select="selectEvidence"
                                />
                            </template>
                            <p v-else class="side-empty">
                                {{ copy.quality.reviewSideEmpty }}
                            </p>
                        </section>
                    </div>
                </aside>
            </template>
        </div>
    </section>
</template>

<script setup lang="ts">
import { useMutation, useQuery } from '@tanstack/vue-query';
import { Alert, Button, Empty, Input, Progress, Spin } from 'antdv-next';
import { computed, defineAsyncComponent, onUnmounted, ref, watch } from 'vue';
import {
    apiUrl,
    getCostTable,
    getEpisodeNormalizedEvents,
    getFilterDetail,
    getLabelTimeline,
    getNormalizedEvents,
    getReportSignals,
    getReviewAlerts,
    listEpisodes,
    saveFilterConfig,
    updateEpisodeDecision,
    uploadKinematicsUrdf,
    type FilterConfig,
    type FilterStageId,
    type Project,
    type ReviewAction,
    type VlmSettings,
} from '../api';
import ArchivePanel from '../components/quality/ArchivePanel.vue';
import CheckRunsPanel from '../components/quality/CheckRunsPanel.vue';
import CleaningRules from '../components/quality/CleaningRules.vue';
import DenseAnnotationPanel from '../components/quality/DenseAnnotationPanel.vue';
import EpisodeNavigation from '../components/quality/EpisodeNavigation.vue';
import EvidencePanel from '../components/quality/EvidencePanel.vue';
import type { EvidenceSelection } from '../components/quality/evidenceSelection';
import ExportPanel from '../components/quality/ExportPanel.vue';
import FilterDetailView from '../components/quality/FilterDetail.vue';
import FindingFilters from '../components/quality/FindingFilters.vue';
import GovernancePanels from '../components/quality/GovernancePanels.vue';
import KinematicsConfig from '../components/quality/KinematicsConfig.vue';
import LabelTimelinePanel from '../components/quality/LabelTimelinePanel.vue';
import LinkedAnnotationTimeline from '../components/quality/LinkedAnnotationTimeline.vue';
import NormalizedEventList from '../components/quality/NormalizedEventList.vue';
import OperatorMotionCorePanels from '../components/quality/OperatorMotionCorePanels.vue';
import ReviewPanel from '../components/quality/ReviewPanel.vue';
import SidecarNotesPanel from '../components/quality/SidecarNotesPanel.vue';
import { buildSignalHighlightBand } from '../components/quality/signalInterval';
import CleaningReport from '../components/report/CleaningReport.vue';
import { useAnnotationClock } from '../composables/useAnnotationClock';
import { useArchive } from '../composables/useArchive';
import { defaultStages, useCleaning } from '../composables/useCleaning';
import { useDatasetExport } from '../composables/useDatasetExport';
import { useEpisodeReplay } from '../composables/useEpisodeReplay';
import type { Translation } from '../i18n';

const props = defineProps<{
    project: Project | null;
    copy: Translation;
    vlm: VlmSettings;
    vlmDirty: boolean;
    projectUuid?: string | null;
}>();
const emit = defineEmits<{ 'running-change': [running: boolean] }>();
const cleaning = useCleaning(
    computed(() => props.project),
    computed(() => props.vlm),
    computed(() => props.vlmDirty),
);
watch(
    () => cleaning.run.isPending.value,
    (running) => {
        emit('running-change', running);
    },
);
const RerunViewer = defineAsyncComponent(
    () => import('@robot-data-studio/web-vue/rerun-viewer'),
);
const qualityPanelWidth = ref(300);
let stopResizing: (() => void) | null = null;

function setPanelWidth(width: number) {
    qualityPanelWidth.value = Math.max(220, Math.min(520, width));
}

function startPanelResize(event: PointerEvent) {
    event.preventDefault();
    stopResizing?.();
    const startX = event.clientX;
    const startWidth = qualityPanelWidth.value;
    const onMove = (moveEvent: PointerEvent) => {
        setPanelWidth(startWidth + startX - moveEvent.clientX);
    };
    const onStop = () => {
        document.removeEventListener('pointermove', onMove);
        document.removeEventListener('pointerup', onStop);
        document.removeEventListener('pointercancel', onStop);
        stopResizing = null;
    };
    stopResizing = onStop;
    document.addEventListener('pointermove', onMove);
    document.addEventListener('pointerup', onStop);
    document.addEventListener('pointercancel', onStop);
}

function resizeWithKeyboard(event: KeyboardEvent) {
    if (event.key === 'ArrowLeft') setPanelWidth(qualityPanelWidth.value + 10);
    else if (event.key === 'ArrowRight')
        setPanelWidth(qualityPanelWidth.value - 10);
    else return;
    event.preventDefault();
}

onUnmounted(() => stopResizing?.());
const activeStage = ref<FilterStageId | null>(null);
const showReport = ref(false);
const updatedKinematics = ref<FilterConfig['kinematics'] | null>(null);
const search = ref('');
const findingFilters = ref<string[]>([...defaultStages]);
watch(
    () => props.vlm.enabled,
    (enabled) => {
        findingFilters.value = findingFilters.value.filter(
            (filter) => filter !== 'vlm_failed',
        );
        if (enabled) findingFilters.value.push('vlm_failed');
    },
);
const selectedIndex = ref<number | null>(null);

const reviewAlerts = useQuery({
    queryKey: computed(() => ['review-alerts', props.project?.id]),
    queryFn: () => getReviewAlerts(props.project!.id),
    enabled: computed(() => Boolean(props.project)),
});
const reviewAlertSummary = computed(
    () =>
        reviewAlerts.data.value?.items
            ?.map((alert) =>
                props.copy.quality.reviewAlertItem(
                    alert.episode_index + 1,
                    alert.attempted_action,
                    alert.reason,
                    alert.at,
                ),
            )
            .join('; ') ?? '',
);

const checkedIndexes = ref<number[]>([]);
const replay = useEpisodeReplay(
    computed(() => props.project),
    selectedIndex,
);
const selectedBasisEventIds = ref<string[]>([]);
const reviewSyncWarning = ref<string | null>(null);
const review = useMutation({
    mutationFn: ({
        projectId,
        episodeIndex,
        action,
        basisEventIds,
    }: {
        projectId: string;
        episodeIndex: number;
        action: ReviewAction;
        basisEventIds: string[];
    }) =>
        updateEpisodeDecision(projectId, episodeIndex, {
            action,
            ...(basisEventIds.length > 0
                ? { basis_event_ids: basisEventIds }
                : {}),
        }),
    onSuccess: (updated, variables) => {
        reviewSyncWarning.value =
            updated.review_sync?.status === 'failed'
                ? updated.review_sync.error ||
                  updated.review_sync.reason ||
                  props.copy.review.syncFailedTitle
                : null;
        selectedBasisEventIds.value = [];
        if (
            props.project?.id !== variables.projectId ||
            !cleaning.summary.value
        )
            return;
        const summary = cleaning.summary.value;
        const previous = summary.results.find(
            (item) => item.episode_index === updated.episode_index,
        );
        const results = summary.results.map((item) =>
            item.episode_index === updated.episode_index ? updated : item,
        );
        cleaning.summary.value = {
            ...summary,
            results,
            passed_count: results.filter((item) => item.status === 'passed')
                .length,
            review_count: results.filter((item) => item.status === 'review')
                .length,
            excluded_count: results.filter((item) => item.status === 'excluded')
                .length,
            unscored_count: results.filter((item) => item.status === 'unscored')
                .length,
        };
        if (variables.action === 'verify' || !previous) return;
        const remaining = results
            .filter((item) => item.status === previous.status)
            .sort((left, right) => left.episode_index - right.episode_index);
        selectedIndex.value =
            (
                remaining.find(
                    (item) => item.episode_index > updated.episode_index,
                ) ?? remaining[0]
            )?.episode_index ?? selectedIndex.value;
    },
});

function selectReportEpisode(index: number) {
    selectedIndex.value = index;
    showReport.value = false;
}

function openFilter(stage: FilterStageId) {
    activeStage.value = stage;
    showReport.value = false;
}

const evidenceSelection = ref<EvidenceSelection | null>(null);

function selectEvidence(selection: EvidenceSelection) {
    evidenceSelection.value = selection;
    if (selection.stageId) openFilter(selection.stageId);
}

function startReplay() {
    showReport.value = false;
    activeStage.value = null;
    replay.start();
}

function runSelectedEpisode() {
    if (selectedEpisode.value)
        cleaning.run.mutate([selectedEpisode.value.episode_index]);
}

function archiveSelectedEpisode() {
    if (selectedIndex.value === null) return;
    archiveState.submit.mutate({ indexes: [selectedIndex.value], force: true });
}

const costTableUnavailable = ref(false);

function openSignedDownload(url: string, filename: string) {
    const anchor = document.createElement('a');
    anchor.href = /^https?:\/\//i.test(url) ? url : apiUrl(url);
    anchor.download = filename;
    document.body.append(anchor);
    anchor.click();
    anchor.remove();
}

const costTable = useMutation({
    mutationFn: async (format: 'json' | 'csv') => {
        const projectId = props.project?.id;
        if (!projectId) throw new Error('No dataset is open');
        const result = await getCostTable(projectId, format);
        if (!result?.url) throw new Error('Cost table URL missing');
        return { projectId, ...result };
    },
    onMutate: () => {
        costTableUnavailable.value = false;
    },
    onError: () => {
        costTableUnavailable.value = true;
    },
    onSuccess: ({ projectId, format, url }) => {
        openSignedDownload(url, `cost-table-${projectId}.${format}`);
    },
});

function submitReview(action: ReviewAction) {
    if (!props.project || selectedIndex.value === null) return;
    reviewSyncWarning.value = null;
    review.mutate({
        projectId: props.project.id,
        episodeIndex: selectedIndex.value,
        action,
        basisEventIds: [...selectedBasisEventIds.value],
    });
}
const episodes = useQuery({
    queryKey: computed(() => ['episodes', props.project?.id]),
    queryFn: () => listEpisodes(props.project!.id),
    enabled: computed(() => Boolean(props.project)),
});
watch(
    () => cleaning.run.data.value,
    (run) => {
        if (!run) return;
        const results = run.cleaning.summary.results;
        const review = results.find((result) => result.status === 'review');
        const scored = results
            .filter((result) => result.score !== null)
            .sort((left, right) => (left.score ?? 1) - (right.score ?? 1));
        selectedIndex.value =
            review?.episode_index ??
            scored[0]?.episode_index ??
            results[0]?.episode_index ??
            null;
    },
);
const detail = useQuery({
    queryKey: computed(() => [
        'filter-detail',
        props.project?.id,
        activeStage.value,
        selectedIndex.value,
    ]),
    queryFn: () =>
        getFilterDetail(
            props.project!.id,
            activeStage.value!,
            selectedIndex.value!,
        ),
    enabled: computed(() =>
        Boolean(
            props.project && activeStage.value && selectedIndex.value !== null,
        ),
    ),
});
const normalizedEvents = useQuery({
    queryKey: computed(() => ['normalized-events', props.project?.id]),
    queryFn: () => getNormalizedEvents(props.project!.id),
    enabled: computed(() => Boolean(props.project)),
});
const episodeNormalizedEvents = useQuery({
    queryKey: computed(() => [
        'episode-normalized-events',
        props.project?.id,
        selectedIndex.value,
    ]),
    queryFn: () =>
        getEpisodeNormalizedEvents(props.project!.id, selectedIndex.value!),
    enabled: computed(() =>
        Boolean(props.project && selectedIndex.value !== null),
    ),
});
const urdfUpload = useMutation({
    mutationFn: (file: File) => uploadKinematicsUrdf(props.project!.id, file),
    onSuccess: () => detail.refetch(),
});
const configSave = useMutation({
    mutationFn: (config: Partial<FilterConfig>) =>
        saveFilterConfig(props.project!.id, config),
    onSuccess: (config) => {
        updatedKinematics.value = config.kinematics;
        const stages: FilterStageId[] = cleaning.enabledStages.value.filter(
            (stage) => stage !== 'kinematic_consistency',
        );
        if (kinematicsConfigured.value) stages.push('kinematic_consistency');
        cleaning.enabledStages.value = stages;
        findingFilters.value = findingFilters.value.filter(
            (filter) => filter !== 'kinematic_consistency',
        );
        if (kinematicsConfigured.value)
            findingFilters.value.push('kinematic_consistency');
        void detail.refetch();
    },
});
watch(selectedIndex, () => {
    activeStage.value = null;
});
watch([() => props.project?.id, selectedIndex], () => {
    evidenceSelection.value = null;
    selectedBasisEventIds.value = [];
    reviewSyncWarning.value = null;
});
const filteredEpisodes = computed(() => {
    const term = search.value.trim().toLowerCase();
    return (episodes.data.value ?? []).filter((episode) => {
        const text = [
            `#${String(episode.episode_index).padStart(6, '0')}`,
            `Episode ${String(episode.episode_index).padStart(6, '0')}`,
            ...episode.tasks,
            ...(episode.subtasks ?? []).flatMap((item) => [
                item.prompt,
                item.skill ?? '',
            ]),
        ]
            .join(' ')
            .toLowerCase();
        if (!text.includes(term)) return false;
        const selectedFilters = findingFilters.value;
        const usingDefaults =
            selectedFilters.length === defaultStages.length &&
            defaultStages.every((stage) => selectedFilters.includes(stage));
        if (
            usingDefaults ||
            selectedFilters.length === 0 ||
            !cleaning.summary.value ||
            !cleaning.filters.value
        )
            return true;
        const filterEpisode = cleaning.filters.value?.episodes.find(
            (item) => item.episode_index === episode.episode_index,
        );
        const quality = cleaning.summary.value?.results.find(
            (item) => item.episode_index === episode.episode_index,
        );
        return selectedFilters.every((filter) => {
            if (filter === 'vlm_failed')
                return Boolean(
                    quality?.findings.some(
                        (finding) => finding.code === filter,
                    ),
                );
            const result =
                filterEpisode?.stage_status[
                    filter as keyof typeof filterEpisode.stage_status
                ];
            return Boolean(
                result && !result.skipped_reason && result.count > 0,
            );
        });
    });
});
const findingCounts = computed(() => {
    const counts: Record<string, number> = {};
    for (const stage of cleaning.filters.value?.stages ?? [])
        counts[stage.id] = stage.count;
    const results = cleaning.summary.value?.results ?? [];
    counts.vlm_failed = results.filter((result) =>
        result.findings?.some((finding) => finding.code === 'vlm_failed'),
    ).length;
    return counts;
});
const reportOpen = computed(
    () => showReport.value && Boolean(cleaning.summary.value),
);
const datasetExport = useDatasetExport(
    computed(() => props.project),
    computed(() => episodes.data.value ?? []),
    filteredEpisodes,
    selectedIndex,
    checkedIndexes,
    cleaning.summary,
);
const archiveState = useArchive(
    computed(() => props.project),
    computed(() => props.projectUuid),
    cleaning.summary,
);
const selectedEpisode = computed(() =>
    (episodes.data.value ?? []).find(
        (episode) => episode.episode_index === selectedIndex.value,
    ),
);
const annotationClock = useAnnotationClock({
    durationSeconds: computed(
        () => selectedEpisode.value?.duration_seconds ?? null,
    ),
    frameCount: computed(() => selectedEpisode.value?.length ?? null),
    fps: computed(() => props.project?.dataset.fps ?? null),
});
const labelTimeline = useQuery({
    queryKey: computed(() => [
        'label-timeline',
        props.project?.id,
        selectedIndex.value,
    ]),
    queryFn: () => getLabelTimeline(props.project!.id, selectedIndex.value!),
    enabled: computed(() =>
        Boolean(props.project && selectedIndex.value !== null),
    ),
    retry: false,
});
const reportSignals = useQuery({
    queryKey: computed(() => [
        'report-signals',
        props.project?.id,
        selectedIndex.value,
    ]),
    queryFn: () => getReportSignals(props.project!.id, selectedIndex.value!),
    enabled: computed(() =>
        Boolean(props.project && selectedIndex.value !== null),
    ),
    retry: false,
});
watch([() => props.project?.id, selectedIndex], () => {
    annotationClock.reset();
});
const highlightBand = computed(() =>
    buildSignalHighlightBand(evidenceSelection.value, {
        episodeDurationSeconds: selectedEpisode.value?.duration_seconds ?? null,
        frameCount: selectedEpisode.value?.length ?? null,
        fps: props.project?.dataset.fps ?? null,
    }),
);
const kinematicsConfigured = computed(() => {
    const config =
        updatedKinematics.value ?? props.project?.filter_config?.kinematics;
    return Boolean(
        config?.urdf_path &&
        config.end_effector_link &&
        config.joint_names.length > 0 &&
        config.eef_position_indices.length > 0,
    );
});
const selectedResult = computed(() =>
    cleaning.summary.value?.results.find(
        (item) => item.episode_index === selectedIndex.value,
    ),
);
watch(
    () => props.project?.id,
    (projectId) => {
        selectedIndex.value = projectId ? 0 : null;
        checkedIndexes.value = [];
        search.value = '';
        findingFilters.value = [...defaultStages];
        const config = props.project?.filter_config?.kinematics;
        if (
            config?.urdf_path &&
            config.end_effector_link &&
            config.joint_names.length > 0 &&
            config.eef_position_indices.length > 0
        ) {
            findingFilters.value.push('kinematic_consistency');
        }
        if (props.vlm.enabled) findingFilters.value.push('vlm_failed');
        updatedKinematics.value = null;
        showReport.value = false;
        costTableUnavailable.value = false;
    },
);
</script>

<style scoped>
.quality-page {
    --q-border: #dee2e6;
    --q-border-strong: #ced4da;
    --q-bg: #f5f6f8;
    --q-card: #ffffff;
    --q-text: #212529;
    --q-muted: #868e96;
    --q-primary: #1976d2;
    display: flex;
    flex-direction: column;
    gap: 12px;
    min-width: 0;
    padding: 16px 0 28px;
    color: var(--q-text);
}
.empty-state {
    padding: 24px;
}
.dataset-strip {
    display: grid;
    grid-template-columns: repeat(5, minmax(0, 1fr));
    border: 1px solid var(--q-border);
    border-radius: 10px;
    background: #ffffff;
}
.dataset-strip > div {
    min-width: 0;
    padding: 13px 17px;
    border-right: 1px solid var(--q-border);
}
.dataset-strip > div:last-child {
    border-right: 0;
}
.dataset-strip span {
    display: block;
    overflow: hidden;
    color: var(--q-muted);
    font-size: 10px;
    font-weight: 800;
    letter-spacing: 0.12em;
    text-overflow: ellipsis;
    text-transform: uppercase;
    white-space: nowrap;
}
.dataset-strip strong {
    display: block;
    overflow: hidden;
    margin-top: 4px;
    font-size: 14px;
    text-overflow: ellipsis;
    white-space: nowrap;
}
.quality-alerts {
    display: flex;
    flex-direction: column;
    gap: 10px;
}
.quality-alerts:empty {
    display: none;
}
.export-result {
    margin: 0;
    padding: 9px 18px;
    border-bottom: 1px solid #a5d6a7;
    background: #e8f5e9;
    color: #2e7d32;
    font-size: 11px;
    overflow-wrap: anywhere;
}
.quality-loading {
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 48px 16px;
}
.workspace {
    display: grid;
    grid-template-columns: 285px minmax(0, 1fr) 8px var(
            --quality-panel-width,
            300px
        );
    align-items: stretch;
    min-width: 0;
    min-height: 680px;
    overflow: hidden;
    border: 1px solid var(--q-border);
    border-radius: 10px;
    background: var(--q-bg);
}
.workspace.report-mode {
    grid-template-columns: 285px minmax(0, 1fr);
}
.episode-panel {
    contain: size;
    display: grid;
    grid-template-rows: 58px minmax(0, 1fr);
    min-width: 0;
    min-height: 0;
    overflow: hidden;
    border-right: 1px solid var(--q-border);
    background: var(--q-bg);
}
.panel-heading {
    height: 58px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    padding: 0 16px;
    border-bottom: 1px solid var(--q-border);
    color: var(--q-text);
    font-size: 13px;
    font-weight: 800;
}
.panel-heading small {
    color: var(--q-muted);
    font-size: 11px;
    font-weight: 500;
}
.sidebar-scroll {
    display: flex;
    flex-direction: column;
    gap: 12px;
    min-height: 0;
    padding: 8px;
    overflow: auto;
}
.search-box {
    display: grid;
    gap: 7px;
    padding: 10px;
    border: 1px solid var(--q-border);
    border-radius: 8px;
    background: var(--q-bg);
    color: var(--q-muted);
    font-size: 11px;
    font-weight: 850;
}
.search-box :deep(input) {
    background: #f8f9fa;
}
.viewer-panel {
    min-width: 0;
    min-height: 0;
    display: flex;
    flex-direction: column;
    background: #f8f9fa;
}
.viewer-toolbar {
    min-height: 74px;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 12px 18px;
    border-bottom: 1px solid var(--q-border);
}
.viewer-toolbar h2 {
    margin: 2px 0 0;
    font-size: 18px;
}
.eyebrow {
    color: var(--q-muted);
    font-size: 10px;
    font-weight: 800;
    letter-spacing: 0.18em;
}
.actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
}
.actions :deep(.ant-btn) {
    font-size: 12px;
}
.toolbar-cost {
    display: inline-flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
}
.viewer-stage {
    flex: 0 0 auto;
    min-height: 0;
    height: clamp(530px, 72vh, 900px);
    overflow-x: hidden;
    overflow-y: auto;
    background: #f0f2f5;
}
.episode-body {
    display: flex;
    flex-direction: column;
    gap: 12px;
    min-width: 0;
    padding: 14px 18px;
}
.episode-body :deep(.linked-timeline),
.episode-body :deep(.normalized-events),
.episode-body :deep(.label-timeline),
.episode-body :deep(.sidecar-notes),
.episode-body :deep(.filter-detail),
.episode-body :deep(.stage-panel),
.episode-body :deep(.viewer) {
    padding: 14px;
    border: 1px solid var(--q-border);
    border-radius: 8px;
    background: #ffffff;
}
.episode-body :deep(.ant-card) {
    border-color: var(--q-border);
    border-radius: 8px;
}
.replay-placeholder {
    margin: 0;
    padding: 24px;
    border: 1px dashed var(--q-border-strong);
    border-radius: 8px;
    background: #f8f9fa;
    color: var(--q-muted);
    font-size: 12px;
    text-align: center;
}
.episode-detail {
    margin-top: auto;
    min-height: 75px;
    display: grid;
    grid-template-columns: 130px 130px 1fr;
    gap: 12px;
    padding: 15px 18px;
    border-top: 1px solid var(--q-border);
    background: #ffffff;
}
.episode-detail span {
    display: block;
    color: var(--q-muted);
    font-size: 10px;
    font-weight: 800;
    letter-spacing: 0.12em;
    text-transform: uppercase;
}
.episode-detail strong {
    display: block;
    margin-top: 5px;
    font-size: 12px;
}
.episode-detail .task strong {
    color: #495057;
    font-weight: 550;
}
.episode-empty {
    display: flex;
    align-items: center;
    justify-content: center;
    min-height: 320px;
    padding: 24px;
    text-align: center;
}
.episode-empty h3 {
    margin: 0 0 6px;
    color: #374151;
    font-size: 15px;
    font-weight: 600;
}
.episode-empty p {
    margin: 0;
    color: var(--q-muted);
    font-size: 12px;
    line-height: 1.6;
}
.quality-resizer {
    position: relative;
    align-self: stretch;
    border-left: 1px solid var(--q-border);
    border-right: 1px solid var(--q-border);
    background: #ffffff;
    cursor: col-resize;
    touch-action: none;
}
.quality-resizer::after {
    position: absolute;
    top: 12px;
    bottom: 12px;
    left: 50%;
    width: 2px;
    border-radius: 999px;
    background: #adb5bd;
    content: '';
    transform: translateX(-50%);
}
.quality-resizer:hover::after,
.quality-resizer:focus-visible::after {
    background: var(--q-primary);
}
.quality-resizer:focus-visible {
    outline: 2px solid var(--q-primary);
    outline-offset: -2px;
}
.quality-panel {
    min-width: 0;
    min-height: 0;
    overflow: auto;
    background: var(--q-bg);
}
.quality-body {
    padding: 16px;
}
.side-card {
    display: flex;
    flex-direction: column;
    gap: 12px;
    min-width: 0;
    overflow-wrap: anywhere;
}
.side-head h3 {
    margin: 0 0 4px;
    color: var(--q-text);
    font-size: 14px;
    font-weight: 800;
}
.side-head p {
    margin: 0;
    color: var(--q-muted);
    font-size: 11px;
    line-height: 1.5;
}
.side-archive {
    display: flex;
    justify-content: flex-start;
}
.side-empty {
    margin: 0;
    padding: 16px;
    border: 1px dashed var(--q-border-strong);
    border-radius: 8px;
    background: #ffffff;
    color: var(--q-muted);
    font-size: 12px;
    line-height: 1.6;
}
@media (max-width: 1200px) {
    .dataset-strip {
        grid-template-columns: repeat(3, minmax(0, 1fr));
    }
    .dataset-strip > div:nth-child(3n) {
        border-right: 0;
    }
    .dataset-strip > div:nth-child(-n + 3) {
        border-bottom: 1px solid var(--q-border);
    }
    .workspace,
    .workspace.report-mode {
        grid-template-columns: minmax(0, 1fr);
    }
    .episode-panel {
        contain: none;
        max-height: 420px;
        border-right: 0;
        border-bottom: 1px solid var(--q-border);
    }
    .quality-resizer {
        display: none;
    }
    .quality-panel {
        border-top: 1px solid var(--q-border);
    }
}
</style>
