<template>
    <Card size="small" :title="q.checkRuns.title" class="check-runs-panel">
        <Space direction="vertical" size="small" style="width: 100%">
            <Spin v-if="query.isPending.value" />
            <Alert
                v-if="query.error.value"
                type="error"
                :title="query.error.value.message"
            />
            <template v-if="query.data.value">
                <Alert
                    v-for="(issue, index) in contradictions"
                    :key="`${issue.stage_id}-${index}`"
                    type="warning"
                    show-icon
                    :message="
                        q.checkRuns.contradictionMessage(
                            issue.stage_id,
                            issue.stored_status,
                            issue.expected_status,
                        )
                    "
                    :description="
                        q.checkRuns.contradictionDescription(
                            JSON.stringify(issue.status_counts),
                            (issue.reasons ?? []).join(', '),
                        )
                    "
                />
                <template v-for="run in runs" :key="run.run_id">
                    <Card
                        size="small"
                        :title="q.checkRuns.runTitle(run.run_id)"
                    >
                        <Alert
                            v-if="run.status !== 'available'"
                            type="warning"
                            show-icon
                            :message="token(run.status)"
                            :description="
                                reasonText(run.reason) ||
                                q.checkRuns.noReasonRecorded
                            "
                        />
                        <template v-else>
                            <Table
                                v-if="run.checks.length > 0"
                                size="small"
                                :pagination="false"
                                :columns="checkColumns"
                                :data-source="checkRows(run.checks)"
                                row-key="key"
                            />
                            <Empty v-else :description="q.checkRuns.noChecks" />
                            <Table
                                v-if="run.events.length > 0"
                                size="small"
                                :pagination="false"
                                :columns="eventColumns"
                                :data-source="eventRows(run.events)"
                                row-key="key"
                            >
                                <template #bodyCell="{ column, record }">
                                    <template v-if="column.key === 'evidence'">
                                        <Button
                                            type="link"
                                            size="small"
                                            @click="
                                                emit('select', record.selection)
                                            "
                                        >
                                            {{ record.summary }}
                                        </Button>
                                    </template>
                                </template>
                            </Table>
                            <Empty v-else :description="q.checkRuns.noEvents" />
                        </template>
                    </Card>
                </template>
                <Empty
                    v-if="runs.length === 0"
                    :description="q.checkRuns.noRuns"
                />
            </template>
        </Space>
    </Card>
</template>

<script setup lang="ts">
import { useQuery } from '@tanstack/vue-query';
import { Alert, Button, Card, Empty, Space, Spin, Table } from 'antdv-next';
import { computed } from 'vue';
import type { NormalizedEventEntry } from '../../api';
import { getEpisodeCheckRuns, type FilterSummary } from '../../api';
import { translations, type Translation } from '../../i18n';
import {
    localizeQualityReason,
    localizeQualityToken,
} from '../../i18n/quality';
import type { EvidenceSelection } from './evidenceSelection';
import { selectionFromNormalizedEvent } from './evidenceSelection';

const props = defineProps<{
    projectId: string;
    episodeIndex: number;
    filterSummary?: FilterSummary | null;
    copy?: Translation;
}>();
const emit = defineEmits<{ select: [selection: EvidenceSelection] }>();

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

const query = useQuery({
    queryKey: computed(() => [
        'check-runs',
        props.projectId,
        props.episodeIndex,
    ]),
    queryFn: ({ signal }) =>
        getEpisodeCheckRuns(props.projectId, props.episodeIndex, signal),
});
const runs = computed(() => query.data.value?.runs ?? []);

const contradictions = computed(
    () =>
        (props.filterSummary?.consistency?.inconsistencies ?? []) as Array<{
            stage_id: string;
            stored_status: string;
            expected_status: string;
            status_counts: Record<string, number>;
            reasons?: string[];
        }>,
);

