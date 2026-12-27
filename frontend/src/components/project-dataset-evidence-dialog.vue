<template>
    <q-dialog :model-value="modelValue" @update:model-value="$emit('update:modelValue', $event)">
        <q-card style="width: 960px; max-width: 95vw">
            <q-card-section class="row items-center">
                <div class="text-h6">{{ dataset?.name ?? $t('project.datasetEvidence') }}</div>
                <q-space />
                <q-btn v-close-popup flat round icon="sym_o_close" />
            </q-card-section>

            <q-separator />
            <q-card-section v-if="dataset">
                <q-banner v-if="dataset.excludedEpisodeCount" class="bg-orange-1 text-orange-10 q-mb-md">
                    {{ $t('project.policyExcluded', { count: dataset.excludedEpisodeCount }) }}
                    · {{ gradeLabel(dataset.authorizationGrade) }}
                </q-banner>
                <q-banner v-if="error" class="bg-red-1 text-negative q-mb-md">
                    {{ error }}
                </q-banner>
                <div v-if="loading" class="row justify-center q-pa-lg">
                    <q-spinner color="primary" size="32px" />
                </div>
                <q-table
                    v-else
                    flat
                    bordered
                    row-key="episodeIndex"
                    :rows="episodes"
                    :columns="provenanceColumns"
                    :pagination="{ rowsPerPage: 0 }"
                    :no-data-label="$t('project.noProvenance')"
                >
                    <template #body-cell-source="props">
                        <q-td :props="props">{{ sourceLabel(props.row.origin) }}</q-td>
                    </template>
                    <template #body-cell-fidelity="props">
                        <q-td :props="props">
                            <q-badge :color="fidelityColor(props.row.fidelityStatus)" :label="fidelityLabel(props.row.fidelityStatus)" />
                            <div v-if="props.row.fidelityReason" class="text-caption text-grey-7 q-mt-xs">
                                {{ props.row.fidelityReason }}
                            </div>
                        </q-td>
                    </template>
                    <template #body-cell-signals="props">
                        <q-td :props="props">
                            <div v-if="props.row.signals.length === 0" class="text-grey-6">
                                {{ $t('project.unrecorded') }}
                            </div>
                            <q-list v-else dense>
                                <q-item v-for="signal in props.row.signals" :key="`${props.row.episodeIndex}-${signal.signal}`">
                                    <q-item-section>
                                        <q-item-label>{{ signal.signal }}</q-item-label>
                                        <q-item-label caption>{{ sourceLabel(signal.source) }} · {{ signal.derivation }}</q-item-label>
                                        <q-item-label v-if="signal.reference" caption>{{ signal.reference }}</q-item-label>
                                    </q-item-section>
                                </q-item>
                            </q-list>
                        </q-td>
                    </template>
                </q-table>

                <div class="text-subtitle1 q-mt-lg q-mb-sm">{{ $t('project.archiveBundles') }}</div>
                <q-banner v-if="archiveError" class="bg-orange-1 text-orange-10 q-mb-sm">
                    {{ archiveError }}
                </q-banner>
                <q-list v-if="datasetBundles.length" bordered separator>
                    <q-item v-for="bundle in datasetBundles" :key="bundle.bundleId">
                        <q-item-section>
                            <q-item-label>
                                {{ $t('project.episode') }} {{ bundle.episodeIndex }} · {{ archiveStatusLabel(bundle.archiveStatus) }} · {{ bundleStatusLabel(bundle.status) }}
                            </q-item-label>
                            <q-item-label v-if="bundle.bundleRef" caption>{{ bundle.bundleRef }}</q-item-label>
                            <q-item-label v-if="bundle.bundleSha256" caption>{{ bundle.bundleSha256 }}</q-item-label>
                            <q-item-label v-if="bundle.error" caption class="text-negative">{{ bundle.error }}</q-item-label>
                            <q-item-label v-if="bundle.missingMembers.length" caption class="text-negative">
                                {{ $t('project.missingMembers') }}: {{ bundle.missingMembers.join(', ') }}
                            </q-item-label>
                            <q-item-label
                                v-if="bundle.status !== 'complete' && !bundle.error && bundle.missingMembers.length === 0"
                                caption
                                class="text-grey-7"
                            >{{ bundleUnavailableReason(bundle) }}</q-item-label>
                        </q-item-section>
                        <q-item-section side>
                            <q-btn
                                v-if="bundle.status === 'complete' && bundle.archiveStatus === 'archived'"
                                flat
                                color="primary"
                                icon="sym_o_download"
                                :label="$t('project.downloadBundle')"
                                :loading="downloadingBundleId === bundle.bundleId"
                                @click="download(bundle)"
                            />
                        </q-item-section>
                    </q-item>
                </q-list>
                <div v-else-if="!archiveError" class="text-grey-6">{{ $t('project.noArchiveBundles') }}</div>
            </q-card-section>
        </q-card>
    </q-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { useI18n } from 'vue-i18n';
