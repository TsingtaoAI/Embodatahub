<template>
    <q-page class="od-page">
        <div class="od-wrap">
            <div class="row items-center q-gutter-sm">
                <div class="text-h4">{{ t('openDatasets.title') }}</div>
                <q-badge
                    outline
                    color="primary"
                    :label="t('openDatasets.badge')"
                />
            </div>
            <div class="text-subtitle1 text-grey-7 q-mt-sm od-intro">
                {{ t('openDatasets.intro') }}
            </div>

            <q-banner v-if="error" class="bg-red-1 text-red-9 q-mt-md" rounded>
                {{ error }}
                <template #action>
                    <q-btn
                        flat
                        dense
                        color="red-9"
                        :label="t('openDatasets.dismiss')"
                        @click="error = ''"
                    />
                </template>
            </q-banner>

            <div class="row items-center q-col-gutter-md q-mt-lg">
                <div class="col-12 col-md-4">
                    <q-select
                        v-model="mirror"
                        :options="mirrorOptions"
                        emit-value
                        map-options
                        options-dense
                        dense
                        outlined
                        :label="t('openDatasets.mirror')"
                    />
                </div>
                <div class="col-12 col-md-4">
                    <q-checkbox
                        v-model="dataOnly"
                        :label="t('openDatasets.dataOnly')"
                    />
                </div>
            </div>

            <div class="text-h6 q-mt-lg">{{ t('openDatasets.catalog') }}</div>
            <div class="row q-col-gutter-md q-mt-xs">
                <div
                    v-for="item in catalog"
                    :key="item.repo_id"
                    class="col-12 col-md-6 col-lg-4"
                >
                    <q-card flat bordered class="full-height od-card">
                        <q-card-section>
                            <div class="row items-center no-wrap">
                                <div class="text-subtitle1 text-weight-medium">
                                    {{ item.title }}
                                </div>
                                <q-space />
                                <q-badge
                                    color="grey-3"
                                    text-color="grey-9"
                                    :label="item.approx_size"
                                />
                            </div>
                            <div class="text-caption text-grey-6 q-mt-xs">
                                {{ item.repo_id }}
                            </div>
                            <div class="text-body2 text-grey-8 q-mt-sm od-desc">
                                {{ localizedDescription(item) }}
                            </div>
                            <div class="q-mt-sm">
                                <q-badge
                                    outline
                                    color="grey-7"
                                    :label="item.format"
                                />
                            </div>
                            <div class="row items-center q-gutter-sm q-mt-md">
                                <q-btn
                                    unelevated
                                    color="primary"
                                    size="sm"
                                    :label="t('openDatasets.download')"
                                    :loading="busyRepo === item.repo_id"
                                    :disable="
                                        starting || hasActive(item.repo_id)
                                    "
                                    @click="() => startJob(item.repo_id)"
                                />
                                <span
                                    v-if="activeFor(item.repo_id)"
                                    class="text-caption text-grey-7"
                                >
                                    {{
                                        statusLabel(
                                            activeFor(item.repo_id)?.status ??
                                                '',
                                        )
                                    }}
                                </span>
                            </div>
                        </q-card-section>
                    </q-card>
                </div>
            </div>

            <q-card flat bordered class="q-mt-lg">
                <q-card-section>
                    <div class="text-subtitle1">
                        {{ t('openDatasets.custom') }}
                    </div>
                    <div class="row q-col-gutter-sm items-start q-mt-sm">
                        <q-input
                            v-model="repoId"
                            dense
                            outlined
                            class="col-12 col-md-9"
                            :label="t('openDatasets.repo')"
                            :hint="t('openDatasets.repoHint')"
                        />
                        <div class="col-12 col-md-3">
                            <q-btn
                                unelevated
                                color="primary"
                                class="full-width"
                                :label="t('openDatasets.start')"
                                :loading="starting"
                                :disable="starting"
                                @click="startCustom"
                            />
                        </div>
                    </div>
                </q-card-section>
            </q-card>

            <div class="row items-center q-mt-lg">
                <div class="text-h6">{{ t('openDatasets.jobs') }}</div>
                <q-space />
                <q-btn
                    flat
                    dense
                    icon="refresh"
                    :label="t('openDatasets.refresh')"
                    @click="refreshJobs"
                />
            </div>

            <q-banner
                v-if="jobs.length === 0"
                class="bg-grey-2 q-mt-sm"
                rounded
            >
                {{ t('openDatasets.empty') }}
            </q-banner>

            <q-card
                v-for="job in jobs"
                :key="job.id"
                flat
                bordered
                class="q-mt-sm"
            >
                <q-card-section>
                    <div class="row items-center q-gutter-sm">
                        <div class="text-subtitle2">{{ job.repo_id }}</div>
                        <q-badge
                            :color="statusColor(job.status)"
                            :label="statusLabel(job.status)"
                        />
                        <q-space />
                        <div class="text-caption text-grey-7">
                            {{ formatTime(job.created_at) }}
                        </div>
                    </div>
                    <div class="text-caption text-grey-7 q-mt-xs">
                        {{
                            t('openDatasets.files', {
                                done: job.done_files,
                                total: job.total_files || '-',
                            })
                        }}
                        · {{ bytesText(job) }}
                    </div>
                    <q-linear-progress
                        v-if="
                            job.status === 'queued' || job.status === 'running'
                        "
                        :value="progress(job)"
                        color="primary"
                        track-color="grey-3"
                        class="q-mt-sm"
                    />
                    <div
                        v-if="job.error"
                        class="text-caption text-red-7 q-mt-xs"
                    >
                        {{ job.error }}
                    </div>
                    <div class="row q-gutter-sm q-mt-md">
                        <q-btn
                            v-if="job.status === 'succeeded' && !job.project_id"
                            unelevated
                            color="primary"
                            size="sm"
                            :label="t('openDatasets.importQc')"
                            :loading="importing === job.id"
                            @click="() => importJob(job)"
                        />
                        <q-btn
                            v-else-if="job.project_id"
                            flat
                            color="primary"
                            size="sm"
                            :label="t('openDatasets.openProject')"
                            @click="() => openProject(job)"
                        />
                    </div>
                </q-card-section>
            </q-card>
        </div>
    </q-page>
