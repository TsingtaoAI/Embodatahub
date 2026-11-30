<template>
    <base-dialog ref="dialogRef">
        <template #title> {{ $t('mission.editMission') }} </template>

        <template #content>
            <q-input
                ref="missionNameInput"
                v-model="missionName"
                name="missionName"
                outlined
                autofocus
                style="padding-bottom: 30px"
                :error="!isNameValid"
                :error-message="$t('validation.invalidMissionName')"
                :placeholder="$t('common.namePlaceholder')"
            />
        </template>

        <template #actions>
            <q-btn
                flat
                :label="$t('mission.saveMission')"
                class="bg-button-primary"
                @click="saveMissionName"
            />
        </template>
    </base-dialog>
</template>
<script setup lang="ts">
import { useI18n } from 'vue-i18n';
import type { MissionWithFilesDto } from '@rslstudio/api-dto/types/mission/mission-with-files.dto';
import { useQueryClient } from '@tanstack/vue-query';
import { QInput, useDialogPluginComponent, useQuasar } from 'quasar';
import BaseDialog from 'src/dialogs/base-dialog.vue';
import { updateMissionName } from 'src/services/mutations/mission';
import { ref } from 'vue';

const { t } = useI18n();

const { dialogRef } = useDialogPluginComponent();
const $q = useQuasar();
const queryClient = useQueryClient();
const isNameValid = ref(true);

const properties = defineProps<{
    mission: MissionWithFilesDto;
}>();

const missionName = ref(properties.mission.name);

const saveMissionName = async () => {
    await updateMissionName(properties.mission.uuid, missionName.value)
        .then(async () => {
            $q.notify({
                message: t('notify.missionNameUpdated'),
                color: 'positive',
            });

            // clear mission and missions cache
            // to force a refetch of the missions
            await queryClient.invalidateQueries({
                queryKey: ['project', properties.mission.project.uuid],
            });
            await queryClient.invalidateQueries({
                queryKey: ['missions'],
            });
            await queryClient.invalidateQueries({
                queryKey: ['mission', properties.mission.uuid],
            });
            dialogRef.value?.hide();
        })
        .catch(() => {
            isNameValid.value = false;
        });
};
</script>
<style scoped></style>
