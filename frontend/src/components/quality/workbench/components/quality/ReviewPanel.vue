<template>
    <section class="review-panel">
        <div v-if="requiresRerun">
            <strong>{{ copy.quality.rerunRequired }}</strong>
            <p>{{ copy.quality.rerunExplanation }}</p>
        </div>
        <Alert
            v-if="syncWarning"
            type="warning"
            :title="copy.review.syncFailedTitle"
            :description="`${copy.review.syncFailedHint} ${syncWarning}`"
        />
        <p>
            {{ copy.status[quality.status] }} ·
            {{
                quality.score == null
                    ? copy.status.unscored
                    : `${Math.round(quality.score * 100)} / 100`
            }}
            · {{ quality.source }}
        </p>
        <dl>
            <dt>{{ copy.quality.unifiedScore }}</dt>
            <dd>{{ scoreText(quality.score) }}</dd>
            <dt>{{ copy.quality.deterministicScore }}</dt>
            <dd>{{ scoreText(quality.data_quality_score) }}</dd>
            <dt>{{ copy.quality.vlmScore }}</dt>
            <dd>{{ scoreText(quality.task_success_score) }}</dd>
            <template
                v-for="(value, name) in quality.per_attribute_scores"
                :key="name"
            >
                <dt>{{ String(name).replaceAll('_', ' ') }}</dt>
                <dd>{{ Math.round(value * 100) }}</dd>
            </template>
        </dl>
        <h3>{{ copy.quality.executionFactors }}</h3>
        <dl v-if="quality.execution_factors">
            <template v-for="name in executionFactorNames" :key="name">
                <dt>{{ executionFactorLabel(name) }}</dt>
                <dd>
                    {{ executionFactorText(quality.execution_factors[name]) }}
                </dd>
            </template>
        </dl>
        <p v-else>{{ copy.quality.notRecorded }}</p>
        <h3>{{ copy.quality.issuesFound(quality.findings.length) }}</h3>
        <p v-if="quality.findings.length === 0">
            {{ copy.quality.noFindings }}
        </p>
        <ul v-else>
            <li
                v-for="(finding, index) in quality.findings"
                :key="`${finding.code}-${finding.message}`"
            >
                <Button
                    type="link"
                    size="small"
                    @click="() => selectFinding(finding, index)"
                >
                    {{ findingText(finding) }}
                </Button>
            </li>
        </ul>
        <div class="review-basis">
            <h3>{{ copy.review.basisTitle }}</h3>
            <p>{{ copy.review.basisHint }}</p>
            <p v-if="basisLoading">{{ copy.review.basisLoading }}</p>
            <Alert
                v-else-if="basisError"
                type="warning"
                :title="copy.review.basisUnavailable"
                :description="basisError"
            />
            <template v-else>
                <p v-if="basisRows.length === 0">
                    {{ copy.review.noBasisEvents }}
                </p>
                <ul v-else class="basis-list">
                    <li v-for="row in basisRows" :key="row.key">
                        <Checkbox
                            :checked="
                                row.eventId ? basisChecked(row.eventId) : false
                            "
                            :disabled="row.legacy || pending"
                            @change="
                                row.eventId
                                    ? toggleBasis(row.eventId, $event)
                                    : undefined
                            "
                        >
                            {{ row.label }}
                        </Checkbox>
                        <small>{{ row.detail }}</small>
                    </li>
                </ul>
                <small v-if="selectedBasisCount">
                    {{ copy.review.selectedBasisCount(selectedBasisCount) }}
                </small>
            </template>
        </div>
        <div
            v-if="stage === 'pending' || stage === 'verified'"
            class="review-actions"
        >
            <Button
                v-if="stage === 'pending'"
                :disabled="pending"
                @click="emit('review', 'verify')"
            >
                {{ copy.review.verify }}
            </Button>
            <Button
                v-else
                :disabled="pending"
                @click="emit('review', 'approve')"
            >
                {{ copy.review.approve }}
            </Button>
            <Button
                :disabled="pending"
                danger
                @click="emit('review', 'reject')"
            >
                {{ copy.review.reject }}
            </Button>
        </div>
        <p v-else>
            {{
                stage === 'approved'
                    ? copy.review.stageApproved
                    : copy.review.stageRejected
            }}
        </p>
        <p v-if="entries.length === 0">{{ copy.review.neverReviewed }}</p>
        <div v-else>
            <h3>{{ copy.review.trail }}</h3>
            <div
                v-for="entry in entries"
                :key="`${entry.label}-${entry.decision.at}`"
                class="review-entry"
            >
                <p>
                    <strong>{{ entry.label }}</strong>
                    {{
                        entry.decision.actor.anonymous
                            ? copy.review.anonymous
                            : entry.decision.actor.name ||
                              entry.decision.actor.email ||
                              entry.decision.actor.uuid
                    }}
                    <small>{{
                        new Date(entry.decision.at).toLocaleString()
                    }}</small>
                    <em v-if="entry.decision.note">{{
                        entry.decision.note
                    }}</em>
                </p>
                <div class="decision-trace">
                    <p>
                        <strong>{{ copy.review.basisEvents }}</strong
                        >:
                        <template v-if="entry.decision.basis_events?.length">
                            <span
                                v-for="basis in entry.decision.basis_events"
                                :key="basis.event_id"
                                class="trace-item"
                            >
                                {{ basis.code }} · {{ basis.summary }}
                                <small>{{ basis.event_id }}</small>
                            </span>
                        </template>
                        <span v-else>{{ basisEmptyText(entry.decision) }}</span>
                    </p>
                    <p>
                        <strong>{{ copy.review.producerSnapshots }}</strong
                        >:
                        <template
                            v-if="entry.decision.producer_snapshots?.length"
                        >
                            <span
                                v-for="(snapshot, index) in entry.decision
                                    .producer_snapshots"
                                :key="`${snapshot.source}-${snapshot.name ?? 'none'}-${index}`"
                                class="trace-item"
                            >
                                {{ producerVersionText(snapshot) }}
                            </span>
                        </template>
                        <span v-else>{{ copy.review.notRecorded }}</span>
                    </p>
                    <p>
                        <strong>{{ copy.review.vlmSnapshot }}</strong
                        >: {{ vlmText(entry.decision.vlm_snapshot) }}
                    </p>
                    <p>
                        <strong>{{ copy.review.effectiveStatus }}</strong
                        >: {{ effectiveStatusText(entry.decision) }}
                    </p>
                    <p>
                        <strong>{{ copy.review.gateDenialReasons }}</strong
                        >: {{ gateReasonsText(entry.decision) }}
                    </p>
                </div>
            </div>
            <small v-if="quality.review?.manual">{{
                copy.review.directHint
            }}</small>
        </div>
        <div class="review-cost">
            <h3>{{ copy.cost.perEpisode }}</h3>
            <template v-if="quality.cost">
                <p>
                    <strong>{{ copy.cost.tokens }}</strong
                    >: {{ quality.cost.input_tokens }} in /
                    {{ quality.cost.output_tokens }} out
                </p>
                <p>
                    <strong>{{ copy.cost.images }}</strong
                    >: {{ quality.cost.image_count }} ·
                    <strong>{{ copy.cost.duration }}</strong
                    >: {{ quality.cost.duration_seconds }}s
                </p>
                <p>
                    <strong>{{ copy.cost.unitPrice }}</strong
                    >: {{ quality.cost.input_price_per_million }} /
                    {{ quality.cost.output_price_per_million }}
                </p>
                <p>
                    <strong>{{ copy.cost.total }}</strong
                    >: {{ quality.cost.cost }}
                    <em
                        >(
                        {{
                            quality.cost.cost_source === 'measured'
                                ? copy.cost.measured
                                : quality.cost.cost_source === 'estimated'
                                  ? copy.cost.estimatedTag
                                  : copy.cost.unrecorded
                        }}
                        )</em
                    >
                </p>
            </template>
            <p v-else>{{ copy.cost.unrecorded }}</p>
        </div>
    </section>
