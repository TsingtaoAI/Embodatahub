<template>
    <section class="rules-panel">
        <header class="panel-head">
            <h3>{{ copy.cleaningRules.title }}</h3>
        </header>
        <fieldset class="rules-group">
            <legend class="group-title">{{ copy.filters.filters }}</legend>
            <div
                v-for="stage in stages"
                :key="stage"
                class="rule"
                :class="{
                    'rule-off': !enabled.includes(stage),
                    'rule-blocked': blocked(stage),
                }"
            >
                <div class="rule-head filter-row-main">
                    <input
                        type="checkbox"
                        class="rule-check"
                        :aria-label="label(stage, copy)"
                        :checked="enabled.includes(stage)"
                        :disabled="blocked(stage)"
                        @change="updateStage(stage, $event, enabled)"
                    />
                    <span class="rule-label">{{ label(stage, copy) }}</span>
                    <button
                        type="button"
                        class="rule-expand"
                        :class="{ expanded: expandedStage === stage }"
                        :aria-label="`${expandedStage === stage ? 'Collapse' : 'Expand'} ${label(stage, copy)} weight`"
                        :aria-expanded="expandedStage === stage"
                        @click="toggleStageWeight(stage)"
                    >
                        <span aria-hidden="true">▸</span>
                    </button>
                    <small class="rule-weight-badge"
                        >{{ (weights[stage] ?? 1).toFixed(2) }}x</small
                    >
                </div>
                <div
                    v-show="expandedStage === stage"
                    class="filter-weight-panel"
                >
                    <input
                        type="range"
                        class="rule-range"
                        min="0.25"
                        max="3"
                        step="0.25"
                        :value="weights[stage]"
                        :aria-label="label(stage, copy)"
                        @input="
                            emit(
                                'update:weight',
                                stage,
                                Number(
                                    ($event.target as HTMLInputElement).value,
                                ),
                            )
                        "
                    />
                </div>
            </div>
        </fieldset>
        <fieldset class="rules-group">
            <legend class="group-title execution-head">
                <span>{{ copy.quality.executionFactorWeights }}</span>
                <button
                    type="button"
                    class="rule-expand"
                    :class="{ expanded: executionOpen }"
                    :aria-expanded="executionOpen"
                    aria-label="Toggle execution factor weights"
                    @click="executionOpen = !executionOpen"
                >
                    <span aria-hidden="true">▸</span>
                </button>
            </legend>
            <div v-show="executionOpen" class="execution-list">
                <div
                    v-for="factor in executionFactors"
                    :key="factor"
                    class="rule"
                >
                    <div class="rule-head">
                        <label class="rule-label">{{
                            factorLabel(factor, copy)
                        }}</label>
                        <span class="rule-weight-badge">{{
                            executionWeights[factor]
                        }}</span>
                    </div>
                    <div class="filter-weight-panel">
                        <input
                            type="range"
                            class="rule-range"
                            min="0.25"
                            max="3"
                            step="0.25"
                            :value="executionWeights[factor]"
                            :aria-label="factorLabel(factor, copy)"
                            @input="
                                emit(
                                    'update:executionWeight',
                                    factor,
                                    Number(
                                        ($event.target as HTMLInputElement)
                                            .value,
                                    ),
                                )
                            "
                        />
                    </div>
                </div>
            </div>
        </fieldset>
    </section>
</template>

<script setup lang="ts">
import { ref } from 'vue';
import type { ExecutionFactorName, FilterStageId } from '../../api';
import type { Translation } from '../../i18n';

const props = defineProps<{
    copy: Translation;
    enabled: FilterStageId[];
    weights: Record<string, number>;
    executionWeights: Record<ExecutionFactorName, number>;
    kinematicsConfigured: boolean;
}>();
const emit = defineEmits<{
    'update:enabled': [value: FilterStageId[]];
    'update:weight': [stage: FilterStageId, value: number];
    'update:executionWeight': [factor: ExecutionFactorName, value: number];
}>();
const expandedStage = ref<FilterStageId | null>(null);
const executionOpen = ref(false);

const stages: FilterStageId[] = [
    'visual_quality',
    'sudden_change',
    'state_action_alignment',
    'extreme_value',
    'kinematic_consistency',
    'orientation_alignment',
    'metadata_completeness',
    'multimodal_alignment',
];
const executionFactors: ExecutionFactorName[] = [
    'cleanliness',
    'steadiness',
    'efficiency',
];

