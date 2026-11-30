<template>
    <base-dialog ref="dialogRef">
        <template #title> {{ $t('file.deleteFile') }} </template>
        <template #content>
            <q-card-section class="q-pa-md">
                <p>
                    {{ $t('dialog.enterFilenameConfirm') }}
                    <b>{{ filename }}</b>
                </p>
                <q-input
                    v-model="fileNameCheck"
                    outlined
                    :placeholder="$t('dialog.confirmFilenamePlaceholder')"
                    autofocus
                />
            </q-card-section>
        </template>

        <template #actions>
            <q-btn
                flat
                :disable="fileNameCheck !== filename"
                :label="$t('file.deleteFile')"
                class="bg-button-danger"
                @click="onDialogOK"
            />
        </template>
    </base-dialog>
</template>
<script setup lang="ts">
import { useDialogPluginComponent } from 'quasar';
import BaseDialog from 'src/dialogs/base-dialog.vue';
import { ref } from 'vue';

const { dialogRef, onDialogOK } = useDialogPluginComponent();
const fileNameCheck = ref('');

defineProps<{
    filename: string;
}>();
</script>
