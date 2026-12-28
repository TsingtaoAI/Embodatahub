<template>
    <div>
        <div class="q-pa-md">
            <div class="text-h5 q-mb-md">
                {{ project?.name ?? $t('project.datasets') }}
            </div>
            <div class="text-grey-7 q-mb-lg">
                {{ project?.description ?? '' }}
            </div>

            <q-btn
                color="primary"
                icon="sym_o_add"
                :label="$t('project.importDataset')"
                class="q-mb-md"
                @click="navigateToRdsImport"
            />

            <q-card v-if="collectionTasks.length" flat bordered class="q-mb-lg">
                <q-card-section class="text-h6">采集任务</q-card-section>
                <q-list separator>
                    <q-item
                        v-for="item in collectionTasks"
                        :key="item.taskUuid"
                    >
                        <q-item-section>
                            <q-item-label>{{ item.name }}</q-item-label>
                            <q-item-label caption>
                                {{ item.sourceType }} · {{ item.status }} ·
                                Dataset {{ item.datasetStatus }}
                                <span v-if="item.status === 'uploading'">
                                    · {{ Math.round(item.progress) }}%</span
                                >
                            </q-item-label>
                        </q-item-section>
                        <q-item-section side>
                            <q-btn
                                v-if="item.datasetStatus === 'ready'"
                                flat
                                dense
                                color="primary"
                                label="打开质检"
                                @click="openTaskQuality(item.taskUuid)"
                            />
                            <q-badge
                                v-else
                                color="orange-8"
                                label="Draft，暂不可质检"
                            />
                        </q-item-section>
                    </q-item>
                </q-list>
            </q-card>

            <div class="row q-col-gutter-sm q-mb-md">
                <q-select
                    v-model="sourceFilter"
                    :options="sourceOptions"
                    emit-value
                    map-options
                    :label="$t('project.source')"
                    dense
                    outlined
                    class="col-12 col-sm-3"
                />
                <q-select
                    v-model="fidelityFilter"
                    :options="fidelityOptions"
                    emit-value
                    map-options
                    :label="$t('project.fidelity')"
                    dense
                    outlined
                    clearable
                    class="col-12 col-sm-3"
                />
                <q-select
                    v-model="gradeFilter"
                    :options="gradeOptions"
                    emit-value
                    map-options
                    :label="$t('project.authorizationGrade')"
                    dense
                    outlined
                    class="col-12 col-sm-3"
                />
                <q-input
                    v-model="sceneFilter"
                    :label="$t('project.filterByScene')"
                    dense
                    outlined
                    clearable
                    class="col-12 col-sm-3"
                />
                <q-input
                    v-model="taskFilter"
                    :label="$t('project.filterByTask')"
                    dense
                    outlined
                    clearable
                    class="col-12 col-sm-4"
                />
            </div>

            <!-- Loading -->
            <div v-if="loading" class="text-center q-py-xl">
                <q-spinner size="48px" color="primary" />
                <div class="text-grey-7 q-mt-md">
                    {{ $t('common.loading') }}
                </div>
            </div>

            <!-- Error -->
            <div v-else-if="error" class="text-center q-py-xl">
                <q-icon name="sym_o_error" size="48px" color="negative" />
                <div class="text-negative q-mt-md">{{ error }}</div>
            </div>

            <!-- Empty -->
            <div v-else-if="datasets.length === 0" class="text-center q-py-xl">
                <q-icon name="sym_o_folder_off" size="64px" color="grey-6" />
                <div class="text-h6 text-grey-7 q-mt-md">
                    {{ $t('project.noDatasets') }}
                </div>
                <p class="text-grey-6">{{ $t('project.noDatasetsHint') }}</p>
            </div>

            <!-- Table -->
            <q-table
                v-else
                :rows="datasets"
                :columns="columns"
                row-key="uuid"
                flat
                bordered
            >
                <template #body-cell-format="props">
                    <q-td :props="props">
                        <q-badge
                            color="primary"
                            :label="props.row.format"
                            outline
                        />
                    </q-td>
                </template>
                <template #body-cell-authorizationGrade="props">
                    <q-td :props="props">{{
                        gradeLabel(props.row.authorizationGrade)
                    }}</q-td>
                </template>
                <template #body-cell-excludedEpisodeCount="props">
                    <q-td :props="props">
                        <q-badge
                            v-if="props.row.excludedEpisodeCount"
                            color="orange-8"
                            :label="
                                $t('project.policyExcluded', {
                                    count: props.row.excludedEpisodeCount,
                                })
                            "
                        />
                        <span v-else class="text-grey-6">—</span>
                    </q-td>
                </template>
                <template #body-cell-evidence="props">
                    <q-td :props="props">
                        <q-btn
                            flat
                            dense
                            color="primary"
                            icon="sym_o_visibility"
                            :label="$t('project.viewEvidence')"
                            @click="openEvidence(props.row)"
                        />
                    </q-td>
                </template>
                <template #body-cell-qualityStatus="props">
                    <q-td :props="props">
                        <span
                            v-if="props.row.passedCount > 0"
                            class="q-mr-sm"
                            style="color: #2e7d32"
                        >
                            {{ $t('project.passed') }}
                            {{ props.row.passedCount }}
                        </span>
                        <span
                            v-if="props.row.reviewCount > 0"
                            class="q-mr-sm"
                            style="color: #e65100"
                        >
                            {{ $t('project.review') }}
                            {{ props.row.reviewCount }}
                        </span>
                        <span
                            v-if="props.row.excludedCount > 0"
                            class="q-mr-sm"
                            style="color: #c62828"
                        >
                            {{ $t('project.excluded') }}
                            {{ props.row.excludedCount }}
                        </span>
                        <span
                            v-if="
                                !props.row.passedCount &&
                                !props.row.reviewCount &&
                                !props.row.excludedCount
                            "
                            class="text-grey-6"
                            >{{ $t('project.unprocessed') }}</span
                        >
                    </q-td>
                </template>
            </q-table>
            <q-banner
                v-if="archiveError"
                class="bg-orange-1 text-orange-10 q-mt-md"
            >
                {{ archiveError }}
            </q-banner>
            <q-card flat bordered class="q-mt-lg">
                <q-card-section>
                    <div class="text-h6">{{ $t('project.costReport') }}</div>
                    <div v-if="costsLoading" class="q-py-md text-grey-7">
                        {{ $t('common.loading') }}
                    </div>
                    <q-banner
                        v-else-if="costError"
                        class="bg-orange-1 text-orange-10 q-mt-md"
                    >
                        {{ costError }}
                    </q-banner>
                    <template v-else-if="costReport">
                        <div class="row q-col-gutter-md q-mt-sm">
                            <div class="col-12 col-sm-3">
                                <div class="text-caption text-grey-7">
                                    {{ $t('project.projectTotal') }}
                                </div>
                                <div class="text-subtitle1">
                                    {{ projectCostTotal }}
                                </div>
                            </div>
                            <div class="col-12 col-sm-3">
                                <div class="text-caption text-grey-7">
                                    {{ $t('project.measuredCost') }}
                                </div>
                                <div class="text-subtitle1">
                                    {{ sourceCostTotal('measured') }}
                                </div>
                            </div>
                            <div class="col-12 col-sm-3">
                                <div class="text-caption text-grey-7">
                                    {{ $t('project.estimatedCost') }}
                                </div>
                                <div class="text-subtitle1">
                                    {{ sourceCostTotal('estimated') }}
                                </div>
                            </div>
                            <div class="col-12 col-sm-3">
                                <div class="text-caption text-grey-7">
                                    {{ $t('project.calibration') }}
                                </div>
                                <q-badge
                                    color="orange-8"
                                    :label="calibrationLabel"
                                />
                            </div>
                        </div>
                        <div class="text-caption text-grey-7 q-mt-sm">
                            {{
                                $t('project.unrecordedCostCount', {
                                    count: costReport.totals.unrecordedCount,
                                })
                            }}
                        </div>
                        <q-table
                            class="q-mt-md"
                            flat
                            bordered
                            :row-key="costRowKey"
                            :rows="costReport.episodes"
                            :columns="costColumns"
                            :pagination="{ rowsPerPage: 10 }"
                            :no-data-label="$t('project.noCostRecords')"
                        >
                            <template #body-cell-datasetUuid="props">
                                <q-td :props="props">{{
                                    datasetLabel(props.row.datasetUuid)
                                }}</q-td>
                            </template>
                            <template #body-cell-costSource="props">
                                <q-td :props="props">
                                    <q-badge
                                        :color="
                                            costSourceColor(
                                                props.row.costSource,
                                            )
                                        "
                                        :label="
                                            costSourceLabel(
                                                props.row.costSource,
                                            )
                                        "
                                    />
                                </q-td>
                            </template>
                            <template #body-cell-cost="props">
                                <q-td :props="props">{{
                                    formatCost(
                                        props.row.cost,
                                        props.row.costSource,
                                    )
                                }}</q-td>
                            </template>
                        </q-table>
                        <div class="text-subtitle2 q-mt-lg">
                            {{ $t('project.budgetEvents') }}
                        </div>
                        <q-list
                            v-if="costReport.budgetEvents.length"
                            bordered
                            separator
                            class="q-mt-sm"
                        >
                            <q-item
                                v-for="(
                                    event, index
                                ) in costReport.budgetEvents"
                                :key="`${event.event}-${event.at ?? event.accepted_at ?? index}`"
                            >
                                <q-item-section>
                                    <q-item-label>{{
                                        budgetEventLabel(event.event)
                                    }}</q-item-label>
                                    <q-item-label caption>
                                        {{ $t('project.budgetEstimate') }}:
                                        {{
                                            formatCost(
                                                event.estimate,
                                                'estimated',
                                            )
                                        }}
                                        <span v-if="event.budget !== undefined">
                                            · {{ $t('project.budgetLimit') }}:
                                            {{
                                                formatCost(
                                                    event.budget,
                                                    'estimated',
                                                )
                                            }}</span
                                        >
                                    </q-item-label>
                                </q-item-section>
                                <q-item-section side>
                                    <q-item-label caption>{{
                                        event.actor?.name ??
                                        event.actor?.uuid ??
                                        ''
                                    }}</q-item-label>
                                    <q-item-label caption>{{
                                        event.at ?? event.accepted_at ?? ''
                                    }}</q-item-label>
                                </q-item-section>
                            </q-item>
                        </q-list>
                        <div v-else class="text-grey-6 q-mt-sm">
                            {{ $t('project.noBudgetEvents') }}
                        </div>
                    </template>
                </q-card-section>
            </q-card>
        </div>
        <project-dataset-evidence-dialog
            v-model="showEvidence"
            :dataset="selectedDataset"
            :grade="gradeFilter"
            :source="sourceFilter"
            :fidelity-status="fidelityFilter"
            :bundles="archiveBundles"
            :archive-error="archiveError"
        />
    </div>