function toggleStageWeight(stage: FilterStageId) {
    expandedStage.value = expandedStage.value === stage ? null : stage;
}

function blocked(stage: FilterStageId) {
    return (
        stage === 'orientation_alignment' ||
        (stage === 'kinematic_consistency' && !props.kinematicsConfigured)
    );
}

function updateStage(
    stage: FilterStageId,
    event: Event,
    enabled: FilterStageId[],
) {
    const checked = (event.target as HTMLInputElement).checked;
    emit(
        'update:enabled',
        checked
            ? [...enabled, stage]
            : enabled.filter((item) => item !== stage),
    );
}

function label(stage: FilterStageId, copy: Translation) {
    const labels: Record<FilterStageId, string> = {
        visual_quality: copy.filters.visualQuality,
        sudden_change: copy.filters.suddenChange,
        state_action_alignment: copy.filters.stateActionAlignment,
        extreme_value: copy.filters.extremeValue,
        kinematic_consistency: copy.filters.kinematicConsistency,
        orientation_alignment: copy.filters.orientationAlignment,
        metadata_completeness: copy.filters.metadataCompleteness,
        multimodal_alignment: copy.filters.multimodalAlignment,
    };
    return labels[stage];
}

function factorLabel(factor: ExecutionFactorName, copy: Translation) {
    const labels: Record<ExecutionFactorName, string> = {
        cleanliness: copy.quality.cleanliness,
        steadiness: copy.quality.steadiness,
        efficiency: copy.quality.efficiency,
    };
    return labels[factor];
}
</script>

<style scoped>
.rules-panel {
    display: flex;
    flex-direction: column;
    gap: 8px;
    min-width: 0;
    padding: 8px 2px 0;
    border-top: 1px solid #dee2e6;
    color: #868e96;
    font-size: 11px;
}
.panel-head h3 {
    margin: 0;
    color: #343a40;
    font-size: 11px;
    font-weight: 850;
    line-height: 1.4;
}
.rules-group {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
    margin: 0;
    padding: 0;
    border: 0;
}
.rules-group + .rules-group {
    padding-top: 8px;
    border-top: 1px solid #e9ecef;
}
.group-title {
    margin: 0 0 2px;
    padding: 0;
    color: #343a40;
    font-size: 11px;
    font-weight: 850;
    line-height: 1.4;
}
.execution-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
}
.rule {
    display: flex;
    flex-direction: column;
    gap: 3px;
    padding: 2px 0;
}
.rule-head {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr) auto auto;
    align-items: center;
    gap: 7px;
    min-width: 0;
}
.execution-list .rule-head {
    grid-template-columns: minmax(0, 1fr) auto;
}
.rule-check {
    flex: 0 0 auto;
    width: 13px;
    height: 13px;
    margin: 0;
    accent-color: #1976d2;
    cursor: pointer;
}
.rule-label {
    min-width: 0;
    overflow: hidden;
    color: #495057;
    font-size: 11px;
    font-weight: 650;
    line-height: 1.5;
    text-overflow: ellipsis;
    white-space: nowrap;
}
.rule-off .rule-label {
    color: #adb5bd;
}
.rule-blocked {
    opacity: 0.7;
}
.rule-blocked .rule-check {
    cursor: not-allowed;
}
.rule-expand {
    display: grid;
    flex: 0 0 auto;
    width: 18px;
    height: 18px;
    place-items: center;
    padding: 0;
    border: 0;
    border-radius: 4px;
    background: transparent;
    color: #868e96;
    cursor: pointer;
}
.rule-expand:hover {
    background: #e3f2fd;
    color: #212529;
}
.rule-expand span {
    display: block;
    font-size: 10px;
    transition: transform 0.15s ease;
}
.rule-expand.expanded span {
    transform: rotate(90deg);
}
.rule-weight-badge {
    flex: 0 0 auto;
    min-width: 34px;
    padding: 1px 5px;
    border: 1px solid #dee2e6;
    border-radius: 999px;
    background: #f0f2f5;
    color: #495057;
    font-size: 10px;
    font-variant-numeric: tabular-nums;
    text-align: center;
}
.filter-weight-panel {
    padding-left: 20px;
}
.rule-range {
    width: 100%;
    height: 14px;
    margin: 0;
    accent-color: #1976d2;
    cursor: pointer;
}
</style>
