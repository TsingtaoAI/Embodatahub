<template>
    <section class="scan-page">
        <header class="scan-header">
            <div class="scan-heading">
                <h1>{{ copy.scan.title }}</h1>
                <p class="scan-guide">{{ copy.scan.description }}</p>
            </div>
            <form class="scan-form" @submit.prevent="submitScan">
                <PathPicker
                    v-model="path"
                    :copy="copy"
                    :label="copy.scan.rootPath"
                />
                <Button
                    class="scan-submit"
                    html-type="submit"
                    type="primary"
                    size="large"
                    :disabled="!path.trim()"
                    :loading="scan.isPending.value"
                >
                    {{ copy.scan.runScan }}
                </Button>
            </form>
        </header>

        <Alert
            v-if="scan.error.value"
            type="error"
            show-icon
            :title="scan.error.value.message"
        />

        <template v-if="scan.data.value">
            <div class="scan-stats">
                <div class="stat-tile">
                    <Statistic
                        :title="copy.scan.datasets"
                        :value="scan.data.value.dataset_count"
                    />
                </div>
                <div class="stat-tile">
                    <Statistic
                        :title="copy.scan.unmapped"
                        :value="scan.data.value.unmapped_count"
                    />
                </div>
                <div class="stat-tile">
                    <Statistic
                        :title="copy.scan.totalSize"
                        :value="formatBytes(scan.data.value.total_size_bytes)"
                    />
                </div>
                <div class="stat-tile stat-tile-time">
                    <Statistic
                        :title="copy.scan.scannedAt"
                        :value="formatScannedAt(scan.data.value.scanned_at)"
                    />
                </div>
            </div>

            <Alert
                v-if="scan.data.value.unmapped_count"
                type="info"
                show-icon
                :title="copy.scan.unmappedHint"
            />
            <Alert
                v-if="scan.data.value.truncated"
                type="warning"
                show-icon
                :title="copy.scan.truncated"
            />

            <Card class="results-card" :title="copy.scan.datasets">
                <template #extra>
                    <Button
                        :disabled="scan.data.value.datasets.length === 0"
                        @click="download"
                    >
                        {{ copy.scan.exportCsv }}
                    </Button>
                </template>
                <Empty
                    v-if="scan.data.value.datasets.length === 0"
                    :description="copy.scan.empty"
                />
                <ScanResultsTable
                    v-else
                    :rows="scan.data.value.datasets"
                    :copy="copy"
                    @fieldmap="emit('fieldmap', $event)"
                    @import="emit('import', $event)"
                />
            </Card>
        </template>
    </section>
</template>
<script setup lang="ts">
import { useMutation } from '@tanstack/vue-query';
import { Alert, Button, Card, Empty, Statistic } from 'antdv-next';
import { ref } from 'vue';
import { scanDatasets } from '../api';
import PathPicker from '../components/PathPicker.vue';
import ScanResultsTable from '../components/scan/ScanResultsTable.vue';
import type { Translation } from '../i18n';
import { downloadCsv, formatBytes, toCsv } from '../utils/scan';

defineProps<{ copy: Translation }>();
const emit = defineEmits<{
    fieldmap: [path: string];
    import: [path: string];
}>();
const path = ref('');
const scan = useMutation({
    mutationFn: (value: string) => scanDatasets(value),
});
function submitScan() {
    if (path.value.trim()) {
        scan.mutate(path.value);
    }
}

function formatScannedAt(value: string) {
    return value.replace('T', ' ').replace(/\+00:00$/, ' UTC');
}

function download() {
    const rows = scan.data.value?.datasets ?? [];
    downloadCsv('robot-data-scan.csv', toCsv(rows));
}
</script>
<style scoped>
.scan-page {
    --s-border: #e6e9f0;
    --s-text: #1f2937;
    --s-muted: #6b7280;
    --s-primary: #1677ff;
    display: flex;
    flex-direction: column;
    gap: 16px;
    min-width: 0;
    padding: 20px 4px 32px;
    color: var(--s-text);
}
.scan-header {
    display: flex;
    flex-direction: column;
    gap: 18px;
    padding: 22px 24px;
    border: 1px solid var(--s-border);
    border-radius: 16px;
    background: linear-gradient(135deg, #ffffff 0%, #f7faff 100%);
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
}
.scan-heading {
    position: relative;
    padding-left: 14px;
}
.scan-heading::before {
    content: '';
    position: absolute;
    top: 4px;
    bottom: 4px;
    left: 0;
    width: 4px;
    border-radius: 4px;
    background: var(--s-primary);
}
.scan-heading h1 {
    margin: 0;
    font-size: 22px;
    font-weight: 650;
    letter-spacing: -0.01em;
    line-height: 1.35;
}
.scan-guide {
    margin: 6px 0 0;
    color: var(--s-muted);
    font-size: 13px;
    line-height: 1.6;
}
.scan-form {
    display: flex;
    align-items: end;
    gap: 10px;
    padding-top: 16px;
    border-top: 1px dashed var(--s-border);
}
.scan-form :deep(.path-picker) {
    flex: 1;
    min-width: 0;
    align-items: end;
    gap: 10px;
}
.scan-form :deep(.path-picker label) {
    flex: 1;
    min-width: 0;
    gap: 8px;
}
.scan-form :deep(.path-picker label > span) {
    color: var(--s-muted);
    font-size: 12px;
    font-weight: 600;
}
.scan-form :deep(input),
.scan-form :deep(.path-picker button),
.scan-submit {
    height: 40px;
    border-radius: 8px;
}
.scan-submit {
    padding: 0 22px;
    font-weight: 600;
}
.scan-stats {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr)) minmax(220px, 1.4fr);
    gap: 12px;
}
.stat-tile {
    padding: 14px 18px;
    border: 1px solid var(--s-border);
    border-radius: 12px;
    background: #ffffff;
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03);
}
.stat-tile :deep(.ant-statistic-title) {
    color: var(--s-muted);
    font-size: 12px;
    font-weight: 600;
}
.stat-tile :deep(.ant-statistic-content) {
    color: var(--s-text);
    font-size: 22px;
    font-weight: 650;
}
.stat-tile-time :deep(.ant-statistic-content) {
    font-size: 16px;
    font-variant-numeric: tabular-nums;
}
.results-card {
    border: 1px solid var(--s-border);
    border-radius: 14px;
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03);
}
.results-card :deep(.ant-card-head) {
    min-height: 52px;
    border-bottom: 1px solid var(--s-border);
}
.results-card :deep(.ant-card-head-title) {
    font-size: 14px;
    font-weight: 650;
}
@media (max-width: 960px) {
    .scan-stats {
        grid-template-columns: repeat(2, minmax(0, 1fr));
    }
}
</style>