</template>

<script setup lang="ts">
import type { ProjectWithRequiredTagsDto } from '@rslstudio/api-dto/types/project/project-with-required-tags.dto';
import type { RdsDatasetSummaryDto } from '@rslstudio/api-dto/types/rds/rds-dataset.dto';
import ProjectDatasetEvidenceDialog from 'src/components/project-dataset-evidence-dialog.vue';
import ENV from 'src/environment';
import { useProjectUUID } from 'src/hooks/router-hooks';
import { getProject } from 'src/services/queries/project';
import {
    getArchiveBundles,
    getCollectionTasksByProject,
    getDatasetsByProject,
    getProjectCosts,
    type CollectionTaskSummary,
    type RdsArchiveBundleSummary,
    type RdsDatasetFilters,
    type RdsProjectCostReport,
} from 'src/services/queries/rds';
import { computed, onMounted, ref, watch } from 'vue';
import { useI18n } from 'vue-i18n';
import { useRouter } from 'vue-router';

const $router = useRouter();
const { t } = useI18n();
const projectUuid = useProjectUUID();

const project = ref<ProjectWithRequiredTagsDto | null>(null);
const datasets = ref<RdsDatasetSummaryDto[]>([]);
const collectionTasks = ref<CollectionTaskSummary[]>([]);
const loading = ref(true);
const error = ref<string | null>(null);
const sourceFilter = ref('');
const fidelityFilter = ref('');
const gradeFilter = ref('');
const sceneFilter = ref('');
const taskFilter = ref('');
const archiveBundles = ref<RdsArchiveBundleSummary[]>([]);
const archiveError = ref<string | null>(null);
const costReport = ref<RdsProjectCostReport | null>(null);
const costError = ref<string | null>(null);
const costsLoading = ref(false);
const selectedDataset = ref<RdsDatasetSummaryDto | null>(null);
const showEvidence = ref(false);
let loadToken = 0;

