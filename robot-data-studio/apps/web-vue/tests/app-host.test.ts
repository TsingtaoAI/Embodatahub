import { VueQueryPlugin } from '@tanstack/vue-query';
import { createApp, nextTick } from 'vue';
import App from '../src/App.vue';

beforeEach(() => {
    Object.defineProperty(window, 'matchMedia', {
        configurable: true,
        value: vi.fn().mockImplementation(() => ({
            matches: false,
            media: '',
            onchange: null,
            addListener: vi.fn(),
            removeListener: vi.fn(),
            addEventListener: vi.fn(),
            removeEventListener: vi.fn(),
            dispatchEvent: vi.fn(),
        })),
    });
});

async function waitForUpdates() {
    for (let index = 0; index < 12; index += 1) {
        await new Promise((resolve) => setTimeout(resolve, 10));
        await nextTick();
    }
}

test('initializes from host parameters without an iframe handshake', async () => {
    const storage = new Map<string, string>();
    Object.defineProperty(window, 'localStorage', {
        configurable: true,
        value: {
            getItem: (key: string) => storage.get(key) ?? null,
            setItem: (key: string, value: string) => storage.set(key, value),
        },
    });
    window.history.replaceState(
        {},
        '',
        '/?page=import&dataset=%2Fdata%2Fdemo&projectUuid=abc&projectName=Demo&lang=zh',
    );
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('[]')));
    const host = document.createElement('div');
    document.body.append(host);
    const app = createApp(App);
    app.use(VueQueryPlugin);
    app.mount(host);
    await waitForUpdates();
    const path = host.querySelector<HTMLInputElement>('input[aria-label]');
    expect(path?.value).toBe('/data/demo');
    expect(host.textContent).toContain('Demo');
    expect(storage.get('robot-data-studio-language')).toBe('zh');
    const source = { postMessage: vi.fn() };
    window.dispatchEvent(
        new MessageEvent('message', {
            data: { type: 'rds-parent-origin' },
            origin: 'https://host.example',
            source: source as unknown as Window,
        }),
    );
    expect(source.postMessage).not.toHaveBeenCalled();
    app.unmount();
    host.remove();
    vi.unstubAllGlobals();
    window.history.replaceState({}, '', '/');
});

test('falls back to quality page and stored language when opened independently', async () => {
    const storage = new Map([['robot-data-studio-language', 'en']]);
    Object.defineProperty(window, 'localStorage', {
        configurable: true,
        value: {
            getItem: (key: string) => storage.get(key) ?? null,
            setItem: (key: string, value: string) => storage.set(key, value),
        },
    });
    window.history.replaceState({}, '', '/?page=unknown');
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('[]')));
    const host = document.createElement('div');
    document.body.append(host);
    const app = createApp(App);
    app.use(VueQueryPlugin);
    app.mount(host);
    await waitForUpdates();
    expect(host.textContent).toContain('Open a robot dataset');
    const workbenchNavigation = host.querySelector('.rds-nav')?.textContent ?? '';
    expect(workbenchNavigation).not.toContain('VLM settings');
    expect(workbenchNavigation).not.toContain('Alignment');
    expect(workbenchNavigation).not.toContain('Training');
    expect(workbenchNavigation).not.toContain('Video inspection');
    expect(workbenchNavigation).not.toContain('Import dataset');
    const chineseButton = [...host.querySelectorAll('button')].find(
        (button) => button.textContent?.replaceAll(/\s/g, '') === '中文',
    )!;
    chineseButton.click();
    await nextTick();
    expect(storage.get('robot-data-studio-language')).toBe('zh');
    app.unmount();
    host.remove();
    vi.unstubAllGlobals();
    window.history.replaceState({}, '', '/');
});

test('shows an actionable message for an old quality link without a stable id', async () => {
    window.history.replaceState({}, '', '/?dataset=%2Fdata%2Fold&projectUuid=project-id');
    const host = document.createElement('div');
    document.body.append(host);
    const app = createApp(App);
    app.use(VueQueryPlugin);
    app.mount(host);
    await waitForUpdates();
    expect(host.textContent).toContain('请从项目数据集列表重新打开质检页面');
    app.unmount();
    host.remove();
    window.history.replaceState({}, '', '/');
});
