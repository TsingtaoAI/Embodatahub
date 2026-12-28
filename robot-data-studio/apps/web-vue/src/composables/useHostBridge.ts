import { onMounted, onUnmounted } from 'vue';

export interface HostContext {
    page: string | null;
    dataset: string;
    datasetId: string | null;
    taskId: string | null;
    projectUuid: string | null;
    projectName: string;
    language: 'zh' | 'en' | null;
}

export function readHostContext(search: string): HostContext {
    const parameters = new URLSearchParams(search);
    const language = parameters.get('lang');
    return {
        page: parameters.get('page'),
        dataset: parameters.get('dataset') ?? '',
        datasetId: parameters.get('datasetId'),
        taskId: parameters.get('taskId'),
        projectUuid: parameters.get('projectUuid'),
        projectName: parameters.get('projectName') ?? '',
        language: language === 'zh' || language === 'en' ? language : null,
    };
}

export function legacyDatasetContextWarning(
    context: HostContext,
): string | null {
    if (context.taskId || context.datasetId) return null;
    if (context.page && context.page !== 'quality') return null;
    if (!context.dataset && !context.projectUuid) return null;
    return '此旧链接没有稳定的数据集或采集任务标识。请从项目数据集列表重新打开质检页面。';
}

export function useHostBridge() {
    function handleMessage(event: MessageEvent) {
        if (event.data?.type !== 'rds-parent-origin' || !event.source) return;
        if (!('postMessage' in event.source)) return;
        (event.source as Window).postMessage(
            { type: 'rds-ready' },
            { targetOrigin: event.origin },
        );
    }

    onMounted(() => {
        window.addEventListener('message', handleMessage);
    });
    onUnmounted(() => {
        window.removeEventListener('message', handleMessage);
    });
}
