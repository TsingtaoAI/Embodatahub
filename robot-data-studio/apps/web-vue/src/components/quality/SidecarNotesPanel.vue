<template>
    <section class="sidecar-notes">
        <header class="sidecar-header">
            <div>
                <h3>{{ copy.sidecarNotes.title }}</h3>
                <p>{{ copy.sidecarNotes.description }}</p>
            </div>
        </header>

        <Alert v-if="datasetError" type="error" :title="datasetError" />
        <Alert v-if="episodeError" type="error" :title="episodeError" />
        <Spin v-if="loading" :description="copy.sidecarNotes.loading" />
        <Empty v-else-if="showEmpty" :description="copy.sidecarNotes.empty" />
        <template v-else>
            <section
                v-for="scope in scopeSections"
                :key="scope.key"
                class="sidecar-scope"
            >
                <header class="scope-header">
                    <h4>{{ scope.title }}</h4>
                    <Tag>{{
                        copy.sidecarNotes.noteCount(scope.rows.length)
                    }}</Tag>
                    <Tag v-if="scope.issues.length > 0" color="warning">
                        {{ copy.sidecarNotes.issueCount(scope.issues.length) }}
                    </Tag>
                </header>
                <p v-if="scope.rows.length === 0" class="scope-empty">
                    {{ copy.sidecarNotes.noScopeNotes }}
                </p>
                <div v-else class="table-wrap">
                    <Table
                        :columns="columns"
                        :data-source="scope.rows"
                        :pagination="false"
                        row-key="key"
                        size="small"
                    >
                        <template #bodyCell="{ column, record }">
                            <template v-if="column.key === 'source'">
                                <code>{{ record.sourcePath }}</code>
                            </template>
                            <template v-else-if="column.key === 'format'">
                                <Tag>{{ record.format }}</Tag>
                            </template>
                            <template v-else-if="column.key === 'text'">
                                <span class="note-text">{{ record.text }}</span>
                            </template>
                            <template v-else-if="column.key === 'references'">
                                {{ record.references }}
                            </template>
                            <template v-else-if="column.key === 'sourceHash'">
                                <code class="source-hash">{{
                                    record.sourceHash
                                }}</code>
                            </template>
                        </template>
                    </Table>
                </div>
                <Alert
                    v-for="(issue, index) in scope.issues"
                    :key="`${scope.key}-issue-${index}`"
                    type="warning"
                    :title="issueTitle(scope.title, issue)"
                    :description="issueDescription(issue)"
                />
            </section>
        </template>
    </section>
</template>

<script setup lang="ts">
import { Alert, Empty, Spin, Table, Tag } from 'antdv-next';
import { computed } from 'vue';
import type { SidecarIssue, SidecarNote } from '../../api';
import { useSidecarNotes } from '../../composables/useSidecarNotes';
import type { Translation } from '../../i18n';

interface NoteRow {
    key: string;
    sourcePath: string;
    format: string;
    text: string;
    references: string;
    sourceHash: string;
}

interface ScopeSection {
    key: 'dataset' | 'episode';
    title: string;
    rows: NoteRow[];
    issues: SidecarIssue[];
}

const props = defineProps<{
    copy: Translation;
    projectId: string | null;
    episodeIndex: number | null;
}>();

const projectId = computed(() => props.projectId);
const episodeIndex = computed(() => props.episodeIndex);
const {
    datasetNotes,
    datasetIssues,
    episodeNotes,
    episodeIssues,
    notes,
    issues,
    datasetError,
    episodeError,
    loading,
} = useSidecarNotes(projectId, episodeIndex);

function hasValue(value: unknown): boolean {
    if (value === null || value === undefined) return false;
    if (typeof value === 'string') return value.trim().length > 0;
    return true;
}

function formatValue(value: unknown): string {
    if (typeof value === 'string') return value;
    if (typeof value === 'number' || typeof value === 'boolean')
        return String(value);
    try {
        return JSON.stringify(value) ?? props.copy.sidecarNotes.unavailable;
    } catch {
        return props.copy.sidecarNotes.unavailable;
    }
}

function displayString(value: unknown): string {
    return typeof value === 'string' && value.trim()
        ? value
        : props.copy.sidecarNotes.unavailable;
}

