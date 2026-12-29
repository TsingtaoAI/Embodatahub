<template>
    <section class="normalized-events">
        <Space direction="vertical" size="small" class="events-stack">
            <header class="events-header">
                <strong>{{ copy.normalizedEvents.title }}</strong>
                <p>{{ copy.normalizedEvents.description }}</p>
            </header>
            <Alert v-if="error" type="error" :title="error" />
            <Table
                :key="`${tableKey}:matched`"
                :columns="columns"
                :data-source="matchedRows"
                :loading="loading"
                :pagination="false"
                :on-row="rowProps"
                :row-class-name="rowClassName"
                row-key="key"
                size="small"
                :locale="{ emptyText: copy.normalizedEvents.empty }"
            >
                <template #bodyCell="{ column, record }">
                    <template v-if="column.key === 'event'">
                        <Space direction="vertical" size="small">
                            <Space size="small" wrap>
                                <strong>{{ record.summary }}</strong>
                                <Tag v-if="record.legacy">{{
                                    copy.normalizedEvents.legacy
                                }}</Tag>
                            </Space>
                            <Space
                                v-if="record.missingFields.length > 0"
                                size="small"
                                wrap
                            >
                                <span
                                    >{{
                                        copy.normalizedEvents.missingFields
                                    }}:</span
                                >
                                <Tag
                                    v-for="field in record.missingFields"
                                    :key="field"
                                    >{{ field }}</Tag
                                >
                            </Space>
                            <pre
                                v-if="record.legacy && record.originalText"
                                class="legacy-original"
                                >{{ record.originalText }}</pre
                            >
                        </Space>
                    </template>
                    <template v-else-if="column.key === 'code'">{{
                        record.code
                    }}</template>
                    <template v-else-if="column.key === 'category'">{{
                        record.category
                    }}</template>
                    <template v-else-if="column.key === 'severity'">{{
                        record.severity
                    }}</template>
                    <template v-else-if="column.key === 'stage'">{{
                        record.stage
                    }}</template>
                    <template v-else-if="column.key === 'interval'">{{
                        record.interval
                    }}</template>
                    <template v-else-if="column.key === 'evidence'">{{
                        record.evidence
                    }}</template>
                </template>
            </Table>
            <details v-if="unmatchedRows.length > 0" class="unmatched-events">
                <summary>{{ copy.normalizedEvents.unmatchedTitle }}</summary>
                <Table
                    :key="`${tableKey}:unmatched`"
                    :columns="columns"
                    :data-source="unmatchedRows"
                    :pagination="false"
                    :on-row="rowProps"
                    :row-class-name="rowClassName"
                    row-key="key"
                    size="small"
                >
                    <template #bodyCell="{ column, record }">
                        <template v-if="column.key === 'event'">
                            <Space direction="vertical" size="small">
                                <Space size="small" wrap>
                                    <strong>{{ record.summary }}</strong>
                                    <Tag v-if="record.legacy">{{
                                        copy.normalizedEvents.legacy
                                    }}</Tag>
                                </Space>
                                <Space
                                    v-if="record.missingFields.length > 0"
                                    size="small"
                                    wrap
                                >
                                    <span
                                        >{{
                                            copy.normalizedEvents.missingFields
                                        }}:</span
                                    >
                                    <Tag
                                        v-for="field in record.missingFields"
                                        :key="field"
                                        >{{ field }}</Tag
                                    >
                                </Space>
                                <pre
                                    v-if="record.legacy && record.originalText"
                                    class="legacy-original"
                                    >{{ record.originalText }}</pre
                                >
                            </Space>
                        </template>
                        <template v-else-if="column.key === 'code'">{{
                            record.code
                        }}</template>
                        <template v-else-if="column.key === 'category'">{{
                            record.category
                        }}</template>
                        <template v-else-if="column.key === 'severity'">{{
                            record.severity
                        }}</template>
                        <template v-else-if="column.key === 'stage'">{{
                            record.stage
                        }}</template>
                        <template v-else-if="column.key === 'interval'">{{
                            record.interval
                        }}</template>
                        <template v-else-if="column.key === 'evidence'">{{
                            record.evidence
                        }}</template>
                    </template>
                </Table>
            </details>
        </Space>
    </section>
</template>

<script setup lang="ts">
import type { TableProps } from 'antdv-next';
import { Alert, Space, Table, Tag } from 'antdv-next';
import { computed } from 'vue';
import type { NormalizedEventEntry } from '../../api';
import { classifyNormalizedEventEpisode, isLegacyView } from '../../api';
import type { Translation } from '../../i18n';
import type { EvidenceInterval, EvidenceSelection } from './evidenceSelection';
import { selectionFromNormalizedEvent } from './evidenceSelection';

