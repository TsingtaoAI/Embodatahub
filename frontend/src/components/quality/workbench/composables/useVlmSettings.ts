import { useMutation, useQuery, useQueryClient } from '@tanstack/vue-query';
import { computed, ref, watch, type Ref } from 'vue';
import {
    getVlmSettings,
    saveVlmSettings,
    type Project,
    type VlmSettings,
} from '../api';

const defaultPrompt =
    'You are an automated robot episode evaluator. Return only JSON with success, score, and reason. Judge whether the task was successfully completed from the visual evidence.';

export function useVlmSettings(
    project: Ref<Project | null>,
    active: Ref<boolean>,
) {
    const queryClient = useQueryClient();
    const settings = ref<VlmSettings>({
        enabled: false,
        provider: 'OpenAI',
        model: 'gpt-4o-mini',
        api_base_url: null,
        prompt: defaultPrompt,
        sample_frames: 4,
    });
    const savedSettings = ref({ ...settings.value });
    const dirty = ref(false);
    const apiKeyChanged = ref(false);
    let revision = 0;

    function withoutApiKey(value: VlmSettings): VlmSettings {
        return { ...value, api_key: null };
    }

    const query = useQuery({
        queryKey: computed(() => ['vlm-settings', project.value?.id]),
        queryFn: async () =>
            withoutApiKey(await getVlmSettings(project.value!.id)),
        enabled: computed(() => Boolean(project.value && active.value)),
    });

    watch(
        () => project.value?.id,
        () => {
            dirty.value = false;
            apiKeyChanged.value = false;
            revision += 1;
            settings.value = { ...savedSettings.value };
        },
    );
    const save = useMutation({
        scope: { id: 'vlm-settings' },
        mutationFn: ({
            projectId,
            value,
            includeApiKey,
        }: {
            projectId: string;
            value: VlmSettings;
            includeApiKey: boolean;
            revision: number;
        }) => {
            const payload = { ...value };
            if (!includeApiKey) delete payload.api_key;
            return saveVlmSettings(projectId, payload);
        },
        onSuccess: (value, variables) => {
            if (
                project.value?.id !== variables.projectId ||
                variables.revision !== revision
            )
                return;
            settings.value = withoutApiKey(value);
            savedSettings.value = withoutApiKey(value);
            dirty.value = false;
            apiKeyChanged.value = false;
            queryClient.setQueryData(
                ['vlm-settings', variables.projectId],
                withoutApiKey(value),
            );
        },
    });

    watch(
        () => query.data.value,
        (value) => {
            if (value && !dirty.value) {
                settings.value = withoutApiKey(value);
                savedSettings.value = withoutApiKey(value);
            }
        },
    );

    function update(changes: Partial<VlmSettings>) {
        settings.value = { ...settings.value, ...changes };
        dirty.value = true;
        if (Object.prototype.hasOwnProperty.call(changes, 'api_key'))
            apiKeyChanged.value = true;
        revision += 1;
    }

    function saveChanges() {
        if (!project.value || !dirty.value || save.isPending.value) return;
        save.mutate({
            projectId: project.value.id,
            value: { ...settings.value },
            includeApiKey: apiKeyChanged.value,
            revision,
        });
    }

    function discardChanges() {
        settings.value = withoutApiKey(savedSettings.value);
        dirty.value = false;
        apiKeyChanged.value = false;
        revision += 1;
    }

    return {
        settings,
        savedSettings,
        dirty,
        query,
        save,
        update,
        saveChanges,
        discardChanges,
    };
}
