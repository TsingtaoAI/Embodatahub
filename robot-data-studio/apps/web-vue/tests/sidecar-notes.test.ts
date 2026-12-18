import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query';
import { createApp, defineComponent, h, nextTick, ref } from 'vue';
import type {
    SidecarIssue,
    SidecarNote,
    SidecarNotesResponse,
} from '../src/api';
import SidecarNotesPanel from '../src/components/quality/SidecarNotesPanel.vue';
import {
    datasetSidecarNotesQueryKey,
    episodeSidecarNotesQueryKey,
    useSidecarNotes,
} from '../src/composables/useSidecarNotes';
import { translations } from '../src/i18n';

if (!window.matchMedia) {
    Object.defineProperty(window, 'matchMedia', {
        writable: true,
        value: vi.fn().mockImplementation((query: string) => ({
            matches: false,
            media: query,
            onchange: null,
            addListener: vi.fn(),
            removeListener: vi.fn(),
            addEventListener: vi.fn(),
            removeEventListener: vi.fn(),
            dispatchEvent: vi.fn(),
        })),
    });
}

async function waitForUpdates() {
    for (let index = 0; index < 20; index += 1) {
        await new Promise((resolve) => setTimeout(resolve, 10));
        await nextTick();
    }
}

function note(overrides: Partial<SidecarNote> = {}): SidecarNote {
    return {
        source_path: 'notes.md',
        source_sha256: 'a'.repeat(64),
        scope: 'dataset',
        episode_index: null,
        format: 'md',
        text: 'note text',
        frame: null,
        start_seconds: null,
        end_seconds: null,
        camera: null,
        extra_fields: {},
        ...overrides,
    };
}

function issue(overrides: Partial<SidecarIssue> = {}): SidecarIssue {
    return {
        source_path: 'notes.json',
        reason: 'invalid JSON',
        line: null,
        ...overrides,
    };
}

function jsonResponse(
    body: SidecarNotesResponse | Record<string, string>,
    status = 200,
) {
    return new Response(JSON.stringify(body), {
        status,
        headers: { 'content-type': 'application/json' },
    });
}

test('requests both read endpoints and keeps project/episode query results independent', async () => {
    const requestedUrls: string[] = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        requestedUrls.push(url);
        if (url.endsWith('/api/projects/project-a/sidecar-notes')) {
            return jsonResponse({
                notes: [note({ text: 'dataset-a', source_path: 'notes.md' })],
                issues: [],
            });
        }
        if (url.endsWith('/api/projects/project-b/sidecar-notes')) {
            return jsonResponse({
                notes: [note({ text: 'dataset-b', source_path: 'notes.md' })],
                issues: [],
            });
        }
        if (url.endsWith('/api/projects/project-a/episodes/0/sidecar-notes')) {
            return jsonResponse({
                notes: [
                    note({
                        text: 'episode-a0',
                        scope: 'episode',
                        episode_index: 0,
                        source_path: 'notes/episode_000000.json',
                        format: 'json',
                    }),
                ],
                issues: [],
            });
        }
        if (url.endsWith('/api/projects/project-a/episodes/1/sidecar-notes')) {
            return jsonResponse({
                notes: [
                    note({
                        text: 'episode-a1',
                        scope: 'episode',
                        episode_index: 1,
                        source_path: 'notes/episode_000001.json',
                        format: 'json',
                    }),
                ],
                issues: [],
            });
        }
        if (url.endsWith('/api/projects/project-b/episodes/1/sidecar-notes')) {
            return jsonResponse({
                notes: [
                    note({
                        text: 'episode-b1',
                        scope: 'episode',
                        episode_index: 1,
                        source_path: 'notes/episode_000001.json',
                        format: 'json',
                    }),
                ],
                issues: [],
            });
        }
        return jsonResponse({ detail: 'unexpected request' }, 500);
    });
    vi.stubGlobal('fetch', fetchMock);

    const projectId = ref<string | null>('project-a');
    const episodeIndex = ref<number | null>(0);
    let notes!: ReturnType<typeof useSidecarNotes>;
    const Host = defineComponent({
        setup() {
            notes = useSidecarNotes(projectId, episodeIndex);
            return () => h('div');
        },
    });
    const queryClient = new QueryClient({
        defaultOptions: { queries: { retry: false } },
    });
    const host = document.createElement('div');
    document.body.append(host);
    const app = createApp(Host);
    app.use(VueQueryPlugin, { queryClient });
    app.mount(host);
    await waitForUpdates();

    expect(requestedUrls).toEqual(
        expect.arrayContaining([
            '/api/projects/project-a/sidecar-notes',
            '/api/projects/project-a/episodes/0/sidecar-notes',
        ]),
    );
    expect(notes.notes.value.map((item) => item.text)).toEqual([
        'dataset-a',
        'episode-a0',
    ]);
    expect(datasetSidecarNotesQueryKey('project-a')).not.toEqual(
        episodeSidecarNotesQueryKey('project-a', 0),
    );
    expect(episodeSidecarNotesQueryKey('project-a', 0)).not.toEqual(
        episodeSidecarNotesQueryKey('project-a', 1),
    );
    expect(
        queryClient.getQueryCache().find({
            queryKey: datasetSidecarNotesQueryKey('project-a'),
        }),
    ).toBeTruthy();
    expect(
        queryClient.getQueryCache().find({
            queryKey: episodeSidecarNotesQueryKey('project-a', 0),
        }),
    ).toBeTruthy();

    episodeIndex.value = 1;
    await waitForUpdates();
    expect(notes.notes.value.map((item) => item.text)).toEqual([
        'dataset-a',
        'episode-a1',
    ]);
    expect(
        queryClient.getQueryCache().find({
            queryKey: episodeSidecarNotesQueryKey('project-a', 0),
        })?.state.data,
    ).toBeTruthy();
    expect(
        queryClient.getQueryData<{ response: SidecarNotesResponse }>(
            episodeSidecarNotesQueryKey('project-a', 0),
        )?.response.notes[0].text,
    ).toBe('episode-a0');

    projectId.value = 'project-b';
    await waitForUpdates();
    expect(notes.notes.value.map((item) => item.text)).toEqual([
        'dataset-b',
        'episode-b1',
    ]);
    expect(requestedUrls).toEqual(
        expect.arrayContaining([
            '/api/projects/project-b/sidecar-notes',
            '/api/projects/project-b/episodes/1/sidecar-notes',
        ]),
    );

    app.unmount();
    host.remove();
    vi.unstubAllGlobals();
});

