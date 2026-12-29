import { useMutation, useQuery } from '@tanstack/vue-query';
import { computed, ref, watch, type Ref } from 'vue';
import {
    apiUrl,
    createMontage,
    exportDataset,
    listFormats,
    type CleaningSummary,
    type Episode,
    type Project,
} from '../api';

export type ExportScope =
    | 'selected'
    | 'all'
    | 'filtered'
    | 'checked'
    | 'status_passed'
    | 'status_review'
    | 'status_excluded';

export function useDatasetExport(
    project: Ref<Project | null>,
    episodes: Ref<Episode[]>,
    filtered: Ref<Episode[]>,
    selected: Ref<number | null>,
    checked: Ref<number[]>,
    summary: Ref<CleaningSummary | null>,
) {
    const format = ref('act_hdf5');
    const outputDir = ref('');
    const scope = ref<ExportScope>('selected');
    const montageUrl = ref<string | null>(null);
    const formats = useQuery({ queryKey: ['formats'], queryFn: listFormats });
    const availableFormats = computed(() =>
        (formats.data.value ?? []).filter((item) => item.can_export),
    );
    const indexes = computed(() => {
        if (scope.value === 'selected')
            return selected.value === null ? [] : [selected.value];
        if (scope.value === 'all')
            return episodes.value.map((item) => item.episode_index);
        if (scope.value === 'filtered')
            return filtered.value.map((item) => item.episode_index);
        if (scope.value === 'checked') {
            const validIndexes = new Set(
                episodes.value.map((item) => item.episode_index),
            );
            return [...new Set(checked.value)]
                .filter((index) => validIndexes.has(index))
                .sort((a, b) => a - b);
        }
        const status = scope.value.replace('status_', '');
        return (summary.value?.results ?? [])
            .filter((item) => item.status === status)
            .map((item) => item.episode_index)
            .sort((a, b) => a - b);
    });
    const exportMutation = useMutation({
        mutationFn: (requestedIndexes?: number[]) =>
            exportDataset(
                project.value!.id,
                requestedIndexes ?? indexes.value,
                format.value,
                outputDir.value,
            ),
    });
    const montage = useMutation({
        mutationFn: ({
            projectId,
            episodeIndex,
        }: {
            projectId: string;
            episodeIndex: number;
        }) => createMontage(projectId, episodeIndex),
        onSuccess: (result, variables) => {
            if (
                project.value?.id === variables.projectId &&
                selected.value === variables.episodeIndex
            ) {
                montageUrl.value = apiUrl(result.montage_url);
            }
        },
    });
    watch([() => project.value?.id, selected], () => {
        montageUrl.value = null;
    });

    function createMontageForSelected() {
        if (!project.value || selected.value === null) return;
        montage.mutate({
            projectId: project.value.id,
            episodeIndex: selected.value,
        });
    }

    return {
        format,
        outputDir,
        scope,
        indexes,
        availableFormats,
        exportMutation,
        montage,
        montageUrl,
        createMontageForSelected,
    };
}
