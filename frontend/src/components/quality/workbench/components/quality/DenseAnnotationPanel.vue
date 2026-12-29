<template>
    <Card size="small" class="dense-annotation-panel" :title="q.dense.title">
        <Space direction="vertical" size="middle" style="width: 100%">
            <Card size="small" :title="q.dense.objectStatesTitle">
                <Spin v-if="timelineLoading" />
                <Alert
                    v-else-if="timelineError"
                    type="error"
                    show-icon
                    :message="q.dense.denseLoadFailed(timelineError)"
                >
                    <template #action>
                        <Button size="small" @click="loadAll">{{
                            q.dense.retry
                        }}</Button>
                    </template>
                </Alert>
                <template v-else-if="dense">
                    <Space wrap>
                        <Tag :color="statusColor(dense.status)">{{
                            token(dense.status)
                        }}</Tag>
                        <Tag
                            >{{ q.dense.statusLabels.object_states }}:
                            {{ token(dense.statuses?.object_states) }}</Tag
                        >
                        <Tag
                            >{{ q.dense.statusLabels.target_frames }}:
                            {{ token(dense.statuses?.target_frames) }}</Tag
                        >
                        <Tag
                            >{{ q.dense.statusLabels.multimodal_evidence }}:
                            {{
                                token(dense.statuses?.multimodal_evidence)
                            }}</Tag
                        >
                    </Space>
                    <Table
                        v-if="objectRows.length > 0"
                        size="small"
                        :pagination="false"
                        :columns="objectColumns"
                        :data-source="objectRows"
                        row-key="object_id"
                    />
                    <Empty v-else :description="q.dense.noDenseObject" />
                </template>
                <Empty v-else :description="q.dense.noTimeline" />
            </Card>

            <Card size="small" :title="q.dense.windowsTitle">
                <Spin v-if="windowsLoading" />
                <Alert
                    v-else-if="windowsError"
                    type="error"
                    show-icon
                    :message="q.dense.windowsLoadFailed(windowsError)"
                >
                    <template #action>
                        <Button size="small" @click="loadAll">{{
                            q.dense.retry
                        }}</Button>
                    </template>
                </Alert>
                <template v-else-if="windows">
                    <Alert
                        v-if="windows.status === 'unavailable'"
                        type="warning"
                        show-icon
                        :message="
                            q.dense.windowPlanUnavailable(
                                reasonText(
                                    windows.reason ?? q.dense.noReasonRecorded,
                                ),
                            )
                        "
                    />
                    <Descriptions
                        bordered
                        size="small"
                        :column="1"
                        :items="windowSummaryItems"
                    />
                    <Table
                        v-if="windowRows.length > 0"
                        size="small"
                        :pagination="false"
                        :columns="windowColumns"
                        :data-source="windowRows"
                        row-key="window_id"
                    >
                        <template #bodyCell="{ column, record }">
                            <template v-if="column.key === 'status'">
                                <Tag
                                    :color="statusColor(String(record.status))"
                                >
                                    {{ token(String(record.status)) }}
                                </Tag>
                                <span
                                    v-if="record.processingReason"
                                    class="dense-reason"
                                >
                                    {{ record.processingReason }}
                                </span>
                            </template>
                        </template>
                    </Table>
                    <Empty v-else :description="q.dense.noWindowPlan" />
                </template>
                <Empty v-else :description="q.dense.noWindowPlan" />
            </Card>

            <Card size="small" :title="q.dense.subgoalTitle">
                <Spin v-if="subgoalsLoading" />
                <Alert
                    v-else-if="subgoalsError"
                    type="error"
                    show-icon
                    :message="q.dense.subgoalLoadFailed(subgoalsError)"
                >
                    <template #action>
                        <Button size="small" @click="loadAll">{{
                            q.dense.retry
                        }}</Button>
                    </template>
                </Alert>
                <template v-else-if="subgoals">
                    <Alert
                        v-if="subgoals.status === 'unavailable'"
                        type="warning"
                        show-icon
                        :message="
                            q.dense.subgoalUnavailable(
                                reasonText(
                                    subgoals.reason ?? q.dense.noReasonRecorded,
                                ),
                            )
                        "
                    />
                    <Descriptions
                        bordered
                        size="small"
                        :column="1"
                        :items="subgoalSummaryItems"
                    />
                    <Table
                        v-if="subgoalRows.length > 0"
                        size="small"
                        :pagination="false"
                        :columns="subgoalColumns"
                        :data-source="subgoalRows"
                        row-key="name"
                    >
                        <template #bodyCell="{ column, record }">
                            <template v-if="column.key === 'completion_status'">
                                <Tag
                                    :color="
                                        statusColor(
                                            String(record.completion_status),
                                        )
                                    "
                                >
                                    {{
                                        token(String(record.completion_status))
                                    }}
                                </Tag>
                            </template>
                            <template v-if="column.key === 'evaluation_status'">
                                <Tag
                                    :color="
                                        statusColor(
                                            String(record.evaluation_status),
                                        )
                                    "
                                >
                                    {{
                                        token(String(record.evaluation_status))
                                    }}
                                </Tag>
                            </template>
                        </template>
                    </Table>
                    <Empty v-else :description="q.dense.noSubgoal" />
                </template>
                <Empty v-else :description="q.dense.noSubgoalReport" />
            </Card>
        </Space>
    </Card>
