<template>
    <Table
        class="tasks-table"
        row-key="taskUuid"
        :columns="columns"
        :data-source="tasks"
        :pagination="false"
        :loading="loading"
        :scroll="{ x: 980 }"
    >
        <template #bodyCell="{ column, record }">
            <template v-if="column.key === 'task'">
                <div class="task-name">{{ record.name }}</div>
                <div class="task-uuid">
                    {{ String(record.taskUuid).slice(0, 8) }}
                </div>
                <div
                    v-if="record.status === 'failed' && record.error"
                    class="task-error"
                >
                    {{ record.error }}
                </div>
            </template>
            <template v-else-if="column.key === 'projectName'">
                <span class="project-name">{{ record.projectName }}</span>
            </template>
            <template v-else-if="column.key === 'sourceType'">
                <Tag variant="outlined" class="source-tag">
                    {{ sourceLabel(record.sourceType) }}
                </Tag>
            </template>
            <template v-else-if="column.key === 'datasetStatus'">
                <Tag :color="datasetMeta(record.datasetStatus).color">
                    {{ datasetMeta(record.datasetStatus).label }}
                </Tag>
            </template>
            <template v-else-if="column.key === 'status'">
                <div class="status-cell">
                    <Tag :color="statusMeta(record).color">
                        {{ statusMeta(record).label }}
                    </Tag>
                    <Progress
                        v-if="isActiveStatus(record.status)"
                        class="status-progress"
                        :percent="Math.round(record.progress)"
                        size="small"
                        :show-info="false"
                        status="active"
                        :stroke-color="statusMeta(record).progressColor"
                    />
                </div>
            </template>
            <template v-else-if="column.key === 'actions'">
                <Button
                    v-if="record.datasetStatus === 'ready'"
                    type="primary"
                    size="small"
                    @click="emit('open-quality', record)"
                >
                    打开质检
                </Button>
                <Tooltip v-else :title="qualityBlockedReason(record)">
                    <span class="muted-text">质检未开放</span>
                </Tooltip>
            </template>
        </template>
    </Table>
</template>

<script setup lang="ts">
import type { TableProps } from 'antdv-next';
import { Button, Progress, Table, Tag, Tooltip } from 'antdv-next';
import {
    datasetMeta,
    isActiveStatus,
    qualityBlockedReason,
    sourceLabel,
    statusMeta,
} from 'src/services/collection-task-display';
import type { CollectionTaskRow } from 'src/services/queries/collection-task';

defineProps<{
    tasks: CollectionTaskRow[];
    loading: boolean;
}>();

const emit = defineEmits<{
    'open-quality': [task: CollectionTaskRow];
}>();

const columns: NonNullable<TableProps<CollectionTaskRow>['columns']> = [
    {
        title: '任务',
        key: 'task',
        dataIndex: 'name',
        width: 260,
        sorter: (left, right) => left.name.localeCompare(right.name),
    },
    {
        title: '所属项目',
        key: 'projectName',
        dataIndex: 'projectName',
        width: 170,
        defaultSortOrder: 'ascend',
        sorter: (left, right) =>
            left.projectName.localeCompare(right.projectName),
    },
    {
        title: '采集来源',
        key: 'sourceType',
        dataIndex: 'sourceType',
        width: 160,
        sorter: (left, right) =>
            sourceLabel(left.sourceType).localeCompare(
                sourceLabel(right.sourceType),
            ),
    },
    {
        title: '数据集',
        key: 'datasetStatus',
        dataIndex: 'datasetStatus',
        width: 130,
        sorter: (left, right) =>
            left.datasetStatus.localeCompare(right.datasetStatus),
    },
    {
        title: '任务状态',
        key: 'status',
        dataIndex: 'status',
        width: 200,
        sorter: (left, right) => left.status.localeCompare(right.status),
    },
    {
        title: '操作',
        key: 'actions',
        width: 130,
        fixed: 'right',
    },
];
</script>

<style scoped>
.tasks-table :deep(.ant-table-thead > tr > th) {
    background: #fafafa;
    color: #646a73;
    font-size: 12px;
    font-weight: 600;
    white-space: nowrap;
}

.tasks-table :deep(.ant-table-tbody > tr > td) {
    vertical-align: top;
    padding-top: 14px;
    padding-bottom: 14px;
}

.task-name {
    font-weight: 500;
    color: #1f2329;
    word-break: break-word;
}

.task-uuid {
    margin-top: 2px;
    font-family: monospace;
    font-size: 12px;
    color: #8f959e;
}

.task-error {
    margin-top: 6px;
    font-size: 12px;
    line-height: 1.4;
    color: #ff4d4f;
    word-break: break-word;
}

.project-name {
    color: #3c4043;
    word-break: break-word;
}

.source-tag {
    border-radius: 6px;
}

.status-cell {
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 4px;
}

.status-progress {
    width: 150px;
    margin: 0;
}

.muted-text {
    font-size: 12px;
    color: #8f959e;
}
</style>