</template>

<script setup lang="ts">
import axios from 'axios';
import axiosInstance from 'src/api/axios';
import { computed, onMounted, onUnmounted, ref } from 'vue';
import { useI18n } from 'vue-i18n';
import { useRouter } from 'vue-router';

interface CatalogItem {
    repo_id: string;
    title: string;
    description_zh: string;
    description_en: string;
    approx_size: string;
    format: string;
}

interface DownloadJob {
    id: string;
    repo_id: string;
    status: string;
    total_files: number;
    done_files: number;
    total_bytes: number;
    done_bytes: number;
    error: string | null;
    created_at: string | Date;
    project_id: string | null;
}

// Dev server proxies /rds-api to RDS; production nginx serves /rds-app/api.
const RDS_API = import.meta.env.DEV
    ? '/rds-api/api/open-datasets'
    : '/rds-app/api/open-datasets';
const POLL_INTERVAL_MS = 2000;

const { t, locale } = useI18n();
const router = useRouter();

const catalog = ref<CatalogItem[]>([]);
const jobs = ref<DownloadJob[]>([]);
const repoId = ref('');
const mirror = ref('hf-mirror');
const dataOnly = ref(false);
const starting = ref(false);
const busyRepo = ref<string | null>(null);
const importing = ref<string | null>(null);
const error = ref('');
let pollTimer: ReturnType<typeof setTimeout> | null = null;

const mirrorOptions = computed(() => [
    { label: t('openDatasets.mirrorHf'), value: 'hf-mirror' },
    { label: t('openDatasets.mirrorOfficial'), value: 'huggingface' },
]);

const isActive = (job: DownloadJob): boolean =>
    job.status === 'queued' || job.status === 'running';

const hasActive = (repo: string): boolean =>
    jobs.value.some((job) => job.repo_id === repo && isActive(job));

const activeFor = (repo: string): DownloadJob | undefined =>
    jobs.value.find((job) => job.repo_id === repo && isActive(job));

function localizedDescription(item: CatalogItem): string {
    return locale.value === 'zh-CN' ? item.description_zh : item.description_en;
}

function statusLabel(status: string): string {
    if (status === 'queued') return t('openDatasets.status.queued');
    if (status === 'running') return t('openDatasets.status.running');
    if (status === 'succeeded') return t('openDatasets.status.succeeded');
    if (status === 'failed') return t('openDatasets.status.failed');
    if (status === 'interrupted') return t('openDatasets.status.interrupted');
    return status;
}