function formatText(value: unknown): string {
    return typeof value === 'string' && value.trim()
        ? value
        : props.copy.sidecarNotes.noText;
}

function formatReferences(record: SidecarNote): string {
    const parts: string[] = [];
    if (hasValue(record.frame)) {
        parts.push(
            `${props.copy.sidecarNotes.frame}: ${formatValue(record.frame)}`,
        );
    }
    const hasStart = hasValue(record.start_seconds);
    const hasEnd = hasValue(record.end_seconds);
    if (hasStart && hasEnd) {
        parts.push(
            `${props.copy.sidecarNotes.time}: ${formatValue(record.start_seconds)}–${formatValue(record.end_seconds)}s`,
        );
    } else if (hasStart) {
        parts.push(
            `${props.copy.sidecarNotes.time}: ${formatValue(record.start_seconds)}s`,
        );
    } else if (hasEnd) {
        parts.push(
            `${props.copy.sidecarNotes.time}: ${formatValue(record.end_seconds)}s`,
        );
    }
    if (hasValue(record.camera)) {
        parts.push(
            `${props.copy.sidecarNotes.camera}: ${formatValue(record.camera)}`,
        );
    }
    return parts.length > 0
        ? parts.join(' · ')
        : props.copy.sidecarNotes.unavailable;
}

function toRows(items: SidecarNote[], scope: 'dataset' | 'episode'): NoteRow[] {
    return items.map((record, index) => ({
        key: `${scope}-${index}-${displayString(record.source_path)}-${displayString(record.source_sha256)}`,
        sourcePath: displayString(record.source_path),
        format: displayString(record.format),
        text: formatText(record.text),
        references: formatReferences(record),
        sourceHash: displayString(record.source_sha256),
    }));
}

const scopeSections = computed<ScopeSection[]>(() =>
    [
        {
            key: 'dataset' as const,
            title: props.copy.sidecarNotes.datasetScope,
            rows: toRows(datasetNotes.value, 'dataset'),
            issues: datasetIssues.value,
        },
        {
            key: 'episode' as const,
            title: props.copy.sidecarNotes.episodeScope,
            rows: toRows(episodeNotes.value, 'episode'),
            issues: episodeIssues.value,
        },
    ].filter((section) => section.rows.length > 0 || section.issues.length > 0),
);

const columns = computed(() => [
    { title: props.copy.sidecarNotes.source, key: 'source' },
    { title: props.copy.sidecarNotes.format, key: 'format' },
    { title: props.copy.sidecarNotes.text, key: 'text' },
    { title: props.copy.sidecarNotes.references, key: 'references' },
    { title: props.copy.sidecarNotes.sourceHash, key: 'sourceHash' },
]);

const hasErrors = computed(() =>
    Boolean(datasetError.value || episodeError.value),
);
const showEmpty = computed(
    () =>
        !loading.value &&
        !hasErrors.value &&
        notes.value.length === 0 &&
        issues.value.length === 0,
);

function issueTitle(scopeTitle: string, issue: SidecarIssue): string {
    const line =
        typeof issue.line === 'number' && Number.isFinite(issue.line)
            ? ` · ${props.copy.sidecarNotes.issueLine(issue.line)}`
            : '';
    return `${scopeTitle} · ${displayString(issue.source_path)}${line}`;
}

function issueDescription(issue: SidecarIssue): string {
    return displayString(issue.reason);
}
</script>

<style scoped>
.sidecar-notes {
    display: grid;
    gap: 14px;
    margin-top: 18px;
    padding-top: 14px;
    border-top: 1px solid #e5e7eb;
}
.sidecar-header h3,
.sidecar-header p,
.scope-header h4 {
    margin: 0;
}
.sidecar-header p {
    color: #64748b;
    font-size: 12px;
}
.sidecar-scope {
    display: grid;
    gap: 8px;
}
.scope-header {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
}
.scope-empty {
    margin: 0;
    color: #64748b;
    font-size: 12px;
}
.table-wrap {
    overflow-x: auto;
}
.source-hash {
    display: inline-block;
    max-width: 220px;
    overflow-wrap: anywhere;
    font-size: 11px;
}
.note-text {
    white-space: pre-wrap;
}
</style>