const checkColumns = computed(() => [
    {
        title: q.value.checkRuns.columns.check,
        dataIndex: 'check_id',
        key: 'check_id',
    },
    {
        title: q.value.checkRuns.columns.status,
        dataIndex: 'status',
        key: 'status',
    },
    {
        title: q.value.checkRuns.columns.confidence,
        dataIndex: 'confidence',
        key: 'confidence',
    },
    {
        title: q.value.checkRuns.columns.reason,
        dataIndex: 'reason',
        key: 'reason',
    },
    {
        title: q.value.checkRuns.columns.limitations,
        dataIndex: 'limitations',
        key: 'limitations',
    },
]);
const eventColumns = computed(() => [
    {
        title: q.value.checkRuns.columns.event,
        dataIndex: 'summary',
        key: 'evidence',
    },
    { title: q.value.checkRuns.columns.code, dataIndex: 'code', key: 'code' },
    {
        title: q.value.checkRuns.columns.severity,
        dataIndex: 'severity',
        key: 'severity',
    },
    {
        title: q.value.checkRuns.columns.confidence,
        dataIndex: 'confidence',
        key: 'confidence',
    },
    {
        title: q.value.checkRuns.columns.limitations,
        dataIndex: 'limitation',
        key: 'limitation',
    },
    {
        title: q.value.checkRuns.columns.location,
        dataIndex: 'location',
        key: 'location',
    },
]);

function checkRows(checks: Array<Record<string, unknown>>) {
    return checks.map((check, index) => ({
        ...check,
        key: `${String(check.check_id ?? 'check')}-${index}`,
        status: token(check.status == null ? undefined : String(check.status)),
        confidence: check.confidence ?? q.value.checkRuns.notRecorded,
        reason:
            reasonText(typeof check.reason === 'string' ? check.reason : '') ||
            q.value.checkRuns.notRecorded,
        limitations: Array.isArray(check.limitations)
            ? check.limitations
                  .map((item) => reasonText(String(item)))
                  .join(', ')
            : q.value.checkRuns.noneRecorded,
    }));
}

function eventRows(events: Array<Record<string, unknown>>) {
    return events.map((event, index) => {
        const entry = {
            event,
            original: event,
            notes: [],
        } as unknown as NormalizedEventEntry;
        const selection = selectionFromNormalizedEvent(entry);
        selection.original = event;
        selection.detail =
            typeof event.detail === 'string' ? event.detail : null;
        const frameEvidence = Array.isArray(event.evidence)
            ? (event.evidence.find(
                  (item) => item && typeof item === 'object' && 'frame' in item,
              ) as Record<string, unknown> | undefined)
            : undefined;
        const intervalEvidence = Array.isArray(event.evidence)
            ? (event.evidence.find(
                  (item) =>
                      item &&
                      typeof item === 'object' &&
                      'start_seconds' in item,
              ) as Record<string, unknown> | undefined)
            : undefined;
        const frame =
            typeof event.frame === 'number'
                ? event.frame
                : frameEvidence?.frame;
        const location =
            typeof frame === 'number'
                ? q.value.checkRuns.frameLocation(frame)
                : typeof event.start_seconds === 'number' &&
                    typeof event.end_seconds === 'number'
                  ? `${event.start_seconds}–${event.end_seconds}s`
                  : typeof intervalEvidence?.start_seconds === 'number' &&
                      typeof intervalEvidence.end_seconds === 'number'
                    ? `${intervalEvidence.start_seconds}–${intervalEvidence.end_seconds}s`
                    : q.value.checkRuns.detailsOnly;
        return {
            key: String(
                event.event_id ??
                    `${event.code === undefined ? 'event' : String(event.code)}-${index}`,
            ),
            summary: reasonText(
                String(
                    event.summary ??
                        event.message ??
                        event.code ??
                        q.value.checkRuns.eventFallback,
                ),
            ),
            code: String(event.code ?? q.value.checkRuns.unavailable),
            severity: token(
                event.severity == null ? undefined : String(event.severity),
            ),
            confidence:
                event.confidence == null
                    ? q.value.checkRuns.notRecorded
                    : String(event.confidence),
            limitation:
                reasonText(String(event.limitation ?? '')) ||
                q.value.checkRuns.noneRecorded,
            location,
            selection,
        };
    });
}
</script>