</template>

<script setup lang="ts">
import type { DescriptionsItemType } from 'antdv-next';
import {
    Alert,
    Button,
    Card,
    Descriptions,
    Empty,
    Space,
    Spin,
    Table,
    Tag,
} from 'antdv-next';
import { computed, onUnmounted, ref, watch } from 'vue';
import {
    getLabelWindows,
    getSubgoalReport,
    type LabelWindowsResponse,
    type SubgoalReportResponse,
} from '../../api/governance';
import { getLabelTimeline } from '../../api/labelTimeline';
import { translations, type Translation } from '../../i18n';
import {
    localizeQualityReason,
    localizeQualityToken,
} from '../../i18n/quality';

const props = defineProps<{
    projectId: string | null;
    episodeIndex: number | null;
    copy?: Translation;
}>();

const copy = computed(() => props.copy ?? translations.en);
const q = computed(() => copy.value.qualityPanels);
const locale = computed<'en' | 'zh'>(() =>
    copy.value.locale === 'zh' ? 'zh' : 'en',
);

function token(value: string | null | undefined): string {
    return localizeQualityToken(locale.value, value);
}

function reasonText(value: string | null | undefined): string {
    return localizeQualityReason(locale.value, value);
}

interface DenseObject {
    object_id: string;
    category?: string | null;
    transitions: Array<Record<string, unknown>>;
    first_target_frame?: Record<string, unknown>;
    final_result_frame?: Record<string, unknown>;
}

interface DenseFields {
    status: string;
    statuses?: Record<string, string>;
    objects?: DenseObject[];
}

const timelineLoading = ref(false);
const timelineError = ref<string | null>(null);
const dense = ref<DenseFields | null>(null);
const windowsLoading = ref(false);
const windowsError = ref<string | null>(null);
const windows = ref<LabelWindowsResponse | null>(null);
const subgoalsLoading = ref(false);
const subgoalsError = ref<string | null>(null);
const subgoals = ref<SubgoalReportResponse | null>(null);

let sequence = 0;
let controller: AbortController | null = null;

const statusColorMap: Record<string, string> = {
    recorded: 'green',
    confirmed: 'green',
    completed: 'green',
    pass: 'green',
    achieved: 'green',
    not_recorded: 'default',
    not_evaluated: 'default',
    pending: 'blue',
    indeterminate: 'orange',
    partial: 'orange',
    unavailable: 'red',
    blocked: 'red',
    failed: 'red',
    failed_status: 'red',
};

function statusColor(status: string): string {
    return statusColorMap[status] ?? 'default';
}

function asRecord(value: unknown): Record<string, unknown> | null {
    return value !== null && typeof value === 'object' && !Array.isArray(value)
        ? (value as Record<string, unknown>)
        : null;
}

