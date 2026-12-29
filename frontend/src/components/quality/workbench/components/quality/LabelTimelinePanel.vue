<template>
    <section class="label-timeline">
        <header class="timeline-header">
            <div>
                <h3>{{ copy.labelTimeline.title }}</h3>
                <p>{{ copy.labelTimeline.description }}</p>
            </div>
            <div class="timeline-actions">
                <Button
                    type="primary"
                    :loading="produce.isPending.value"
                    :disabled="projectId === null || episodeIndex === null"
                    @click="generateTimeline"
                >
                    {{
                        timeline
                            ? copy.labelTimeline.regenerate
                            : produce.isPending.value
                              ? copy.labelTimeline.generating
                              : copy.labelTimeline.generate
                    }}
                </Button>
                <Button
                    v-if="timeline"
                    :loading="replay.isPending.value"
                    :disabled="replay.isPending.value"
                    @click="replayTimeline"
                >
                    {{
                        replay.isPending.value
                            ? copy.labelTimeline.replaying
                            : copy.labelTimeline.replay
                    }}
                </Button>
            </div>
        </header>

        <CheckboxGroup
            v-model:value="denseScopes"
            :options="denseScopeOptions"
            :disabled="produce.isPending.value"
            class="dense-scope-options"
        />

        <Alert
            v-if="
                query.error.value ||
                produce.error.value ||
                replay.error.value ||
                exportMutation.error.value
            "
            type="error"
            :title="
                query.error.value?.message ??
                produce.error.value?.message ??
                replay.error.value?.message ??
                exportMutation.error.value?.message ??
                ''
            "
        />
        <Spin v-if="query.isPending.value" />
        <p v-else-if="!timeline" class="timeline-empty">
            {{ copy.labelTimeline.notProduced }}
        </p>

        <template v-if="timeline">
            <dl class="facts">
                <dt>{{ copy.labelTimeline.episodeId }}</dt>
                <dd>{{ timeline.episode_id }}</dd>
                <dt>{{ copy.labelTimeline.labelVersion }}</dt>
                <dd>
                    <code>{{ timeline.label_version }}</code>
                </dd>
                <dt>{{ copy.labelTimeline.reference }}</dt>
                <dd>
                    <code>{{ timeline.artifact_ref }}</code>
                </dd>
                <dt>{{ copy.labelTimeline.producer }}</dt>
                <dd>{{ timeline.producer_identity }}</dd>
                <dt>{{ copy.labelTimeline.outcome }}</dt>
                <dd>
                    <Tag>{{ timelineStatus(timeline.outcome.status) }}</Tag>
                    {{ copy.labelTimeline.progress }}:
                    {{ formatPercent(timeline.outcome.progress) }} ·
                    {{ copy.labelTimeline.confidence }}:
                    {{ formatConfidence(timeline.outcome.confidence) }} ·
                    {{ copy.labelTimeline.limitation }}:
                    {{ timelineLimitation(timeline.outcome.limitation) }} ·
                    {{ formatProducer(timeline.outcome.producer) }} ·
                    {{ formatEvidence(timeline.outcome.evidence) }}
                </dd>
                <dt>{{ copy.labelTimeline.executionScore }}</dt>
                <dd>
                    {{ displayValue(timeline.execution_score.value) }}
                    <template v-if="timeline.execution_score.value !== null">
                        ({{ timeline.execution_score.producer_name }})
                    </template>
                    ·
                    {{
                        timelineLimitation(timeline.execution_score.limitation)
                    }}
                </dd>
                <dt>{{ copy.labelTimeline.canonicalInputs }}</dt>
                <dd>
                    <ul
                        v-if="timeline.canonical_inputs.length > 0"
                        class="chip-list"
                    >
                        <li
                            v-for="input in timeline.canonical_inputs"
                            :key="input"
                        >
                            <code>{{ input }}</code>
                        </li>
                    </ul>
                    <span v-else>{{ copy.labelTimeline.unavailable }}</span>
                </dd>
                <dt>{{ copy.labelTimeline.evidencePaths }}</dt>
                <dd>
                    <ul v-if="evidencePaths.length > 0" class="chip-list">
                        <li v-for="path in evidencePaths" :key="path">
                            <code>{{ path }}</code>
                        </li>
                    </ul>
                    <span v-else>{{ copy.labelTimeline.unavailable }}</span>
                </dd>
                <dt>{{ copy.labelTimeline.linkedEvents }}</dt>
                <dd>
                    <span v-if="timeline.linked_event_ids.length === 0">
                        {{ copy.labelTimeline.unavailable }}
                    </span>
                    <Tag
                        v-for="eventId in timeline.linked_event_ids"
                        v-else
                        :key="eventId"
                    >
                        {{ eventId }}
                    </Tag>
                </dd>
            </dl>

            <section
                v-for="section in annotationSections"
                :key="section.key"
                class="timeline-section"
            >
                <h4>{{ section.title }}</h4>
                <p v-if="section.rows.length === 0">{{ section.empty }}</p>
                <div v-else class="table-wrap">
                    <Table
                        :columns="annotationColumns"
                        :data-source="section.rows"
                        :pagination="false"
                        :on-row="annotationRowProps"
                        :row-class-name="annotationRowClassName"
                        row-key="key"
                        size="small"
                    >
                        <template #bodyCell="{ column, record }">
                            <template v-if="column.key === 'event'">
                                <strong>{{ record.title }}</strong>
                                <Tag v-if="record.badge">{{
                                    record.badge
                                }}</Tag>
                                <small v-if="record.detail">{{
                                    record.detail
                                }}</small>
                            </template>
                            <template v-else-if="column.key === 'interval'">{{
                                record.interval
                            }}</template>
                            <template v-else-if="column.key === 'confidence'">{{
                                record.confidence
                            }}</template>
                            <template v-else-if="column.key === 'limitation'">{{
                                record.limitation
                            }}</template>
                            <template v-else-if="column.key === 'producer'">{{
                                record.producer
                            }}</template>
                            <template v-else-if="column.key === 'evidence'">{{
                                record.evidence
                            }}</template>
                        </template>
                    </Table>
                </div>
            </section>

            <details class="replay-panel">
                <summary>{{ copy.labelTimeline.replayOptions }}</summary>
                <p>{{ copy.labelTimeline.replayNote }}</p>
                <div class="option-grid">
                    <label>
                        <span>{{ copy.labelTimeline.replayModel }}</span>
                        <Input
                            :value="replayOptions.model ?? ''"
                            :placeholder="
                                copy.labelTimeline.overridePlaceholder
                            "
                            @update:value="setReplayOption('model', $event)"
                        />
                    </label>
                    <label>
                        <span>{{ copy.labelTimeline.replayModelVersion }}</span>
                        <Input
                            :value="replayOptions.model_version ?? ''"
                            :placeholder="
                                copy.labelTimeline.overridePlaceholder
                            "
                            @update:value="
                                setReplayOption('model_version', $event)
                            "
                        />
                    </label>
                    <label>
                        <span>{{
                            copy.labelTimeline.replayPromptVersion
                        }}</span>
                        <Input
                            :value="replayOptions.prompt_version ?? ''"
                            :placeholder="
                                copy.labelTimeline.overridePlaceholder
                            "
                            @update:value="
                                setReplayOption('prompt_version', $event)
                            "
                        />
                    </label>
                    <label>
                        <span>{{
                            copy.labelTimeline.replayTaxonomyVersion
                        }}</span>
                        <Input
                            :value="replayOptions.taxonomy_version ?? ''"
                            :placeholder="
                                copy.labelTimeline.overridePlaceholder
                            "
                            @update:value="
                                setReplayOption('taxonomy_version', $event)
                            "
                        />
                    </label>
                </div>
            </details>

            <div v-if="replayResult" class="replay-result">
                <strong>{{ copy.labelTimeline.replayResult }}</strong>
                <p>
                    {{
                        replayResult.replay.available
                            ? copy.labelTimeline.replayProduced
                            : copy.labelTimeline.replayUnavailable
                    }}
                    · {{ copy.labelTimeline.reference }}:
                    <code>{{ replayResult.reference }}</code>
                </p>
                <p>
                    {{ copy.labelTimeline.replayCurrentUnchanged }}:
                    <code>{{
                        replayResult.current_ref ??
                        copy.labelTimeline.unavailable
                    }}</code>
                </p>
                <p v-if="replayResult.replay.unavailable_reason">
                    {{ replayResult.replay.unavailable_reason }}
                </p>
                <p v-if="replayResult.semantic.reason">
                    {{ replayResult.semantic.reason }}
                </p>
            </div>

            <section class="export-panel">
                <h4>{{ copy.labelTimeline.exportSection }}</h4>
                <label>
                    <span>{{ copy.labelTimeline.format }}</span>
                    <select
                        :value="exportFormat"
                        @change="
                            exportFormat = ($event.target as HTMLSelectElement)
                                .value as LabelTimelineExportFormat
                        "
                    >
                        <option value="json">
                            {{ copy.labelTimeline.formatJson }}
                        </option>
                        <option value="jsonl">
                            {{ copy.labelTimeline.formatJsonl }}
                        </option>
                        <option value="lerobot">
                            {{ copy.labelTimeline.formatLerobot }}
                        </option>
                    </select>
                </label>
                <label>
                    <span>{{ copy.labelTimeline.exportReference }}</span>
                    <select
                        :value="exportReference"
                        @change="
                            exportReference = (
                                $event.target as HTMLSelectElement
                            ).value
                        "
                    >
                        <option
                            v-for="option in exportReferenceOptions"
                            :key="option.value"
                            :value="option.value"
                        >
                            {{ option.label }}
                        </option>
                    </select>
                </label>
                <Button
                    type="primary"
                    :loading="exportMutation.isPending.value"
                    @click="exportPackage"
                >
                    {{
                        exportMutation.isPending.value
                            ? copy.labelTimeline.exporting
                            : copy.labelTimeline.exportButton
                    }}
                </Button>
                <span v-if="downloadedFilename" role="status">
                    {{ copy.labelTimeline.downloaded(downloadedFilename) }}
                </span>
            </section>
        </template>

        <details class="legacy-panel" :open="!timeline">
            <summary>{{ copy.labelTimeline.legacyTitle }}</summary>
            <p>{{ copy.labelTimeline.legacyNote }}</p>
            <Alert
                v-if="legacy.error.value"
                type="error"
                :title="legacy.error.value.message"
            />
            <Spin v-if="legacy.isPending.value" />
            <template v-else-if="legacyView">
                <p>
                    {{ copy.labelTimeline.legacyMissingFields }}:
                    <Tag
                        v-for="field in legacyView.missing_v1_fields"
                        :key="field"
                        >{{ field }}</Tag
                    >
                </p>
                <p v-if="legacyView.subtasks.length === 0">
                    {{ copy.labelTimeline.legacyEmpty }}
                </p>
                <div v-else class="table-wrap">
                    <Table
                        :columns="legacyColumns"
                        :data-source="legacyRows"
                        :pagination="false"
                        row-key="key"
                        size="small"
                    >
                        <template #bodyCell="{ column, record }">
                            <template v-if="column.key === 'prompt'">{{
                                record.prompt
                            }}</template>
                            <template v-else-if="column.key === 'interval'">{{
                                record.interval
                            }}</template>
                            <template v-else-if="column.key === 'skill'">{{
                                record.skill
                            }}</template>
                            <template v-else-if="column.key === 'track'">{{
                                record.track
                            }}</template>
                            <template v-else-if="column.key === 'mistake'">{{
                                record.mistake
                            }}</template>
                        </template>
                    </Table>
                </div>
            </template>
        </details>
    </section>
