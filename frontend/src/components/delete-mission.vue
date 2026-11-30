<template>
    <q-card-section class="q-pa-md">
        <p>
            {{ $t('mission.confirmDeletePrompt') }}
            <b>{{ mission.name }}</b>
        </p>
        <q-input
            v-model="missionNameCheck"
            outlined
            :placeholder="$t('mission.confirmDeletePlaceholder')"
            autofocus
        />
    </q-card-section>
</template>
<script setup lang="ts">
import { useI18n } from 'vue-i18n';
import type { MissionWithFilesDto } from '@rslstudio/api-dto/types/mission/mission-with-files.dto';
import { useQueryClient } from '@tanstack/vue-query';
import { AxiosError } from 'axios';
import { Notify } from 'quasar';
import ROUTES from 'src/router/routes';
import { deleteMission } from 'src/services/mutations/mission';
import { ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';

const { t } = useI18n();

const missionNameCheck = ref('');
const client = useQueryClient();
const properties = defineProps<{
    mission: MissionWithFilesDto;
}>();

const route = useRoute();
const router = useRouter();

const deleteMissionAction = async (): Promise<void> => {
    if (missionNameCheck.value === properties.mission.name) {
        await deleteMission(properties.mission)
            .then(async () => {
                await client.invalidateQueries({
                    predicate: (query) =>
                        query.queryKey[0] === 'missions' ||
                        (query.queryKey[0] === 'mission' &&
                            query.queryKey[1] === properties.mission.uuid),
                });

                await client.invalidateQueries({
                    predicate: (query) =>
                        query.queryKey[0] === 'projects' ||
                        (query.queryKey[0] === 'project' &&
                            query.queryKey[1] ===
                                properties.mission.project.uuid),
                });

                Notify.create({
                    message: t('mission.deleted'),
                    color: 'positive',
                    timeout: 2000,
                    position: 'bottom',
                });

                if (route.name === ROUTES.FILES.routeName) {
                    await router.push({
                        name: ROUTES.MISSIONS.routeName,
                        params: {
                            projectUuid: route.params.projectUuid,
                        },
                    });
                }
            })
            .catch((error: unknown) => {
                let errorMessage = '';

                if (error instanceof AxiosError) {
                    if (error.response) {
                        const status = error.response.status;
                        if (status === 403) {
                            errorMessage = t('mission.noPermissionToDelete');
                        } else if (status === 409) {
                            errorMessage = t('mission.nonEmpty');
                        } else {
                            // eslint-disable-next-line @typescript-eslint/restrict-template-expressions
                            errorMessage = t('mission.serverErrorCode', { code: status });
                        }
                    } else if (error.request) {
                        errorMessage = t('mission.serverNoResponse');
                    } else {
                        errorMessage = error.message;
                    }
                } else if (error instanceof Error) {
                    errorMessage = error.message;
                } else {
                    errorMessage = t('mission.unknownDeleteError');
                }

                Notify.create({
                    message: t('mission.deleteFailed', { message: errorMessage }),
                    color: 'negative',
                    position: 'bottom',
                });
            });
    }
};

defineExpose({
    deleteMissionAction,

    // eslint-disable-next-line @typescript-eslint/naming-convention
    mission_name_check: missionNameCheck,
});
</script>
<style scoped></style>