function pretty(value: unknown, fallback?: string): string {
    if (value === null || value === undefined || value === '')
        return fallback ?? token('unavailable');
    if (typeof value === 'string') return value;
    try {
        return JSON.stringify(value);
    } catch {
        return String(value);
    }
}

function formatFrame(frame: unknown): string {
    const item = asRecord(frame);
    if (!item) return token('unavailable');
    const status = token(pretty(item.status));
    const value = item.frame;
    const reason =
        typeof item.reason === 'string' && item.reason
            ? reasonText(item.reason)
            : typeof item.limitation === 'string' && item.limitation
              ? reasonText(item.limitation)
              : null;
    const frameText =
        value === null || value === undefined
            ? q.value.dense.frameUnavailable
            : q.value.dense.frame(value);
    return `${status} · ${frameText}${reason ? ` · ${reason}` : ''}`;
}

function transitionText(transitions: Array<Record<string, unknown>>): string {
    if (transitions.length === 0) return token('not_recorded');
    return transitions
        .map((item) => {
            const status = token(pretty(item.status));
            const from =
                typeof item.from_state === 'string'
                    ? item.from_state
                    : token('unavailable');
            const to =
                typeof item.to_state === 'string'
                    ? item.to_state
                    : token('unavailable');
            const reason =
                typeof item.indeterminate_reason === 'string' &&
                item.indeterminate_reason
                    ? ` (${reasonText(item.indeterminate_reason)})`
                    : typeof item.limitation === 'string' &&
                        item.limitation &&
                        item.status === 'indeterminate'
                      ? ` (${reasonText(item.limitation)})`
                      : '';
            return `${status}: ${from} -> ${to}${reason}`;
        })
        .join('; ');
}

const objectColumns = computed(() => [
    {
        title: q.value.dense.columns.object,
        dataIndex: 'object_id',
        key: 'object_id',
    },
    {
        title: q.value.dense.columns.category,
        dataIndex: 'category',
        key: 'category',
    },
    {
        title: q.value.dense.columns.transitions,
        dataIndex: 'transitionsText',
        key: 'transitionsText',
    },
    {
        title: q.value.dense.columns.firstTargetFrame,
        dataIndex: 'firstFrameText',
        key: 'firstFrameText',
    },
    {
        title: q.value.dense.columns.finalResultFrame,
        dataIndex: 'finalFrameText',
        key: 'finalFrameText',
    },
]);

const objectRows = computed(() =>
    (dense.value?.objects ?? []).map((item) => ({
        object_id: item.object_id,
        category: pretty(item.category, token('unavailable')),
        transitionsText: transitionText(item.transitions ?? []),
        firstFrameText: formatFrame(item.first_target_frame),
        finalFrameText: formatFrame(item.final_result_frame),
    })),
);

const windowColumns = computed(() => [
    {
        title: q.value.dense.columns.window,
        dataIndex: 'window_id',
        key: 'window_id',
    },
    {
        title: q.value.dense.columns.frames,
        dataIndex: 'framesText',
        key: 'framesText',
    },
    { title: q.value.dense.columns.processing, key: 'status' },
    {
        title: q.value.dense.columns.attempt,
        dataIndex: 'attemptText',
        key: 'attemptText',
    },
    {
        title: q.value.dense.columns.cost,
        dataIndex: 'costText',
        key: 'costText',
    },
    {
        title: q.value.dense.columns.costStatus,
        dataIndex: 'costStatus',
        key: 'costStatus',
    },
]);

const windowRows = computed(() =>
    (windows.value?.windows ?? []).map((item) => {
        const processing = asRecord(item.processing) ?? {};
        return {
            window_id: pretty(item.window_id),
            framesText: `${pretty(item.start_frame)}-${pretty(item.end_frame)} (${pretty(item.frame_count, token('unavailable'))})`,
            status: pretty(processing.status),
            processingReason: reasonText(
                pretty(processing.reason ?? processing.failure_reason, ''),
            ),
            attemptText:
                processing.attempt === null || processing.attempt === undefined
                    ? token('unavailable')
                    : String(processing.attempt),
            costText:
                processing.cost === null || processing.cost === undefined
                    ? token('unavailable')
                    : String(processing.cost),
            costStatus: token(pretty(processing.cost_status)),
        };
    }),
);

