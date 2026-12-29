<template>
    <section class="cleaning-report-dashboard">
        <header class="report-page-header">
            <div>
                <div class="report-title-line">
                    <h2>{{ copy.report.title }}</h2>
                    <strong>{{ datasetName(project.dataset.path) }}</strong>
                    <span class="pipeline-badge">{{
                        copy.report.pipelineComplete
                    }}</span>
                </div>
                <p>
                    {{ copy.report.analyzed(summary.total) }} ·
                    {{ project.dataset.format }}
                    {{ project.dataset.version }}
                </p>
            </div>
            <div class="report-page-actions">
                <Button @click="emit('inspect')">{{
                    copy.report.inspectEpisodes
                }}</Button>
                <Button @click="download">{{
                    copy.report.exportReport
                }}</Button>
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
        <div class="report-snapshot">
            <div>
                <span>{{ copy.report.episodes }}</span>
                <strong>{{
                    project.dataset.total_episodes.toLocaleString()
                }}</strong>
            </div>
            <div>
                <span>{{ copy.report.frames }}</span>
                <strong>{{
                    project.dataset.total_frames.toLocaleString()
                }}</strong>
            </div>
            <div>
                <span>{{ copy.report.duration }}</span>
                <strong>{{ durationText }}</strong>
            </div>
            <div>
                <span>{{ copy.report.rate }}</span>
                <strong>{{ project.dataset.fps }} Hz</strong>
            </div>
            <div>
                <span>{{ copy.report.sourceFormat }}</span>
                <strong
                    >{{ project.dataset.format }} ·
                    {{ project.dataset.version }}</strong
                >
            </div>
            <div>
                <span>{{ copy.report.overallScore }}</span>
                <strong :class="{ accent: meanScore !== null }">
                    {{
                        meanScore === null
                            ? copy.quality.notScored
                            : `${meanScore} / 100`
                    }}
                </strong>
            </div>
        </div>
        <section class="report-card report-distribution">
            <div class="report-section-heading">
                <div>
                    <h3>{{ copy.report.qualityDistribution }}</h3>
                    <p>{{ copy.report.scoreHint }}</p>
                </div>
                <div class="report-legend">
                    <span
                        v-for="group in reportStatusGroups"
                        :key="group.status"
                        :class="group.status"
                    >
                        {{ statusLabel(group.status) }} <b>{{ group.count }}</b>
                    </span>
                </div>
            </div>
            <div class="report-score-chart">
                <div class="score-axis" aria-hidden="true">
                    <span>100</span><span>75</span><span>50</span><span>25</span
                    ><span>0</span>
                </div>
                <div
                    class="score-bars"
                    role="list"
                    :aria-label="copy.cleaningSummary.scoreChart"
                >
                    <button
                        v-for="result in sortedResults"
                        :key="result.episode_index"
                        type="button"
                        class="score-bar"
                        :class="result.status"
                        :aria-label="`Episode ${String(result.episode_index).padStart(6, '0')} score ${Math.round((result.score ?? 0) * 100)} status ${statusLabel(result.status)}`"
                        :style="{
                            '--bar-height': `${Math.max(5, Math.round((result.score ?? 0) * 100))}%`,
                        }"
                        @click="emit('select', result.episode_index)"
                    >
                        <i />
                    </button>
                </div>
            </div>
            <div class="report-status-strip">
                <div
                    v-for="group in reportStatusGroups"
                    :key="group.status"
                    class="report-status-group"
                    :class="group.status"
                >
                    <strong
                        >{{ statusLabel(group.status).toUpperCase() }}
                        {{ group.count }}</strong
                    >
                    <span>
                        <button
                            v-for="result in group.results.slice(0, 6)"
                            :key="result.episode_index"
                            type="button"
                            :aria-label="`#${String(result.episode_index).padStart(6, '0')} ${statusLabel(result.status)}`"
                            @click="emit('select', result.episode_index)"
                        >
                            #{{ String(result.episode_index).padStart(6, '0') }}
                        </button>
                        <small v-if="group.results.length > 6"
                            >+{{ group.results.length - 6 }}</small
                        >
                        <small v-if="group.results.length === 0">—</small>
                    </span>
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
        <div class="report-detail-grid">
            <section class="report-card">
                <h3>{{ copy.report.dataContract }}</h3>
                <dl class="report-definition-list">
                    <div v-for="row in contractRows" :key="row[0]">
                        <dt>{{ row[0] }}</dt>
                        <dd :title="row[1]">{{ row[1] }}</dd>
                    </div>
                </dl>
            </section>
            <section class="report-card">
                <h3>{{ copy.report.taskAndSensors }}</h3>
                <span class="report-overline">{{
                    copy.report.taskDescription
                }}</span>
                <p class="report-task">{{ tasks[0] ?? copy.report.noTask }}</p>
                <small v-if="tasks.length > 1" class="report-more-tasks">
                    +{{ tasks.length - 1 }} more task descriptions
                </small>
                <dl class="report-definition-list">
                    <div>
                        <dt>{{ copy.report.robot }}</dt>
                        <dd>
                            {{
                                project.dataset.robot_type ||
                                copy.report.notDeclared
                            }}
                        </dd>
                    </div>
                    <div>
                        <dt>{{ copy.report.cameras }}</dt>
                        <dd>{{ cameraSummary }}</dd>
                    </div>
                    <div :title="project.dataset.video_keys.join(', ')">
                        <dt>{{ copy.report.streams }}</dt>
                        <dd>
                            {{
                                project.dataset.video_keys.join(', ') ||
                                copy.report.notDeclared
                            }}
                        </dd>
                    </div>
                    <div>
                        <dt>{{ copy.report.episodeLength }}</dt>
                        <dd>{{ episodeLengthSummary }}</dd>
                    </div>
                </dl>
            </section>
        </div>
        <section class="report-card report-findings">
            <h3>{{ copy.report.qualityFindings }}</h3>
            <div class="report-findings-grid">
                <div class="report-metric-group">
                    <h4>{{ copy.report.visualTemporal }}</h4>
                    <p v-for="metric in visualMetrics" :key="metric.id">
                        <span>{{ metric.name }}</span
                        ><strong>{{ metric.value }}</strong>
                    </p>
                    <p v-if="visualMetrics.length === 0">
                        <span>{{ copy.quality.notEvaluated }}</span
                        ><strong>—</strong>
                    </p>
                </div>
                <div class="report-metric-group">
                    <h4>{{ copy.report.motionControl }}</h4>
                    <p v-for="metric in motionMetrics" :key="metric.id">
                        <span>{{ metric.name }}</span
                        ><strong>{{ metric.value }}</strong>
                    </p>
                    <p v-if="motionMetrics.length === 0">
                        <span>{{ copy.quality.notEvaluated }}</span
                        ><strong>—</strong>
                    </p>
                </div>
                <div class="report-recommendations">
                    <h4>{{ copy.report.recommendedActions }}</h4>
                    <p
                        v-for="(action, index) in actionList"
                        :key="action ?? index"
                    >
                        <span
                            :class="
                                index === 1
                                    ? 'danger'
                                    : index === 0
                                      ? 'warning'
                                      : ''
                            "
                            aria-hidden="true"
                            >•</span
                        >{{ action }}
                    </p>
                </div>
            </div>
            <div class="report-execution">
                <h4>{{ copy.quality.executionFactors }}</h4>
                <dl class="report-definition-list">
                    <div>
                        <dt>{{ copy.quality.unifiedScore }}</dt>
                        <dd>
                            {{
                                meanScore === null
                                    ? copy.quality.notScored
                                    : `${meanScore} / 100`
                            }}
                        </dd>
                    </div>
                    <div>
                        <dt>{{ copy.quality.deterministicScore }}</dt>
                        <dd>
                            {{
                                deterministicMean === null
                                    ? copy.quality.notEvaluated
                                    : deterministicMean
                            }}
                        </dd>
                    </div>
                    <div>
                        <dt>{{ copy.quality.vlmScore }}</dt>
                        <dd>
                            {{
                                vlmMean === null
                                    ? copy.quality.notEvaluated
                                    : vlmMean
                            }}
                        </dd>
                    </div>
                    <div
                        v-for="factor in executionFactorSummary"
                        :key="factor.name"
                    >
                        <dt>{{ factor.label }}</dt>
                        <dd>
                            {{
                                factor.value !== null
                                    ? factor.value
                                    : factor.recorded
                                      ? copy.quality.unavailable
                                      : copy.quality.notRecorded
                            }}
                        </dd>
                    </div>
                </dl>
            </div>
            <footer>
                Report schema v1.0 · {{ filters?.stages.length ?? 0 }} checks ·
                {{ summary.scorer_version }}
            </footer>
        </section>
    </section>