</template>

<script setup lang="ts">
import {
    Alert,
    Button,
    CheckboxGroup,
    Input,
    Spin,
    Table,
    Tag,
} from 'antdv-next';
import { computed, ref, watch } from 'vue';
import type {
    LabelTimelineExportFormat,
    LabelTimelineReplayRequest,
    TimelineAnnotationBase,
    TimelineEvidence,
    TimelineProducer,
} from '../../api';
import { useLabelTimeline } from '../../composables/useLabelTimeline';
import type { Translation } from '../../i18n';
import type { EvidenceSelection } from './evidenceSelection';
import {
    selectionFromTimelineAnnotation,
    type TimelineSelectionKind,
} from './evidenceSelection';

interface AnnotationRow {
    key: string;
    title: string;
    badge: string;
    detail: string;
    interval: string;
    confidence: string;
    limitation: string;
    producer: string;
    evidence: string;
    selection: EvidenceSelection;
}

interface LegacySubtaskRow {
    key: string;
    prompt: string;
    interval: string;
    skill: string;
    track: string;
    mistake: string;
}

const props = defineProps<{
    copy: Translation;
    projectId: string | null;
    episodeIndex: number | null;
    selectedKey?: string | null;
}>();

const emit = defineEmits<{ select: [selection: EvidenceSelection] }>();