test('shows dataset and episode notes, references, hashes and issues without edit controls', async () => {
    const datasetHash = 'a'.repeat(64);
    const episodeHash = 'b'.repeat(64);
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith('/api/projects/project/sidecar-notes')) {
            return jsonResponse({
                notes: [
                    note({
                        text: 'dataset memo',
                        source_path: 'notes.md',
                        source_sha256: datasetHash,
                        format: 'md',
                    }),
                ],
                issues: [],
            });
        }
        if (url.endsWith('/api/projects/project/episodes/0/sidecar-notes')) {
            return jsonResponse({
                notes: [
                    note({
                        text: 'grasp succeeded',
                        source_path: 'notes/episode_000000.csv',
                        source_sha256: episodeHash,
                        scope: 'episode',
                        episode_index: 0,
                        format: 'csv',
                        frame: '12',
                        start_seconds: '1.5',
                        end_seconds: '2',
                        camera: 'front',
                        extra_fields: { operator: 'alice' },
                    }),
                    note({
                        text: 'second note',
                        source_path: 'notes/episode_000000.csv',
                        source_sha256: episodeHash,
                        scope: 'episode',
                        episode_index: 0,
                        format: 'csv',
                    }),
                ],
                issues: [
                    issue({
                        source_path: 'notes/episode_000000.json',
                        reason: 'invalid JSON at line 1',
                        line: 1,
                    }),
                ],
            });
        }
        return jsonResponse({ detail: 'unexpected request' }, 500);
    });
    vi.stubGlobal('fetch', fetchMock);

    const host = document.createElement('div');
    document.body.append(host);
    const app = createApp(SidecarNotesPanel, {
        copy: translations.en,
        projectId: 'project',
        episodeIndex: 0,
    });
    app.use(VueQueryPlugin);
    app.mount(host);
    await waitForUpdates();

    expect(host.textContent).toContain(translations.en.sidecarNotes.title);
    expect(host.textContent).toContain(
        translations.en.sidecarNotes.datasetScope,
    );
    expect(host.textContent).toContain(
        translations.en.sidecarNotes.episodeScope,
    );
    expect(host.textContent).toContain('dataset memo');
    expect(host.textContent).toContain('grasp succeeded');
    expect(host.textContent).toContain('second note');
    expect(host.textContent).toContain('notes/episode_000000.csv');
    expect(host.textContent).toContain('Frame: 12');
    expect(host.textContent).toContain('Time: 1.5–2s');
    expect(host.textContent).toContain('Camera: front');
    expect(host.textContent).toContain(datasetHash);
    expect(host.textContent).toContain(episodeHash);
    expect(host.textContent).toContain('notes/episode_000000.json');
    expect(host.textContent).toContain('invalid JSON at line 1');
    expect(host.textContent).toContain('Line 1');
    expect(
        host.querySelectorAll(
            'button, input, textarea, select, [contenteditable="true"]',
        ),
    ).toHaveLength(0);
    expect(
        host.querySelector(
            '.linked-timeline, .linked-annotation-timeline, .timeline-track',
        ),
    ).toBeNull();

    app.unmount();
    host.remove();
    vi.unstubAllGlobals();
});

