<template>
    <!-- here we need to set the height explicitly to avoid a visual bug -->
    <base-dialog ref="dialogRef" content-height="366px">
        <template #title> {{ $t('dialog.defineTagField') }}</template>

        <template #content>
            <create-metadata-type ref="tagType" />
        </template>

        <template #actions>
            <q-btn
                flat
                :label="$t('tag.createTagType')"
                class="bg-button-primary"
                @click="createTagTypeAction"
            />
        </template>
    </base-dialog>
</template>
<script setup lang="ts">
import CreateMetadataType from 'components/metadata/create-metadata-type.vue';
import { useDialogPluginComponent } from 'quasar';
import BaseDialog from 'src/dialogs/base-dialog.vue';
import { ref } from 'vue';

const tagType = ref();

const { dialogRef, onDialogOK } = useDialogPluginComponent();

const createTagTypeAction = async (): Promise<void> => {
    // eslint-disable-next-line @typescript-eslint/no-unsafe-call, @typescript-eslint/no-unsafe-member-access
    if (!(await tagType.value.createTagTypeAction())) {
        // eslint-disable-next-line no-console
        console.log('Error creating Tag');
        return;
    }

    onDialogOK();
};
</script>