const windowSummaryItems = computed<DescriptionsItemType[]>(() => {
    const value = windows.value;
    if (!value) return [];
    const summary = q.value.dense.windowSummary;
    const stitching = asRecord(value.stitching) ?? {};
    const cost = asRecord(value.cost_records) ?? {};
    return [
        {
            key: 'status',
            label: summary.planStatus,
            content: token(pretty(value.status)),
        },
        ...(value.reason
            ? [
                  {
                      key: 'reason',
                      label: summary.reason,
                      content: reasonText(String(value.reason)),
                  },
              ]
            : []),
        {
            key: 'planned',
            label: summary.plannedWindows,
            content: pretty(value.planned_windows),
        },
        {
            key: 'frame_count',
            label: summary.episodeFrames,
            content: pretty(value.frame_count),
        },
        { key: 'fps', label: summary.fps, content: pretty(value.fps) },
        {
            key: 'settings',
            label: summary.windowOverlap,
            content: `${pretty(value.window_seconds)} / ${pretty(value.overlap_seconds)}`,
        },
        {
            key: 'stitching',
            label: summary.stitching,
            content: `${token(pretty(stitching.status))} · ${summary.contiguous}: ${token(pretty(stitching.contiguous))} · ${summary.gaps}: ${token(pretty(stitching.gaps))} · ${summary.overlaps}: ${token(pretty(stitching.overlaps))}`,
        },
        {
            key: 'cost',
            label: summary.recordedWindowCost,
            content: `${token(pretty(cost.status))} · ${summary.total}: ${pretty(cost.total)}`,
        },
    ];
});

const subgoalColumns = computed(() => [
    { title: q.value.dense.columns.subgoal, dataIndex: 'name', key: 'name' },
    { title: q.value.dense.columns.completion, key: 'completion_status' },
    { title: q.value.dense.columns.evaluation, key: 'evaluation_status' },
    {
        title: q.value.dense.columns.executionQuality,
        dataIndex: 'qualityText',
        key: 'qualityText',
    },
    {
        title: q.value.dense.columns.completionScore,
        dataIndex: 'completionText',
        key: 'completionText',
    },
    {
        title: q.value.dense.columns.limitation,
        dataIndex: 'limitation',
        key: 'limitation',
    },
]);

const subgoalRows = computed(() =>
    (subgoals.value?.subgoals ?? []).map((item) => {
        const record = asRecord(item) ?? {};
        const notEvaluated = token('not_evaluated');
        return {
            name: pretty(record.name),
            completion_status: pretty(record.completion_status),
            evaluation_status: pretty(
                record.execution_quality_status ?? 'not_evaluated',
            ),
            qualityText:
                record.execution_quality === null ||
                record.execution_quality === undefined
                    ? notEvaluated
                    : String(record.execution_quality),
            completionText:
                record.completion === null || record.completion === undefined
                    ? notEvaluated
                    : String(record.completion),
            limitation: reasonText(
                pretty(
                    record.evaluation_limitation ?? record.limitation,
                    token('unavailable'),
                ),
            ),
        };
    }),
);