const sourceOptions = computed(() => [
    { label: t('project.allSources'), value: '' },
    { label: t('project.sourceReal'), value: 'real' },
    { label: t('project.sourceSynthetic'), value: 'synthetic' },
    { label: t('project.sourceMixed'), value: 'mixed' },
    { label: t('project.sourceUnclassified'), value: 'unclassified' },
]);

const fidelityOptions = computed(() => [
    { label: t('project.allFidelity'), value: '' },
    { label: t('project.fidelityRecorded'), value: 'recorded' },
    { label: t('project.fidelityUnavailable'), value: 'unavailable' },
    { label: t('project.fidelityUnverified'), value: 'unverified' },
    { label: t('project.fidelityUnrecorded'), value: 'unrecorded' },
]);

const gradeOptions = computed(() => [
    { label: t('project.defaultGrade'), value: '' },
    { label: t('project.realOnly'), value: 'real_only' },
    { label: t('project.syntheticOnly'), value: 'synthetic_only' },
]);

const costColumns = computed(() => [
    {
        name: 'datasetUuid',
        label: t('project.dataset'),
        field: 'datasetUuid',
        align: 'left' as const,
    },
    {
        name: 'episodeIndex',
        label: t('project.episode'),
        field: 'episodeIndex',
        align: 'center' as const,
    },
    {
        name: 'costSource',
        label: t('project.costSource'),
        field: 'costSource',
        align: 'left' as const,
    },
    {
        name: 'cost',
        label: t('project.cost'),
        field: 'cost',
        align: 'right' as const,
    },
]);

