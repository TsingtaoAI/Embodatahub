<template>
    <div class="filter-chart">
        <div class="chart-labels">
            <span v-for="[name] in series" :key="name">{{ name }}</span>
            <strong v-for="name in thresholdNames" :key="name">{{
                name
            }}</strong>
        </div>
        <svg
            viewBox="0 0 720 260"
            role="img"
            :aria-label="`${detail.title} visualization`"
        >
            <rect width="720" height="260" fill="#f8fafc" rx="8" />
            <line
                v-for="index in 6"
                :key="`h-${index}`"
                x1="0"
                x2="720"
                :y1="(index - 1) * 52"
                :y2="(index - 1) * 52"
                stroke="#e2e8f0"
            />
            <line
                v-for="index in 9"
                :key="`v-${index}`"
                y1="0"
                y2="260"
                :x1="(index - 1) * 90"
                :x2="(index - 1) * 90"
                stroke="#e2e8f0"
            />
            <g
                v-if="highlight"
                class="signal-highlight"
                role="group"
                :aria-label="highlightLabel"
            >
                <rect
                    :x="highlightStartX"
                    y="0"
                    :width="highlightWidth"
                    height="260"
                    fill="rgba(250, 204, 21, 0.28)"
                    stroke="#f59e0b"
                    stroke-width="1"
                />
                <line
                    :x1="highlightStartX"
                    :x2="highlightStartX"
                    y1="0"
                    y2="260"
                    stroke="#f59e0b"
                    stroke-width="2"
                />
                <line
                    :x1="highlightEndX"
                    :x2="highlightEndX"
                    y1="0"
                    y2="260"
                    stroke="#f59e0b"
                    stroke-width="2"
                />
                <text x="8" y="16" fill="#92400e" font-size="12">
                    {{ highlightLabel }}
                </text>
            </g>
            <polyline
                v-for="([name, values], index) in series"
                :key="name"
                :points="points(values)"
                fill="none"
                :stroke="colors[index]"
                stroke-width="2"
            />
            <line
                v-for="(row, index) in detail.table_rows.slice(0, 12)"
                :key="`flag-${index}`"
                :x1="Math.min(700, Number(row.frame ?? 0) * 4)"
                :x2="Math.min(700, Number(row.frame ?? 0) * 4)"
                y1="20"
                y2="240"
                stroke="#ef4444"
                stroke-dasharray="4 3"
            />
        </svg>
    </div>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import type { FilterDetail } from '../../api';
import type { SignalHighlightBand } from './signalInterval';
import { formatSignalWindow } from './signalInterval';

const props = defineProps<{
    detail: FilterDetail;
    highlight?: SignalHighlightBand | null;
}>();
const series = computed(() => Object.entries(props.detail.series).slice(0, 3));
const thresholdNames = computed(() =>
    Object.keys(Object.values(props.detail.thresholds)[0] ?? {}),
);
const colors = ['#1677ff', '#dc2626', '#16a34a'];
const highlightLabel = computed(() =>
    props.highlight ? formatSignalWindow(props.highlight) : '',
);
const highlightStartX = computed(
    () => (props.highlight?.startRatio ?? 0) * 720,
);
const highlightEndX = computed(() => (props.highlight?.endRatio ?? 0) * 720);
const highlightWidth = computed(() =>
    Math.max(highlightEndX.value - highlightStartX.value, 2),
);

function points(values: number[]) {
    if (values.length === 0) return '';
    const minimum = Math.min(...values);
    const maximum = Math.max(...values);
    const span = Math.max(maximum - minimum, 1e-9);
    return values
        .map((value, index) => {
            const x =
                values.length === 1 ? 0 : (index / (values.length - 1)) * 720;
            const y = 240 - ((value - minimum) / span) * 220;
            return `${x.toFixed(1)},${y.toFixed(1)}`;
        })
        .join(' ');
}
</script>

<style scoped>
.chart-labels {
    display: flex;
    flex-wrap: wrap;
    gap: 12px;
}
svg {
    display: block;
    width: 100%;
    max-height: 260px;
}
</style>