const projectId = computed(() => props.projectId);
const episodeIndex = computed(() => props.episodeIndex);
const { query, legacy, produce, replay, exportMutation, replayResult } =
    useLabelTimeline(projectId, episodeIndex);

const timeline = computed(() => query.data.value ?? null);
const legacyView = computed(() => legacy.data.value ?? null);
const exportFormat = ref<LabelTimelineExportFormat>('json');
const exportReference = ref('');
const denseScopes = ref<string[]>([]);
const denseScopeOptions = computed(() => [
    { label: props.copy.labelTimeline.objectStates, value: 'object_states' },
    { label: props.copy.labelTimeline.targetFrames, value: 'target_frames' },
]);
const downloadedFilename = ref<string | null>(null);
const replayOptions = ref<LabelTimelineReplayRequest>({});

const replayReference = computed(() => replayResult.value?.reference ?? null);
const exportReferenceOptions = computed<{ value: string; label: string }[]>(
    () => {
        const options: { value: string; label: string }[] = [
            { value: '', label: props.copy.labelTimeline.currentVersion },
        ];
        if (replayReference.value) {
            options.push({
                value: replayReference.value,
                label: props.copy.labelTimeline.replayReferenceOption(
                    replayReference.value,
                ),
            });
        }
        return options;
    },
);

