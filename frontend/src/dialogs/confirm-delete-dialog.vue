<template>
    <base-dialog ref="dialogRef">
        <template #title>
            {{ $t('dialog.confirmDeleteFiles', { n: filenames.length }) }}
        </template>

        <template #content>
            <div>
                <p style="font-size: 16pt" />
                <ul>
                    <li
                        v-for="filename in filenames.slice(0, 5)"
                        :key="filename"
                    >
                        {{ filename }}
                    </li>
                    <li v-if="filenames.length > 6">...</li>
                    <li v-if="filenames.length >= 6">
                        {{ filenames.slice(-1)[0] }}
                    </li>
                </ul>
                <p class="q-mt-md">
                    {{ $t('dialog.enterConfirmText') }}
                    <b>delete {{ filenames.length }} files</b>
                </p>
                <q-input
                    v-model="confirmationInput"
                    outlined
                    :placeholder="`delete ${filenames.length} files`"
                    autofocus
                    dense
                />
            </div>
        </template>

        <template #actions>
            <div class="flex justify-end">
                <q-btn flat :label="$t('common.cancel')" @click="onDialogCancel" />
                <q-btn
                    unelevated
                    :disable="
                        confirmationInput !== `delete ${filenames.length} files`
                    "
                    :label="$t('common.delete')"
                    color="negative"
                    icon="sym_o_delete"
                    @click="onDialogOK"
                />
            </div>
        </template>
    </base-dialog>
</template>
<script setup lang="ts">
import { useDialogPluginComponent } from 'quasar';
import BaseDialog from 'src/dialogs/base-dialog.vue';
import { ref } from 'vue';

const { dialogRef, onDialogOK, onDialogCancel } = useDialogPluginComponent();

const { filenames } = defineProps<{
    filenames: string[];
}>();

const confirmationInput = ref('');
</script>

<style scoped></style>
