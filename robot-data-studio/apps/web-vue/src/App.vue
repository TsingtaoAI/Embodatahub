<template>
  <RobotDataStudio
    :initial-page="initialPage"
    :dataset="context.dataset"
    :project-uuid="context.projectUuid"
    :project-name="context.projectName"
    :language="context.language"
    standalone
  />
</template>

<script setup lang="ts">
import RobotDataStudio from './RobotDataStudio.vue'
import { readHostContext } from './composables/useHostBridge'

const context = readHostContext(globalThis.location.search)
const allowedPages = ['quality', 'scan', 'fieldmap', 'import', 'vlm', 'benefit', 'training', 'alignment', 'video'] as const
const initialPage = allowedPages.includes(context.page as typeof allowedPages[number])
  ? context.page as typeof allowedPages[number]
  : 'quality'
</script>
