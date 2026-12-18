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
                <div class="text-grey-7 q-mt-md">{{ $t('common.loading') }}</div>
            </div>

            <!-- Error -->
            <div v-else-if="error" class="text-center q-py-xl">
                <q-icon name="sym_o_error" size="48px" color="negative" />
                <div class="text-negative q-mt-md">{{ error }}</div>
            </div>

            <!-- Empty -->
            <div v-else-if="datasets.length === 0" class="text-center q-py-xl">
                <q-icon name="sym_o_folder_off" size="64px" color="grey-6" />
                <div class="text-h6 text-grey-7 q-mt-md">{{ $t('project.noDatasets') }}</div>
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
                        <q-badge color="primary" :label="props.row.format" outline />
                    </q-td>
                </template>
                <template #body-cell-qualityStatus="props">
                    <q-td :props="props">
                        <span v-if="props.row.passedCount > 0" class="q-mr-sm" style="color:#2e7d32">
                            {{ $t('project.passed') }} {{ props.row.passedCount }}
                        </span>
                        <span v-if="props.row.reviewCount > 0" class="q-mr-sm" style="color:#e65100">
                            {{ $t('project.review') }} {{ props.row.reviewCount }}
                        </span>
                        <span v-if="props.row.excludedCount > 0" class="q-mr-sm" style="color:#c62828">
                            {{ $t('project.excluded') }} {{ props.row.excludedCount }}
                        </span>
                        <span
                            v-if="!props.row.passedCount && !props.row.reviewCount && !props.row.excludedCount"
                            class="text-grey-6"
                        >{{ $t('project.unprocessed') }}</span>
                    </q-td>
                </template>
            </q-table>
        </div>
    </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue';
import { useRouter } from 'vue-router';
import { useI18n } from 'vue-i18n';
import { useProjectUUID } from 'src/hooks/router-hooks';
import { getProject } from 'src/services/queries/project';
import { getDatasetsByProject, type RdsDatasetFilters } from 'src/services/queries/rds';
import type { RdsDatasetSummaryDto } from '@rslstudio/api-dto/types/rds/rds-dataset.dto';
import type { ProjectWithRequiredTagsDto } from '@rslstudio/api-dto/types/project/project-with-required-tags.dto';

const $router = useRouter();
const { t } = useI18n();
const projectUuid = useProjectUUID();

const project = ref<ProjectWithRequiredTagsDto | null>(null);
const datasets = ref<RdsDatasetSummaryDto[]>([]);
const loading = ref(true);
const error = ref<string | null>(null);
const sourceFilter = ref('');
const sceneFilter = ref('');
const taskFilter = ref('');
let loadToken = 0;

const sourceOptions = computed(() => [
    { label: t('project.allSources'), value: '' },
    { label: t('project.sourceReal'), value: 'real' },
    { label: t('project.sourceSynthetic'), value: 'synthetic' },
    { label: t('project.sourceMixed'), value: 'mixed' },
    { label: t('project.sourceUnclassified'), value: 'unclassified' },
]);

function sourceLabel(value: string): string {
    if (value === 'real') return t('project.sourceReal');
    if (value === 'synthetic') return t('project.sourceSynthetic');
    if (value === 'mixed') return t('project.sourceMixed');
    return t('project.sourceUnclassified');
}

const columns = computed(() => [
    { name: 'name', label: t('project.datasetName'), field: 'name', align: 'left' as const, sortable: true },
    { name: 'format', label: t('project.format'), field: 'format', align: 'left' as const, sortable: true },
    {
        name: 'source',
        label: t('project.source'),
        field: (row: RdsDatasetSummaryDto) => row.source ?? row.origin ?? 'unclassified',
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
    { name: 'totalEpisodes', label: t('project.episodes'), field: 'totalEpisodes', align: 'center' as const, sortable: true },
    {
        name: 'totalFrames',
        label: t('project.totalFrames'),
        field: (row: RdsDatasetSummaryDto) => row.totalFrames.toLocaleString(),
        align: 'right' as const,
        sortable: true,
    },
    { name: 'fps', label: t('project.frameRate'), field: 'fps', align: 'center' as const, sortable: true, format: (value: number) => `${value} Hz` },
    { name: 'qualityStatus', label: t('project.qualityStatus'), field: 'passedCount', align: 'left' as const, sortable: true },
]);

async function loadData() {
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
        if (sceneFilter.value.trim()) filters.scene = sceneFilter.value.trim();
        if (taskFilter.value.trim()) filters.task = taskFilter.value.trim();
        const [projectData, datasetsData] = await Promise.all([
            getProject(projectUuid.value),
            getDatasetsByProject(projectUuid.value, filters),
        ]);
        if (token !== loadToken) return;
        project.value = projectData;
        datasets.value = datasetsData;
    } catch (error_) {
        if (token !== loadToken) return;
        error.value = error_ instanceof Error ? error_.message : t('errors.loadDatasetsFailed');
    } finally {
        if (token === loadToken) loading.value = false;
    }
}

watch([sourceFilter, sceneFilter, taskFilter], () => {
    if (projectUuid.value) void loadData();
});

function navigateToRdsImport() {
    const params = new URLSearchParams();
    params.set('page', 'import');
    if (projectUuid.value) params.set('projectUuid', projectUuid.value);
    if (project.value?.name) params.set('projectName', project.value.name);
    void $router.push(`/robot-data-studio/import?${params.toString()}`);
}

onMounted(() => {
    void loadData();
});
</script>
