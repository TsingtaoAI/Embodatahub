<template>
    <Table
        class="scan-table"
        :columns="columns"
        :data-source="rows"
        :pagination="false"
        size="medium"
        row-key="path"
    >
        <template #bodyCell="{ column, record }">
            <template v-if="column.key === 'name'">
                <div class="cell-name">
                    <strong>{{ record.name }}</strong>
                    <small>{{ record.path }}</small>
                </div>
            </template>
            <template v-else-if="column.key === 'format'">
                <Tag :color="record.kind === 'dataset' ? 'blue' : 'orange'">
                    {{
                        record.kind === 'dataset'
                            ? (record.format_label ?? record.format)
                            : copy.scan.unmapped
                    }}
                </Tag>
            </template>
            <template v-else-if="column.key === 'size'">{{
                formatBytes(record.size_bytes)
            }}</template>
            <template v-else-if="column.key === 'episodes'">{{
                record.total_episodes ?? '—'
            }}</template>
            <template v-else-if="column.key === 'frames'">{{
                record.total_frames ?? '—'
            }}</template>
            <template v-else-if="column.key === 'duration'">
                {{
                    record.duration_seconds == null
                        ? '—'
                        : `${record.duration_seconds}s`
                }}
            </template>
            <template v-else-if="column.key === 'fps'">{{
                record.fps ?? '—'
            }}</template>
            <template v-else-if="column.key === 'cameras'">{{
                record.video_keys.join(', ') || '—'
            }}</template>
            <template v-else-if="column.key === 'actions'">
                <Button type="link" size="small" @click="() => openRow(record)">
                    {{
                        record.kind === 'dataset'
                            ? copy.scan.importDataset
                            : copy.scan.configureFieldMap
                    }}
                </Button>
            </template>
        </template>
    </Table>
</template>

<script setup lang="ts">
import { Button, Table, Tag } from 'antdv-next';
import { computed } from 'vue';
import type { ScannedDataset } from '../../api';
import type { Translation } from '../../i18n';
import { formatBytes } from '../../utils/scan';

const props = defineProps<{ rows: ScannedDataset[]; copy: Translation }>();
const emit = defineEmits<{
    fieldmap: [path: string];
    import: [path: string];
}>();

const columns = computed(() => {
    const labels = props.copy.scan;
    return [
        { title: labels.name, key: 'name', width: 240 },
        { title: labels.format, key: 'format', width: 150 },
        { title: labels.size, key: 'size', width: 85, align: 'right' as const },
        {
            title: labels.episodes,
            key: 'episodes',
            width: 68,
            align: 'right' as const,
        },
        {
            title: labels.frames,
            key: 'frames',
            width: 68,
            align: 'right' as const,
        },
        {
            title: labels.duration,
            key: 'duration',
            width: 80,
            align: 'right' as const,
        },
        { title: labels.fps, key: 'fps', width: 68, align: 'right' as const },
        { title: labels.cameras, key: 'cameras', width: 90 },
        {
            title: labels.actions,
            key: 'actions',
            width: 120,
            align: 'right' as const,
        },
    ];
});

function openRow(row: ScannedDataset) {
    if (row.kind === 'dataset') {
        emit('import', row.path);
    } else {
        emit('fieldmap', row.path);
    }
}
</script>

<style scoped>
.scan-table {
    overflow-x: auto;
}
.scan-table :deep(.ant-table) {
    min-width: 969px;
}
.scan-table :deep(.ant-table-thead > tr > th) {
    background: #f8fafc;
    border-bottom: 1px solid #e6e9f0;
    color: #4b5563;
    font-size: 12px;
    font-weight: 650;
}
.scan-table :deep(.ant-table-tbody > tr > td) {
    border-bottom: 1px solid #f1f3f7;
    padding: 12px 14px;
    font-variant-numeric: tabular-nums;
}
.scan-table :deep(.ant-table-tbody > tr:hover > td) {
    background: #f5f9ff;
}
.cell-name {
    display: flex;
    flex-direction: column;
    gap: 3px;
    min-width: 0;
}
.cell-name strong {
    color: #111827;
    font-size: 13px;
    font-weight: 650;
    overflow-wrap: anywhere;
}
.cell-name small {
    color: #868e96;
    font-size: 11px;
    line-height: 1.4;
    overflow-wrap: anywhere;
}
</style>
