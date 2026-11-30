<template>
    <q-card-section class="q-pa-md">
        <p>
            {{ $t('action.enterNameToConfirm') }}
            <b>{{ action.template.name }}</b>
        </p>
        <q-input
            v-model="actionNameCheck"
            outlined
            :placeholder="$t('action.confirmName')"
            autofocus
        />
    </q-card-section>
</template>

<script setup lang="ts">
import { useI18n } from 'vue-i18n';
import type { ActionDto } from '@rslstudio/api-dto/types/actions/action.dto';
import { Notify } from 'quasar';
import { useDeleteAction } from 'src/composables/use-action-mutations';
import { ref } from 'vue';

const { t } = useI18n();

const props = defineProps<{
    action: ActionDto;
}>();

const actionNameCheck = ref('');

const { mutateAsync: removeAction } = useDeleteAction();

async function deleteActionAction(): Promise<void> {
    if (actionNameCheck.value !== props.action.template.name) {
        return;
    }

    try {
        await removeAction(props.action.uuid);

        Notify.create({
            message: t('action.deleted'),
            color: 'positive',
            timeout: 2000,
            position: 'bottom',
        });
    } catch (error: unknown) {
        const message =
            error instanceof Error ? error.message : t('errors.unknown');
        Notify.create({
            message: t('action.deleteFailed', { message }),
            color: 'negative',
            position: 'bottom',
        });
    }
}

defineExpose({
    deleteActionAction,

    // eslint-disable-next-line @typescript-eslint/naming-convention
    action_name_check: actionNameCheck,
});
</script>

<style scoped></style>