const calibrationLabel = computed(() =>
    costReport.value?.calibrationStatus === 'calibrated'
        ? t('project.calibrated')
        : t('project.uncalibrated'),
);

const projectCostTotal = computed(() => {
    if (!costReport.value) return t('project.unrecorded');
    const hasRecordedCost = costReport.value.episodes.some(
        (episode) =>
            episode.costSource !== 'unrecorded' && episode.cost !== null,
    );
    return hasRecordedCost
        ? formatCost(costReport.value.totals.projectTotal, 'measured')
        : t('project.unrecorded');
});

function sourceLabel(value: string): string {
    if (value === 'real') return t('project.sourceReal');
    if (value === 'synthetic') return t('project.sourceSynthetic');
    if (value === 'mixed') return t('project.sourceMixed');
    return t('project.sourceUnclassified');
}

function gradeLabel(value: string | null | undefined): string {
    if (value === 'real_only') return t('project.realOnly');
    if (value === 'synthetic_only') return t('project.syntheticOnly');
    return t('project.noGrade');
}

function costSourceLabel(value: string): string {
    if (value === 'measured') return t('project.measured');
    if (value === 'estimated') return t('project.estimated');
    return t('project.unrecorded');
}

function costSourceColor(value: string): string {
    if (value === 'measured') return 'positive';
    if (value === 'estimated') return 'orange-8';
    return 'grey-7';
}

function costRowKey(row: {
    datasetUuid: string;
    episodeIndex: number;
}): string {
    return `${row.datasetUuid}-${row.episodeIndex}`;
}

function datasetLabel(uuid: string): string {
    return (
        datasets.value.find((dataset) => dataset.uuid === uuid)?.name ?? uuid
    );
}

function formatCost(value: number | null | undefined, source: string): string {
    if (value === null || value === undefined || source === 'unrecorded') {
        return t('project.unrecorded');
    }
    return value.toFixed(8);
}

function sourceCostTotal(source: 'measured' | 'estimated'): string {
    if (!costReport.value) return t('project.unrecorded');
    const hasSource = costReport.value.episodes.some(
        (episode) => episode.costSource === source,
    );
    if (!hasSource) return t('project.unrecorded');
    return formatCost(costReport.value.totals[source], source);
}

function budgetEventLabel(event: string): string {
    return event === 'paused'
        ? t('project.budgetPaused')
        : t('project.budgetContinued');
}