interface EventRow {
    key: string;
    selectionKey: string;
    legacy: boolean;
    summary: string;
    code: string;
    category: string;
    severity: string;
    stage: string;
    interval: string;
    evidence: string;
    missingFields: string[];
    originalText: string;
    selection: EvidenceSelection;
}

const props = defineProps<{
    copy: Translation;
    entries: NormalizedEventEntry[];
    loading?: boolean;
    error?: string | null;
    projectId: string;
    episodeIndex: number;
    selectedKey?: string | null;
}>();

const emit = defineEmits<{ select: [selection: EvidenceSelection] }>();

function formatInterval(interval: EvidenceInterval): string {
    const parts: string[] = [];
    if (interval.startSeconds !== null && interval.endSeconds !== null) {
        parts.push(`${interval.startSeconds}–${interval.endSeconds}s`);
    }
    if (interval.startFrame !== null && interval.endFrame !== null) {
        parts.push(`${interval.startFrame}–${interval.endFrame} f`);
    }
    return parts.length > 0
        ? parts.join(' · ')
        : props.copy.evidence.unavailable;
}

function displayValue(value: string | null | undefined): string {
    return value?.trim() ? value : props.copy.evidence.unavailable;
}

function buildRow(entry: NormalizedEventEntry, index: number): EventRow {
    const selection = selectionFromNormalizedEvent(entry);
    const event = entry.event;
    if (isLegacyView(event)) {
        return {
            key: `${selection.key}:${index}`,
            selectionKey: selection.key,
            legacy: true,
            summary: displayValue(selection.summary),
            code: displayValue(selection.code),
            category: displayValue(selection.category),
            severity: displayValue(selection.severity),
            stage: displayValue(selection.stageId),
            interval: formatInterval(selection.interval),
            evidence: props.copy.evidence.unavailable,
            missingFields: selection.missingFields,
            originalText: JSON.stringify(event.original ?? {}),
            selection,
        };
    }
    return {
        key: `${selection.key}:${index}`,
        selectionKey: selection.key,
        legacy: false,
        summary: event.summary,
        code: event.code,
        category: event.category,
        severity: event.severity,
        stage: event.detail_target.stage_id,
        interval: formatInterval(selection.interval),
        evidence: props.copy.normalizedEvents.evidenceCount(
            event.evidence.length,
        ),
        missingFields: [],
        originalText: '',
        selection,
    };
}

const entryListIds = new WeakMap<object, number>();
let nextEntryListId = 1;

function entryListIdentity(entries: NormalizedEventEntry[]): string {
    const existing = entryListIds.get(entries);
    if (existing) return String(existing);
    const assigned = nextEntryListId;
    nextEntryListId += 1;
    entryListIds.set(entries, assigned);
    return String(assigned);
}

const tableKey = computed(() =>
    [
        props.projectId,
        String(props.episodeIndex),
        entryListIdentity(props.entries ?? []),
        props.selectedKey ?? '',
        props.loading ? 'loading' : 'idle',
    ].join(':'),
);

const matchedRows = computed<EventRow[]>(() =>
    props.entries
        .filter(
            (entry) =>
                classifyNormalizedEventEpisode(
                    entry,
                    props.projectId,
                    props.episodeIndex,
                ) === 'episode',
        )
        .map(buildRow),
);

const unmatchedRows = computed<EventRow[]>(() =>
    props.entries
        .filter((entry) => {
            const match = classifyNormalizedEventEpisode(
                entry,
                props.projectId,
                props.episodeIndex,
            );
            return match === 'dataset' || match === 'unmatched';
        })
        .map(buildRow),
);

const columns = computed<NonNullable<TableProps<EventRow>['columns']>>(() => {
    const labels = props.copy.normalizedEvents.columns;
    return [
        { title: labels.event, key: 'event' },
        { title: labels.code, key: 'code' },
        { title: labels.category, key: 'category' },
        { title: labels.severity, key: 'severity' },
        { title: labels.stage, key: 'stage' },
        { title: labels.interval, key: 'interval' },
        { title: labels.evidence, key: 'evidence' },
    ];
});

function rowProps(record: EventRow) {
    return {
        onClick: () => {
            emit('select', record.selection);
        },
        style: { cursor: 'pointer' },
    };
}

function rowClassName(record: EventRow): string {
    return record.selectionKey === props.selectedKey
        ? 'selected-event-row'
        : '';
}
</script>

<style scoped>
.normalized-events {
    margin-top: 14px;
}
.events-stack {
    width: 100%;
}
.events-header p {
    margin: 0;
    color: #64748b;
    font-size: 12px;
}
.legacy-original {
    margin: 0;
    max-width: 320px;
    overflow-wrap: anywhere;
    font-size: 11px;
    color: #475569;
}
:deep(.selected-event-row td) {
    background: #e6f4ff;
}
.unmatched-events {
    margin-top: 8px;
}
.unmatched-events summary {
    cursor: pointer;
    color: #64748b;
    font-size: 12px;
}
</style>
