import { useMutation } from '@tanstack/vue-query';
import { ref, watch, type Ref } from 'vue';
import { apiUrl, createRecording, warmRecording, type Project } from '../api';

export function useEpisodeReplay(
    project: Ref<Project | null>,
    selectedIndex: Ref<number | null>,
) {
    const recordingUrl = ref<string | null>(null);
    const build = useMutation({
        mutationFn: ({
            projectId,
            episodeIndex,
        }: {
            projectId: string;
            episodeIndex: number;
        }) => createRecording(projectId, episodeIndex),
        onSuccess: (result, variables) => {
            if (
                project.value?.id === variables.projectId &&
                selectedIndex.value === variables.episodeIndex
            ) {
                recordingUrl.value = apiUrl(result.recording_url);
            }
        },
    });

    watch(
        [() => project.value?.id, selectedIndex],
        ([projectId, episodeIndex]) => {
            recordingUrl.value = null;
            build.reset();
            if (projectId && episodeIndex !== null) {
                void warmRecording(projectId, episodeIndex).catch(() => {});
            }
        },
    );

    function start() {
        if (!project.value || selectedIndex.value === null) return;
        recordingUrl.value = null;
        build.mutate({
            projectId: project.value.id,
            episodeIndex: selectedIndex.value,
        });
    }

    return { recordingUrl, build, start };
}