const subgoalSummaryItems = computed<DescriptionsItemType[]>(() => {
    const value = subgoals.value;
    if (!value) return [];
    const summary = q.value.dense.subgoalSummary;
    return [
        {
            key: 'status',
            label: summary.reportStatus,
            content: token(pretty(value.status)),
        },
        ...(value.reason
            ? [
                  {
                      key: 'reason',
                      label: summary.reason,
                      content: reasonText(String(value.reason)),
                  },
              ]
            : []),
        {
            key: 'total',
            label: summary.totalSubgoals,
            content: pretty(value.total_subgoals),
        },
        {
            key: 'evaluated',
            label: summary.evaluatedSubgoals,
            content: pretty(value.evaluated_subgoals),
        },
        {
            key: 'unevaluated',
            label: summary.unevaluatedSubgoals,
            content:
                value.unevaluated_subgoals &&
                value.unevaluated_subgoals.length > 0
                    ? value.unevaluated_subgoals.join(', ')
                    : q.value.dense.none,
        },
        {
            key: 'counts',
            label: summary.completionStatusCounts,
            content: pretty(value.completion_status_counts),
        },
        {
            key: 'quality',
            label: summary.aggregateExecutionQuality,
            content: `${token(pretty(value.aggregate_execution_quality))}${value.aggregate_execution_quality_limitation ? ` · ${reasonText(value.aggregate_execution_quality_limitation)}` : ''}`,
        },
        {
            key: 'completion',
            label: summary.aggregateCompletion,
            content: `${token(pretty(value.aggregate_completion))}${value.aggregate_completion_limitation ? ` · ${reasonText(value.aggregate_completion_limitation)}` : ''}`,
        },
        {
            key: 'results',
            label: summary.resultsArtifact,
            content: `${token(pretty(value.results_status))}${value.results_reason ? ` · ${reasonText(value.results_reason)}` : ''}`,
        },
    ];
});

function resetState(): void {
    timelineLoading.value = false;
    timelineError.value = null;
    dense.value = null;
    windowsLoading.value = false;
    windowsError.value = null;
    windows.value = null;
    subgoalsLoading.value = false;
    subgoalsError.value = null;
    subgoals.value = null;
}

function failureMessage(error: unknown): string {
    return error instanceof Error && error.message
        ? error.message
        : String(error);
}

function isAborted(error: unknown): boolean {
    return (
        (error instanceof DOMException && error.name === 'AbortError') ||
        (error instanceof Error && error.name === 'AbortError')
    );
}

async function loadAll(): Promise<void> {
    const projectId = props.projectId;
    const episodeIndex = props.episodeIndex;
    const current = ++sequence;
    controller?.abort();
    if (!projectId || episodeIndex === null) {
        controller = null;
        timelineLoading.value = false;
        windowsLoading.value = false;
        subgoalsLoading.value = false;
        timelineError.value = null;
        windowsError.value = null;
        subgoalsError.value = null;
        dense.value = null;
        windows.value = null;
        subgoals.value = null;
        return;
    }
    controller = new AbortController();
    const signal = controller.signal;
    timelineLoading.value = true;
    timelineError.value = null;
    windowsLoading.value = true;
    windowsError.value = null;
    subgoalsLoading.value = true;
    subgoalsError.value = null;

    const timelineTask = getLabelTimeline(projectId, episodeIndex, { signal })
        .then((timeline) => {
            if (current !== sequence) return;
            const view = asRecord(timeline);
            dense.value = view
                ? (asRecord(view.dense_fields) as DenseFields | null)
                : null;
        })
        .catch((error) => {
            if (current !== sequence || isAborted(error)) return;
            timelineError.value = failureMessage(error);
        })
        .finally(() => {
            if (current === sequence) timelineLoading.value = false;
        });

    const windowsTask = getLabelWindows(projectId, episodeIndex, { signal })
        .then((response) => {
            if (current !== sequence) return;
            windows.value = response;
        })
        .catch((error) => {
            if (current !== sequence || isAborted(error)) return;
            windowsError.value = failureMessage(error);
        })
        .finally(() => {
            if (current === sequence) windowsLoading.value = false;
        });

    const subgoalTask = getSubgoalReport(projectId, episodeIndex, { signal })
        .then((response) => {
            if (current !== sequence) return;
            subgoals.value = response;
        })
        .catch((error) => {
            if (current !== sequence || isAborted(error)) return;
            subgoalsError.value = failureMessage(error);
        })
        .finally(() => {
            if (current === sequence) subgoalsLoading.value = false;
        });

    await Promise.allSettled([timelineTask, windowsTask, subgoalTask]);
}

watch(
    [() => props.projectId, () => props.episodeIndex],
    () => {
        resetState();
        void loadAll();
    },
    { immediate: true },
);

onUnmounted(() => {
    sequence += 1;
    controller?.abort();
});
</script>

<style scoped>
.dense-reason {
    margin-left: 8px;
    color: #64748b;
    font-size: 12px;
}
</style>
