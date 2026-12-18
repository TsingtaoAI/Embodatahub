<template>
  <section class="signals">
    <h3>{{ copy.report.datasetSignals }}</h3>
    <div class="charts">
      <section>
        <h4>{{ copy.report.gripperCurve }}</h4>
        <label>
          {{ copy.report.reportEpisode }}
          <select
            :value="selected ?? ''"
            :disabled="episodes.length === 0"
            @change="emit('select', Number(($event.target as HTMLSelectElement).value))"
          >
            <option
              v-for="episode in sortedEpisodes"
              :key="episode.episode_index"
              :value="episode.episode_index"
            >
              Episode {{ String(episode.episode_index).padStart(6, '0') }}
            </option>
          </select>
        </label>
        <p v-if="pending && !signals">{{ copy.report.loadingSignals }}</p>
        <p v-else-if="error && !signals" role="alert">{{ copy.report.signalsError }}</p>
        <template v-else-if="signals?.gripper_series.length">
          <svg viewBox="0 0 600 220" role="img" :aria-label="copy.report.gripperCurve">
            <g v-for="step in 5" :key="step">
              <line x1="40" x2="580" :y1="180 - (step - 1) * 37.5" :y2="180 - (step - 1) * 37.5" stroke="#e2e8f0" />
              <text x="34" :y="184 - (step - 1) * 37.5" text-anchor="end">
                {{ (bounds.minY + (bounds.maxY - bounds.minY) * (step - 1) / 4).toFixed(2) }}
              </text>
              <text :x="40 + (step - 1) * 135" y="196" text-anchor="middle">
                {{ (bounds.minX + (bounds.maxX - bounds.minX) * (step - 1) / 4).toFixed(2) }}
              </text>
            </g>
            <polyline
              v-for="(series, index) in signals.gripper_series"
              :key="`${series.dimension_index}-${series.label}`"
              :points="linePoints(series)"
              fill="none"
              :stroke="colors[index % colors.length]"
              stroke-width="2"
            />
            <text x="270" y="212">{{ copy.report.timeSeconds }}</text>
            <text transform="rotate(-90 12 110)" x="12" y="110">{{ copy.report.actionValue }}</text>
          </svg>
          <span
            v-for="(series, index) in signals.gripper_series"
            :key="series.label"
            class="legend"
          >
            <i :style="{ background: colors[index % colors.length] }" />{{ series.label }}
          </span>
        </template>
        <p v-else-if="signals">{{ unavailableText }}</p>
      </section>
      <section>
        <h4>{{ copy.report.durationDistribution }}</h4>
        <p v-if="pending && !signals">{{ copy.report.loadingSignals }}</p>
        <p v-else-if="error && !signals" role="alert">{{ copy.report.signalsError }}</p>
        <template v-else-if="signals">
          <svg viewBox="0 0 600 220" role="img" :aria-label="copy.report.durationDistribution">
            <g v-for="step in 5" :key="step">
              <line x1="40" x2="580" :y1="180 - (step - 1) * 37.5" :y2="180 - (step - 1) * 37.5" stroke="#e2e8f0" />
              <text x="34" :y="184 - (step - 1) * 37.5" text-anchor="end">
                {{ (maxDuration * (step - 1) / 4).toFixed(1) }}
              </text>
            </g>
            <rect
              v-for="(row, index) in signals.episode_durations"
              :key="row.episode_index"
              :x="40 + index * (540 / Math.max(signals.episode_durations.length, 1))"
              :y="180 - (row.duration_seconds / maxDuration) * 150"
              :width="
                Math.max(
                  1,
                  Math.min(18, (540 / Math.max(signals.episode_durations.length, 1)) * 0.72),
                )
              "
              :height="Math.max(1, (row.duration_seconds / maxDuration) * 150)"
              fill="#4e9ff3"
            />
            <text
              v-for="(row, index) in signals.episode_durations"
              v-show="index % Math.max(1, Math.ceil(signals.episode_durations.length / 8)) === 0 || index === signals.episode_durations.length - 1"
              :key="`label-${row.episode_index}`"
              :x="40 + (index + 0.5) * (540 / Math.max(signals.episode_durations.length, 1))"
              y="196"
              text-anchor="middle"
            >
              {{ row.episode_index }}
            </text>
            <line
              x1="40"
              x2="580"
              :y1="180 - (signals.mean_episode_duration_seconds / maxDuration) * 150"
              :y2="180 - (signals.mean_episode_duration_seconds / maxDuration) * 150"
              stroke="#d97706"
              stroke-dasharray="5 3"
            />
            <text x="578" :y="Math.max(15, 173 - (signals.mean_episode_duration_seconds / maxDuration) * 150)" text-anchor="end">
              {{ copy.report.meanDuration(signals.mean_episode_duration_seconds) }}
            </text>
            <text x="270" y="212">{{ copy.report.episodeIndex }}</text>
            <text transform="rotate(-90 12 110)" x="12" y="110">
              {{ copy.report.durationSeconds }}
            </text>
          </svg>
          <p>
            {{ signals.episode_durations.length }} {{ copy.report.episodes }} ·
            {{ copy.report.meanDuration(signals.mean_episode_duration_seconds) }}
          </p>
        </template>
      </section>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import type { Episode, ReportGripperSeries, ReportSignals } from '../../api'
import type { Translation } from '../../i18n'

const props = defineProps<{
  copy: Translation
  episodes: Episode[]
  selected: number | null
  signals: ReportSignals | null
  pending: boolean
  error: boolean
}>()
const emit = defineEmits<{ select: [episodeIndex: number] }>()
const colors = ['#62aaf3', '#ef7f8c', '#75d7a4', '#f0bf68']
const sortedEpisodes = computed(() =>
  [...props.episodes].sort((a, b) => a.episode_index - b.episode_index),
)
const allPoints = computed(
  () => props.signals?.gripper_series.flatMap((series) => series.points) ?? [],
)
const bounds = computed(() => {
  const points = allPoints.value
  if (points.length === 0) return { minX: 0, maxX: 1, minY: 0, maxY: 1 }
  const minX = Math.min(...points.map((point) => point.timestamp))
  const maxX = Math.max(...points.map((point) => point.timestamp))
  const minY = Math.min(...points.map((point) => point.value))
  const maxY = Math.max(...points.map((point) => point.value))
  return {
    minX,
    maxX: maxX === minX ? maxX + 1 : maxX,
    minY,
    maxY: maxY === minY ? maxY + 1 : maxY,
  }
})
const maxDuration = computed(() =>
  Math.max(
    1,
    props.signals?.mean_episode_duration_seconds ?? 0,
    ...(props.signals?.episode_durations.map((row) => row.duration_seconds) ?? []),
  ),
)
const unavailableText = computed(() =>
  props.signals?.gripper_unavailable_reason === 'no_named_gripper_dimensions'
    ? props.copy.report.noNamedGripperDimensions
    : props.copy.report.noGripperSamples,
)

function linePoints(series: ReportGripperSeries) {
  const { minX, maxX, minY, maxY } = bounds.value
  return series.points
    .map((point) => {
      const x = 40 + ((point.timestamp - minX) / (maxX - minX)) * 540
      const y = 180 - ((point.value - minY) / (maxY - minY)) * 150
      return `${x},${y}`
    })
    .join(' ')
}
</script>

<style scoped>
.charts {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
  gap: 20px;
}
svg {
  display: block;
  width: 100%;
}
svg text {
  font-size: 11px;
  fill: #555;
}
.legend {
  margin-right: 12px;
}
.legend i {
  display: inline-block;
  width: 9px;
  height: 9px;
  margin-right: 4px;
}
</style>
