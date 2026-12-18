<template>
  <section class="benefit-page">
    <p v-if="!projectId">{{ copy.benefit.noProject }}</p>
    <template v-else>
      <header>
        <div>
          <h2>{{ copy.benefit.title }}</h2>
          <p>{{ copy.benefit.description }}</p>
        </div>
        <Button :loading="report.isFetching.value" @click="report.refetch()">
          {{ copy.benefit.refresh }}
        </Button>
      </header>
      <Alert v-if="report.error.value" type="error" :title="report.error.value.message" />
      <template v-if="report.data.value">
        <p>
          {{ copy.benefit.totalEpisodes }}: {{ report.data.value.total_episodes }} ·
          {{ copy.benefit.scoredEpisodes }}: {{ report.data.value.scored_episodes }}
        </p>
        <Alert
          v-if="report.data.value.unknown_codes.length > 0"
          type="warning"
          :title="copy.benefit.unknownHint(report.data.value.unknown_codes.length)"
        >
          <template #description>{{ report.data.value.unknown_codes.join(', ') }}</template>
        </Alert>
        <p v-if="report.data.value.rows.length === 0">{{ copy.benefit.notRun }}</p>
        <table v-else>
          <thead>
            <tr>
              <th v-for="heading in headings" :key="heading">{{ heading }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(row, index) in report.data.value.rows" :key="row.code">
              <td>{{ index + 1 }}</td>
              <td>
                <strong>{{ row.code }}</strong>
                <Tag v-if="!row.known" color="warning">{{ copy.benefit.unknown }}</Tag>
                <div :title="row.sample_messages.join('\n')">{{ row.sample_messages[0] }}</div>
              </td>
              <td>
                <Tag>{{ row.train_impact }}</Tag
                >{{ copy.benefit.grades[row.train_impact] }}
              </td>
              <td>{{ row.severity }}</td>
              <td>{{ row.affected_episodes }} / {{ report.data.value.total_episodes }}</td>
              <td>{{ (row.prevalence * 100).toFixed(0) }}%</td>
              <td>{{ row.repair_cost }}</td>
              <td>{{ copy.benefit.fixabilities[row.fixability] }}</td>
              <td>{{ row.priority.toFixed(1) }}</td>
              <td>{{ row.note }}</td>
            </tr>
          </tbody>
        </table>
      </template>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { Alert, Button, Tag } from 'antdv-next'
import { fetchBenefitReport } from '../api'
import type { Translation } from '../i18n'

const props = defineProps<{ copy: Translation; projectId: string | null }>()
const report = useQuery({
  queryKey: computed(() => ['benefit', props.projectId]),
  queryFn: () => fetchBenefitReport(props.projectId!),
  enabled: computed(() => Boolean(props.projectId)),
})
const headings = computed(() => {
  const label = props.copy.benefit
  return [
    label.rank,
    label.issue,
    label.impact,
    label.severity,
    label.episodes,
    label.prevalence,
    label.cost,
    label.fixability,
    label.priority,
    label.note,
  ]
})
</script>

<style scoped>
.benefit-page {
  padding: 24px;
  overflow: auto;
}
header {
  display: flex;
  justify-content: space-between;
  gap: 16px;
}
table {
  width: 100%;
  border-collapse: collapse;
}
th,
td {
  text-align: left;
  vertical-align: top;
  padding: 8px;
  border-bottom: 1px solid #eee;
}
</style>
