<template>
    <Card
        v-if="selection"
        :key="panelKey"
        class="evidence-panel"
        size="small"
        :title="copy.evidence.title"
    >
        <Space direction="vertical" size="middle" class="evidence-stack">
            <p class="evidence-description">{{ copy.evidence.description }}</p>
            <Descriptions
                bordered
                size="small"
                :column="1"
                :items="detailItems"
            />

            <Space
                v-if="selection.unavailableReasons.length > 0"
                direction="vertical"
                size="small"
                class="unavailable-reasons"
            >
                <strong>{{ copy.evidence.unavailableReasonsTitle }}</strong>
                <Space wrap>
                    <Tag
                        v-for="reason in selection.unavailableReasons"
                        :key="reason"
                    >
                        {{ reasonLabel(reason) }}
                    </Tag>
                </Space>
            </Space>

            <Alert
                v-if="selection.unavailableReasons.includes('location')"
                type="info"
                :title="copy.evidence.locationUnavailable"
            />

            <Space direction="vertical" size="small" class="evidence-items">
                <strong>{{ copy.evidence.evidenceItems }}</strong>
                <Alert
                    v-if="evidenceRows.length === 0"
                    type="info"
                    :title="copy.evidence.unavailableReasons.evidence"
                />
                <Table
                    v-else
                    :columns="evidenceColumns ?? []"
                    :data-source="evidenceRows"
                    :pagination="false"
                    row-key="key"
                    size="small"
                >
                    <template #bodyCell="{ column, record }">
                        <template v-if="column.key === 'kind'">{{
                            record.kind
                        }}</template>
                        <template v-else-if="column.key === 'detail'">{{
                            record.detail
                        }}</template>
                        <template v-else-if="column.key === 'signal'">{{
                            record.signal
                        }}</template>
                        <template v-else-if="column.key === 'artifact'">{{
                            record.artifact
                        }}</template>
                    </template>
                </Table>
            </Space>

            <Space direction="vertical" size="small" class="evidence-previews">
                <strong>{{ copy.evidence.preview }}</strong>
                <strong>{{ copy.evidence.framePreview }}</strong>
                <template v-if="frameUrl">
                    <Alert
                        v-if="imageFailed.has(frameUrl)"
                        type="warning"
                        :title="copy.evidence.previewUnavailable"
                        :description="frameAlt"
                    />
                    <Image
                        v-else
                        :src="frameUrl"
                        :alt="frameAlt"
                        :width="240"
                        @error="markFailed(frameUrl)"
                    />
                </template>
                <Alert
                    v-else
                    type="info"
                    :title="copy.evidence.framePreviewUnavailable"
                />

                <strong>{{ copy.evidence.artifactPreview }}</strong>
                <Space v-if="artifactPreviews.length > 0" wrap>
                    <template
                        v-for="preview in artifactPreviews"
                        :key="preview.reference"
                    >
                        <Alert
                            v-if="imageFailed.has(preview.url)"
                            type="warning"
                            :title="copy.evidence.previewUnavailable"
                            :description="preview.reference"
                        />
                        <Space v-else direction="vertical" size="small">
                            <Image
                                :src="preview.url"
                                :alt="preview.reference"
                                :width="180"
                                @error="() => markFailed(preview.url)"
                            />
                            <code>{{ preview.reference }}</code>
                        </Space>
                    </template>
                </Space>
                <Alert
                    v-else
                    type="info"
                    :title="copy.evidence.artifactPreviewUnavailable"
                />
            </Space>

            <Space
                v-if="selection.recovery"
                direction="vertical"
                size="small"
                class="recovery-section"
            >
                <strong>{{ copy.evidence.recovery }}</strong>
                <Descriptions
                    bordered
                    size="small"
                    :column="1"
                    :items="recoveryItems"
                />
            </Space>

            <Space direction="vertical" size="small" class="signal-interval">
                <strong>{{ copy.evidence.signalInterval.title }}</strong>
                <Descriptions
                    bordered
                    size="small"
                    :column="1"
                    :items="signalItems"
                />
            </Space>

            <Space
                v-if="selection.original"
                direction="vertical"
                size="small"
                class="legacy-payload"
            >
                <strong>{{ copy.evidence.legacyPayload }}</strong>
                <pre class="original-json">{{
                    JSON.stringify(selection.original, null, 2)
                }}</pre>
            </Space>
        </Space>
    </Card>
</template>