watch(
    () => [props.projectId, props.episodeIndex],
    () => {
        exportReference.value = '';
        downloadedFilename.value = null;
        replayOptions.value = {};
    },
);

function displayValue(value: unknown): string {
    if (value === null || value === undefined || value === '') {
        return props.copy.labelTimeline.unavailable;
    }
    return String(value);
}

function timelineStatus(value: string): string {
    return (
        props.copy.quality.timelineStatuses[
            value as keyof typeof props.copy.quality.timelineStatuses
        ] ?? value
    );
}

function timelineLimitation(value: string | null | undefined): string {
    if (!value) return props.copy.labelTimeline.unavailable;
    const known: Record<
        string,
        keyof typeof props.copy.quality.timelineLimitations
    > = {
        'at least one required subgoal is indeterminate':
            'subgoal_indeterminate',
        'no field dictionary reference is configured for annotation production':
            'field_dictionary_missing',
        'no execution score producer: vlm provider is not enabled for this project':
            'vlm_disabled',
    };
    const key = known[value.toLowerCase()];
    return key ? props.copy.quality.timelineLimitations[key] : value;
}

function formatConfidence(value: number | null | undefined): string {
    if (value === null || value === undefined)
        return props.copy.labelTimeline.unavailable;
    return Number.isFinite(value) ? value.toFixed(2) : String(value);
}

function formatPercent(value: number | null | undefined): string {
    if (value === null || value === undefined)
        return props.copy.labelTimeline.unavailable;
    return `${Math.round(value * 100)}% (${value})`;
}