</template>

<script setup lang="ts">
import { Alert, Button, Checkbox } from 'antdv-next';
import { computed } from 'vue';
import {
    isLegacyView,
    type EpisodeQualityResult,
    type ExecutionFactorName,
    type ExecutionFactorValue,
    type FilterStageId,
    type NormalizedEventEntry,
    type QualityFinding,
    type ReviewAction,
    type ReviewProducerSnapshot,
    type ReviewVlmSnapshot,
    type StageDecision,
} from '../../api';
import type { Translation } from '../../i18n';
import type { EvidenceSelection } from './evidenceSelection';
import { selectionFromQualityFinding } from './evidenceSelection';

const props = withDefaults(
    defineProps<{
        copy: Translation;
        quality: EpisodeQualityResult;
        pending: boolean;
        requiresRerun?: boolean;
        basisEvents?: NormalizedEventEntry[];
        basisEventIds?: string[];
        basisLoading?: boolean;
        basisError?: string | null;
        syncWarning?: string | null;
    }>(),
    {
        basisEvents: () => [],
        basisEventIds: () => [],
        basisLoading: false,
        basisError: null,
        syncWarning: null,
    },
);
const emit = defineEmits<{
    review: [action: ReviewAction];
    open: [stage: FilterStageId];
    select: [selection: EvidenceSelection];
    'update:basisEventIds': [ids: string[]];
}>();

