<template>
    <div class="rds-module" :class="{ 'is-standalone': standalone }">
        <ConfigProvider>
            <Layout
                class="app-shell page-layout"
                :class="{ 'embedded-shell': !standalone }"
            >
                <LayoutHeader class="topbar">
                    <Space class="brand" direction="vertical" :size="0">
                        <span class="eyebrow">{{ copy.topbar.eyebrow }}</span>
                    </Space>
                    <Tabs
                        class="rds-nav"
                        :active-key="page"
                        :items="navigation"
                        @change="changePage"
                    />
                    <Space class="topbar-actions">
                        <Space class="language-toggle">
                            <Button
                                :type="
                                    language === 'zh' ? 'primary' : 'default'
                                "
                                @click="setLanguage('zh')"
                                >中文</Button
                            >
                            <Button
                                :type="
                                    language === 'en' ? 'primary' : 'default'
                                "
                                @click="setLanguage('en')"
                                >English</Button
                            >
                        </Space>
                        <span class="status-dot">{{ copy.topbar.local }}</span>
                    </Space>
                </LayoutHeader>
                <LayoutContent class="page-content">
                    <Spin
                        v-if="contextLoading"
                        :description="'Loading dataset context…'"
                    />
                    <Result
                        v-else-if="contextError"
                        :status="contextNotFound ? '404' : 'error'"
                        :title="
                            contextNotFound
                                ? 'Dataset not found'
                                : 'Dataset could not be loaded'
                        "
                        :sub-title="contextError"
                    />
                    <template v-else>
                        <ScanPage
                            v-if="page === 'scan'"
                            :copy="copy"
                            @fieldmap="openFieldMap"
                            @import="openImport"
                        />
                        <FieldMapPage
                            v-else-if="page === 'fieldmap'"
                            :copy="copy"
                            :initial-path="selectedPath"
                            :project-id="project?.id ?? null"
                            @import="openImport"
                        />
                        <ImportPage
                            v-else-if="page === 'import'"
                            :copy="copy"
                            :initial-path="selectedPath"
                            :project-uuid="projectUuid"
                            :project-name="projectName"
                            :cleaning="isCleaning"
                            @imported="onImported"
                        />
                        <VlmPage
                            v-else-if="page === 'vlm'"
                            :copy="copy"
                            :settings="vlm.settings.value"
                            :project-id="project?.id ?? null"
                            :loading="vlm.query.isLoading.value"
                            :saving="vlm.save.isPending.value"
                            :dirty="vlm.dirty.value"
                            :error="
                                vlm.save.error.value?.message ??
                                vlm.query.error.value?.message ??
                                null
                            "
                            :prompt-versions="promptTemplates.versions.value"
                            :prompt-loading="
                                promptTemplates.query.isLoading.value
                            "
                            :prompt-busy="promptTemplates.busy.value"
                            :prompt-error="promptTemplates.error.value"
                            @update="vlm.update"
                            @save="vlm.saveChanges"
                            @discard="vlm.discardChanges"
                            @register-prompt="promptTemplates.register"
                            @set-prompt-active="promptTemplates.setActive"
                        />
                        <BenefitPage
                            v-else-if="page === 'benefit'"
                            :copy="copy"
                            :project-id="project?.id ?? null"
                        />
                        <TrainingPage
                            v-else-if="page === 'training'"
                            :copy="copy"
                            :project-id="project?.id ?? null"
                        />
                        <AlignmentPage
                            v-else-if="page === 'alignment'"
                            :copy="copy"
                        />
                        <VideoInspectionPage
                            v-else-if="page === 'video'"
                            :copy="copy"
                            :project-uuid="projectUuid"
                            :project-name="projectName"
                        />
                        <QualityPage
                            v-show="page === 'quality'"
                            :project="project"
                            :copy="copy"
                            :vlm="vlm.savedSettings.value"
                            :vlm-dirty="vlm.dirty.value"
                            :project-uuid="projectUuid"
                            @running-change="isCleaning = $event"
                        />
                    </template>
                </LayoutContent>
            </Layout>
        </ConfigProvider>
    </div>
</template>

<script setup lang="ts">
import {
    Button,
    ConfigProvider,
    Layout,
    LayoutContent,
    LayoutHeader,
    Result,
    Space,
    Spin,
    Tabs,
} from 'antdv-next';
import { computed, ref, watch } from 'vue';
import type { Project } from './api';
import { configureApiBase } from './api/client';
import { loadCollectionTaskContext, loadDatasetContext } from './api/datasets';
import { useLanguage } from './composables/useLanguage';
import { usePromptTemplates } from './composables/usePromptTemplates';
import { useVlmSettings } from './composables/useVlmSettings';
import AlignmentPage from './pages/AlignmentPage.vue';
import BenefitPage from './pages/BenefitPage.vue';
import FieldMapPage from './pages/FieldMapPage.vue';
import ImportPage from './pages/ImportPage.vue';
import QualityPage from './pages/QualityPage.vue';
import ScanPage from './pages/ScanPage.vue';
import TrainingPage from './pages/TrainingPage.vue';
import VideoInspectionPage from './pages/VideoInspectionPage.vue';
import VlmPage from './pages/VlmPage.vue';

