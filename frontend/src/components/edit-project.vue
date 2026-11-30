<template>
    <div v-if="project">
        <label for="projectName">{{ $t('project.nameLabel') }}</label>
        <q-input
            ref="projectNameInput"
            v-model="projectName"
            name="projectName"
            outlined
            autofocus
            style="padding-bottom: 30px"
            :placeholder="$t('project.editNamePlaceholder')"
            :rules="[
                (val) => !!val || $t('project.ruleNameRequired'),
                (val) => val.length <= 20 || $t('project.ruleNameTooLong'),
                (val) => val.length >= 3 || $t('project.ruleNameTooShort'),
                (val) => /^[\p{L}\p{N}_-]*$/u.test(val) || $t('project.ruleNameIllegalChars', { chars: val.match(/[^\p{L}\p{N}_-]/gu)?.map((c: string) => `'${c}'`).join(', ') || '' }),
                (val) => !invalidProjectNames.includes(val) || $t('project.ruleNameExists'),
            ]"
            @update:model-value="onProjectNameUpdate"
        />

        <label for="projectDescription">{{ $t('project.descriptionLabel') }}</label>
        <q-input
            v-model="projectDescription"
            autofocus
            name="projectDescription"
            type="textarea"
            outlined
            :placeholder="$t('project.descriptionPlaceholder')"
            :rules="[(val) => !!val || $t('validation.projectDescriptionRequired')]"
            @update:model-value="onProjectNameUpdate"
        />

        <div class="flex column">
            <label for="autoConvert"
                >{{ $t('project.autoConvertMcap') }}</label
            >
            <q-toggle
                v-model="autoConvert"
                name="autoConvert"
                :label="$t('project.enableAutoConvertMcap')"
                color="primary"
                dense
                style="margin: 10px 0"
            />
            <span class="text-grey-8">
                {{ $t('project.autoConvertLimitation') }}
                https://github.com/leggedrobotics/kleinkram/issues/1250.
            </span>
        </div>
    </div>
    <div v-else>
        <q-spinner />
    </div>
</template>
<script setup lang="ts">
import { useI18n } from 'vue-i18n';
import type { ProjectWithRequiredTagsDto } from '@rslstudio/api-dto/types/project/project-with-required-tags.dto';
import { useQueryClient } from '@tanstack/vue-query';
import { Notify, QInput } from 'quasar';
import { useProjectQuery } from 'src/hooks/query-hooks';
import { updateProject } from 'src/services/mutations/project';
import { computed, Ref, ref, watch } from 'vue';

const { t } = useI18n();

const { projectUuid } = defineProps<{
    projectUuid: string;
}>();
const queryClient = useQueryClient();

const projectName = ref('');
const autoConvert = ref(true);
const projectDescription = ref('');
const hasValidInput = ref(false);

const invalidProjectNames: Ref<string[]> = ref([]);

const { data: project } = useProjectQuery(computed(() => projectUuid));

watch(
    () => project.value,
    (newVale: ProjectWithRequiredTagsDto | undefined) => {
        if (newVale) {
            projectName.value = newVale.name;
            projectDescription.value = newVale.description;
            autoConvert.value = newVale.autoConvert;
        }
    },
    { immediate: true },
);

// eslint-disable-next-line @typescript-eslint/naming-convention
async function save_changes(): Promise<void> {
    // resolve immediately if no changes
    if (
        projectName.value === project.value?.name &&
        projectDescription.value === project.value.description &&
        autoConvert.value === project.value.autoConvert
    )
        return;

    // validate input
    if (!project.value?.uuid) {
        throw new Error(t('project.invalidUuid'));
    }
    if (!project.value.name) {
        throw new Error(t('validation.projectNameRequired'));
    }
    if (!project.value.description) {
        throw new Error(t('validation.projectDescriptionRequired'));
    }

    await updateProject(
        project.value.uuid,
        projectName.value.trim(),
        projectDescription.value,
        autoConvert.value,
    ).catch((error: unknown) => {
        let errorMessage = '';
        errorMessage =
            error instanceof Error
                ? error.message
                : ((error as { response?: { data?: { message?: string } } })
                      .response?.data?.message ?? t('common.unknownError'));

        if (errorMessage.includes('Project')) {
            Notify.create({
                message: t('project.updateFailed', { message: errorMessage }),
                color: 'negative',
                position: 'bottom',
                timeout: 5000,
            });
        } else {
            Notify.create({
                message: t('project.updateFailed', { message: errorMessage }),
                color: 'negative',
                position: 'bottom',
                timeout: 5000,
            });
        }

        throw error as Error;
    });

    const cache = queryClient.getQueryCache();
    const filtered = cache
        .getAll()
        .filter(
            (query) =>
                query.queryKey[0] === 'projects' ||
                query.queryKey[0] === 'project',
        );
    await Promise.all(
        filtered.map((query) =>
            queryClient.invalidateQueries({ queryKey: query.queryKey }),
        ),
    );

    Notify.create({
        message: t('project.updated'),
        color: 'positive',
        position: 'bottom',
        timeout: 2000,
    });
}

defineExpose({
    // eslint-disable-next-line @typescript-eslint/naming-convention
    save_changes,
});

const onProjectNameUpdate = () => {
    hasValidInput.value = !!projectName.value && !!projectDescription.value;
};
</script>
<style scoped></style>
