<template>
    <section class="report-card report-signals">
        <div class="report-section-heading">
            <div>
                <h3>{{ copy.report.datasetSignals }}</h3>
                <p>
                    {{ copy.report.timeSeconds }} ·
                    {{ copy.report.durationSeconds }}
                </p>
            </div>
        </div>
        <div class="report-signal-grid">
            <div class="report-signal-panel">
                <div class="report-signal-chart-header">
                    <h4>{{ copy.report.gripperCurve }}</h4>
                    <label class="report-signal-controls">
                        <span>{{ copy.report.reportEpisode }}</span>
                        <select
                            :value="selected ?? ''"
                            :disabled="episodes.length === 0"
                            @change="
                                emit(
                                    'select',
                                    Number(
                                        ($event.target as HTMLSelectElement)
                                            .value,
                                    ),
                                )
                            "
                        >
                            <option
                                v-for="episode in sortedEpisodes"
                                :key="episode.episode_index"
                                :value="episode.episode_index"
                            >
                                Episode
                                {{
                                    String(episode.episode_index).padStart(
                                        6,
                                        '0',
                                    )
                                }}
                            </option>
                        </select>
                    </label>
                </div>
                <p v-if="pending && !signals" class="report-chart-empty">
                    {{ copy.report.loadingSignals }}
                </p>
                <p
                    v-else-if="error && !signals"
                    class="report-chart-empty error"
                    role="alert"
                >
                    {{ copy.report.signalsError }}
                </p>
                <template v-else-if="signals?.gripper_series.length">
                    <svg
                        viewBox="0 0 640 250"
                        role="img"
                        :aria-label="copy.report.gripperCurve"
                        class="report-chart"
                    >
                        <title>{{ copy.report.gripperCurve }}</title>
                        <g v-for="tick in yTicks" :key="`y-${tick}`">
                            <line
                                class="report-chart-gridline"
                                x1="48"
                                x2="624"
                                :y1="scaleY(tick, bounds.minY, bounds.maxY)"
                                :y2="scaleY(tick, bounds.minY, bounds.maxY)"
                            />
                            <text
                                class="report-chart-tick"
                                text-anchor="end"
                                x="41"
                                :y="scaleY(tick, bounds.minY, bounds.maxY) + 4"
                            >
                                {{ tick.toFixed(2) }}
                            </text>
                        </g>
                        <text
                            v-for="tick in xTicks"
                            :key="`x-${tick}`"
                            class="report-chart-tick"
                            text-anchor="middle"
                            :x="scaleX(tick, bounds.minX, bounds.maxX)"
                            y="230"
                        >
                            {{ tick.toFixed(1) }}
                        </text>
                        <path
                            v-for="(series, index) in signals.gripper_series"
                            :key="`${series.dimension_index}-${series.label}`"
                            :d="linePath(series)"
                            fill="none"
                            :stroke="colors[index % colors.length]"
                            stroke-linecap="round"
                            stroke-linejoin="round"
                            stroke-width="2.4"
                            vector-effect="non-scaling-stroke"
                        />
                        <text class="report-chart-axis-label" x="336" y="246">
                            {{ copy.report.timeSeconds }}
                        </text>
                        <text
                            class="report-chart-axis-label"
                            transform="rotate(-90 12 116)"
                            x="12"
                            y="116"
                        >
                            {{ copy.report.actionValue }}
                        </text>
                    </svg>
                    <div class="report-chart-legend">
                        <span
                            v-for="(series, index) in signals.gripper_series"
                            :key="series.label"
                        >
                            <i
                                :style="{
                                    background: colors[index % colors.length],
                                }"
                            />{{ series.label }}
                        </span>
                    </div>
                </template>
                <p v-else-if="signals" class="report-chart-empty">
                    {{ unavailableText }}
                </p>
            </div>
            <div class="report-signal-panel">
                <h4>{{ copy.report.durationDistribution }}</h4>
                <p v-if="pending && !signals" class="report-chart-empty">
                    {{ copy.report.loadingSignals }}
                </p>
                <p
                    v-else-if="error && !signals"
                    class="report-chart-empty error"
                    role="alert"
                >
                    {{ copy.report.signalsError }}
                </p>
                <template v-else-if="signals">
                    <svg
                        viewBox="0 0 640 250"
                        role="img"
                        :aria-label="copy.report.durationDistribution"
                        class="report-chart"
                    >
                        <title>{{ copy.report.durationDistribution }}</title>
                        <g v-for="tick in durationTicks" :key="`y-${tick}`">
                            <line
                                class="report-chart-gridline"
                                x1="48"
                                x2="624"
                                :y1="scaleDurationY(tick)"
                                :y2="scaleDurationY(tick)"
                            />
                            <text
                                class="report-chart-tick"
                                text-anchor="end"
                                x="41"
                                :y="scaleDurationY(tick) + 4"
                            >
                                {{ tick.toFixed(1) }}
                            </text>
                        </g>
                        <g
                            v-for="(row, index) in signals.episode_durations"
                            :key="row.episode_index"
                        >
                            <rect
                                fill="#4e9ff3"
                                :height="
                                    Math.max(
                                        1,
                                        214 -
                                            scaleDurationY(
                                                row.duration_seconds,
                                            ),
                                    )
                                "
                                rx="2"
                                :width="barWidth"
                                :x="barX(index)"
                                :y="scaleDurationY(row.duration_seconds)"
                            />
                            <text
                                v-if="
                                    index % labelEvery === 0 ||
                                    index ===
                                        signals.episode_durations.length - 1
                                "
                                class="report-chart-tick"
                                text-anchor="middle"
                                :x="barX(index) + barWidth / 2"
                                y="230"
                            >
                                {{ row.episode_index }}
                            </text>
                        </g>
                        <line
                            class="report-chart-mean"
                            x1="48"
                            x2="624"
                            :y1="
                                scaleDurationY(
                                    signals.mean_episode_duration_seconds,
                                )
                            "
                            :y2="
                                scaleDurationY(
                                    signals.mean_episode_duration_seconds,
                                )
                            "
                        />
                        <text
                            class="report-chart-mean-label"
                            text-anchor="end"
                            x="624"
                            :y="
                                Math.max(
                                    12,
                                    scaleDurationY(
                                        signals.mean_episode_duration_seconds,
                                    ) - 7,
                                )
                            "
                        >
                            {{
                                copy.report.meanDuration(
                                    signals.mean_episode_duration_seconds,
                                )
                            }}
                        </text>
                        <text class="report-chart-axis-label" x="336" y="246">
                            {{ copy.report.episodeIndex }}
                        </text>
                        <text
                            class="report-chart-axis-label"
                            transform="rotate(-90 12 116)"
                            x="12"
                            y="116"
                        >
                            {{ copy.report.durationSeconds }}
                        </text>
                    </svg>
                    <p class="report-chart-summary">
                        {{ signals.episode_durations.length }}
                        {{ copy.report.episodes.toLowerCase() }} ·
                        {{
                            copy.report.meanDuration(
                                signals.mean_episode_duration_seconds,
                            )
                        }}
                    </p>
                </template>
            </div>
        </div>
    </section>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import type { Episode, ReportGripperSeries, ReportSignals } from '../../api';