import type { RdsDatasetSummaryDto } from '@rslstudio/api-dto/types/rds/rds-dataset.dto';
import {
    downloadArchiveBundle,
    getDatasetProvenance,
    type RdsArchiveBundleSummary,
    type RdsEpisodeProvenance,
} from 'src/services/queries/rds';

const props = defineProps<{
    modelValue: boolean;
    dataset: RdsDatasetSummaryDto | null;
    grade: string;
    source: string;
    fidelityStatus: string;
    bundles: RdsArchiveBundleSummary[];
    archiveError: string | null;
}>();
defineEmits<{ 'update:modelValue': [value: boolean] }>();

const { t } = useI18n();
const loading = ref(false);
const error = ref<string | null>(null);
const episodes = ref<RdsEpisodeProvenance[]>([]);
const downloadingBundleId = ref<string | null>(null);
let provenanceLoadToken = 0;

const datasetBundles = computed(() =>
    props.dataset
        ? props.bundles.filter((bundle) => bundle.datasetUuid === props.dataset?.uuid)
        : [],
);

const provenanceColumns = computed(() => [
    { name: 'episodeIndex', label: t('project.episode'), field: 'episodeIndex', align: 'left' as const },
    { name: 'source', label: t('project.source'), field: 'origin', align: 'left' as const },
    { name: 'fidelity', label: t('project.fidelity'), field: 'fidelityStatus', align: 'left' as const },
    { name: 'signals', label: t('project.signalProvenance'), field: 'signals', align: 'left' as const },
]);

function sourceLabel(value: string | null | undefined): string {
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

function fidelityLabel(value: string): string {
    return t(`project.fidelity${value.charAt(0).toUpperCase()}${value.slice(1)}`);
}

function fidelityColor(value: string): string {
    return value === 'recorded' ? 'positive' : value === 'unavailable' ? 'negative' : 'grey-7';
}

function bundleStatusLabel(value: string): string {
    const key = value === 'complete'
        ? 'project.bundleComplete'
        : value === 'incomplete'
          ? 'project.bundleIncomplete'
          : 'project.bundleLegacy';
    return t(key);
}

function archiveStatusLabel(value: string): string {
    return value === 'failed'
        ? t('project.archiveFailed')
        : value === 'archived'
          ? t('project.archiveComplete')
          : t('project.archiveUnknown');
}

function bundleUnavailableReason(bundle: RdsArchiveBundleSummary): string {
    if (bundle.archiveStatus === 'failed') return t('project.archiveFailed');
    return bundle.error || (bundle.missingMembers.length
        ? t('project.missingMembers') + ': ' + bundle.missingMembers.join(', ')
        : t('project.bundleNotDownloadable'));
}

async function loadProvenance() {
    const token = ++provenanceLoadToken;
    if (!props.modelValue || !props.dataset) {
        episodes.value = [];
        error.value = null;
        return;
    }
    loading.value = true;
    error.value = null;
    try {
        const filters: { grade?: string; source?: string; fidelityStatus?: string } = {};
        if (props.grade) filters.grade = props.grade;
        if (props.source) filters.source = props.source;
        if (props.fidelityStatus) filters.fidelityStatus = props.fidelityStatus;
        const result = await getDatasetProvenance(props.dataset.uuid, filters);
        if (token !== provenanceLoadToken) return;
        episodes.value = result.episodes;
    } catch (cause) {
        if (token !== provenanceLoadToken) return;
        error.value = cause instanceof Error ? cause.message : t('errors.loadDatasetsFailed');
        episodes.value = [];
    } finally {
        if (token === provenanceLoadToken) loading.value = false;
    }
}

async function download(bundle: RdsArchiveBundleSummary) {
    downloadingBundleId.value = bundle.bundleId;
    try {
        const content = await downloadArchiveBundle(bundle.bundleId);
        const url = URL.createObjectURL(content);
        const link = document.createElement('a');
        link.href = url;
        link.download = `archive-bundle-${bundle.episodeIndex}.zip`;
        link.click();
        URL.revokeObjectURL(url);
    } catch (cause) {
        error.value = cause instanceof Error ? cause.message : t('project.bundleNotDownloadable');
    } finally {
        downloadingBundleId.value = null;
    }
}

watch(
    () => [
        props.modelValue,
        props.dataset?.uuid,
        props.grade,
        props.source,
        props.fidelityStatus,
    ],
    () => void loadProvenance(),
    { immediate: true },
);
</script>
