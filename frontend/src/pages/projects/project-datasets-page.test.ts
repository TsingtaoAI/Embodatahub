import { MESSAGES } from 'src/i18n/messages';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createApp, defineComponent, h, nextTick } from 'vue';
import { createI18n } from 'vue-i18n';
import ProjectDatasetsPage from './project-datasets-page.vue';

const api = vi.hoisted(() => ({
    getProject: vi.fn(),
    getDatasetsByProject: vi.fn(),
    getCollectionTasksByProject: vi.fn(),
    getArchiveBundles: vi.fn(),
    getDatasetProvenance: vi.fn(),
    getProjectCosts: vi.fn(),
    downloadArchiveBundle: vi.fn(),
}));

vi.mock('vue-router', () => ({
    useRouter: () => ({ push: vi.fn() }),
}));
vi.mock('src/hooks/router-hooks', () => ({
    useProjectUUID: () => ({ value: 'project-1' }),
}));
vi.mock('src/services/queries/project', () => ({
    getProject: api.getProject,
}));
vi.mock('src/services/queries/rds', () => api);

const WrapperStub = defineComponent({
    inheritAttrs: false,
    setup(_props, { slots, attrs }) {
        return () => h('div', attrs, slots.default?.());
    },
});

const SelectStub = defineComponent({
    props: {
        label: { type: String, default: '' },
        modelValue: { type: String, default: '' },
        options: { type: Array, default: () => [] },
    },
    emits: ['update:modelValue'],
    setup(props, { emit }) {
        return () =>
            h('label', [
                props.label,
                h(
                    'select',
                    {
                        'aria-label': props.label,
                        value: props.modelValue,
                        onChange: (event: Event) =>
                            emit(
                                'update:modelValue',
                                (event.target as HTMLSelectElement).value,
                            ),
                    },
                    (
                        props.options as Array<{ label: string; value: string }>
                    ).map((option) =>
                        h('option', { value: option.value }, option.label),
                    ),
                ),
            ]);
    },
});

const InputStub = defineComponent({
    props: { label: String, modelValue: String },
    emits: ['update:modelValue'],
    setup(props, { emit }) {
        return () =>
            h('label', [
                props.label,
                h('input', {
                    'aria-label': props.label,
                    value: props.modelValue,
                    onInput: (event: Event) =>
                        emit(
                            'update:modelValue',
                            (event.target as HTMLInputElement).value,
                        ),
                }),
            ]);
    },
});

const TableStub = defineComponent({
    props: {
        rows: { type: Array, default: () => [] },
        columns: { type: Array, default: () => [] },
    },
    setup(props, { slots }) {
        return () =>
            h(
                'div',
                { class: 'table-stub' },
                (props.rows as Array<Record<string, unknown>>).map((row) =>
                    h(
                        'div',
                        { class: 'row-stub' },
                        (props.columns as Array<Record<string, unknown>>).map(
                            (column) => {
                                const name = String(column.name);
                                const slot = slots[`body-cell-${name}`];
                                if (slot) return slot({ row });
                                const field = column.field;
                                const value =
                                    typeof field === 'function'
                                        ? (
                                              field as (
                                                  value: typeof row,
                                              ) => unknown
                                          )(row)
                                        : row[String(field)];
                                return h('span', String(value ?? ''));
                            },
                        ),
                    ),
                ),
            );
    },
});

const ButtonStub = defineComponent({
    props: { label: String },
    setup(props, { attrs, slots }) {
        return () => h('button', attrs, props.label ?? slots.default?.());
    },
});

const BadgeStub = defineComponent({
    props: { label: String },
    setup(props) {
        return () => h('span', { class: 'badge-stub' }, props.label);
    },
});

const components = [
    'q-dialog',
    'q-card',
    'q-card-section',
    'q-separator',
    'q-banner',
    'q-space',
    'q-list',
    'q-item',
    'q-item-section',
    'q-item-label',
    'q-td',
    'q-icon',
    'q-spinner',
    'q-tooltip',
];

