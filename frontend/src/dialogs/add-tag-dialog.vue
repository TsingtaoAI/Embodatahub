<template>
    <base-dialog ref="dialogRef">
        <template #title> {{ $t('dialog.addTag') }}</template>

        <template #content>
            <AddTag :mission-uuid="missionUuid" />
        </template>

        <template #actions>
            <q-btn
                flat
                :label="$t('dialog.addTag')"
                class="bg-button-primary"
                @click="onDialogOK"
            />
        </template>
    </base-dialog>
    >
</template>

<script setup lang="ts">
import AddTag from 'components/AddTag.vue';
import { useDialogPluginComponent } from 'quasar';
import BaseDialog from 'src/dialogs/base-dialog.vue';

const { dialogRef, onDialogOK } = useDialogPluginComponent();

const { missionUuid } = defineProps<{
    missionUuid: string;
}>();
</script>

<style scoped></style>