const columns = computed(() => [
    {
        name: 'name',
        label: t('project.datasetName'),
        field: 'name',
        align: 'left' as const,
        sortable: true,
    },
    {
        name: 'format',
        label: t('project.format'),
        field: 'format',
        align: 'left' as const,
        sortable: true,
    },
    {
        name: 'authorizationGrade',
        label: t('project.authorizationGrade'),
        field: 'authorizationGrade',
        align: 'left' as const,
    },
    {
        name: 'excludedEpisodeCount',
        label: t('project.policy'),
        field: 'excludedEpisodeCount',
        align: 'left' as const,
    },
    {
        name: 'source',
        label: t('project.source'),
        field: (row: RdsDatasetSummaryDto) =>
            row.source ?? row.origin ?? 'unclassified',
        align: 'left' as const,
        sortable: true,
        format: (value: string) => sourceLabel(value),
    },
    {
        name: 'scene',
        label: t('project.scene'),
        field: (row: RdsDatasetSummaryDto) => row.scene ?? '',
        align: 'left' as const,
        sortable: true,
        format: (value: string) => value || t('project.unrecorded'),
    },
    {
        name: 'taskVersion',
        label: t('project.taskVersion'),
        field: (row: RdsDatasetSummaryDto) => row.taskVersion ?? '',
        align: 'left' as const,
        sortable: true,
        format: (value: string) => value || t('project.unrecorded'),
    },
    {
        name: 'generatorVersion',
        label: t('project.generatorVersion'),
        field: (row: RdsDatasetSummaryDto) => row.generatorVersion ?? '',
        align: 'left' as const,
        sortable: true,
        format: (value: string) => value || t('project.unrecorded'),
    },
    {
        name: 'totalEpisodes',
        label: t('project.episodes'),
        field: 'totalEpisodes',
        align: 'center' as const,
        sortable: true,
    },
    {
        name: 'totalFrames',
        label: t('project.totalFrames'),
        field: (row: RdsDatasetSummaryDto) => row.totalFrames.toLocaleString(),
        align: 'right' as const,
        sortable: true,
    },
    {
        name: 'fps',
        label: t('project.frameRate'),
        field: 'fps',
        align: 'center' as const,
        sortable: true,
        format: (value: number) => `${value} Hz`,
    },
    {
        name: 'qualityStatus',
        label: t('project.qualityStatus'),
        field: 'passedCount',
        align: 'left' as const,
        sortable: true,
    },
    {
        name: 'evidence',
        label: t('project.evidence'),
        field: 'uuid',
        align: 'left' as const,
    },
]);

async function loadData(loadArchive = false, loadCosts = false) {
    if (!projectUuid.value) {
        error.value = t('errors.projectUuidNotFound');
        loading.value = false;
        return;
    }
    const token = ++loadToken;
    try {
        loading.value = true;
        error.value = null;
        const filters: RdsDatasetFilters = {};
        if (sourceFilter.value) filters.source = sourceFilter.value;
        if (fidelityFilter.value) filters.fidelityStatus = fidelityFilter.value;
        if (gradeFilter.value) filters.grade = gradeFilter.value;
        if (sceneFilter.value.trim()) filters.scene = sceneFilter.value.trim();
        if (taskFilter.value.trim()) filters.task = taskFilter.value.trim();
        const [projectData, datasetsData, taskData] = await Promise.all([
            getProject(projectUuid.value),
            getDatasetsByProject(projectUuid.value, filters),
            getCollectionTasksByProject(projectUuid.value),
        ]);
        if (token !== loadToken) return;
        project.value = projectData;
        datasets.value = datasetsData;
        collectionTasks.value = taskData;
        if (loadArchive) {
            archiveError.value = null;
            try {
                archiveBundles.value = await getArchiveBundles(
                    projectUuid.value,
                );
            } catch (archiveCause) {
                archiveError.value =
                    archiveCause instanceof Error
                        ? archiveCause.message
                        : t('project.archiveUnavailable');
                archiveBundles.value = [];
            }
        }
        if (loadCosts) {
            costsLoading.value = true;
            costError.value = null;
            try {
                costReport.value = await getProjectCosts(projectUuid.value);
            } catch (costCause) {
                costError.value =
                    costCause instanceof Error
                        ? costCause.message
                        : t('project.costUnavailable');
                costReport.value = null;
            } finally {
                costsLoading.value = false;
            }
        }
    } catch (error_) {
        if (token !== loadToken) return;
        error.value =
            error_ instanceof Error
                ? error_.message
                : t('errors.loadDatasetsFailed');
    } finally {
        if (token === loadToken) loading.value = false;
    }
}

watch(
    [sourceFilter, fidelityFilter, gradeFilter, sceneFilter, taskFilter],
    () => {
        if (projectUuid.value) void loadData();
    },
);

function openEvidence(dataset: RdsDatasetSummaryDto) {
    selectedDataset.value = dataset;
    showEvidence.value = true;
}

function navigateToRdsImport() {
    const query = projectUuid.value ? { projectUuid: projectUuid.value } : {};
    void $router.push({ path: '/collection-tasks/new', query });
}

function openTaskQuality(taskUuid: string) {
    const url = new URL(ENV.RDS_FRONTEND_URL);
    url.searchParams.set('taskId', taskUuid);
    window.location.assign(url.toString());
}

onMounted(() => {
    void loadData(true, true);
});
</script>
