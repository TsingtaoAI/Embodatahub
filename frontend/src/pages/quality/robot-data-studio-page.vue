<template>
    <q-page class="rds-page">
        <Suspense v-if="!isReactVersion">
            <component
                :is="RobotDataStudio"
                :initial-page="rdsPage"
                :dataset="queryString('dataset')"
                :dataset-id="queryString('datasetId')"
                :task-id="queryString('taskId')"
                :project-uuid="queryString('projectUuid')"
                :project-name="queryString('projectName')"
                :language="rdsLanguage"
                api-base="/rds-api"
            />
            <template #fallback>
                <div class="rds-loading-overlay">
                    <q-spinner size="48px" color="primary" class="q-mb-md" />
                    <div class="text-grey-7">{{ loadingText }}</div>
                </div>
            </template>
        </Suspense>
        <iframe
            v-else
            ref="rdsIframeRef"
            :src="rdsUrl"
            class="rds-iframe"
            frameborder="0"
            allow="clipboard-read; clipboard-write"
            @load="onIframeLoaded"
        />
        <div v-if="isReactVersion && loading" class="rds-loading-overlay">
            <q-spinner size="48px" color="primary" class="q-mb-md" />
            <div class="text-grey-7">{{ loadingText }}</div>
        </div>
    </q-page>
</template>

<script setup lang="ts">
import { defineAsyncComponent, ref, computed, onMounted, onUnmounted } from 'vue';
import { useRoute } from 'vue-router';
import { useI18n } from 'vue-i18n';
import environment from 'src/environment';

const RobotDataStudio = defineAsyncComponent(
    () => import('@robot-data-studio/web-vue/embedded'),
);
const $route = useRoute();
const { t, locale } = useI18n();
const loading = ref(true);
const rdsIframeRef = ref<HTMLIFrameElement | null>(null);
let loadTimer: ReturnType<typeof setTimeout> | null = null;
const isReactVersion = computed(() => $route.path.endsWith('/react'));
type RdsPage = 'quality' | 'vlm' | 'import' | 'alignment';

const queryString = (key: string): string => {
    const value = $route.query[key];
    return Array.isArray(value) ? value[0] ?? '' : value ?? '';
};

const rdsPage = computed<RdsPage>(() => {
    const path = $route.path;
    if (path.endsWith('/vlm')) return 'vlm';
    if (path.endsWith('/import')) return 'import';
    if (path.endsWith('/alignment')) return 'alignment';
    return 'quality';
});

const rdsLanguage = computed(() => locale.value === 'zh-CN' ? 'zh' : 'en');

const loadingText = computed(() => {
    if (rdsPage.value === 'quality') return t('robotDataStudio.loadingQc');
    if (rdsPage.value === 'vlm') return t('robotDataStudio.loadingVlm');
    if (rdsPage.value === 'import') return t('robotDataStudio.loadingImport');
    if (rdsPage.value === 'alignment') return t('robotDataStudio.loadingAlignment');
    return t('robotDataStudio.unavailable');
});

const rdsUrl = computed(() => {
    const url = new URL(environment.RDS_REACT_FRONTEND_URL);
    const dataset = queryString('dataset');
    const projectUuid = queryString('projectUuid');
    const projectName = queryString('projectName');
    if (dataset) url.searchParams.set('dataset', dataset);
    if (projectUuid) url.searchParams.set('projectUuid', projectUuid);
    if (projectName) url.searchParams.set('projectName', projectName);
    if (locale.value) url.searchParams.set('lang', rdsLanguage.value);
    return url.toString();
});

const rdsOrigin = computed(() => new URL(rdsUrl.value).origin);

const onIframeLoaded = (): void => {
    if (loadTimer) clearTimeout(loadTimer);
    loading.value = false;
    const iframe = rdsIframeRef.value;
    iframe?.contentWindow?.postMessage(
        {
            type: 'rds-parent-origin',
            payload: { origin: globalThis.location.origin, referrer: document.referrer },
        },
        rdsOrigin.value,
    );
};

const handleMessage = (event: MessageEvent): void => {
    if (event.origin !== rdsOrigin.value || event.data?.type !== 'rds-ready') return;
    rdsIframeRef.value?.contentWindow?.postMessage(
        { type: 'rds-set-token', payload: { source: 'rsl-studio' } },
        rdsOrigin.value,
    );
};

onMounted(() => {
    window.addEventListener('message', handleMessage);
    if (isReactVersion.value) {
        loadTimer = setTimeout(() => {
            loading.value = false;
        }, 30_000);
    }
});

onUnmounted(() => {
    window.removeEventListener('message', handleMessage);
    if (loadTimer) clearTimeout(loadTimer);
});
</script>

<style scoped>
.rds-page {
    display: flex;
    flex-direction: column;
    height: 100%;
    min-height: 0;
    position: relative;
}

.rds-page :deep(.rds-module) {
    flex: 1;
    min-height: 0;
}

.rds-iframe {
    width: 100%;
    height: 100%;
    border: none;
    flex: 1;
}

.rds-loading-overlay {
    position: absolute;
    inset: 0;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    background: var(--q-background, #fff);
    z-index: 1;
}
</style>