</template>

<script setup lang="ts">
import { useQuery } from '@tanstack/vue-query';
import { Alert, Button } from 'antdv-next';
import { computed, ref, watch } from 'vue';
import {
    getReportSignals,
    type CleaningStatus,
    type CleaningSummary,
    type Episode,
    type FilterSummary,
    type Project,
} from '../../api';
import type { Translation } from '../../i18n';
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
} from '../../utils/cleaningReport';
import SignalCharts from './SignalCharts.vue';

const props = defineProps<{
    copy: Translation;
    project: Project;
    episodes: Episode[];
    summary: CleaningSummary;
    filters: FilterSummary | null;
    exportPending: boolean;
    exportError: Error | null;
}>();
const emit = defineEmits<{
    inspect: [];
    select: [index: number];
    exportClean: [indexes: number[]];
}>();
const selectedReportEpisode = ref<number | null>(null);
watch(
    () => props.episodes,
    (episodes) => {
        if (
            !episodes.some(
                (item) => item.episode_index === selectedReportEpisode.value,
            )
        ) {
            selectedReportEpisode.value = episodes[0]?.episode_index ?? null;
        }
    },
    { immediate: true },
);
const signals = useQuery({
    queryKey: computed(() => [
        'report-signals',
        props.project.id,
        selectedReportEpisode.value,
    ]),
    queryFn: () =>
        getReportSignals(props.project.id, selectedReportEpisode.value!),
    enabled: computed(() => selectedReportEpisode.value !== null),
    retry: false,
});
const sortedResults = computed(() =>
    [...props.summary.results].sort((left, right) => {
        if (left.score === null)
            return right.score === null
                ? left.episode_index - right.episode_index
                : 1;
        if (right.score === null) return -1;
        return (
            left.score - right.score || left.episode_index - right.episode_index
        );
    }),
);
const duration = computed(() =>
    props.episodes.reduce(
        (total, episode) => total + episode.duration_seconds,
        0,
    ),
);
const durationText = computed(() => formatDuration(duration.value));
const tasks = computed(() => [
    ...new Set(
        props.episodes.flatMap((episode) => episode.tasks).filter(Boolean),
    ),
]);
const meanScore = computed(() => averageScores(props.summary));
const executionFactorNames = [
    'cleanliness',
    'steadiness',
    'efficiency',
] as const;
const executionFactorSummary = computed(() =>
    executionFactorNames.map((name) => {
        const recorded = props.summary.results.some(
            (result) => result.execution_factors?.[name] !== undefined,
        );
        const values = props.summary.results
            .map((result) => result.execution_factors?.[name]?.value ?? null)
            .filter((value): value is number => typeof value === 'number');
        return {
            name,
            label: props.copy.quality[name],
            value:
                values.length > 0
                    ? Math.round(
                          (values.reduce((sum, value) => sum + value, 0) /
                              values.length) *
                              100,
                      )
                    : null,
            recorded,
        };
    }),
);
function meanComponent(
    selector: (result: CleaningSummary['results'][number]) => number | null,
) {
    const values = props.summary.results
        .map(selector)
        .filter(
            (value): value is number =>
                typeof value === 'number' && Number.isFinite(value),
        );
    return values.length > 0
        ? Math.round(
              (values.reduce((sum, value) => sum + value, 0) / values.length) *
                  100,
          )
        : null;
}
const deterministicMean = computed(() =>
    meanComponent((result) => result.data_quality_score),
);
const vlmMean = computed(() =>
    meanComponent((result) => result.task_success_score),
);
const statusOrder = ['passed', 'excluded', 'review'] as const;
const reportStatusGroups = computed(() =>
    statusOrder.map((status) => {
        const results = props.summary.results
            .filter((result) => result.status === status)
            .sort((left, right) => left.episode_index - right.episode_index);
        const count = {
            passed: props.summary.passed_count,
            excluded: props.summary.excluded_count,
            review: props.summary.review_count,
        }[status];
        return { status, count, results };
    }),
);
function statusLabel(status: CleaningStatus) {
    return props.copy.status[status];
}
const metrics = computed(() => {
    const groups = new Map<string, number[]>();
    for (const result of props.summary.results) {
        for (const [name, score] of Object.entries(
            result.per_attribute_scores,
        )) {
            if (Number.isFinite(score))
                groups.set(name, [...(groups.get(name) ?? []), score]);
        }
    }
    return [...groups.entries()]
        .sort(([left], [right]) => left.localeCompare(right))
        .map(([name, values]) => ({
            id: name,
            name: humanizeMetric(name),
            value: Math.round(
                (values.reduce((sum, value) => sum + value, 0) /
                    values.length) *
                    100,
            ),
        }));
});
const visualMetrics = computed(() =>
    metrics.value
        .filter((metric) =>
            /visual|clarity|time|sync|metadata|runtime/i.test(metric.id),
        )
        .slice(0, 3),
);
const motionMetrics = computed(() =>
    metrics.value
        .filter(
            (metric) =>
                !visualMetrics.value.some((visual) => visual.id === metric.id),
        )
        .slice(0, 3),
);
function feature(name: string) {
    return schemaRecord(props.project.dataset.features[name]);
}
const cameraSummary = computed(() => {
    const cameras = props.project.dataset.video_keys
        .map((key) => feature(key))
        .filter(Boolean);
    if (cameras.length === 0) return '0';
    const shape = cameras[0]?.shape;
    const dimensions =
        Array.isArray(shape) &&
        shape.every((value) => typeof value === 'number')
            ? ` · ${shape.join(' × ')}`
            : '';
    return `${cameras.length} RGB${dimensions}`;
});
const actionSchema = computed(() => feature('action'));
const contractRows = computed(() => {
    const fallback = props.copy.report.notDeclared;
    const action = actionSchema.value;
    const timestamp = feature('timestamp');
    const timestampUnit = schemaString(timestamp, ['unit', 'units']);
    return [
        [
            props.copy.report.actionRepresentation,
            actionRepresentation(action, fallback),
        ],
        [props.copy.report.actionShape, schemaDescription(action, fallback)],
        [
            props.copy.report.translation,
            schemaString(action, [
                'translation',
                'translation_order',
                'position_order',
            ]) ?? fallback,
        ],
        [
            props.copy.report.rotation,
            schemaString(action, ['rotation', 'rotation_representation']) ??
                fallback,
        ],
        [
            props.copy.report.quaternionOrder,
            schemaString(action, [
                'quaternion_order',
                'quaternion_convention',
            ]) ?? fallback,
        ],
        [
            props.copy.report.coordinateFrame,
            schemaString(action, ['coordinate_frame', 'frame']) ?? fallback,
        ],
        [
            props.copy.report.observationState,
            schemaDescription(feature('observation.state'), fallback),
        ],
        [
            props.copy.report.timestamp,
            timestamp
                ? `${schemaDescription(timestamp, fallback)}${timestampUnit ? ` · ${timestampUnit}` : ''}`
                : fallback,
        ],
    ];
});
const durations = computed(() =>
    props.episodes
        .map((episode) => episode.duration_seconds)
        .sort((a, b) => a - b),
);
const episodeLengthSummary = computed(() => {
    if (durations.value.length === 0) return props.copy.report.notDeclared;
    const median =
        durations.value[Math.floor((durations.value.length - 1) / 2)] ?? 0;
    return `${median.toFixed(1)}s median · ${(durations.value[0] ?? median).toFixed(1)}–${durations.value.at(-1)?.toFixed(1) ?? median.toFixed(1)}s range`;
});
const recommendedActions = computed(() =>
    [
        props.summary.review_count
            ? props.copy.report.reviewEpisodes(props.summary.review_count)
            : null,
        props.summary.excluded_count
            ? props.copy.report.excludeEpisodes(props.summary.excluded_count)
            : null,
        !schemaString(actionSchema.value, ['coordinate_frame', 'frame']) ||
        !schemaString(actionSchema.value, [
            'quaternion_order',
            'quaternion_convention',
        ])
            ? props.copy.report.declareSemantics
            : null,
    ].filter(Boolean),
);
const actionList = computed(() =>
    recommendedActions.value.length > 0
        ? recommendedActions.value
        : [props.copy.report.noActions],
);
function formatDuration(totalSeconds: number) {
    const seconds = Math.max(0, Math.round(totalSeconds));
    const hours = Math.floor(seconds / 3600);
    const minutes = Math.floor((seconds % 3600) / 60);
    const remainder = seconds % 60;
    if (hours > 0) return `${hours}h ${minutes}m ${remainder}s`;
    if (minutes > 0) return `${minutes}m ${remainder}s`;
    return `${remainder}s`;
}
function download() {
    const payload = buildCleaningReport(
        props.project,
        props.episodes,
        props.summary,
        props.filters,
        signals.data.value ?? null,
        signals.error.value,
    );
    downloadCleaningReport(datasetName(props.project.dataset.path), payload);
}
function exportClean() {
    emit(
        'exportClean',
        props.summary.results
            .filter((item) => item.status === 'passed')
            .map((item) => item.episode_index)
            .sort((a, b) => a - b),
    );
}
</script>

