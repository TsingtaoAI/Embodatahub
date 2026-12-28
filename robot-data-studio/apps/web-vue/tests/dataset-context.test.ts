import { VueQueryPlugin } from '@tanstack/vue-query';
import { createApp, h, nextTick, ref } from 'vue';
import {
    loadCollectionTaskContext,
    loadDatasetContext,
} from '../src/api/datasets';
import RobotDataStudio from '../src/RobotDataStudio.vue';

vi.mock('../src/api/datasets', () => ({
    loadCollectionTaskContext: vi.fn(),
    loadDatasetContext: vi.fn(),
}));

vi.mock('../src/pages/QualityPage.vue', () => ({
    default: {
        props: ['project'],
        template: '<div class="quality-context">{{ project?.id }}</div>',
    },
}));

async function settle() {
    for (let index = 0; index < 8; index += 1) {
        await new Promise((resolve) => setTimeout(resolve, 0));
    }
}

function mount(props: { datasetId?: string | null; taskId?: string | null }) {
    const host = document.createElement('div');
    document.body.append(host);
    const app = createApp(RobotDataStudio, {
        ...props,
        initialPage: 'quality',
    });
    app.use(VueQueryPlugin);
    app.mount(host);
    return { app, host };
}

beforeEach(() => {
    Object.defineProperty(window, 'matchMedia', {
        configurable: true,
        value: vi.fn().mockReturnValue({
            matches: false,
            addListener: vi.fn(),
            removeListener: vi.fn(),
            addEventListener: vi.fn(),
            removeEventListener: vi.fn(),
        }),
    });
});

test('opens a stable dataset context on direct access', async () => {
    vi.mocked(loadDatasetContext).mockResolvedValue({
        id: 'dataset-uuid',
    } as never);
    const { app, host } = mount({ datasetId: 'dataset-uuid' });

    await settle();

    expect(loadDatasetContext).toHaveBeenCalledWith('dataset-uuid');
    expect(host.querySelector('.quality-context')?.textContent).toBe(
        'dataset-uuid',
    );
    app.unmount();
    host.remove();
});

test('loads a task context and replaces old panels with a not-found state', async () => {
    vi.mocked(loadCollectionTaskContext).mockResolvedValue({
        id: 'task-dataset',
    } as never);
    const taskId = ref('task-uuid');
    const host = document.createElement('div');
    document.body.append(host);
    const app = createApp({
        setup: () => () =>
            h(RobotDataStudio, {
                taskId: taskId.value,
                initialPage: 'quality',
            }),
    });
    app.use(VueQueryPlugin);
    app.mount(host);

    await settle();
    expect(loadCollectionTaskContext).toHaveBeenCalledWith('task-uuid');
    expect(host.querySelector('.quality-context')?.textContent).toBe(
        'task-dataset',
    );

    vi.mocked(loadCollectionTaskContext).mockRejectedValueOnce(
        Object.assign(new Error('Dataset missing'), { status: 404 }),
    );
    taskId.value = 'unknown-task';
    await nextTick();
    await settle();
    expect(host.textContent).toContain('Dataset not found');
    expect(host.querySelector('.quality-context')).toBeNull();
    app.unmount();
    host.remove();
});