function mountPage() {
    const host = document.createElement('div');
    document.body.append(host);
    const app = createApp(ProjectDatasetsPage);
    const messages = Object.fromEntries(
        Object.entries(MESSAGES).map(([key, pair]) => [key, pair[1]]),
    );
    app.use(
        createI18n({
            legacy: false,
            locale: 'en-US',
            messages: { 'en-US': messages },
        }),
    );
    app.component('q-select', SelectStub);
    app.component('q-input', InputStub);
    app.component('q-table', TableStub);
    app.component('q-btn', ButtonStub);
    app.component('q-badge', BadgeStub);
    for (const component of components) app.component(component, WrapperStub);
    app.directive('close-popup', {});
    app.mount(host);
    return {
        host,
        unmount: () => {
            app.unmount();
            host.remove();
        },
    };
}

async function settle() {
    await Promise.resolve();
    await nextTick();
    await Promise.resolve();
    await nextTick();
}

const dataset = {
    uuid: 'dataset-1',
    name: 'Kitchen robot',
    format: 'lerobot',
    source: 'real',
    origin: 'real',
    authorizationGrade: 'real_only',
    excludedEpisodeCount: 1,
    totalEpisodes: 2,
    totalFrames: 100,
    fps: 10,
    robotType: 'arm',
    passedCount: 1,
    reviewCount: 0,
    excludedCount: 0,
    unscoredCount: 0,
    createdAt: new Date('2026-01-01T00:00:00Z'),
};