<script setup lang="ts">
import type { DescriptionsItemType, TableProps } from 'antdv-next';
import {
    Alert,
    Card,
    Descriptions,
    Image,
    Space,
    Table,
    Tag,
} from 'antdv-next';
import { computed, ref, watch } from 'vue';
import { apiUrl, type FilterDetail } from '../../api';
import type { Translation } from '../../i18n';
import type {
    EvidenceInterval,
    EvidenceSelection,
    EvidenceUnavailableReason,
    SelectionEvidenceItem,
} from './evidenceSelection';
import { isPreviewableImageReference } from './evidenceSelection';
import {
    buildSignalIntervalSlice,
    type SignalIntervalOptions,
    type SignalIntervalUnavailableReason,
} from './signalInterval';

const props = defineProps<{
    copy: Translation;
    projectId: string;
    episodeIndex: number;
    selection: EvidenceSelection | null;
    detail?: FilterDetail | null;
    episodeDurationSeconds?: number | null;
    frameCount?: number | null;
    fps?: number | null;
}>();

const imageFailed = ref<Set<string>>(new Set());

watch(
    () => [props.selection?.key, props.projectId, props.episodeIndex],
    () => {
        imageFailed.value = new Set();
    },
);

const intervalOptions = computed<SignalIntervalOptions>(() => ({
    episodeDurationSeconds: props.episodeDurationSeconds ?? null,
    frameCount: props.frameCount ?? null,
    fps: props.fps ?? null,
}));

const signalSlice = computed(() =>
    buildSignalIntervalSlice(
        props.detail ?? null,
        props.selection,
        intervalOptions.value,
    ),
);

const sourceLabel = computed(() => {
    if (!props.selection) return '';
    return props.copy.evidence.sources[props.selection.source];
});

function displayValue(value: string | number | null | undefined): string {
    if (value === null || value === undefined || value === '') {
        return props.copy.evidence.unavailable;
    }
    return String(value);
}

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

const intervalText = computed(() =>
    props.selection ? formatInterval(props.selection.interval) : '',
);

const frameLocationText = computed(() => {
    const frame = props.selection?.frame;
    if (!frame) return props.copy.evidence.unavailable;
    return `${frame.camera} · ${props.copy.evidence.frame} ${frame.frame}`;
});

const confidenceText = computed(() => {
    const value = props.selection?.confidence;
    if (value === null || value === undefined)
        return props.copy.evidence.unavailable;
    return Number.isFinite(value) ? value.toFixed(2) : String(value);
});

const producerText = computed(() => {
    const producer = props.selection?.producer;
    if (!producer) return props.copy.evidence.unavailable;
    const name = producer.name ?? props.copy.evidence.unavailable;
    const kind = producer.kind ?? props.copy.evidence.unavailable;
    return `${name} (${kind})`;
});

function reasonLabel(reason: EvidenceUnavailableReason): string {
    return props.copy.evidence.unavailableReasons[reason];
}

function signalReasonLabel(
    reason: SignalIntervalUnavailableReason | null,
): string {
    if (!reason) return '';
    return props.copy.evidence.signalInterval.reasons[reason];
}

const frameUrl = computed(() => {
    const frame = props.selection?.frame;
    if (!frame) return null;
    const base = `/api/projects/${encodeURIComponent(props.projectId)}/episodes/${props.episodeIndex}/visual-quality/frame`;
    return apiUrl(
        `${base}?camera=${encodeURIComponent(frame.camera)}&frame=${frame.frame}&width=640`,
    );
});

const frameAlt = computed(() => {
    const frame = props.selection?.frame;
    if (!frame) return '';
    return `${frame.camera} frame ${frame.frame}`;
});

const artifactPreviews = computed(() => {
    const references = props.selection?.artifactRefs ?? [];
    return references
        .filter((reference) => isPreviewableImageReference(reference))
        .map((reference) => {
            const base = `/api/projects/${encodeURIComponent(props.projectId)}/episodes/${props.episodeIndex}/evidence/artifact`;
            return {
                reference,
                url: apiUrl(
                    `${base}?reference=${encodeURIComponent(reference)}`,
                ),
            };
        });
});

function markFailed(url: string) {
    imageFailed.value = new Set(imageFailed.value).add(url);
}

const allEvidenceItems = computed<SelectionEvidenceItem[]>(() => {
    if (!props.selection) return [];
    return [
        ...props.selection.evidenceItems,
        ...(props.selection.recovery?.evidenceItems ?? []),
    ];
});

interface EvidenceItemRow {
    key: string;
    kind: string;
    detail: string;
    signal: string;
    artifact: string;
}

