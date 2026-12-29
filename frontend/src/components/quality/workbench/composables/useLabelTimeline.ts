import { useMutation, useQuery, useQueryClient } from '@tanstack/vue-query';
import { computed, ref, watch, type Ref } from 'vue';
import {
    exportLabelTimeline,
    getLabelTimeline,
    getLegacySubtasks,
    produceLabelTimeline,
    replayLabelTimeline,
    type LabelTimelineExportFormat,
    type LabelTimelineReplayRequest,
    type LabelTimelineReplayResponse,
} from '../api';

export function useLabelTimeline(
    projectId: Ref<string | null>,
    episodeIndex: Ref<number | null>,
) {
    const client = useQueryClient();
    const enabled = computed(() =>
        Boolean(projectId.value && episodeIndex.value !== null),
    );
    const queryKey = computed(() => [
        'label-timeline',
        projectId.value,
        episodeIndex.value,
    ]);
    const legacyQueryKey = computed(() => [
        'label-timeline-legacy',
        projectId.value,
        episodeIndex.value,
    ]);
    const replayResult = ref<LabelTimelineReplayResponse | null>(null);

    const query = useQuery({
        queryKey,
        queryFn: () => getLabelTimeline(projectId.value!, episodeIndex.value!),
        enabled,
    });
    const legacy = useQuery({
        queryKey: legacyQueryKey,
        queryFn: () => getLegacySubtasks(projectId.value!, episodeIndex.value!),
        enabled,
    });
    const produce = useMutation({
        mutationFn: (denseScopes: string[] = []) =>
            produceLabelTimeline(
                projectId.value!,
                episodeIndex.value!,
                denseScopes,
            ),
        onSuccess: (production) => {
            client.setQueryData(queryKey.value, production.timeline);
            replayResult.value = null;
        },
    });
    const replay = useMutation({
        mutationFn: (payload: LabelTimelineReplayRequest = {}) =>
            replayLabelTimeline(projectId.value!, episodeIndex.value!, payload),
        onSuccess: (result) => {
            replayResult.value = result;
            if (result.current_ref) {
                void client.invalidateQueries({ queryKey: queryKey.value });
            }
        },
    });
    const exportMutation = useMutation({
        mutationFn: (options: {
            format: LabelTimelineExportFormat;
            reference?: string;
        }) =>
            exportLabelTimeline(projectId.value!, episodeIndex.value!, options),
    });

    watch([() => projectId.value, () => episodeIndex.value], () => {
        replayResult.value = null;
        produce.reset();
        replay.reset();
        exportMutation.reset();
    });

    return { query, legacy, produce, replay, exportMutation, replayResult };
}