import type { Translation } from '../../i18n';

const props = defineProps<{
    copy: Translation;
    episodes: Episode[];
    selected: number | null;
    signals: ReportSignals | null;
    pending: boolean;
    error: boolean;
}>();
const emit = defineEmits<{ select: [episodeIndex: number] }>();
const colors = ['#62aaf3', '#ef7f8c', '#75d7a4', '#f0bf68'];
const plot = { left: 48, top: 18, right: 624, bottom: 214 };
const sortedEpisodes = computed(() =>
    [...props.episodes].sort((a, b) => a.episode_index - b.episode_index),
);
const allPoints = computed(
    () =>
        props.signals?.gripper_series.flatMap((series) => series.points) ?? [],
);
const bounds = computed(() => {
    const points = allPoints.value;
    if (points.length === 0) return { minX: 0, maxX: 1, minY: 0, maxY: 1 };
    const minX = Math.min(...points.map((point) => point.timestamp));
    const maxX = Math.max(...points.map((point) => point.timestamp));
    const lower = Math.min(...points.map((point) => point.value));
    const upper = Math.max(...points.map((point) => point.value));
    if (lower === upper) {
        const padding = Math.max(1, Math.abs(lower) * 0.1);
        return {
            minX,
            maxX: maxX === minX ? maxX + 1 : maxX,
            minY: lower - padding,
            maxY: upper + padding,
        };
    }
    const padding = (upper - lower) * 0.08;
    return {
        minX,
        maxX: maxX === minX ? maxX + 1 : maxX,
        minY: lower - padding,
        maxY: upper + padding,
    };
});
const xTicks = computed(() => ticks(bounds.value.minX, bounds.value.maxX));
const yTicks = computed(() => ticks(bounds.value.minY, bounds.value.maxY));
const maxDuration = computed(() =>
    Math.max(
        1,
        props.signals?.mean_episode_duration_seconds ?? 0,
        ...(props.signals?.episode_durations.map(
            (row) => row.duration_seconds,
        ) ?? []),
    ),
);
const durationTicks = computed(() => ticks(0, maxDuration.value));
const barWidth = computed(() => {
    const rowCount = props.signals?.episode_durations.length ?? 0;
    const slot = (plot.right - plot.left) / Math.max(rowCount, 1);
    return Math.max(1, Math.min(18, slot * 0.72));
});
const labelEvery = computed(() => {
    const rowCount = props.signals?.episode_durations.length ?? 0;
    return Math.max(1, Math.ceil(rowCount / 8));
});
const unavailableText = computed(() =>
    props.signals?.gripper_unavailable_reason === 'no_named_gripper_dimensions'
        ? props.copy.report.noNamedGripperDimensions
        : props.copy.report.noGripperSamples,
);

