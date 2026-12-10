<script setup lang="ts">
import { computed } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { getTrainingLogs } from '../../api'
import type { Translation } from '../../i18n'

const props = defineProps<{ jobId: string; copy: Translation }>()
const log = useQuery({
  queryKey: computed(() => ['training-log', props.jobId]),
  queryFn: () => getTrainingLogs(props.jobId, 0),
  refetchInterval: 3000,
})
</script>

<template>
  <section>
    <h4>{{ copy.training.logsTitle }}</h4>
    <p v-if="log.error.value" role="alert">{{ log.error.value.message }}</p>
    <pre>{{ log.data.value?.text.trim() || copy.training.logsEmpty }}</pre>
  </section>
</template>

<style scoped>
pre {
  max-height: 360px;
  overflow: auto;
  white-space: pre-wrap;
  background: #f5f5f5;
  padding: 12px;
}
</style>
