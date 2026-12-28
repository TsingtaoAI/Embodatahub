import { createApp } from 'vue';
import type { ArchiveEntry, ArchiveItem, ArchiveState } from '../src/api';
import ArchivePanel from '../src/components/quality/ArchivePanel.vue';
import { translations } from '../src/i18n';

function mountPanel(
    props: {
        state?: ArchiveState | null;
        results?: ArchiveItem[] | null;
        checkedCount?: number;
        missionUuid?: string | null;
        error?: string | null;
        onArchive?: () => void;
    } = {},
) {
    const host = document.createElement('div');
    document.body.append(host);
    const app = createApp(ArchivePanel, {
        copy: translations.en,
        missionUuid: props.missionUuid ?? null,
        pending: false,
        checkedCount: props.checkedCount ?? 0,
        state: props.state ?? null,
        results: props.results ?? null,
        error: props.error ?? null,
        onArchive: props.onArchive,
    });
    app.mount(host);
    return { host, app };
}

function entry(
    overrides: Partial<ArchiveEntry> & Pick<ArchiveEntry, 'episode_index'>,
): ArchiveEntry {
    return {
        status: 'archived',
        filename: 'data_ep000000.hdf5',
        mission_uuid: 'mission-1',
        file_uuid: 'file-1',
        md5: 'md5',
        source_updated_at: '2026-01-01T00:00:00Z',
        archived_at: '2026-01-01T00:00:00Z',
        error: null,
        bundle_ref: 'projects/p/archive-evidence/bundle-1.json',
        bundle_sha256: 'b'.repeat(64),
        bundle_status: 'complete',
        bundle_error: null,
        missing_members: [],
        label_version: 'c'.repeat(64),
        label_package_ref: 'artifacts/label-timeline/label-c.json',
        ...overrides,
    };
}

test('shows failed archive entries and disables archive without a mission', () => {
    const { host, app } = mountPanel({
        checkedCount: 2,
        error: 'Request failed',
        results: [
            {
                episode_index: 3,
                status: 'failed',
                filename: 'file.h5',
                file_uuid: null,
                error: 'Permission denied',
            },
        ],
    });
    expect(host.textContent).toContain('Permission denied');
    expect(host.textContent).toContain('Request failed');
    expect(host.querySelector('select')).toBeNull();
    expect(host.textContent).toContain('No archive Mission is bound');
    expect(host.querySelector<HTMLButtonElement>('button')!.disabled).toBe(
        true,
    );
    app.unmount();
    host.remove();
});

test('renders completeness and complete, failed, and legacy entry states read-only', () => {
    const onArchive = vi.fn();
    const state: ArchiveState = {
        mission_uuid: 'mission-1',
        dataset_name: 'dataset',
        items: [
            entry({ episode_index: 0 }),
            entry({
                episode_index: 1,
                bundle_ref: null,
                bundle_sha256: null,
                bundle_status: 'legacy_unverified',
                label_version: null,
                label_package_ref: null,
            }),
            entry({
                episode_index: 2,
                status: 'failed',
                file_uuid: null,
                md5: null,
                archived_at: null,
                error: '该集还没有质检结果',
                bundle_ref: null,
                bundle_sha256: null,
                bundle_status: 'incomplete',
                bundle_error: 'label_package: current label package is missing',
                missing_members: ['label_package'],
                label_version: null,
                label_package_ref: null,
            }),
        ],
        summary: {
            passed: 2,
            archived: 2,
            failed: 1,
            archived_episodes: 2,
            complete_bundles: 1,
            legacy_unverified: 1,
            artifact_completeness: 0.5,
        },
    };
    const { host, app } = mountPanel({
        state,
        missionUuid: 'mission-1',
        checkedCount: 1,
        onArchive,
    });
    const text = host.textContent ?? '';
    expect(text).toContain(
        'Artifact completeness: 50% (1/2 archived episodes)',
    );
    expect(text).toContain('Episode 0: Bundle complete');
    expect(text).toContain('Episode 1: Legacy bundle unverified');
    expect(text).toContain('Episode 2: Bundle incomplete');
    expect(text).toContain('Archive failed');
    expect(text).toContain('Missing: label_package');
    expect(text).toContain('label_package: current label package is missing');
    expect(text).toContain('mission-1');
    expect(onArchive).not.toHaveBeenCalled();
    expect(host.querySelector<HTMLButtonElement>('button')!.disabled).toBe(
        false,
    );
    app.unmount();
    host.remove();
});

test('renders undefined completeness as not applicable and never as 100%', () => {
    const empty: ArchiveState = {
        mission_uuid: null,
        dataset_name: 'dataset',
        items: [],
        summary: {
            passed: 0,
            archived: 0,
            failed: 0,
            archived_episodes: 0,
            complete_bundles: 0,
            legacy_unverified: 0,
            artifact_completeness: null,
        },
    };
    const mounted = mountPanel({ state: empty });
    expect(mounted.host.textContent).toContain(
        'Artifact completeness: not applicable',
    );
    expect(mounted.host.textContent).not.toContain('100%');
    mounted.app.unmount();
    mounted.host.remove();

    const legacy: ArchiveState = {
        ...empty,
        mission_uuid: 'mission-1',
        items: [
            entry({
                episode_index: 0,
                bundle_ref: null,
                bundle_sha256: null,
                bundle_status: 'legacy_unverified',
            }),
        ],
        summary: {
            ...empty.summary,
            archived: 1,
            archived_episodes: 1,
            complete_bundles: 0,
            legacy_unverified: 1,
            artifact_completeness: 0,
        },
    };
    const legacyMounted = mountPanel({ state: legacy });
    expect(legacyMounted.host.textContent).toContain(
        'Artifact completeness: 0% (0/1 archived episodes)',
    );
    expect(legacyMounted.host.textContent).not.toContain('100%');
    legacyMounted.app.unmount();
    legacyMounted.host.remove();
});
