import { useQuery } from '@tanstack/vue-query';
import { computed, type Ref } from 'vue';
import {
    getDatasetSidecarNotes,
    getEpisodeSidecarNotes,
    type SidecarIssue,
    type SidecarNote,
    type SidecarNotesResponse,
} from '../api';

type ScopedSidecarNotes = {
    projectId: string;
    episodeIndex: number | null;
    response: SidecarNotesResponse;
};

class ScopedSidecarNotesError extends Error {
    readonly projectId: string;
    readonly episodeIndex: number | null;

    constructor(
        projectId: string,
        episodeIndex: number | null,
        cause: unknown,
    ) {
        super(
            cause instanceof Error
                ? cause.message
                : 'Sidecar notes request failed',
            { cause },
        );
        this.name = 'ScopedSidecarNotesError';
        this.projectId = projectId;
        this.episodeIndex = episodeIndex;
    }
}

export function datasetSidecarNotesQueryKey(projectId: string | null) {
    return ['sidecar-notes', 'dataset', projectId] as const;
}

export function episodeSidecarNotesQueryKey(
    projectId: string | null,
    episodeIndex: number | null,
) {
    return ['sidecar-notes', 'episode', projectId, episodeIndex] as const;
}

export function useSidecarNotes(
    projectId: Ref<string | null>,
    episodeIndex: Ref<number | null>,
) {
    const datasetEnabled = computed(() => Boolean(projectId.value));
    const episodeEnabled = computed(
        () => Boolean(projectId.value) && episodeIndex.value !== null,
    );

    const datasetQueryKey = computed(() =>
        datasetSidecarNotesQueryKey(projectId.value),
    );
    const episodeQueryKey = computed(() =>
        episodeSidecarNotesQueryKey(projectId.value, episodeIndex.value),
    );

    const datasetQuery = useQuery({
        queryKey: datasetQueryKey,
        queryFn: async (): Promise<ScopedSidecarNotes> => {
            const requestedProjectId = projectId.value;
            if (!requestedProjectId) throw new Error('No project selected');
            try {
                return {
                    projectId: requestedProjectId,
                    episodeIndex: null,
                    response: await getDatasetSidecarNotes(requestedProjectId),
                };
            } catch (error) {
                throw new ScopedSidecarNotesError(
                    requestedProjectId,
                    null,
                    error,
                );
            }
        },
        enabled: datasetEnabled,
        retry: false,
    });

    const episodeQuery = useQuery({
        queryKey: episodeQueryKey,
        queryFn: async (): Promise<ScopedSidecarNotes> => {
            const requestedProjectId = projectId.value;
            const requestedEpisodeIndex = episodeIndex.value;
            if (!requestedProjectId || requestedEpisodeIndex === null) {
                throw new Error('No episode selected');
            }
            try {
                return {
                    projectId: requestedProjectId,
                    episodeIndex: requestedEpisodeIndex,
                    response: await getEpisodeSidecarNotes(
                        requestedProjectId,
                        requestedEpisodeIndex,
                    ),
                };
            } catch (error) {
                throw new ScopedSidecarNotesError(
                    requestedProjectId,
                    requestedEpisodeIndex,
                    error,
                );
            }
        },
        enabled: episodeEnabled,
        retry: false,
    });

    const datasetData = computed<SidecarNotesResponse | null>(() => {
        const entry = datasetQuery.data.value;
        if (
            !entry ||
            entry.projectId !== projectId.value ||
            entry.episodeIndex !== null
        ) {
            return null;
        }
        return entry.response;
    });

    const episodeData = computed<SidecarNotesResponse | null>(() => {
        const entry = episodeQuery.data.value;
        if (
            !entry ||
            entry.projectId !== projectId.value ||
            entry.episodeIndex !== episodeIndex.value
        ) {
            return null;
        }
        return entry.response;
    });

    function scopedError(
        error: unknown,
        expectedProjectId: string | null,
        expectedEpisodeIndex: number | null,
    ): string | null {
        if (!(error instanceof ScopedSidecarNotesError)) return null;
        if (
            error.projectId !== expectedProjectId ||
            error.episodeIndex !== expectedEpisodeIndex
        ) {
            return null;
        }
        return error.message;
    }

    const datasetError = computed(() =>
        scopedError(datasetQuery.error.value, projectId.value, null),
    );
    const episodeError = computed(() =>
        scopedError(
            episodeQuery.error.value,
            projectId.value,
            episodeIndex.value,
        ),
    );

    const datasetLoading = computed(
        () =>
            datasetEnabled.value &&
            datasetData.value === null &&
            datasetError.value === null,
    );
    const episodeLoading = computed(
        () =>
            episodeEnabled.value &&
            episodeData.value === null &&
            episodeError.value === null,
    );
    const loading = computed(
        () => datasetLoading.value || episodeLoading.value,
    );

    const datasetNotes = computed<SidecarNote[]>(
        () => datasetData.value?.notes ?? [],
    );
    const datasetIssues = computed<SidecarIssue[]>(
        () => datasetData.value?.issues ?? [],
    );
    const episodeNotes = computed<SidecarNote[]>(
        () => episodeData.value?.notes ?? [],
    );
    const episodeIssues = computed<SidecarIssue[]>(
        () => episodeData.value?.issues ?? [],
    );
    const notes = computed<SidecarNote[]>(() => [
        ...datasetNotes.value,
        ...episodeNotes.value,
    ]);
    const issues = computed<SidecarIssue[]>(() => [
        ...datasetIssues.value,
        ...episodeIssues.value,
    ]);

    return {
        datasetQuery,
        episodeQuery,
        datasetData,
        episodeData,
        datasetNotes,
        datasetIssues,
        episodeNotes,
        episodeIssues,
        notes,
        issues,
        datasetError,
        episodeError,
        loading,
    };
}