describe('project dataset evidence and costs', () => {
    const mounted: Array<{ unmount: () => void }> = [];

    beforeEach(() => {
        vi.clearAllMocks();
        api.getProject.mockResolvedValue({ name: 'Project one' });
        api.getDatasetsByProject.mockResolvedValue([dataset]);
        api.getCollectionTasksByProject.mockResolvedValue([]);
        api.getArchiveBundles.mockResolvedValue([
            {
                bundleId: 'dataset-1~0',
                datasetUuid: 'dataset-1',
                episodeIndex: 0,
                status: 'complete',
                archiveStatus: 'archived',
                bundleRef: 'archive/bundle.json',
                bundleSha256: 'a'.repeat(64),
                missingMembers: [],
                error: null,
            },
            {
                bundleId: 'dataset-1~1',
                datasetUuid: 'dataset-1',
                episodeIndex: 1,
                status: 'incomplete',
                archiveStatus: 'failed',
                bundleRef: null,
                bundleSha256: null,
                missingMembers: ['provenance'],
                error: null,
            },
        ]);
        api.getDatasetProvenance.mockResolvedValue({
            datasetUuid: 'dataset-1',
            authorizationGrade: 'real_only',
            excludedEpisodeCount: 1,
            episodes: [
                {
                    episodeIndex: 0,
                    origin: 'real',
                    provenanceRef: 'provenance/ep-0.json',
                    provenanceSha256: 'b'.repeat(64),
                    fidelityValue: 0.91,
                    fidelityStatus: 'recorded',
                    fidelityReason: null,
                    provenanceStatus: 'recorded',
                    signals: [
                        {
                            signal: 'observation.arm_pose',
                            source: 'real',
                            derivation: 'measured from robot state',
                            reference: 'provenance/ep-0.json',
                        },
                    ],
                },
            ],
        });
        api.getProjectCosts.mockResolvedValue({
            projectUuid: 'project-1',
            authorizationGrade: 'real_only',
            episodes: [
                {
                    datasetUuid: 'dataset-1',
                    episodeIndex: 0,
                    cost: 0.2,
                    costSource: 'measured',
                },
                {
                    datasetUuid: 'dataset-1',
                    episodeIndex: 1,
                    cost: 0.3,
                    costSource: 'estimated',
                },
                {
                    datasetUuid: 'dataset-1',
                    episodeIndex: 2,
                    cost: null,
                    costSource: 'unrecorded',
                },
            ],
            totals: {
                projectTotal: 0.5,
                measured: 0.2,
                estimated: 0.3,
                unrecordedCount: 1,
            },
            calibrationStatus: 'uncalibrated',
            calibrationErrorMargin: null,
            budgetEvents: [
                {
                    event: 'paused',
                    estimate: 1.2,
                    budget: 1,
                    at: '2026-01-01T00:00:00Z',
                },
                {
                    event: 'continued',
                    estimate: 1.2,
                    actor: { name: 'Reviewer' },
                    accepted_at: '2026-01-01T00:05:00Z',
                },
            ],
        });
    });

    afterEach(() => {
        mounted.splice(0).forEach((entry) => entry.unmount());
        document.body.innerHTML = '';
    });

    it('applies source, fidelity and grade filters and shows provenance and unavailable archive reasons', async () => {
        const page = mountPage();
        mounted.push(page);
        await settle();

        const selects = page.host.querySelectorAll('select');
        const filterValues = ['real', 'recorded', 'real_only'];
        for (const [index, value] of filterValues.entries()) {
            const select = selects[index] as HTMLSelectElement;
            select.value = value;
            select.dispatchEvent(new Event('change', { bubbles: true }));
            await settle();
        }
        expect(api.getDatasetsByProject).toHaveBeenLastCalledWith(
            'project-1',
            expect.objectContaining({
                source: 'real',
                fidelityStatus: 'recorded',
                grade: 'real_only',
            }),
        );
        expect(page.host.textContent).toContain('Policy excluded 1 episodes');

        const evidenceButton = [...page.host.querySelectorAll('button')].find(
            (button) => button.textContent === 'Evidence details',
        );
        expect(evidenceButton).toBeDefined();
        evidenceButton?.click();
        await settle();

        expect(api.getDatasetProvenance).toHaveBeenCalledWith('dataset-1', {
            grade: 'real_only',
            source: 'real',
            fidelityStatus: 'recorded',
        });
        expect(page.host.textContent).toContain('observation.arm_pose');
        expect(page.host.textContent).toContain('measured from robot state');
        expect(page.host.textContent).toContain('Missing members: provenance');
        expect(page.host.textContent).toContain('Incomplete');
        const downloadButtons = [
            ...page.host.querySelectorAll('button'),
        ].filter((button) => button.textContent === 'Download ZIP');
        expect(downloadButtons).toHaveLength(1);
    });

    it('shows measured, estimated, unrecorded, uncalibrated and budget event states', async () => {
        const page = mountPage();
        mounted.push(page);
        await settle();

        expect(page.host.textContent).toContain('0.50000000');
        expect(page.host.textContent).toContain('Measured');
        expect(page.host.textContent).toContain('Estimated');
        expect(page.host.textContent).toContain('Not recorded');
        expect(page.host.textContent).toContain('Uncalibrated');
        expect(page.host.textContent).toContain('Over budget, run paused');
        expect(page.host.textContent).toContain('Continuation accepted');
        expect(page.host.textContent).not.toContain('0.00000000');
    });

    it('shows collection task state and keeps Draft datasets out of quality review', async () => {
        api.getCollectionTasksByProject.mockResolvedValue([
            {
                taskUuid: 'task-draft',
                name: 'Road run',
                sourceType: 'upload',
                status: 'uploading',
                progress: 42,
                datasetUuid: 'dataset-draft',
                datasetStatus: 'draft',
            },
        ]);
        const page = mountPage();
        mounted.push(page);
        await settle();
        expect(api.getCollectionTasksByProject).toHaveBeenCalledWith(
            'project-1',
        );
        expect(page.host.textContent).toContain('Road run');
        expect(page.host.textContent).toContain('42%');
        expect(page.host.textContent).toContain('Draft，暂不可质检');
        expect(page.host.textContent).not.toContain('打开质检');
    });
});