test('shows an explicit empty state when both scopes have no sidecars', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes('/sidecar-notes')) {
            return jsonResponse({ notes: [], issues: [] });
        }
        return jsonResponse({ detail: 'unexpected request' }, 500);
    });
    vi.stubGlobal('fetch', fetchMock);

    const host = document.createElement('div');
    document.body.append(host);
    const app = createApp(SidecarNotesPanel, {
        copy: translations.en,
        projectId: 'project',
        episodeIndex: 0,
    });
    app.use(VueQueryPlugin);
    app.mount(host);
    await waitForUpdates();

    expect(host.textContent).toContain(translations.en.sidecarNotes.empty);
    expect(host.querySelectorAll('tbody tr')).toHaveLength(0);

    app.unmount();
    host.remove();
    vi.unstubAllGlobals();
});

test('clears stale notes immediately while a new episode is loading or fails', async () => {
    let resolveEpisodeOne!: (value: Response) => void;
    const pendingEpisodeOne = new Promise<Response>((resolve) => {
        resolveEpisodeOne = resolve;
    });
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith('/api/projects/project/sidecar-notes')) {
            return jsonResponse({ notes: [], issues: [] });
        }
        if (url.endsWith('/api/projects/project/episodes/0/sidecar-notes')) {
            return jsonResponse({
                notes: [
                    note({
                        text: 'episode zero note',
                        scope: 'episode',
                        episode_index: 0,
                        source_path: 'notes/episode_000000.md',
                    }),
                ],
                issues: [],
            });
        }
        if (url.endsWith('/api/projects/project/episodes/1/sidecar-notes')) {
            return pendingEpisodeOne;
        }
        if (url.endsWith('/api/projects/project/episodes/2/sidecar-notes')) {
            return jsonResponse({ detail: 'episode sidecar failed' }, 500);
        }
        if (url.endsWith('/api/projects/project/episodes/3/sidecar-notes')) {
            return jsonResponse({ notes: [], issues: [] });
        }
        return jsonResponse({ detail: 'unexpected request' }, 500);
    });
    vi.stubGlobal('fetch', fetchMock);

    const projectId = ref<string | null>('project');
    const episodeIndex = ref<number | null>(0);
    const Root = defineComponent({
        setup() {
            return () =>
                h(SidecarNotesPanel, {
                    copy: translations.en,
                    projectId: projectId.value,
                    episodeIndex: episodeIndex.value,
                });
        },
    });
    const queryClient = new QueryClient({
        defaultOptions: { queries: { retry: false } },
    });
    const host = document.createElement('div');
    document.body.append(host);
    const app = createApp(Root);
    app.use(VueQueryPlugin, { queryClient });
    app.mount(host);
    await waitForUpdates();

    expect(host.textContent).toContain('episode zero note');

    episodeIndex.value = 1;
    await nextTick();
    expect(host.textContent).not.toContain('episode zero note');
    expect(host.textContent).toContain(translations.en.sidecarNotes.loading);

    resolveEpisodeOne(
        jsonResponse({
            notes: [
                note({
                    text: 'episode one note',
                    scope: 'episode',
                    episode_index: 1,
                    source_path: 'notes/episode_000001.md',
                }),
            ],
            issues: [],
        }),
    );
    await waitForUpdates();
    expect(host.textContent).toContain('episode one note');
    expect(host.textContent).not.toContain('episode zero note');

    episodeIndex.value = 2;
    await waitForUpdates();
    expect(host.textContent).toContain('episode sidecar failed');
    expect(host.textContent).not.toContain('episode one note');
    expect(host.textContent).not.toContain('episode zero note');

    episodeIndex.value = 3;
    await waitForUpdates();
    expect(host.textContent).toContain(translations.en.sidecarNotes.empty);
    expect(host.textContent).not.toContain('episode sidecar failed');
    expect(host.textContent).not.toContain('episode one note');

    app.unmount();
    host.remove();
    vi.unstubAllGlobals();
});
