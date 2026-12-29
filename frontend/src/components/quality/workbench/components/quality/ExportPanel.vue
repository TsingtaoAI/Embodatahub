<template>
    <section class="export-panel tool-card">
        <header class="tool-card-head">
            <h3>{{ copy.exportPanel.title }}</h3>
            <p>{{ copy.exportPanel.hint }}</p>
        </header>
        <div class="tool-fields">
            <div class="tool-field">
                <span class="field-label">{{ copy.exportPanel.format }}</span>
                <Select
                    class="field-control"
                    :value="format"
                    :options="formatOptions"
                    :aria-label="copy.exportPanel.format"
                    @update:value="emit('update:format', String($event))"
                />
            </div>
            <div class="tool-field">
                <span class="field-label">{{
                    copy.exportPanel.outputFolder
                }}</span>
                <Input
                    :value="outputDir"
                    :placeholder="copy.exportPanel.outputPlaceholder"
                    :aria-label="copy.exportPanel.outputFolder"
                    @update:value="emit('update:outputDir', $event)"
                />
            </div>
            <div class="tool-field">
                <span class="field-label">{{ copy.exportPanel.scope }}</span>
                <Select
                    class="field-control"
                    :value="scope"
                    :options="scopeOptions"
                    :aria-label="copy.exportPanel.scope"
                    @update:value="emit('update:scope', $event as ExportScope)"
                />
            </div>
        </div>
        <div class="tool-footer">
            <div class="tool-count" aria-live="polite">
                <span
                    >{{ copy.exportPanel.exportingCount }}:
                    <strong>{{ count }}</strong></span
                >
                <small>{{
                    copy.exportPanel.scopeCount(count, checkedCount)
                }}</small>
            </div>
            <div class="tool-actions">
                <Button
                    type="primary"
                    :disabled="!count"
                    :loading="pending"
                    @click="emit('export')"
                >
                    {{ copy.exportPanel.exportCount(count) }}
                </Button>
                <div class="montage-action">
                    <Button
                        :disabled="montageDisabled"
                        :loading="montagePending"
                        @click="emit('montage')"
                    >
                        {{ copy.exportPanel.montage }}
                    </Button>
                    <small>{{ copy.exportPanel.montageHint }}</small>
                </div>
            </div>
        </div>
        <div v-if="montageUrl" class="montage">
            <span>{{ copy.exportPanel.montageReady }}</span>
            <video
                :src="montageUrl"
                :aria-label="copy.exportPanel.montageReady"
                controls
                preload="metadata"
            />
            <a :href="montageUrl" download>{{
                copy.exportPanel.montageDownload
            }}</a>
        </div>
    </section>
</template>

<script setup lang="ts">
import { Button, Input, Select } from 'antdv-next';
import { computed } from 'vue';
import type { FormatInfo } from '../../api';
import type { ExportScope } from '../../composables/useDatasetExport';
import type { Translation } from '../../i18n';

const props = defineProps<{
    copy: Translation;
    formats: FormatInfo[];
    format: string;
    outputDir: string;
    scope: ExportScope;
    count: number;
    checkedCount: number;
    cleaningReady: boolean;
    pending: boolean;
    montagePending: boolean;
    montageDisabled: boolean;
    montageUrl: string | null;
}>();
const emit = defineEmits<{
    'update:format': [value: string];
    'update:outputDir': [value: string];
    'update:scope': [value: ExportScope];
    export: [];
    montage: [];
}>();

const formatOptions = computed(() =>
    props.formats.map((item) => ({ value: item.id, label: item.label })),
);

const scopeOptions = computed(() => [
    { value: 'selected', label: props.copy.exportPanel.selectedEpisode },
    { value: 'all', label: props.copy.exportPanel.allEpisodes },
    { value: 'filtered', label: props.copy.exportPanel.filteredEpisodes },
    { value: 'checked', label: props.copy.exportPanel.checkedEpisodes },
    {
        value: 'status_passed',
        label: props.copy.exportPanel.passedEpisodes,
        disabled: !props.cleaningReady,
    },
    {
        value: 'status_review',
        label: props.copy.exportPanel.reviewEpisodes,
        disabled: !props.cleaningReady,
    },
    {
        value: 'status_excluded',
        label: props.copy.exportPanel.excludedEpisodes,
        disabled: !props.cleaningReady,
    },
]);
</script>

<style scoped>
.tool-card {
    display: flex;
    flex-wrap: wrap;
    align-items: flex-end;
    gap: 12px;
    min-width: 0;
    padding: 12px 18px;
    border-bottom: 1px solid #dee2e6;
    background: #f3f4f6;
}
.tool-card-head {
    display: none;
}
.tool-fields {
    display: flex;
    flex: 1 1 520px;
    flex-wrap: wrap;
    align-items: flex-end;
    gap: 10px 12px;
    min-width: 0;
}
.tool-field {
    display: flex;
    flex: 1 1 150px;
    flex-direction: column;
    gap: 5px;
    min-width: 0;
}
.field-label {
    color: #868e96;
    font-size: 11px;
    font-weight: 850;
    line-height: 1.3;
}
.field-control {
    width: 100%;
}
.tool-footer {
    display: flex;
    flex: 1 1 100%;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 10px 12px;
}
.tool-count {
    display: flex;
    flex-direction: column;
    gap: 1px;
    min-width: 96px;
    padding: 5px 9px;
    border: 1px solid #dee2e6;
    border-radius: 6px;
    background: #ffffff;
    color: #495057;
    font-size: 11px;
    line-height: 1.35;
}
.tool-count small {
    color: #868e96;
    font-size: 10px;
}
.tool-actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
}
.montage-action {
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
}
.montage-action small {
    max-width: 280px;
    color: #868e96;
    font-size: 10px;
    line-height: 1.35;
}
.montage {
    display: grid;
    flex: 1 1 100%;
    gap: 8px;
    padding: 10px 12px;
    border: 1px solid #dee2e6;
    border-radius: 7px;
    background: #ffffff;
    font-size: 12px;
}
.montage video {
    width: min(100%, 640px);
    border-radius: 8px;
    background: #0f172a;
}
.montage a {
    color: #1677ff;
    font-size: 12px;
}
</style>