function ticks(minimum: number, maximum: number) {
    return Array.from(
        { length: 5 },
        (_, index) => minimum + ((maximum - minimum) * index) / 4,
    );
}

function scaleX(value: number, minimum: number, maximum: number) {
    return (
        plot.left +
        ((value - minimum) / Math.max(maximum - minimum, Number.EPSILON)) *
            (plot.right - plot.left)
    );
}

function scaleY(value: number, minimum: number, maximum: number) {
    return (
        plot.bottom -
        ((value - minimum) / Math.max(maximum - minimum, Number.EPSILON)) *
            (plot.bottom - plot.top)
    );
}

function scaleDurationY(value: number) {
    return scaleY(value, 0, maxDuration.value);
}

function barX(index: number) {
    const rowCount = props.signals?.episode_durations.length ?? 0;
    const slot = (plot.right - plot.left) / Math.max(rowCount, 1);
    return plot.left + slot * index + (slot - barWidth.value) / 2;
}

function linePath(series: ReportGripperSeries) {
    const { minX, maxX, minY, maxY } = bounds.value;
    return series.points
        .map((point, index) => {
            const x = scaleX(point.timestamp, minX, maxX);
            const y = scaleY(point.value, minY, maxY);
            return `${index === 0 ? 'M' : 'L'} ${x.toFixed(2)} ${y.toFixed(2)}`;
        })
        .join(' ');
}
</script>

<style scoped>
.report-card {
    min-width: 0;
    padding: 14px 18px;
    border: 1px solid #dee2e6;
    border-radius: 9px;
    background: #f5f6f8;
}
.report-signals {
    padding-bottom: 17px;
}
.report-section-heading {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 16px;
}
.report-section-heading h3 {
    margin: 0;
    color: #212529;
    font-size: 16px;
}
.report-section-heading p {
    margin: 3px 0 0;
    color: #868e96;
    font-size: 10px;
}
.report-signal-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 12px;
    margin-top: 11px;
}
.report-signal-panel {
    min-width: 0;
    padding: 12px 13px 10px;
    overflow: hidden;
    border: 1px solid #dee2e6;
    border-radius: 7px;
    background: #f1f3f5;
}
.report-signal-panel h4 {
    margin: 0 0 7px;
    color: #495057;
    font-size: 11px;
    font-weight: 800;
}
.report-signal-chart-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    margin-bottom: 7px;
}
.report-signal-chart-header h4 {
    flex: 1;
    min-width: 0;
    margin: 0;
}
.report-signal-controls {
    display: flex;
    flex: 0 0 auto;
    align-items: center;
    gap: 9px;
    color: #868e96;
    font-size: 10px;
    font-weight: 800;
    letter-spacing: 0.08em;
    text-transform: uppercase;
}
.report-signal-controls select {
    min-width: 154px;
    padding: 7px 26px 7px 9px;
    border: 1px solid #ced4da;
    border-radius: 6px;
    background: #f0f2f5;
    color: #212529;
    font-size: 11px;
    letter-spacing: 0;
    text-transform: none;
}
.report-chart {
    display: block;
    width: 100%;
    min-height: 210px;
    border-radius: 5px;
    background: #e9ecef;
    color: #868e96;
}
.report-chart-gridline {
    stroke: #dee2e6;
    stroke-width: 1;
}
.report-chart-tick {
    fill: #868e96;
    font-size: 9px;
    font-weight: 650;
}
.report-chart-axis-label {
    fill: #868e96;
    font-size: 9px;
    font-weight: 750;
    text-anchor: middle;
}
.report-chart-mean {
    stroke: #e57373;
    stroke-width: 1.5;
    stroke-dasharray: 5 4;
}
.report-chart-mean-label {
    fill: #e57373;
    font-size: 10px;
    font-weight: 800;
}
.report-chart-legend {
    display: flex;
    flex-wrap: wrap;
    gap: 8px 14px;
    margin-top: 8px;
    color: #868e96;
    font-size: 10px;
}
.report-chart-legend span {
    display: inline-flex;
    align-items: center;
    gap: 6px;
}
.report-chart-legend i {
    width: 14px;
    height: 3px;
    border-radius: 2px;
}
.report-chart-summary {
    margin: 8px 0 0;
    color: #868e96;
    font-size: 10px;
}
.report-chart-empty {
    min-height: 210px;
    display: grid;
    place-items: center;
    margin: 0;
    padding: 18px;
    border: 1px dashed #dee2e6;
    border-radius: 6px;
    background: #e9ecef;
    color: #868e96;
    font-size: 11px;
    text-align: center;
}
.report-chart-empty.error {
    color: #e57373;
}
</style>
