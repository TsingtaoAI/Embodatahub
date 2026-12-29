import { useMutation, useQuery, useQueryClient } from '@tanstack/vue-query';
import { computed, ref, watch, type Ref } from 'vue';
import {
    archiveEpisodes,
    getArchiveState,
    type ArchiveItem,
    type CleaningSummary,
    type Project,
} from '../api';

export function useArchive(
    project: Ref<Project | null>,
    projectUuid: Ref<string | null | undefined>,
    summary: Ref<CleaningSummary | null>,
) {
    const client = useQueryClient();
    const missionUuid = ref<string | null>(null);
    const lastRun = ref<ArchiveItem[] | null>(null);
    const archive = useQuery({
        queryKey: computed(() => ['archive', project.value?.id]),
        queryFn: () => getArchiveState(project.value!.id),
        enabled: computed(() => Boolean(project.value)),
        refetchInterval: (query) => {
            const accounted = new Set(
                (query.state.data?.items ?? []).map(
                    (item) => item.episode_index,
                ),
            );
            return (summary.value?.results ?? []).some(
                (item) =>
                    item.status === 'passed' &&
                    !accounted.has(item.episode_index),
            )
                ? 4000
                : false;
        },
    });
    const submit = useMutation({
        mutationFn: ({
            indexes,
            force,
        }: {
            indexes: number[];
            force?: boolean;
        }) => {
            if (!project.value || !missionUuid.value)
                throw new Error('No archive Mission is bound to this dataset');
            return archiveEpisodes(
                project.value.id,
                indexes,
                missionUuid.value,
                {
                    ...(projectUuid.value
                        ? { projectUuid: projectUuid.value }
                        : {}),
                    ...(force === undefined ? {} : { force }),
                },
            );
        },
        onMutate: () => {
            lastRun.value = null;
        },
        onSuccess: (result) => {
            lastRun.value = result.results;
            void client.invalidateQueries({
                queryKey: ['archive', project.value?.id],
            });
        },
    });
    watch(
        () => archive.data.value,
        (value) => {
            if (value) missionUuid.value = value.mission_uuid;
        },
    );
    watch(
        () => project.value?.id,
        () => {
            missionUuid.value = null;
            lastRun.value = null;
        },
    );

    return { missionUuid, lastRun, archive, submit };
}