function formatInterval(
    startFrame: number | null | undefined,
    endFrame: number | null | undefined,
    startSeconds: number | null | undefined,
    endSeconds: number | null | undefined,
): string {
    const unavailable = props.copy.labelTimeline.unavailable;
    const frames =
        startFrame === null ||
        startFrame === undefined ||
        endFrame === null ||
        endFrame === undefined
            ? unavailable
            : `${startFrame}–${endFrame}`;
    const seconds =
        startSeconds === null ||
        startSeconds === undefined ||
        endSeconds === null ||
        endSeconds === undefined
            ? unavailable
            : `${startSeconds}–${endSeconds}s`;
    return `${frames} f · ${seconds}`;
}

function intervalFor(item: {
    start_frame?: number | null;
    end_frame?: number | null;
    start_seconds?: number | null;
    end_seconds?: number | null;
    evidence?: TimelineEvidence | null;
}): string {
    const hasTopLevel =
        (item.start_frame !== null && item.start_frame !== undefined) ||
        (item.end_frame !== null && item.end_frame !== undefined) ||
        (item.start_seconds !== null && item.start_seconds !== undefined) ||
        (item.end_seconds !== null && item.end_seconds !== undefined);
    const source = hasTopLevel ? item : item.evidence;
    return formatInterval(
        source?.start_frame,
        source?.end_frame,
        source?.start_seconds,
        source?.end_seconds,
    );
}

function formatEvidence(evidence: TimelineEvidence | null | undefined): string {
    if (!evidence) return props.copy.labelTimeline.unavailable;
    const parts: string[] = [];
    if (evidence.frame !== null && evidence.frame !== undefined) {
        parts.push(`frame ${evidence.frame}`);
    }
    parts.push(
        evidence.resolved
            ? props.copy.labelTimeline.resolved
            : props.copy.labelTimeline.unresolved,
    );
    if (evidence.artifact_ref) parts.push(evidence.artifact_ref);
    if (!evidence.resolved && evidence.unresolved_references?.length) {
        parts.push(evidence.unresolved_references.join('; '));
    }
    return parts.join(' · ');
}

function formatProducer(producer: TimelineProducer | null | undefined): string {
    if (!producer) return props.copy.labelTimeline.unavailable;
    const provenance = producer.provenance;
    const versions = [
        provenance?.model,
        provenance?.model_version,
        provenance?.prompt_version,
        provenance?.taxonomy_version,
    ].filter(Boolean);
    const suffix = versions.length > 0 ? ` · ${versions.join(' / ')}` : '';
    const name =
        producer.name === 'deterministic-stage'
            ? props.copy.labelTimeline.deterministicStage
            : producer.name;
    const kind =
        producer.kind === 'deterministic'
            ? props.copy.labelTimeline.deterministicKind
            : producer.kind;
    return `${name} (${kind})${suffix}`;
}

function toRow(
    key: string,
    item: TimelineAnnotationBase,
    title: string,
    kind: TimelineSelectionKind,
    index: number,
    options: { badge?: string; detail?: string } = {},
): AnnotationRow {
    return {
        key,
        title,
        badge: options.badge ?? '',
        detail: options.detail ?? '',
        interval: intervalFor(item),
        confidence: formatConfidence(item.confidence),
        limitation: displayValue(item.limitation),
        producer: formatProducer(item.producer),
        evidence: formatEvidence(item.evidence),
        selection: selectionFromTimelineAnnotation(
            kind,
            item,
            timeline.value!,
            index,
        ),
    };
}