function selectFinding(finding: QualityFinding, index: number) {
    const selection = selectionFromQualityFinding(finding, index);
    emit('select', selection);
    if (selection.stageId) emit('open', selection.stageId);
}
const stage = computed(() => props.quality.review?.stage ?? 'pending');
const entries = computed(() => {
    const result: { label: string; decision: StageDecision }[] = [];
    const review = props.quality.review;
    if (review?.verification) {
        result.push({
            label:
                review.verification.action === 'reject'
                    ? props.copy.review.rejectedAtVerification
                    : props.copy.review.verifiedBy,
            decision: review.verification,
        });
    }
    if (review?.approval) {
        result.push({
            label:
                review.approval.action === 'reject'
                    ? props.copy.review.rejectedAtApproval
                    : props.copy.review.approvedBy,
            decision: review.approval,
        });
    }
    if (review?.manual) {
        result.push({
            label:
                review.manual.action === 'reject'
                    ? props.copy.review.stageRejected
                    : props.copy.review.decidedDirectly,
            decision: review.manual,
        });
    }
    return result;
});

interface BasisRow {
    key: string;
    eventId: string | null;
    label: string;
    detail: string;
    legacy: boolean;
}

const basisRows = computed<BasisRow[]>(() =>
    (props.basisEvents ?? []).map((entry, index) => {
        const event = entry.event;
        if (isLegacyView(event)) {
            const original = event.original;
            const text =
                typeof original.message === 'string'
                    ? original.message
                    : typeof original.code === 'string'
                      ? original.code
                      : props.copy.review.legacyNotCitable;
            return {
                key: `legacy-${index}`,
                eventId: null,
                label: text,
                detail: props.copy.review.legacyNotCitable,
                legacy: true,
            };
        }
        return {
            key: event.event_id,
            eventId: event.event_id,
            label: `${event.code} · ${event.summary}`,
            detail: `${event.producer.name} ${event.producer.version}`,
            legacy: false,
        };
    }),
);

function basisChecked(eventId: string): boolean {
    return (props.basisEventIds ?? []).includes(eventId);
}

function toggleBasis(eventId: string, changeEvent: unknown) {
    const checked = Boolean(
        (changeEvent as { target?: { checked?: boolean } } | null)?.target
            ?.checked,
    );
    const current = props.basisEventIds ?? [];
    const next = checked
        ? current.includes(eventId)
            ? current
            : [...current, eventId]
        : current.filter((id) => id !== eventId);
    emit('update:basisEventIds', next);
}

const selectedBasisCount = computed(() => (props.basisEventIds ?? []).length);

function basisEmptyText(decision: StageDecision): string {
    if (decision.basis_events?.length) return '';
    if (decision.basis_event_ids?.length)
        return decision.basis_event_ids.join(', ');
    if (decision.basis_event_ids !== undefined)
        return props.copy.review.noBasisCited;
    return props.copy.review.notRecorded;
}

function producerSourceLabel(snapshot: ReviewProducerSnapshot): string {
    return snapshot.source === 'label_timeline'
        ? props.copy.review.sourceLabelTimeline
        : props.copy.review.sourceAuditEvent;
}

function modelValue(
    kind: string | null | undefined,
    value: string | null | undefined,
): string {
    if (value) return value;
    return kind === 'deterministic'
        ? props.copy.review.notApplicable
        : props.copy.review.notRecorded;
}

function producerVersionText(snapshot: ReviewProducerSnapshot): string {
    const parts = [
        `${producerSourceLabel(snapshot)}: ${snapshot.name ?? props.copy.review.notRecorded} ${snapshot.version ?? props.copy.review.notRecorded}`,
        `${props.copy.review.modelName} ${modelValue(snapshot.kind, snapshot.model_name)}`,
        `${props.copy.review.modelVersion} ${modelValue(snapshot.kind, snapshot.model_version)}`,
        `${props.copy.review.promptVersion} ${modelValue(snapshot.kind, snapshot.prompt_version)}`,
    ];
    return parts.join(' · ');
}

function vlmText(snapshot: ReviewVlmSnapshot | null | undefined): string {
    if (snapshot === undefined) return props.copy.review.notRecorded;
    if (snapshot === null) return props.copy.review.notApplicable;
    const parts = [
        `${props.copy.review.provider} ${snapshot.provider ?? props.copy.review.notRecorded}`,
        `${props.copy.review.modelName} ${snapshot.model ?? props.copy.review.notRecorded}`,
        `${props.copy.review.modelVersion} ${snapshot.model_version ?? props.copy.review.notRecorded}`,
        `${props.copy.review.promptVersion} ${snapshot.prompt_version ?? props.copy.review.notRecorded}`,
    ];
    return parts.join(' · ');
}

function effectiveStatusText(decision: StageDecision): string {
    if (
        decision.effective_status === undefined ||
        decision.effective_status === null
    ) {
        return props.copy.review.notRecorded;
    }
    return props.copy.status[decision.effective_status];
}

