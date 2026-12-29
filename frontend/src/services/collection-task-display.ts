import type { CollectionTaskRow } from 'src/services/queries/collection-task';

export type TaskFilterCategory = 'all' | 'active' | 'inspectable' | 'failed';

export interface CollectionTaskStat {
    key: TaskFilterCategory;
    label: string;
    count: number;
}

export interface StatusMeta {
    label: string;
    color: string;
    progressColor: string;
}

export interface DatasetStatusMeta {
    label: string;
    color: string;
}

const ACTIVE_STATUSES = ['uploading', 'validating', 'processing'];

export const SOURCE_OPTIONS = [
    { label: '视频加工', value: 'video_pipeline' },
    { label: '真机遥操作', value: 'teleop' },
    { label: '手持夹爪（UMI）', value: 'umi' },
    { label: '动捕与数据手套', value: 'mocap' },
    { label: '仿真合成数据', value: 'simulation' },
    { label: '开源数据集接入', value: 'open_dataset' },
    { label: '多模态对齐', value: 'alignment' },
    { label: '上传文件夹', value: 'upload' },
    { label: '服务器路径', value: 'server_path' },
];

const STATUS_META: Record<string, StatusMeta> = {
    uploading: {
        label: '上传中',
        color: 'blue',
        progressColor: '#0F62FE',
    },
    validating: {
        label: '校验中',
        color: 'blue',
        progressColor: '#0F62FE',
    },
    processing: {
        label: '处理中',
        color: 'blue',
        progressColor: '#0F62FE',
    },
    ready: { label: '已完成', color: 'green', progressColor: '#52c41a' },
    failed: { label: '失败', color: 'red', progressColor: '#ff4d4f' },
    paused: { label: '已暂停', color: 'orange', progressColor: '#faad14' },
    cancelled: { label: '已取消', color: 'default', progressColor: '#8c8c8c' },
    draft: { label: '草稿', color: 'default', progressColor: '#8c8c8c' },
};

const DATASET_META: Record<string, DatasetStatusMeta> = {
    ready: { label: '数据集就绪', color: 'green' },
    draft: { label: '草稿', color: 'orange' },
};

export function isActiveStatus(status: string) {
    return ACTIVE_STATUSES.includes(status);
}

export function sourceLabel(value: string) {
    return (
        SOURCE_OPTIONS.find((option) => option.value === value)?.label ?? value
    );
}

export function statusMeta(task: CollectionTaskRow): StatusMeta {
    const base = STATUS_META[task.status];
    if (isActiveStatus(task.status) && base) {
        return {
            ...base,
            label: `${base.label} ${Math.round(task.progress)}%`,
        };
    }
    return (
        base ?? {
            label: task.status,
            color: 'default',
            progressColor: '#0F62FE',
        }
    );
}

export function datasetMeta(status: string): DatasetStatusMeta {
    return DATASET_META[status] ?? { label: status, color: 'default' };
}

export function qualityBlockedReason(task: CollectionTaskRow) {
    if (task.status === 'failed') {
        return task.error || '任务执行失败，数据集尚未就绪';
    }
    if (task.datasetStatus === 'draft') {
        return '数据集仍为草稿，校验通过后才开放质检';
    }
    return '数据集尚未就绪，暂不可质检';
}