const stageRows = computed<AnnotationRow[]>(() =>
    (timeline.value?.stages ?? []).map((stage, index) =>
        toRow(
            `stage-${index}`,
            stage,
            displayValue(stage.name),
            'stage',
            index,
        ),
    ),
);
const subgoalRows = computed<AnnotationRow[]>(() =>
    (timeline.value?.subgoals ?? []).map((subgoal, index) =>
        toRow(
            `subgoal-${index}`,
            subgoal,
            displayValue(subgoal.name),
            'subgoal',
            index,
            {
                badge: timelineStatus(subgoal.status),
            },
        ),
    ),
);
const mistakeRows = computed<AnnotationRow[]>(() =>
    (timeline.value?.mistakes ?? []).map((mistake, index) => {
        const recovery = mistake.recovery;
        const recoveryDetail = recovery
            ? `${props.copy.labelTimeline.recovery}: ${formatInterval(
                  recovery.start_frame,
                  recovery.end_frame,
                  recovery.start_seconds,
                  recovery.end_seconds,
              )} · ${formatEvidence(recovery.evidence)}`
            : '';
        return toRow(
            `mistake-${index}`,
            mistake,
            displayValue(mistake.type),
            'mistake',
            index,
            { detail: recoveryDetail },
        );
    }),
);
const instructionRows = computed<AnnotationRow[]>(() =>
    (timeline.value?.instruction_verifications ?? []).map((item, index) =>
        toRow(
            `instruction-${index}`,
            item,
            displayValue(item.reference),
            'instruction',
            index,
            {
                badge: displayValue(item.verdict),
                detail: `${displayValue(item.reason)} · ${props.copy.labelTimeline.declaredLanguage}: ${displayValue(
                    item.declared_language,
                )} · ${props.copy.labelTimeline.declaredTaskType}: ${displayValue(
                    item.declared_task_type,
                )}`,
            },
        ),
    ),
);
const annotationColumns = computed(() => [
    { title: props.copy.labelTimeline.event, key: 'event' },
    { title: props.copy.labelTimeline.interval, key: 'interval' },
    { title: props.copy.labelTimeline.confidence, key: 'confidence' },
    { title: props.copy.labelTimeline.limitation, key: 'limitation' },
    { title: props.copy.labelTimeline.producer, key: 'producer' },
    { title: props.copy.labelTimeline.evidence, key: 'evidence' },
]);

const legacyColumns = computed(() => [
    { title: props.copy.labelTimeline.legacyPrompt, key: 'prompt' },
    { title: props.copy.labelTimeline.interval, key: 'interval' },
    { title: props.copy.labelTimeline.legacySkill, key: 'skill' },
    { title: props.copy.labelTimeline.legacyTrack, key: 'track' },
    { title: props.copy.labelTimeline.legacyMistake, key: 'mistake' },
]);

const legacyRows = computed<LegacySubtaskRow[]>(() =>
    (legacyView.value?.subtasks ?? []).map((subtask, index) => ({
        key: `legacy-${index}`,
        prompt: subtask.prompt,
        interval: formatInterval(
            subtask.start_frame,
            subtask.end_frame,
            subtask.start_seconds,
            subtask.end_seconds,
        ),
        skill: displayValue(subtask.skill),
        track: displayValue(subtask.track),
        mistake: subtask.is_mistake ? 'true' : 'false',
    })),
);

const annotationSections = computed(() => [
    {
        key: 'stages',
        title: props.copy.labelTimeline.stages,
        empty: props.copy.labelTimeline.noStages,
        rows: stageRows.value,
    },
    {
        key: 'subgoals',
        title: props.copy.labelTimeline.subgoals,
        empty: props.copy.labelTimeline.noSubgoals,
        rows: subgoalRows.value,
    },
    {
        key: 'mistakes',
        title: props.copy.labelTimeline.mistakes,
        empty: props.copy.labelTimeline.noMistakes,
        rows: mistakeRows.value,
    },
    {
        key: 'instructions',
        title: props.copy.labelTimeline.instructions,
        empty: props.copy.labelTimeline.noInstructions,
        rows: instructionRows.value,
    },
]);
const evidencePaths = computed(() => {
    const document = timeline.value;
    if (!document) return [];
    const paths = new Set<string>();
    const add = (evidence: TimelineEvidence | null | undefined) => {
        if (evidence?.artifact_ref) paths.add(evidence.artifact_ref);
    };
    for (const item of [
        ...document.stages,
        ...document.subgoals,
        ...document.mistakes,
        ...document.instruction_verifications,
        document.outcome,
    ]) {
        add(item?.evidence);
        if ('recovery' in (item ?? {})) {
            add(
                (item as { recovery?: { evidence?: TimelineEvidence } | null })
                    .recovery?.evidence,
            );
        }
    }
    return [...paths];
});

function annotationRowProps(record: AnnotationRow) {
    return {
        tabIndex: 0,
        style: { cursor: 'pointer' },
        onClick: () => {
            emit('select', record.selection);
        },
        onKeydown: (event: KeyboardEvent) => {
            if (event.key === 'Enter' || event.key === ' ') {
                event.preventDefault();
                emit('select', record.selection);
            }
        },
    };
}

