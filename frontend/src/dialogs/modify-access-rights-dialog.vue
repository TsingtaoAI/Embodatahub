<template>
    <base-dialog ref="dialogRef">
        <template #title>{{ $t('dialog.changeAccessRights') }}</template>

        <template #content>
            <access-rights-manager
                v-model="modifiableAccessRights"
                :min-access-rights="minAccessRights"
            />
        </template>

        <template #actions>
            <q-btn
                flat
                :label="$t('common.confirm')"
                class="bg-button-primary"
                @click="confirmAccessRightsModification"
            />
        </template>
    </base-dialog>
</template>

<script setup lang="ts">
import AccessRightsManager from 'components/configure-access-rights/access-rights-manager.vue';
import { useDialogPluginComponent } from 'quasar';
import BaseDialog from 'src/dialogs/base-dialog.vue';
import { useUpdateAccessRightsMutation } from 'src/hooks/mutation-hooks';
import {
    useMinimalAccessRightsForNewProject,
    useProjectAccessRights,
} from 'src/hooks/query-hooks';
import { useEditablePaginatedResponse } from 'src/hooks/utility-hooks';

const { projectUuid: projectUuid } = defineProps<{ projectUuid: string }>();

const { dialogRef, onDialogOK } = useDialogPluginComponent();

const minAccessRights = useMinimalAccessRightsForNewProject();
const { data: projectAccess } = useProjectAccessRights(projectUuid);
const modifiableAccessRights = useEditablePaginatedResponse(projectAccess);

const { mutate: changeAccessRights } = useUpdateAccessRightsMutation(
    projectUuid,
    modifiableAccessRights,
);

const confirmAccessRightsModification: () => void = () => {
    changeAccessRights();
    onDialogOK();
};
</script>