function evidenceItemDetail(item: SelectionEvidenceItem): string {
    if (item.kind === 'frame') {
        const timestamp =
            item.timestampSeconds === null
                ? ''
                : ` · ${item.timestampSeconds}s`;
        return `${item.camera} · ${props.copy.evidence.frame} ${item.frame}${timestamp}`;
    }
    if (item.kind === 'artifact') {
        const parts = [item.artifactRef];
        if (item.camera) parts.push(item.camera);
        if (item.frame !== null)
            parts.push(`${props.copy.evidence.frame} ${item.frame}`);
        if (item.timestampSeconds !== null)
            parts.push(`${item.timestampSeconds}s`);
        return parts.join(' · ');
    }
    if (item.kind === 'interval') {
        const camera = item.camera ? ` · ${item.camera}` : '';
        return `${item.startSeconds}–${item.endSeconds}s${camera}`;
    }
    if (item.kind === 'measurement') {
        const unit = item.unit ? ` ${item.unit}` : '';
        const threshold =
            item.threshold === null ? '' : ` · threshold ${item.threshold}`;
        const camera = item.camera ? ` · ${item.camera}` : '';
        return `${item.name} = ${item.value}${unit}${threshold}${camera}`;
    }
    const parts: string[] = [];
    if (item.startSeconds !== null && item.endSeconds !== null) {
        parts.push(`${item.startSeconds}–${item.endSeconds}s`);
    }
    if (item.startFrame !== null && item.endFrame !== null) {
        parts.push(`${item.startFrame}–${item.endFrame} f`);
    }
    if (item.frame !== null)
        parts.push(`${props.copy.evidence.frame} ${item.frame}`);
    parts.push(
        item.resolved
            ? props.copy.labelTimeline.resolved
            : props.copy.labelTimeline.unresolved,
    );
    if (item.unresolvedReferences.length > 0) {
        parts.push(item.unresolvedReferences.join('; '));
    }
    return parts.join(' · ');
}

function evidenceItemArtifact(item: SelectionEvidenceItem): string | null {
    if (
        item.kind === 'frame' ||
        item.kind === 'artifact' ||
        item.kind === 'timeline'
    ) {
        return item.artifactRef;
    }
    return null;
}

function evidenceItemSignal(item: SelectionEvidenceItem): string | null {
    if (item.kind === 'interval' || item.kind === 'measurement')
        return item.signal;
    return null;
}

const evidenceRows = computed<EvidenceItemRow[]>(() =>
    allEvidenceItems.value.map((item, index) => ({
        key: `${props.selection?.key ?? 'selection'}:evidence:${index}`,
        kind: props.copy.evidence.evidenceKinds[item.kind],
        detail: evidenceItemDetail(item),
        signal: displayValue(evidenceItemSignal(item)),
        artifact: displayValue(evidenceItemArtifact(item)),
    })),
);

const evidenceColumns = computed<TableProps['columns']>(() => [
    { title: props.copy.evidence.evidenceKind, key: 'kind' },
    { title: props.copy.evidence.evidenceDetail, key: 'detail' },
    { title: props.copy.evidence.evidenceSignal, key: 'signal' },
    { title: props.copy.evidence.evidenceArtifact, key: 'artifact' },
]);

function signalSampleText(values: number[]): string {
    if (values.length <= 24) return values.join(', ');
    return `${values.slice(0, 24).join(', ')} …`;
}

const detailIds = new WeakMap<object, number>();
let nextDetailId = 1;

function detailIdentity(detail: FilterDetail | null | undefined): string {
    if (!detail) return 'none';
    const existing = detailIds.get(detail);
    if (existing) return String(existing);
    const assigned = nextDetailId;
    nextDetailId += 1;
    detailIds.set(detail, assigned);
    return String(assigned);
}

const panelKey = computed(() =>
    props.selection
        ? [
              props.selection.key,
              detailIdentity(props.detail),
              props.projectId,
              String(props.episodeIndex),
          ].join(':')
        : 'empty',
);