function statusColor(status: string): string {
    if (status === 'succeeded') return 'positive';
    if (status === 'failed') return 'negative';
    if (status === 'interrupted') return 'orange-8';
    if (status === 'running') return 'primary';
    return 'grey-6';
}

function progress(job: DownloadJob): number {
    if (job.total_bytes > 0)
        return Math.min(job.done_bytes / job.total_bytes, 1);
    if (job.total_files > 0)
        return Math.min(job.done_files / job.total_files, 1);
    return 0;
}

function formatBytes(value: number): string {
    if (!value) return '0 B';
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    let size = value;
    let index = 0;
    while (size >= 1024 && index < units.length - 1) {
        size /= 1024;
        index += 1;
    }
    return `${size.toFixed(index === 0 ? 0 : 1)} ${units[index]}`;
}

function bytesText(job: DownloadJob): string {
    const total = job.total_bytes ? formatBytes(job.total_bytes) : '?';
    return `${formatBytes(job.done_bytes)} / ${total}`;
}

function formatTime(value: string | Date): string {
    const date = value instanceof Date ? value : new Date(value);
    if (Number.isNaN(date.getTime())) return '';
    return date.toLocaleString(locale.value);
}

function errorDetail(cause: unknown): string {
    if (axios.isAxiosError(cause)) {
        const data = cause.response?.data as { detail?: unknown } | undefined;
        if (typeof data?.detail === 'string') return data.detail;
        return cause.message;
    }
    return cause instanceof Error ? cause.message : String(cause);
}

async function loadCatalog(): Promise<void> {
    try {
        const response = await axiosInstance.get<CatalogItem[]>(
            `${RDS_API}/catalog`,
        );
        if (!Array.isArray(response.data)) {
            throw new TypeError(t('openDatasets.invalidResponse'));
        }
        catalog.value = response.data;
    } catch (error_) {
        error.value = errorDetail(error_);
    }
}

async function refreshJobs(): Promise<void> {
    try {
        const response = await axiosInstance.get<DownloadJob[]>(
            `${RDS_API}/jobs`,
        );
        if (!Array.isArray(response.data)) {
            throw new TypeError(t('openDatasets.invalidResponse'));
        }
        jobs.value = response.data;
    } catch (error_) {
        error.value = errorDetail(error_);
    }
}

function schedulePoll(): void {
    if (pollTimer) clearTimeout(pollTimer);
    if (!jobs.value.some(isActive)) return;
    pollTimer = setTimeout(() => {
        void refreshJobs().then(schedulePoll);
    }, POLL_INTERVAL_MS);
}

async function startJob(repo: string): Promise<void> {
    const value = repo.trim();
    if (!value) {
        error.value = t('openDatasets.repoRequired');
        return;
    }
    error.value = '';
    starting.value = true;
    busyRepo.value = value;
    try {
        await axiosInstance.post(`${RDS_API}/jobs`, {
            repo_id: value,
            revision: 'main',
            mirror: mirror.value,
            data_only: dataOnly.value,
        });
        repoId.value = '';
        await refreshJobs();
        schedulePoll();
    } catch (error_) {
        error.value = errorDetail(error_);
    } finally {
        starting.value = false;
        busyRepo.value = null;
    }
}

function startCustom(): void {
    void startJob(repoId.value);
}

async function importJob(job: DownloadJob): Promise<void> {
    error.value = '';
    importing.value = job.id;
    try {
        const response = await axiosInstance.post<{ id: string }>(
            `${RDS_API}/jobs/${job.id}/import`,
        );
        job.project_id = response.data.id;
        openProject(job);
    } catch (error_) {
        error.value = errorDetail(error_);
    } finally {
        importing.value = null;
    }
}

function openProject(job: DownloadJob): void {
    if (!job.project_id) return;
    void router.push({
        path: '/robot-data-studio',
        query: { projectUuid: job.project_id },
    });
}

onMounted(async () => {
    await Promise.all([loadCatalog(), refreshJobs()]);
    schedulePoll();
});

onUnmounted(() => {
    if (pollTimer) clearTimeout(pollTimer);
});
</script>

<style scoped>
.od-page {
    padding: 32px 32px 48px;
}

.od-wrap {
    max-width: 1200px;
    margin: 0 auto;
}

.od-intro {
    max-width: 78em;
    line-height: 1.6;
}

.od-card {
    min-height: 200px;
}

.od-desc {
    line-height: 1.5;
}
</style>
