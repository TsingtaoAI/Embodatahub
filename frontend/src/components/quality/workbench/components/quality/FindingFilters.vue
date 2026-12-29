<template>
    <section class="filter-box">
        <h3 class="filter-box-title">{{ copy.filters.filters }}</h3>
        <div class="filter-rows">
            <div
                v-for="filter in filters"
                :key="filter.code"
                class="filter-row"
                :class="{
                    'is-disabled': !configured(filter.code) || !cleaningReady,
                }"
            >
                <div class="filter-row-main">
                    <input
                        type="checkbox"
                        class="filter-check"
                        :aria-label="copy.filters[filter.label]"
                        :checked="selected.includes(filter.code)"
                        :disabled="!configured(filter.code) || !cleaningReady"
                        @change="toggle(filter.code, $event)"
                    />
                    <button
                        v-if="filter.stage"
                        type="button"
                        class="filter-link"
                        @click="emit('open', filter.stage!)"
                    >
                        {{ copy.filters[filter.label] }}
                    </button>
                    <span v-else class="filter-link filter-name">{{
                        copy.filters[filter.label]
                    }}</span>
                </div>
                <small class="filter-count">{{ badge(filter.code) }}</small>
            </div>
        </div>
    </section>
</template>

<script setup lang="ts">
import type { FilterStageId } from '../../api';
import type { Translation } from '../../i18n';

interface FindingFilter {
    code: string;
    label: keyof Translation['filters'];
    stage?: FilterStageId;
}

const props = withDefaults(
    defineProps<{
        copy: Translation;
        selected: string[];
        kinematicsConfigured: boolean;
        vlmEnabled: boolean;
        cleaningReady?: boolean;
        counts?: Partial<Record<string, number>>;
    }>(),
    { cleaningReady: true },
);
const emit = defineEmits<{
    'update:selected': [value: string[]];
    open: [stage: FilterStageId];
}>();

const filters: FindingFilter[] = [
    { code: 'visual_quality', label: 'visualQuality', stage: 'visual_quality' },
    { code: 'sudden_change', label: 'suddenChange', stage: 'sudden_change' },
    {
        code: 'state_action_alignment',
        label: 'stateActionAlignment',
        stage: 'state_action_alignment',
    },
    { code: 'extreme_value', label: 'extremeValue', stage: 'extreme_value' },
    {
        code: 'metadata_completeness',
        label: 'metadataCompleteness',
        stage: 'metadata_completeness',
    },
    {
        code: 'kinematic_consistency',
        label: 'kinematicConsistency',
        stage: 'kinematic_consistency',
    },
    { code: 'vlm_failed', label: 'taskVlmValidity' },
    {
        code: 'orientation_alignment',
        label: 'orientationAlignment',
        stage: 'orientation_alignment',
    },
    {
        code: 'multimodal_alignment',
        label: 'multimodalAlignment',
        stage: 'multimodal_alignment',
    },
];

function configured(code: string) {
    if (code === 'kinematic_consistency') return props.kinematicsConfigured;
    if (code === 'orientation_alignment') return false;
    if (code === 'vlm_failed') return props.vlmEnabled;
    return true;
}

function badge(code: string) {
    if (!props.cleaningReady) return props.copy.dataset.notRun;
    if (!configured(code)) return props.copy.filters.notConfigured;
    return String(props.counts?.[code] ?? 0);
}

function toggle(code: string, event: Event) {
    const checked = (event.target as HTMLInputElement).checked;
    emit(
        'update:selected',
        checked
            ? [...props.selected, code]
            : props.selected.filter((item) => item !== code),
    );
}
</script>

<style scoped>
.filter-box {
    display: flex;
    flex-direction: column;
    gap: 7px;
    min-width: 0;
    padding: 0 2px;
    color: #868e96;
    font-size: 11px;
}
.filter-box-title {
    margin: 0;
    color: #343a40;
    font-size: 11px;
    font-weight: 850;
    line-height: 1.4;
}
.filter-rows {
    display: flex;
    flex-direction: column;
    gap: 2px;
}
.filter-row {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    align-items: center;
    gap: 5px;
    min-width: 0;
    padding: 2px 0;
}
.filter-row-main {
    display: flex;
    align-items: center;
    gap: 7px;
    min-width: 0;
}
.filter-check {
    flex: 0 0 auto;
    width: 13px;
    height: 13px;
    margin: 0;
    accent-color: #1976d2;
    cursor: pointer;
}
.filter-check:disabled {
    cursor: not-allowed;
}
.filter-link {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    padding: 0;
    border: 0;
    background: transparent;
    color: #495057;
    font-size: 11px;
    font-weight: 650;
    line-height: 1.5;
    text-align: left;
    text-overflow: ellipsis;
    white-space: nowrap;
}
button.filter-link {
    cursor: pointer;
}
button.filter-link:hover {
    color: #212529;
}
.filter-row.is-disabled .filter-link {
    color: #adb5bd;
    cursor: not-allowed;
}
.filter-count {
    flex: 0 0 auto;
    min-width: 22px;
    padding: 2px 6px;
    border: 1px solid #dee2e6;
    border-radius: 999px;
    background: #f0f2f5;
    color: #495057;
    font-size: 10px;
    font-weight: 600;
    line-height: 1.2;
    text-align: center;
}
</style>
