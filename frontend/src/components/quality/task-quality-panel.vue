<template>
    <div class="rds-module task-quality-panel">
        <Spin v-if="contextLoading" />
        <Result
            v-else-if="contextError"
            :status="contextNotFound ? '404' : 'error'"
            title="Dataset could not be loaded"
            :sub-title="contextError"
        />
        <QualityPage
            v-else-if="project"
            :project="project"
            :copy="copy"
            :vlm="vlm.savedSettings.value"
            :vlm-dirty="vlm.dirty.value"
            :project-uuid="props.projectUuid"
        />
    </div>
</template>

<script setup lang="ts">
import { Result, Spin } from 'antdv-next';
import { computed, ref, watch } from 'vue';
import { configureApiBase } from './workbench/api/client';
import {
    loadCollectionTaskContext,
    loadDatasetContext,
} from './workbench/api/datasets';
import type { Project } from './workbench/api/types';
import { useLanguage } from './workbench/composables/useLanguage';
import { useVlmSettings } from './workbench/composables/useVlmSettings';
import QualityPage from './workbench/pages/QualityPage.vue';
import './workbench/styles.css';

const props = withDefaults(
    defineProps<{
        taskId?: string | null;
        datasetId?: string | null;
        projectUuid?: string | null;
        language?: 'zh' | 'en' | null;
        apiBase?: string;
    }>(),
    {
        taskId: null,
        datasetId: null,
        projectUuid: null,
        language: null,
        apiBase: '',
    },
);

if (props.apiBase) configureApiBase(props.apiBase);

const project = ref<Project | null>(null);
const contextLoading = ref(false);
const contextError = ref<string | null>(null);
const contextNotFound = ref(false);
const { copy, setLanguage } = useLanguage(props.language);
const vlm = useVlmSettings(
    project,
    computed(() => false),
);

let contextLoadSequence = 0;
watch(
    () => [props.taskId, props.datasetId] as const,
    async ([taskId, datasetId]) => {
        const sequence = ++contextLoadSequence;
        if (!taskId && !datasetId) {
            project.value = null;
            contextLoading.value = false;
            contextError.value = null;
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
</script>

<style scoped>
.task-quality-panel {
    height: 100%;
    width: 100%;
    overflow: hidden;
}
</style>
