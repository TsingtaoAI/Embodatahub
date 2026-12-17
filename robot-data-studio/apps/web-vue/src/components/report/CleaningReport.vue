<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { Alert, Button } from 'antdv-next'
import {
  getReportSignals,
  type CleaningSummary,
  type Episode,
  type FilterSummary,
  type Project,
} from '../../api'
import type { Translation } from '../../i18n'
import {
  actionRepresentation,
  averageScores,
  buildCleaningReport,
  datasetName,
  downloadCleaningReport,
  humanizeMetric,
  schemaDescription,
  schemaRecord,
  schemaString,
} from '../../utils/cleaningReport'
import SignalCharts from './SignalCharts.vue'

const props = defineProps<{
  copy: Translation
  project: Project
  episodes: Episode[]
  summary: CleaningSummary
  filters: FilterSummary | null
  exportPending: boolean
  exportError: Error | null
}>()
const emit = defineEmits<{
  inspect: []
  select: [index: number]
  exportClean: [indexes: number[]]
}>()
const selectedReportEpisode = ref<number | null>(null)
watch(
  () => props.episodes,
  (episodes) => {
    if (!episodes.some((item) => item.episode_index === selectedReportEpisode.value)) {
      selectedReportEpisode.value = episodes[0]?.episode_index ?? null
    }
  },
  { immediate: true },
)
const signals = useQuery({
  queryKey: computed(() => ['report-signals', props.project.id, selectedReportEpisode.value]),
  queryFn: () => getReportSignals(props.project.id, selectedReportEpisode.value!),
  enabled: computed(() => selectedReportEpisode.value !== null),
  retry: false,
})
const sortedResults = computed(() =>
  [...props.summary.results].sort((left, right) => {
    if (left.score === null)
      return right.score === null ? left.episode_index - right.episode_index : 1
    if (right.score === null) return -1
    return left.score - right.score || left.episode_index - right.episode_index
  }),
)
const duration = computed(() =>
  props.episodes.reduce((total, episode) => total + episode.duration_seconds, 0),
)
const tasks = computed(() => [
  ...new Set(props.episodes.flatMap((episode) => episode.tasks).filter(Boolean)),
])
const meanScore = computed(() => averageScores(props.summary))
const executionFactorNames = ['cleanliness', 'steadiness', 'efficiency'] as const
const executionFactorSummary = computed(() =>
  executionFactorNames.map((name) => {
    const recorded = props.summary.results.some(
      (result) => result.execution_factors?.[name] !== undefined,
    )
    const values = props.summary.results
      .map((result) => result.execution_factors?.[name]?.value ?? null)
      .filter((value): value is number => typeof value === 'number')
    return {
      name,
      label: props.copy.quality[name],
      value: values.length
        ? Math.round((values.reduce((sum, value) => sum + value, 0) / values.length) * 100)
        : null,
      recorded,
    }
  }),
)
function meanComponent(selector: (result: CleaningSummary['results'][number]) => number | null) {
  const values = props.summary.results
    .map(selector)
    .filter((value): value is number => typeof value === 'number' && Number.isFinite(value))
  return values.length
    ? Math.round((values.reduce((sum, value) => sum + value, 0) / values.length) * 100)
    : null
}
const deterministicMean = computed(() => meanComponent((result) => result.data_quality_score))
const vlmMean = computed(() => meanComponent((result) => result.task_success_score))
const statusGroups = computed(() => [
  { status: 'passed' as const, label: props.copy.status.passed, count: props.summary.passed_count },
  {
    status: 'excluded' as const,
    label: props.copy.status.excluded,
    count: props.summary.excluded_count,
  },
  { status: 'review' as const, label: props.copy.status.review, count: props.summary.review_count },
])
const metrics = computed(() => {
  const groups = new Map<string, number[]>()
  for (const result of props.summary.results) {
    for (const [name, score] of Object.entries(result.per_attribute_scores)) {
      if (Number.isFinite(score)) groups.set(name, [...(groups.get(name) ?? []), score])
    }
  }
  return [...groups.entries()]
    .sort(([left], [right]) => left.localeCompare(right))
    .map(([name, values]) => ({
      id: name,
      name: humanizeMetric(name),
      value: Math.round((values.reduce((sum, value) => sum + value, 0) / values.length) * 100),
    }))
})
const visualMetrics = computed(() => metrics.value.filter((metric) =>
  /visual|clarity|time|sync|metadata|runtime/i.test(metric.id),
).slice(0, 3))
const motionMetrics = computed(() => metrics.value.filter((metric) =>
  !visualMetrics.value.some((visual) => visual.id === metric.id),
).slice(0, 3))
function feature(name: string) {
  return schemaRecord(props.project.dataset.features[name])
}
const cameraSummary = computed(() => {
  const cameras = props.project.dataset.video_keys
    .map((key) => feature(key))
    .filter((value): value is Record<string, unknown> => Boolean(value))
  if (!cameras.length) return '0'
  const shape = cameras[0].shape
  const dimensions = Array.isArray(shape) && shape.every((value) => typeof value === 'number')
    ? ` · ${shape.join(' × ')}` : ''
  return `${cameras.length} RGB${dimensions}`
})
const actionSchema = computed(() => feature('action'))
const contractRows = computed(() => {
  const fallback = props.copy.report.notDeclared
  const action = actionSchema.value
  const timestamp = feature('timestamp')
  const timestampUnit = schemaString(timestamp, ['unit', 'units'])
  return [
    [props.copy.report.actionRepresentation, actionRepresentation(action, fallback)],
    [props.copy.report.actionShape, schemaDescription(action, fallback)],
    [
      props.copy.report.translation,
      schemaString(action, ['translation', 'translation_order', 'position_order']) ?? fallback,
    ],
    [
      props.copy.report.rotation,
      schemaString(action, ['rotation', 'rotation_representation']) ?? fallback,
    ],
    [
      props.copy.report.quaternionOrder,
      schemaString(action, ['quaternion_order', 'quaternion_convention']) ?? fallback,
    ],
    [
      props.copy.report.coordinateFrame,
      schemaString(action, ['coordinate_frame', 'frame']) ?? fallback,
    ],
    [props.copy.report.observationState, schemaDescription(feature('observation.state'), fallback)],
    [
      props.copy.report.timestamp,
      timestamp
        ? `${schemaDescription(timestamp, fallback)}${timestampUnit ? ` · ${timestampUnit}` : ''}`
        : fallback,
    ],
  ]
})
const durations = computed(() =>
  props.episodes.map((episode) => episode.duration_seconds).sort((a, b) => a - b),
)
const recommendedActions = computed(() =>
  [
    props.summary.review_count
      ? props.copy.report.reviewEpisodes(props.summary.review_count)
      : null,
    props.summary.excluded_count
      ? props.copy.report.excludeEpisodes(props.summary.excluded_count)
      : null,
    !schemaString(actionSchema.value, ['coordinate_frame', 'frame']) ||
    !schemaString(actionSchema.value, ['quaternion_order', 'quaternion_convention'])
      ? props.copy.report.declareSemantics
      : null,
  ].filter((item): item is string => Boolean(item)),
)
function download() {
  const payload = buildCleaningReport(
    props.project,
    props.episodes,
    props.summary,
    props.filters,
    signals.data.value ?? null,
    signals.error.value,
  )
  downloadCleaningReport(datasetName(props.project.dataset.path), payload)
}
function exportClean() {
  emit(
    'exportClean',
    props.summary.results
      .filter((item) => item.status === 'passed')
      .map((item) => item.episode_index)
      .sort((a, b) => a - b),
  )
}
</script>

