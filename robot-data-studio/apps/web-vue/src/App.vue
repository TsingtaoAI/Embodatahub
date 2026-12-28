<template>
    <RobotDataStudio
        :initial-page="initialPage"
        :dataset="context.dataset"
        :dataset-id="context.datasetId"
        :task-id="context.taskId"
        :project-uuid="context.projectUuid"
        :project-name="context.projectName"
        :language="context.language"
        :legacy-context-warning="legacyContextWarning"
        standalone
    />
</template>

<script setup lang="ts">
import RobotDataStudio from './RobotDataStudio.vue';
import {
    legacyDatasetContextWarning as getLegacyDatasetContextWarning,
    readHostContext,
} from './composables/useHostBridge';

const context = readHostContext(globalThis.location.search);
const legacyContextWarning = getLegacyDatasetContextWarning(context);
const allowedPages = [
    'quality',
    'scan',
    'fieldmap',
    'import',
    'vlm',
    'benefit',
    'training',
    'alignment',
    'video',
] as const;
const initialPage = allowedPages.includes(
    context.page as (typeof allowedPages)[number],
)
    ? (context.page as (typeof allowedPages)[number])
    : 'quality';
</script>