const detailItems = computed<DescriptionsItemType[]>(() => {
    if (!props.selection) return [];
    const selection = props.selection;
    const copy = props.copy;
    const items: DescriptionsItemType[] = [
        {
            key: 'source',
            label: copy.evidence.source,
            content: selection.legacy
                ? `${sourceLabel.value} · ${copy.normalizedEvents.legacy}`
                : sourceLabel.value,
        },
        {
            key: 'summary',
            label: copy.evidence.summary,
            content: selection.summary,
        },
    ];
    if (selection.detail) {
        items.push({
            key: 'detail',
            label: copy.evidence.detail,
            content: selection.detail,
        });
    }
    items.push(
        {
            key: 'event-id',
            label: copy.evidence.eventId,
            content: displayValue(selection.eventId),
        },
        {
            key: 'code',
            label: copy.evidence.code,
            content: displayValue(selection.code),
        },
        {
            key: 'category',
            label: copy.evidence.category,
            content: displayValue(selection.category),
        },
        {
            key: 'severity',
            label: copy.evidence.severity,
            content: displayValue(selection.severity),
        },
        {
            key: 'stage',
            label: copy.evidence.stage,
            content: displayValue(selection.stageId),
        },
        {
            key: 'interval',
            label: copy.evidence.interval,
            content: intervalText.value,
        },
        {
            key: 'frame',
            label: copy.evidence.frameLocation,
            content: frameLocationText.value,
        },
        {
            key: 'confidence',
            label: copy.evidence.confidence,
            content: confidenceText.value,
        },
        {
            key: 'limitation',
            label: copy.evidence.limitation,
            content: displayValue(selection.limitation),
        },
        {
            key: 'producer',
            label: copy.evidence.producer,
            content: producerText.value,
        },
        {
            key: 'producer-kind',
            label: copy.evidence.producerKind,
            content: displayValue(selection.producer?.kind),
        },
        {
            key: 'producer-version',
            label: copy.evidence.producerVersion,
            content: displayValue(selection.producer?.version),
        },
        {
            key: 'model',
            label: copy.evidence.model,
            content: displayValue(selection.producer?.model),
        },
        {
            key: 'model-version',
            label: copy.evidence.modelVersion,
            content: displayValue(selection.producer?.modelVersion),
        },
        {
            key: 'prompt-version',
            label: copy.evidence.promptVersion,
            content: displayValue(selection.producer?.promptVersion),
        },
        {
            key: 'taxonomy-version',
            label: copy.evidence.taxonomyVersion,
            content: displayValue(selection.producer?.taxonomyVersion),
        },
        {
            key: 'producer-source',
            label: copy.evidence.producerSource,
            content: displayValue(selection.producer?.source),
        },
        {
            key: 'linked-events',
            label: copy.evidence.linkedEvents,
            content:
                selection.linkedEventIds.length > 0
                    ? selection.linkedEventIds.join(', ')
                    : copy.evidence.unavailable,
        },
    );
    if (selection.legacy) {
        items.push({
            key: 'missing-fields',
            label: copy.evidence.missingFields,
            content:
                selection.missingFields.length > 0
                    ? selection.missingFields.join(', ')
                    : copy.evidence.unavailable,
        });
    }
    return items;
});

const signalItems = computed<DescriptionsItemType[]>(() => {
    const slice = signalSlice.value;
    const copy = props.copy;
    const items: DescriptionsItemType[] = [
        {
            key: 'bounds',
            label: copy.evidence.signalInterval.bounds,
            content: slice.bounds
                ? `${slice.bounds.startSeconds}–${slice.bounds.endSeconds}s`
                : copy.evidence.unavailable,
        },
    ];
    for (const signal of slice.signals) {
        items.push({
            key: `signal-${signal.name}`,
            label: `${copy.evidence.signalInterval.signal}: ${signal.name}`,
            content: `${copy.evidence.signalInterval.sampleRange}: ${signalSampleText(signal.values)} · ${copy.evidence.signalInterval.pointCount}: ${signal.pointCount} · min/max: ${signal.min}–${signal.max}`,
        });
    }
    if (slice.missingSignalNames.length > 0) {
        items.push({
            key: 'missing-signals',
            label: copy.evidence.signalInterval.signal,
            content: slice.missingSignalNames
                .map((name) => `${name}: ${copy.evidence.unavailable}`)
                .join('; '),
        });
    }
    if (!slice.available) {
        items.push({
            key: 'reason',
            label: copy.evidence.signalInterval.reason,
            content: signalReasonLabel(slice.reason),
        });
    }
    return items;
});

const recoveryItems = computed<DescriptionsItemType[]>(() => {
    const recovery = props.selection?.recovery;
    if (!recovery) return [];
    return [
        {
            key: 'interval',
            label: props.copy.evidence.interval,
            content: formatInterval(recovery.interval),
        },
        {
            key: 'artifact',
            label: props.copy.evidence.evidenceArtifact,
            content:
                recovery.artifactRefs.length > 0
                    ? recovery.artifactRefs.join(', ')
                    : props.copy.evidence.unavailable,
        },
    ];
});
</script>

<style scoped>
.evidence-panel {
    margin-top: 14px;
}
.evidence-stack {
    width: 100%;
}
.evidence-description {
    margin: 0;
    color: #64748b;
    font-size: 12px;
}
.original-json {
    margin: 0;
    padding: 8px;
    overflow-x: auto;
    background: #f8fafc;
    border: 1px solid #e5e7eb;
    border-radius: 4px;
    font-size: 11px;
}
</style>