<style scoped>
.cleaning-report-dashboard {
    display: grid;
    gap: 12px;
    min-width: 0;
    padding: 16px;
    padding-bottom: 28px;
}
.report-page-header {
    min-height: 58px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 20px;
}
.report-title-line {
    display: flex;
    align-items: center;
    gap: 12px;
}
.report-title-line h2 {
    margin: 0;
    color: #212529;
    font-size: 25px;
    letter-spacing: -0.025em;
}
.report-title-line strong {
    color: #868e96;
    font-size: 12px;
}
.pipeline-badge {
    padding: 4px 8px;
    border: 1px solid #a5d6a7;
    border-radius: 6px;
    background: #e8f5e9;
    color: #2e7d32;
    font-size: 10px;
    font-weight: 800;
}
.report-page-header p {
    margin: 5px 0 0;
    color: #868e96;
    font-size: 11px;
}
.report-page-actions {
    display: flex;
    gap: 9px;
}
.report-page-actions :deep(.ant-btn) {
    padding: 9px 13px;
    font-size: 12px;
}
.report-snapshot {
    display: grid;
    grid-template-columns: repeat(6, minmax(0, 1fr));
    border: 1px solid #dee2e6;
    border-radius: 9px;
    background: #ffffff;
}
.report-snapshot > div {
    min-width: 0;
    padding: 12px 16px;
    border-right: 1px solid #dee2e6;
}
.report-snapshot > div:last-child {
    border-right: 0;
}
.report-snapshot span {
    display: block;
    overflow: hidden;
    color: #868e96;
    font-size: 9px;
    font-weight: 850;
    letter-spacing: 0.1em;
    text-overflow: ellipsis;
    text-transform: uppercase;
    white-space: nowrap;
}
.report-snapshot strong {
    display: block;
    overflow: hidden;
    margin-top: 5px;
    color: #212529;
    font-size: 19px;
    letter-spacing: -0.02em;
    text-overflow: ellipsis;
    white-space: nowrap;
}
.report-snapshot .accent {
    color: #2e7d32;
}
.report-card {
    min-width: 0;
    padding: 14px 18px;
    border: 1px solid #dee2e6;
    border-radius: 9px;
    background: #f5f6f8;
}
.report-card h3 {
    margin: 0;
    color: #212529;
    font-size: 16px;
}
.report-section-heading {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 16px;
}
.report-section-heading p {
    margin: 3px 0 0;
    color: #868e96;
    font-size: 10px;
}
.report-legend {
    display: flex;
    align-items: center;
    gap: 18px;
    color: #868e96;
    font-size: 11px;
}
.report-legend span::before {
    display: inline-block;
    width: 9px;
    height: 9px;
    margin-right: 7px;
    border-radius: 2px;
    background: #868e96;
    content: '';
}
.report-legend .passed::before {
    background: #66bb6a;
}
.report-legend .review::before {
    background: #ffa726;
}
.report-legend .excluded::before {
    background: #d32f2f;
}
.report-legend b {
    margin-left: 3px;
    color: #212529;
}
.report-score-chart {
    display: grid;
    grid-template-columns: 28px minmax(0, 1fr);
    gap: 8px;
    height: 150px;
    margin-top: 9px;
}
.score-axis {
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    padding: 7px 0;
    color: #868e96;
    font-size: 9px;
    font-weight: 750;
    text-align: right;
}
.score-bars {
    display: grid;
    grid-auto-flow: column;
    grid-auto-columns: minmax(8px, 1fr);
    gap: 4px;
    align-items: end;
    min-height: 0;
    height: 150px;
    padding: 8px;
    overflow-x: auto;
    border: 1px solid #dee2e6;
    border-radius: 8px;
    background:
        repeating-linear-gradient(
            to bottom,
            #dee2e655 0 1px,
            transparent 1px 25%
        ),
        linear-gradient(180deg, #f8f9fa, #f0f2f5);
}
.score-bar {
    display: flex;
    align-items: end;
    height: 100%;
    min-width: 8px;
    padding: 0;
    border: 0;
    background: transparent;
    cursor: pointer;
}
.score-bar i {
    display: block;
    width: 100%;
    height: var(--bar-height);
    min-height: 5px;
    border-radius: 5px 5px 2px 2px;
    background: #ffa726;
}
.score-bar.passed i {
    background: #66bb6a;
}
.score-bar.review i {
    background: #ffa726;
}
.score-bar.excluded i {
    background: #d32f2f;
}
.score-bar.unscored i {
    background: #868e96;
}
.report-status-strip {
    display: grid;
    grid-template-columns: minmax(0, 1.7fr) minmax(220px, 0.8fr) minmax(
            260px,
            1fr
        );
    margin-top: 10px;
    overflow: hidden;
    border: 1px solid #ced4da;
    border-radius: 7px;
}
.report-status-group {
    min-width: 0;
    min-height: 42px;
    display: grid;
    grid-template-columns: auto minmax(0, 1fr);
    align-items: center;
    gap: 16px;
    padding: 7px 13px;
    border-right: 1px solid currentColor;
}
.report-status-group:last-child {
    border-right: 0;
}
.report-status-group.passed {
    color: #2e7d32;
    background: #e8f5e9;
}
.report-status-group.excluded {
    color: #d32f2f;
    background: #ffebee;
}
.report-status-group.review {
    color: #ffa726;
    background: #fff3e0;
}
.report-status-group > strong {
    font-size: 11px;
    letter-spacing: 0.03em;
    white-space: nowrap;
}
.report-status-group > span {
    min-width: 0;
    display: flex;
    align-items: center;
    gap: 7px;
    overflow: hidden;
}
.report-status-group button {
    flex: 0 0 auto;
    padding: 2px 0;
    border: 0;
    background: transparent;
    color: currentColor;
    font-size: 11px;
    font-weight: 750;
    cursor: pointer;
}
.report-status-group button:hover {
    color: #ffffff;
    text-decoration: underline;
}
.report-status-group small {
    font-weight: 800;
    white-space: nowrap;
}
.report-detail-grid {
    display: grid;
    grid-template-columns: minmax(0, 0.9fr) minmax(0, 1.1fr);
    gap: 12px;
}
.report-definition-list {
    display: grid;
    margin: 9px 0 0;
    border: 1px solid #dee2e6;
    border-radius: 7px;
}
.report-definition-list > div {
    min-width: 0;
    display: grid;
    grid-template-columns: minmax(145px, 0.75fr) minmax(0, 1.5fr);
    border-bottom: 1px solid #dee2e6;
}
.report-definition-list > div:last-child {
    border-bottom: 0;
}
.report-definition-list dt,
.report-definition-list dd {
    min-width: 0;
    margin: 0;
    padding: 6px 10px;
    font-size: 11px;
}
.report-definition-list dt {
    border-right: 1px solid #dee2e6;
    background: #f1f3f5;
    color: #868e96;
}
.report-definition-list dd {
    overflow: hidden;
    color: #495057;
    text-overflow: ellipsis;
    white-space: nowrap;
}
.report-overline {
    display: block;
    margin-top: 14px;
    color: #868e96;
    font-size: 9px;
    font-weight: 850;
    letter-spacing: 0.16em;
    text-transform: uppercase;
}
.report-task {
    margin: 6px 0 9px;
    color: #343a40;
    font-size: 15px;
    font-weight: 750;
}
.report-more-tasks {
    color: #868e96;
    font-size: 10px;
}
.report-findings {
    padding-bottom: 10px;
}
.report-findings-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    margin-top: 10px;
    border: 1px solid #dee2e6;
    border-radius: 7px;
}
.report-findings-grid > div {
    min-width: 0;
    padding: 11px 18px;
    border-right: 1px solid #dee2e6;
}
.report-findings-grid > div:last-child {
    border-right: 0;
}
.report-findings-grid h4,
.report-execution h4 {
    margin: 0 0 8px;
    color: #868e96;
    font-size: 9px;
    letter-spacing: 0.14em;
    text-transform: uppercase;
}
.report-metric-group p,
.report-recommendations p {
    min-width: 0;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    margin: 5px 0;
    color: #495057;
    font-size: 11px;
}
.report-metric-group strong {
    color: #2e7d32;
    font-size: 12px;
}
.report-recommendations p {
    justify-content: flex-start;
}
.report-recommendations p > span {
    color: #42a5f5;
    font-size: 18px;
    line-height: 0;
}
.report-recommendations p > span.warning {
    color: #ffa726;
}
.report-recommendations p > span.danger {
    color: #d32f2f;
}
.report-execution {
    margin-top: 10px;
    padding-top: 10px;
    border-top: 1px solid #dee2e6;
}
.report-execution .report-definition-list {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    border-radius: 7px;
}
.report-execution .report-definition-list > div {
    border-right: 1px solid #dee2e6;
}
.report-execution .report-definition-list > div:nth-child(2n) {
    border-right: 0;
}
.report-findings footer {
    padding-top: 9px;
    color: #868e96;
    font-size: 9px;
}
@media (max-width: 1100px) {
    .report-snapshot {
        grid-template-columns: repeat(3, minmax(0, 1fr));
    }
    .report-snapshot > div:nth-child(3) {
        border-right: 0;
    }
    .report-snapshot > div:nth-child(-n + 3) {
        border-bottom: 1px solid #dee2e6;
    }
    .report-detail-grid {
        grid-template-columns: 1fr;
    }
    .report-findings-grid {
        grid-template-columns: 1fr;
    }
    .report-findings-grid > div {
        border-right: 0;
        border-bottom: 1px solid #dee2e6;
    }
}
</style>