function gateReasonsText(decision: StageDecision): string {
    if (decision.gate_denial_reasons === undefined)
        return props.copy.review.notRecorded;
    if (decision.gate_denial_reasons.length === 0)
        return props.copy.review.noneRecorded;
    return decision.gate_denial_reasons.join('; ');
}

const executionFactorNames: ExecutionFactorName[] = [
    'cleanliness',
    'steadiness',
    'efficiency',
];

function executionFactorLabel(factor: ExecutionFactorName): string {
    return props.copy.quality[factor];
}

function executionFactorText(factor: ExecutionFactorValue): string {
    if (factor.value !== null) return String(Math.round(factor.value * 100));
    return factor.limitation || props.copy.quality.unavailable;
}

function scoreText(value: number | null): string {
    return value === null
        ? props.copy.quality.notEvaluated
        : String(Math.round(value * 100));
}

function findingText(finding: QualityFinding): string {
    if (finding.message) return finding.message;
    return (
        props.copy.quality.findingMessages[
            finding.code as keyof typeof props.copy.quality.findingMessages
        ] ?? finding.code
    );
}
</script>

<style scoped>
.review-panel {
    display: flex;
    flex-direction: column;
    gap: 12px;
    min-width: 0;
    color: #1f2937;
    font-size: 13px;
    overflow-wrap: anywhere;
}
.review-panel ul {
    margin: 0;
    padding-left: 18px;
}
.review-panel li {
    min-width: 0;
}
.review-panel :deep(.ant-btn-link) {
    display: inline-flex;
    height: auto;
    max-width: 100%;
    padding: 2px 0;
    text-align: left;
    white-space: normal;
    overflow-wrap: anywhere;
}
.review-panel > p {
    margin: 0;
    color: #475569;
    font-size: 12px;
    line-height: 1.5;
}
.review-panel h3 {
    margin: 8px 0 0;
    color: #1f2937;
    font-size: 13px;
    font-weight: 650;
    line-height: 1.4;
}
.review-panel dl {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 0;
    margin: 0;
    overflow: hidden;
    border: 1px solid #eef1f6;
    border-radius: 10px;
    background: #ffffff;
}
.review-panel dt {
    padding: 7px 10px;
    border-top: 1px solid #eef1f6;
    background: #f8fafc;
    color: #64748b;
    font-size: 12px;
    line-height: 1.4;
}
.review-panel dd {
    margin: 0;
    padding: 7px 10px;
    border-top: 1px solid #eef1f6;
    color: #111827;
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    text-align: right;
    overflow-wrap: anywhere;
}
.review-panel dt:first-child,
.review-panel dd:nth-child(2) {
    border-top: 0;
}
.review-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    padding-top: 2px;
}
.review-basis,
.review-cost {
    display: flex;
    flex-direction: column;
    gap: 8px;
    margin: 0;
    padding: 12px;
    border: 1px solid #e6e9f0;
    border-radius: 10px;
    background: #fbfcfe;
}
.review-basis h3,
.review-cost h3 {
    margin: 0;
}
.review-basis p,
.review-cost p {
    margin: 0;
    font-size: 12px;
    line-height: 1.5;
}
.basis-list {
    display: flex;
    flex-direction: column;
    gap: 6px;
    margin: 0;
    padding: 0;
    list-style: none;
}
.basis-list li {
    display: flex;
    flex-direction: column;
    gap: 2px;
    margin: 0;
    padding: 8px;
    border: 1px solid #eef1f6;
    border-radius: 8px;
    background: #ffffff;
}
.basis-list small {
    color: #6b7280;
    font-size: 11px;
}
.review-panel > small {
    color: #6b7280;
    font-size: 11px;
}
.review-entry {
    margin-bottom: 10px;
    padding: 10px 12px;
    border: 1px solid #eef1f6;
    border-radius: 10px;
    background: #ffffff;
}
.review-entry > p {
    margin: 0 0 6px;
    font-size: 12px;
    line-height: 1.5;
}
.review-entry > p small {
    display: block;
    margin-top: 2px;
    color: #6b7280;
    font-size: 11px;
}
.review-entry em {
    display: block;
    margin-top: 4px;
    color: #475569;
    font-style: normal;
}
.decision-trace {
    display: flex;
    flex-direction: column;
    gap: 4px;
    padding-left: 10px;
    border-left: 2px solid #e6e9f0;
}
.decision-trace p {
    margin: 0;
    color: #475569;
    font-size: 12px;
    line-height: 1.5;
}
.trace-item {
    display: inline-block;
    margin: 2px 4px 0 0;
    padding: 2px 6px;
    border-radius: 6px;
    background: #f1f5f9;
    font-size: 11px;
}
.trace-item small {
    display: block;
    color: #94a3b8;
    font-size: 10px;
}
</style>