<template>
  <section class="report">
    <header>
      <div>
        <h2>{{ copy.report.title }} · {{ datasetName(project.dataset.path) }}</h2>
        <p>
          {{ copy.report.analyzed(summary.total) }} · {{ project.dataset.format }}
          {{ project.dataset.version }}
        </p>
      </div>
      <div class="actions">
        <Button @click="emit('inspect')">{{ copy.report.inspectEpisodes }}</Button>
        <Button @click="download">{{ copy.report.exportReport }}</Button>
        <Button
          type="primary"
          :disabled="!summary.passed_count"
          :loading="exportPending"
          @click="exportClean"
          >{{ copy.report.exportCleanDataset }}</Button
        >
      </div>
    </header>
    <Alert v-if="exportError" type="error" :title="exportError.message" />
    <Alert
      v-if="summary.requires_rerun"
      type="warning"
      :title="copy.quality.rerunRequired"
      :description="
        summary.previous_scorer_version
          ? `${copy.quality.rerunExplanation} ${copy.quality.previousScorerVersion}: ${summary.previous_scorer_version}`
          : copy.quality.rerunExplanation
      "
    />
    <section class="snapshot">
      <div>
        {{ copy.report.episodes }}<strong>{{ project.dataset.total_episodes }}</strong>
      </div>
      <div>
        {{ copy.report.frames }}<strong>{{ project.dataset.total_frames }}</strong>
      </div>
      <div>
        {{ copy.report.duration }}<strong>{{ duration.toFixed(1) }} s</strong>
      </div>
      <div>
        {{ copy.report.rate }}<strong>{{ project.dataset.fps }} Hz</strong>
      </div>
      <div>
        {{ copy.report.sourceFormat
        }}<strong>{{ project.dataset.format }} · {{ project.dataset.version }}</strong>
      </div>
      <div>
        {{ copy.report.overallScore
        }}<strong>{{ meanScore === null ? copy.quality.notScored : `${meanScore} / 100` }}</strong>
      </div>
    </section>
    <section class="card">
      <h3>{{ copy.report.qualityDistribution }}</h3>
      <p>{{ copy.report.scoreHint }}</p>
      <div class="score-bars" role="list" :aria-label="copy.cleaningSummary.scoreChart">
        <button
          v-for="result in sortedResults"
          :key="result.episode_index"
          type="button"
          :aria-label="`Episode ${String(result.episode_index).padStart(6, '0')} score ${Math.round((result.score ?? 0) * 100)} status ${copy.status[result.status]}`"
          @click="emit('select', result.episode_index)"
        >
          <span
            :class="result.status"
            :style="{ height: `${Math.max(5, Math.round((result.score ?? 0) * 100))}%` }"
          />
        </button>
      </div>
      <div class="status-groups">
        <div v-for="group in statusGroups" :key="group.status">
          <strong>{{ group.label }} {{ group.count }}</strong>
          <div>
            <Button
              v-for="result in summary.results
                .filter((item) => item.status === group.status)
                .slice(0, 6)"
              :key="result.episode_index"
              type="link"
              :aria-label="`#${String(result.episode_index).padStart(6, '0')} ${group.label}`"
              @click="emit('select', result.episode_index)"
            >
              #{{ String(result.episode_index).padStart(6, '0') }}
            </Button>
            <small v-if="group.count > 6">+{{ group.count - 6 }}</small>
            <small v-if="!group.count">—</small>
          </div>
        </div>
      </div>
    </section>
    <SignalCharts
      :copy="copy"
      :episodes="episodes"
      :selected="selectedReportEpisode"
      :signals="signals.data.value ?? null"
      :pending="signals.isLoading.value"
      :error="Boolean(signals.error.value)"
      @select="selectedReportEpisode = $event"
    />
    <div class="details">
      <section class="card">
        <h3>{{ copy.report.dataContract }}</h3>
        <dl>
          <template v-for="row in contractRows" :key="row[0]">
            <dt>{{ row[0] }}</dt>
            <dd>{{ row[1] }}</dd>
          </template>
        </dl>
      </section>
      <section class="card">
        <h3>{{ copy.report.taskAndSensors }}</h3>
        <p>{{ tasks[0] ?? copy.report.noTask }}</p>
        <small v-if="tasks.length > 1">+{{ tasks.length - 1 }} more task descriptions</small>
        <p>{{ copy.report.robot }}: {{ project.dataset.robot_type || copy.report.notDeclared }}</p>
        <p>{{ copy.report.cameras }}: {{ cameraSummary }}</p>
        <p>
          {{ copy.report.streams }}:
          {{ project.dataset.video_keys.join(', ') || copy.report.notDeclared }}
        </p>
        <p v-if="durations.length">
          {{ copy.report.episodeLength }}:
          {{ durations[Math.floor((durations.length - 1) / 2)].toFixed(1) }}s median ·
          {{ durations[0].toFixed(1) }}–{{ durations[durations.length - 1].toFixed(1) }}s
        </p>
      </section>
    </div>
    <section class="card">
      <h3>{{ copy.quality.executionFactors }}</h3>
      <p>
        {{ copy.quality.unifiedScore }}:
        {{ meanScore === null ? copy.quality.notScored : `${meanScore} / 100` }}
      </p>
      <p>
        {{ copy.quality.deterministicScore }}:
        {{ deterministicMean === null ? copy.quality.notEvaluated : deterministicMean }}
      </p>
      <p>
        {{ copy.quality.vlmScore }}:
        {{ vlmMean === null ? copy.quality.notEvaluated : vlmMean }}
      </p>
      <p v-for="factor in executionFactorSummary" :key="factor.name">
        {{ factor.label }}:
        {{
          factor.value !== null
            ? factor.value
            : factor.recorded
              ? copy.quality.unavailable
              : copy.quality.notRecorded
        }}
      </p>
    </section>
    <section class="card">
      <h3>{{ copy.report.qualityFindings }}</h3>
      <h4>{{ copy.report.visualTemporal }}</h4>
      <p v-for="metric in visualMetrics" :key="metric.id">{{ metric.name }}: {{ metric.value }}</p>
      <h4>{{ copy.report.motionControl }}</h4>
      <p v-for="metric in motionMetrics" :key="metric.id">{{ metric.name }}: {{ metric.value }}</p>
      <h4>{{ copy.report.recommendedActions }}</h4>
      <p v-for="action in recommendedActions" :key="action">{{ action }}</p>
      <p v-if="!recommendedActions.length">{{ copy.report.noActions }}</p>
      <small
        >Report schema v1.0 · {{ filters?.stages.length ?? 0 }} checks ·
        {{ summary.scorer_version }}</small
      >
    </section>
  </section>
</template>

<style scoped>
.report {
  display: grid;
  gap: 16px;
  padding: 16px;
}
header,
.actions,
.status-groups {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 12px;
}
.snapshot {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(130px, 1fr));
  gap: 12px;
}
.snapshot strong {
  display: block;
}
.card {
  border: 1px solid #e2e8f0;
  border-radius: 6px;
  padding: 16px;
}
.details {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
  gap: 16px;
}
dl {
  display: grid;
  grid-template-columns: 1fr 1fr;
}
dd {
  margin: 0;
}
.score-bars {
  display: flex;
  height: 180px;
  align-items: end;
  overflow-x: auto;
}
.score-bars button {
  display: flex;
  align-items: end;
  padding: 0 2px;
  min-width: 12px;
  height: 100%;
  border: 0;
  background: none;
  cursor: pointer;
}
.score-bars span {
  width: 10px;
  background: #94a3b8;
}
.score-bars .passed {
  background: #22c55e;
}
.score-bars .review {
  background: #f59e0b;
}
.score-bars .excluded {
  background: #ef4444;
}
</style>
