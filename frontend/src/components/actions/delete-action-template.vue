<template>
    <q-card-section class="q-pa-md">
        <p v-if="isArchiving">
            {{ $t('action.templateHasPrefix') }}
            <b>{{ template.executionCount }}</b>
            {{ $t('action.runsCannotDelete') }}
            <b>{{ $t('action.archivedDot') }}</b>
        </p>
        <p v-else>
            {{ $t('action.noRunsPrefix') }}<b>{{ $t('action.permanentlyDeletedFull') }}</b>
        </p>

        <p>
            {{ $t('action.enterTemplateNameToConfirm') }}
            <b>{{ template.name }}</b>
        </p>
        <q-input
            v-model="nameCheck"
            outlined
            :placeholder="$t('action.confirmTemplateName')"
            autofocus
            dense
        />
    </q-card-section>
</template>

<script setup lang="ts">
import { useI18n } from 'vue-i18n';
import type { ActionTemplateDto } from '@rslstudio/api-dto/types/actions/action-template.dto';
import { Notify } from 'quasar';
import { useDeleteTemplate } from 'src/composables/use-action-mutations';
import { computed, ref } from 'vue';

const { t } = useI18n();

const props = defineProps<{
    template: ActionTemplateDto;
}>();

const nameCheck = ref('');
const { mutateAsync: removeTemplate } = useDeleteTemplate();

const isArchiving = computed(() => props.template.executionCount > 0);

async function executeAction(): Promise<void> {
    if (nameCheck.value !== props.template.name) {
        return;
    }

    try {
        await removeTemplate(props.template.uuid);

        Notify.create({
            message: isArchiving.value
                ? t('action.templateArchived')
                : t('action.templateDeleted'),
            color: 'positive',
            timeout: 2000,
            position: 'bottom',
        });
    } catch (error: unknown) {
        const message =
            error instanceof Error ? error.message : t('errors.unknown');
        Notify.create({
            message: `${t('action.errorPrefix')}${message}`,
            color: 'negative',
            position: 'bottom',
        });
    }
}

defineExpose({
    executeAction,
    nameCheck,
    isArchiving,
});
</script>