type Page =
    | 'quality'
    | 'scan'
    | 'fieldmap'
    | 'import'
    | 'vlm'
    | 'benefit'
    | 'training'
    | 'alignment'
    | 'video';

const props = withDefaults(
    defineProps<{
        initialPage?: Page;
        dataset?: string;
        datasetId?: string | null;
        taskId?: string | null;
        projectUuid?: string | null;
        projectName?: string;
        language?: 'zh' | 'en' | null;
        legacyContextWarning?: string | null;
        apiBase?: string;
        standalone?: boolean;
    }>(),
    {
        initialPage: 'quality',
        dataset: '',
        datasetId: null,
        taskId: null,
        projectUuid: null,
        projectName: '',
        language: null,
        legacyContextWarning: null,
        apiBase: '',
        standalone: false,
    },
);

if (props.apiBase) configureApiBase(props.apiBase);

const availablePages: Page[] = [
    'quality',
    'scan',
    'fieldmap',
    'import',
    'vlm',
    'benefit',
    'training',
    'alignment',
    'video',
];
const page = ref<Page>(
    availablePages.includes(props.initialPage) ? props.initialPage : 'quality',
);
const selectedPath = ref(props.dataset);
const projectUuid = computed(() => props.projectUuid);
const projectName = computed(() => props.projectName);
const project = ref<Project | null>(null);
const contextLoading = ref(false);
const contextError = ref<string | null>(props.legacyContextWarning);
const contextNotFound = ref(false);
const isCleaning = ref(false);
const { language, copy, setLanguage } = useLanguage(props.language);
watch(
    () => props.initialPage,
    (value) => {
        if (availablePages.includes(value)) page.value = value;
    },
);
watch(
    () => props.dataset,
    (value) => {
        selectedPath.value = value;
    },
);
let contextLoadSequence = 0;
watch(
    () => [props.taskId, props.datasetId] as const,
    async ([taskId, datasetId]) => {
        const sequence = ++contextLoadSequence;
        if (!taskId && !datasetId) {
            contextLoading.value = false;
            contextError.value = props.legacyContextWarning;
            contextNotFound.value = false;
            return;
        }
        project.value = null;
        contextLoading.value = true;
        contextError.value = null;
        contextNotFound.value = false;
        try {
            const loaded = taskId
                ? await loadCollectionTaskContext(taskId)
                : await loadDatasetContext(datasetId!);
            if (sequence === contextLoadSequence) project.value = loaded;
        } catch (error) {
            if (sequence !== contextLoadSequence) return;
            const requestError = error as Error & { status?: number };
            contextError.value = requestError.message;
            contextNotFound.value = requestError.status === 404;
        } finally {
            if (sequence === contextLoadSequence) contextLoading.value = false;
        }
    },
    { immediate: true },
);
watch(
    () => props.language,
    (value) => {
        if (value) setLanguage(value);
    },
);
const vlmActive = computed(() => page.value === 'vlm');
const vlm = useVlmSettings(project, vlmActive);
const promptTemplates = usePromptTemplates(project, vlmActive);
const navigation = computed(() => [
    { key: 'quality', label: copy.value.topbar.qualityInspection },
    { key: 'vlm', label: copy.value.topbar.vlmSettings },
    { key: 'alignment', label: copy.value.topbar.alignment },
    {
        key: 'import',
        label: copy.value.topbar.importDataset,
        disabled: isCleaning.value,
    },
    { key: 'scan', label: copy.value.topbar.scan },
    { key: 'fieldmap', label: copy.value.topbar.fieldMap },
    { key: 'benefit', label: copy.value.topbar.benefit },
    { key: 'training', label: copy.value.topbar.training },
    { key: 'video', label: copy.value.topbar.videoInspection },
]);

function changePage(value: string) {
    if (availablePages.includes(value as Page)) page.value = value as Page;
}

function openFieldMap(path: string) {
    selectedPath.value = path;
    page.value = 'fieldmap';
}

function openImport(path: string) {
    selectedPath.value = path;
    page.value = 'import';
}

function onImported(value: Project) {
    project.value = value;
    page.value = 'quality';
}
</script>

<style src="./styles.css"></style>