function annotationRowClassName(record: AnnotationRow): string {
    return record.selection.key === props.selectedKey
        ? 'selected-annotation-row'
        : '';
}

function generateTimeline() {
    produce.mutate(denseScopes.value);
}

function setReplayOption(key: keyof LabelTimelineReplayRequest, value: string) {
    replayOptions.value = {
        ...replayOptions.value,
        [key]: value.trim() || undefined,
    };
}

function replayTimeline() {
    const payload: LabelTimelineReplayRequest = {};
    for (const key of [
        'model',
        'model_version',
        'prompt_version',
        'taxonomy_version',
    ] as const) {
        const value = replayOptions.value[key]?.trim();
        if (value) payload[key] = value;
    }
    replay.mutate(payload);
}

async function exportPackage() {
    downloadedFilename.value = null;
    try {
        const artifact = await exportMutation.mutateAsync({
            format: exportFormat.value,
            ...(exportReference.value
                ? { reference: exportReference.value }
                : {}),
        });
        const url = URL.createObjectURL(artifact.blob);
        const anchor = document.createElement('a');
        anchor.href = url;
        anchor.download = artifact.filename;
        document.body.append(anchor);
        anchor.click();
        anchor.remove();
        URL.revokeObjectURL(url);
        downloadedFilename.value = artifact.filename;
    } catch {
        // exportMutation.error carries the failure for the inline alert.
    }
}
</script>

<style scoped>
.label-timeline {
    display: grid;
    gap: 14px;
    margin-top: 18px;
    padding-top: 14px;
    border-top: 1px solid #e5e7eb;
}
.timeline-header {
    display: flex;
    flex-wrap: wrap;
    align-items: flex-start;
    justify-content: space-between;
    gap: 12px;
}
.timeline-header h3,
.timeline-header p,
.timeline-section h4,
.export-panel h4 {
    margin: 0;
}
.timeline-header p {
    color: #64748b;
    font-size: 12px;
}
.timeline-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
}
.timeline-empty {
    margin: 0;
    color: #64748b;
}
.facts {
    display: grid;
    grid-template-columns: minmax(120px, 180px) minmax(0, 1fr);
    gap: 6px 12px;
    margin: 0;
    font-size: 12px;
}
.facts dt {
    color: #64748b;
}
.facts dd {
    margin: 0;
    word-break: break-word;
}
.facts code {
    font-size: 11px;
}
.chip-list {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    margin: 0;
    padding: 0;
    list-style: none;
}
.timeline-section {
    display: grid;
    gap: 6px;
}
.table-wrap {
    overflow-x: auto;
    min-width: 0;
}
.table-wrap :deep(table) {
    min-width: 1040px;
    table-layout: fixed;
}
.table-wrap :deep(th),
.table-wrap :deep(td) {
    white-space: normal;
    overflow-wrap: anywhere;
    vertical-align: top;
}
small {
    display: block;
    margin-top: 4px;
    color: #475569;
}
.replay-panel summary,
.legacy-panel summary {
    cursor: pointer;
    font-weight: 600;
}
.replay-panel p,
.legacy-panel p {
    margin: 6px 0;
    color: #64748b;
    font-size: 12px;
}
.option-grid,
.export-panel {
    display: flex;
    flex-wrap: wrap;
    align-items: end;
    gap: 10px;
}
.option-grid label,
.export-panel label {
    display: grid;
    gap: 4px;
    min-width: 140px;
    font-size: 12px;
}
.replay-result {
    padding: 8px 10px;
    border: 1px solid #e5e7eb;
    border-radius: 4px;
    background: #f8fafc;
    font-size: 12px;
}
.replay-result p {
    margin: 4px 0 0;
    word-break: break-word;
}
.legacy-panel {
    border-top: 1px dashed #e5e7eb;
    padding-top: 10px;
}
:deep(.selected-annotation-row td) {
    background: #e6f4ff;
}
</style>
