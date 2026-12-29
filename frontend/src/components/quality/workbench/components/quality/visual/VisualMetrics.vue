<template>
    <div class="camera-charts">
        <section v-for="(samples, camera) in metrics" :key="camera">
            <h4>{{ camera }}</h4>
            <div class="metric-grid">
                <div v-for="definition in definitions" :key="definition.key">
                    <strong>{{ definition.key }}</strong>
                    <svg
                        viewBox="0 0 300 110"
                        role="img"
                        :aria-label="`${camera} ${definition.key}`"
                    >
                        <polyline
                            :points="
                                geometry(
                                    samples,
                                    definition.key,
                                    definition.thresholds,
                                ).points
                            "
                            fill="none"
                            stroke="#1677ff"
                            stroke-width="2"
                        />
                        <line
                            v-for="threshold in geometry(
                                samples,
                                definition.key,
                                definition.thresholds,
                            ).thresholds"
                            :key="threshold.value"
                            x1="0"
                            x2="300"
                            :y1="threshold.y"
                            :y2="threshold.y"
                            stroke="#d97706"
                            stroke-dasharray="4 3"
                        />
                    </svg>
                    <small
                        v-if="
                            geometry(
                                samples,
                                definition.key,
                                definition.thresholds,
                            ).thresholds.length > 0
                        "
                    >
                        {{
                            geometry(
                                samples,
                                definition.key,
                                definition.thresholds,
                            )
                                .thresholds.map((item) => item.value)
                                .join(' / ')
                        }}
                    </small>
                </div>
            </div>
        </section>
    </div>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import type { VisualQualityMetricSample } from '../../../api';

const props = defineProps<{
    metrics: Record<string, VisualQualityMetricSample[]>;
    thresholds: Record<string, number>;
    duration: number;
}>();
const presentThresholds = (values: Array<number | undefined>) =>
    values.filter((value): value is number => value !== undefined);

const definitions = computed(() => [
    {
        key: 'sharpness' as const,
        thresholds: presentThresholds([props.thresholds.blur_laplacian]),
    },
    {
        key: 'brightness' as const,
        thresholds: presentThresholds([
            props.thresholds.dark_mean,
            props.thresholds.bright_mean,
        ]),
    },
    {
        key: 'contrast' as const,
        thresholds: presentThresholds([props.thresholds.low_contrast_std]),
    },
]);

function geometry(
    samples: VisualQualityMetricSample[],
    key: 'sharpness' | 'brightness' | 'contrast',
    thresholds: number[],
) {
    const points = samples.filter(
        (sample) =>
            typeof sample[key] === 'number' && Number.isFinite(sample[key]),
    );
    const limits = thresholds.filter(Number.isFinite);
    const values = [...points.map((sample) => sample[key]!), ...limits];
    const min = Math.min(0, ...values);
    const max = Math.max(1, ...values);
    const range = max - min || 1;
    return {
        points: points
            .map((sample) => {
                const x =
                    (sample.timestamp / Math.max(props.duration, 0.001)) * 300;
                const y = 100 - ((sample[key]! - min) / range) * 100;
                return `${x},${y}`;
            })
            .join(' '),
        thresholds: limits.map((value) => ({
            value,
            y: 100 - ((value - min) / range) * 100,
        })),
    };
}
</script>

<style scoped>
.metric-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
    gap: 12px;
}
svg {
    display: block;
    width: 100%;
    height: 100px;
}
</style>
