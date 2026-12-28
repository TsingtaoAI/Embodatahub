import { createApp, h } from 'vue';
import {
    legacyDatasetContextWarning,
    readHostContext,
    useHostBridge,
} from '../src/composables/useHostBridge';

test('reads current and stable dataset context query parameters', () => {
    expect(
        readHostContext(
            '?page=quality&dataset=%2Fdata&datasetId=dataset-id&taskId=task-id&projectUuid=abc&projectName=Demo&lang=zh',
        ),
    ).toEqual({
        page: 'quality',
        dataset: '/data',
        datasetId: 'dataset-id',
        taskId: 'task-id',
        projectUuid: 'abc',
        projectName: 'Demo',
        language: 'zh',
    });
});

test('keeps old host links readable without stable identifiers', () => {
    const context = readHostContext('?page=import&dataset=%2Fdata');
    expect(context).toMatchObject({
        page: 'import',
        dataset: '/data',
        datasetId: null,
        taskId: null,
    });
    expect(legacyDatasetContextWarning(context)).toBeNull();
});

test('explains when a legacy quality link has no stable dataset identifier', () => {
    const context = readHostContext('?dataset=%2Fdata&projectUuid=project-id');
    expect(legacyDatasetContextWarning(context)).toContain(
        '请从项目数据集列表重新打开质检页面',
    );
    expect(
        legacyDatasetContextWarning(
            readHostContext('?datasetId=dataset-id&dataset=%2Fold'),
        ),
    ).toBeNull();
});

test('responds to the host origin and removes the listener on unmount', () => {
    const host = document.createElement('div');
    document.body.append(host);
    const app = createApp({
        setup() {
            useHostBridge();
            return () => h('div');
        },
    });
    app.mount(host);
    const source = { postMessage: vi.fn() };
    window.dispatchEvent(
        new MessageEvent('message', {
            data: { type: 'rds-parent-origin' },
            origin: 'https://example.test',
            source: source as unknown as Window,
        }),
    );
    expect(source.postMessage).toHaveBeenCalledWith(
        { type: 'rds-ready' },
        { targetOrigin: 'https://example.test' },
    );
    app.unmount();
    window.dispatchEvent(
        new MessageEvent('message', {
            data: { type: 'rds-parent-origin' },
            origin: 'https://example.test',
            source: source as unknown as Window,
        }),
    );
    expect(source.postMessage).toHaveBeenCalledTimes(1);
    host.remove();
});
