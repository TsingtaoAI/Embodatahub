<template>
    <base-dialog ref="dialogRef">
        <template #title> {{ $t('dialog.createAccessGroup') }} </template>

        <template #content>
            <label for="name" class="text-weight-bold">
                {{ $t('access.groupName') }}<span class="text-negative">*</span>
            </label>
            <q-input
                v-model="name"
                :placeholder="$t('common.namePlaceholder')"
                name="name"
                :error-message="errorMessagesProjectName"
                :error="isInErrorStateProjectName"
                outlined
                dense
                autofocus
            />
        </template>

        <template #actions>
            <q-btn
                flat
                :label="$t('dialog.createAccessGroup')"
                class="bg-button-primary"
                :disable="isInErrorStateProjectName"
                @click="createAccessGroup"
            />
        </template>
    </base-dialog>
</template>
<script setup lang="ts">
import { useI18n } from 'vue-i18n';
import { QInput, useDialogPluginComponent } from 'quasar';
import BaseDialog from 'src/dialogs/base-dialog.vue';
import { ref, watch } from 'vue';

const { t } = useI18n();

const { dialogRef, onDialogOK } = useDialogPluginComponent();
const isInErrorStateProjectName = ref(false);
const errorMessagesProjectName = ref<string>();
const name = ref('');

watch(name, () => {
    if (/^[\p{L}\p{N}_-]{3,20}$/u.test(name.value)) {
        isInErrorStateProjectName.value = false;
        errorMessagesProjectName.value = '';
    } else {
        isInErrorStateProjectName.value = true;
        errorMessagesProjectName.value =
            t('validation.groupNameRule');
    }
});

const createAccessGroup = (): void => {
    onDialogOK(name);
};
</script>

<style scoped></style>
