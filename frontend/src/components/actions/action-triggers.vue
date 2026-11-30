<template>
    <div class="column q-gutter-y-md">
        <div class="flex justify-between items-center">
            <AppSearchBar
                v-model="searchTerm"
                :placeholder="$t('trigger.searchTriggers')"
                style="min-width: 300px"
            />
            <div class="row q-gutter-x-sm">
                <AppRefreshButton @click="loadTriggers" />
                <AppCreateButton
                    :label="$t('trigger.new')"
                    @click="openCreateDrawer"
                />
            </div>
        </div>

        <div v-if="isLoading" class="flex flex-center q-pa-lg">
            <q-spinner color="primary" size="3em" />
        </div>

        <q-table
            v-else-if="filteredTriggers.length > 0"
            :rows="filteredTriggers"
            :columns="columns"
            row-key="uuid"
            flat
            bordered
            separator="none"
            class="bg-white"
            :pagination="{ rowsPerPage: 20 }"
        >
            <template #body="props">
                <q-tr :props="props">
                    <q-td key="name" :props="props">
                        <div class="row items-center">
                            <q-icon
                                :name="getTypeIcon(props.row.type)"
                                size="sm"
                                class="q-mr-md text-grey-7"
                            />
                            <div class="column">
                                <span class="text-weight-bold">{{
                                    props.row.name
                                }}</span>
                                <span class="text-caption text-grey-7">{{
                                    props.row.description
                                }}</span>
                            </div>
                        </div>
                    </q-td>
                    <q-td key="type" :props="props">
                        <q-badge
                            color="grey-3"
                            text-color="grey-9"
                            :label="
                                triggerTypeLabelMap[
                                    props.row.type as TriggerType
                                ] ?? props.row.type
                            "
                        />
                    </q-td>
                    <q-td key="template" :props="props">
                        <span class="text-grey-8">{{
                            props.row.templateName || props.row.templateUuid
                        }}</span>
                    </q-td>
                    <q-td key="creator" :props="props">
                        <span class="text-grey-8">{{
                            props.row.creatorName || props.row.creatorUuid
                        }}</span>
                    </q-td>
                    <q-td key="actions" :props="props">
                        <div class="row justify-end q-gutter-x-sm">
                            <q-btn
                                flat
                                round
                                dense
                                icon="sym_o_edit"
                                color="grey-7"
                                :disable="
                                    props.row.creatorUuid !== currentUser?.uuid
                                "
                                @click="() => editTrigger(props.row)"
                            >
                                <q-tooltip
                                    v-if="
                                        props.row.creatorUuid ===
                                        currentUser?.uuid
                                    "
                                    >{{ $t('common.edit') }}</q-tooltip
                                >
                                <q-tooltip v-else
                                    >{{ $t('trigger.onlyCreatorCanEdit') }}</q-tooltip
                                >
                            </q-btn>
                            <q-btn
                                flat
                                round
                                dense
                                icon="sym_o_delete"
                                color="negative"
                                :disable="
                                    props.row.creatorUuid !== currentUser?.uuid
                                "
                                @click="() => confirmDelete(props.row)"
                            >
                                <q-tooltip
                                    v-if="
                                        props.row.creatorUuid ===
                                        currentUser?.uuid
                                    "
                                    >{{ $t('common.delete') }}</q-tooltip
                                >
                                <q-tooltip v-else
                                    >{{ $t('trigger.onlyCreatorCanDelete') }}</q-tooltip
                                >
                            </q-btn>
                        </div>
                    </q-td>
                </q-tr>
            </template>
        </q-table>

        <div v-else class="flex flex-center q-pa-xl text-grey col-grow">
            <div class="column items-center text-center">
                <q-icon
                    name="sym_o_bolt"
                    size="4rem"
                    class="q-mb-md text-grey-4"
                />
                <span class="text-h6 text-grey-6">{{ $t('trigger.none') }}</span>
                <q-btn
                    v-if="!searchTerm"
                    unelevated
                    color="primary"
                    :label="$t('trigger.create')"
                    class="q-mt-md"
                    @click="openCreateDrawer"
                />
            </div>
        </div>

        <TriggerDefinitionDrawer
            :open="isDrawerOpen"
            :trigger-to-edit="selectedTrigger"
            @close="closeDrawer"
            @saved="loadTriggers"
        />
    </div>
</template>

<script setup lang="ts">
import { useI18n } from 'vue-i18n';
import type { ActionTriggerDto } from '@rslstudio/api-dto/types/actions/action-trigger.dto';
import type { CurrentAPIUserDto } from '@rslstudio/api-dto/types/user/current-api-user.dto';
import { TriggerType } from '@rslstudio/shared';
import AppCreateButton from 'components/common/app-create-button.vue';
import AppRefreshButton from 'components/common/app-refresh-button.vue';
import AppSearchBar from 'components/common/app-search-bar.vue';
import { QTableColumn, useQuasar } from 'quasar';
import { ActionService } from 'src/api/services/action.service';
import { i18n } from 'src/boot/i18n';
import { useHandler } from 'src/hooks/query-hooks';
import { getUser } from 'src/services/auth';
import { computed, onMounted, ref } from 'vue';
import TriggerDefinitionDrawer from './trigger-definition-drawer.vue';

const { t } = useI18n();

const $q = useQuasar();
const handler = useHandler();

// State
const triggers = ref<ActionTriggerDto[]>([]);
const isLoading = ref(false);
const searchTerm = ref('');
const isDrawerOpen = ref(false);
const selectedTrigger = ref<ActionTriggerDto | undefined>(undefined);
const currentUser = ref<CurrentAPIUserDto | null>(null);

// Columns
const columns = computed<QTableColumn[]>(() => [
    { name: 'name', label: t('trigger.name'), field: 'name', align: 'left' },
    { name: 'type', label: t('common.type'), field: 'type', align: 'left' },
    {
        name: 'template',
        label: t('trigger.targetTemplate'),
        field: (row: ActionTriggerDto) => row.templateName ?? row.templateUuid,
        align: 'left',
    },
    { name: 'creator', label: t('common.creator'), field: 'creatorName', align: 'left' },
    { name: 'actions', label: '', field: 'actions', align: 'right' },
]);

const triggerTypeLabelMap: Record<TriggerType, string> = {
    [TriggerType.WEBHOOK]: 'Webhook',
    get [TriggerType.TIME]() {
        return i18n.global.t('trigger.schedule');
    },
    get [TriggerType.FILE]() {
        return i18n.global.t('trigger.fileWatch');
    },
};

// Computed
const filteredTriggers = computed(() => {
    if (!searchTerm.value) return triggers.value;
    const lower = searchTerm.value.toLowerCase();
    return triggers.value.filter((t) => t.name.toLowerCase().includes(lower));
});

// Methods
const loadTriggers = async () => {
    isLoading.value = true;
    try {
        triggers.value = await ActionService.getTriggers(
            handler.value.missionUuid,
        );
    } catch {
        $q.notify({
            type: 'negative',
            message: t('trigger.loadFailed'),
        });
    } finally {
        isLoading.value = false;
    }
};

const getTypeIcon = (type: TriggerType) => {
    switch (type) {
        case TriggerType.WEBHOOK: {
            return 'sym_o_webhook';
        }
        case TriggerType.TIME: {
            return 'sym_o_schedule';
        }
        case TriggerType.FILE: {
            return 'sym_o_folder_open';
        }
        default: {
            return 'sym_o_bolt';
        }
    }
};

const openCreateDrawer = () => {
    selectedTrigger.value = undefined;
    isDrawerOpen.value = true;
};

const editTrigger = (trigger: ActionTriggerDto) => {
    selectedTrigger.value = trigger;
    isDrawerOpen.value = true;
};

const closeDrawer = () => {
    isDrawerOpen.value = false;
    selectedTrigger.value = undefined;
};

const confirmDelete = (trigger: ActionTriggerDto) => {
    $q.dialog({
        title: t('trigger.deleteTitle'),
        message: t('trigger.deleteConfirm', { name: trigger.name }),
        cancel: true,
        persistent: true,
    }).onOk(() => {
        void deleteTriggerConfirmed(trigger);
    });
};

const deleteTriggerConfirmed = async (trigger: ActionTriggerDto) => {
    try {
        await ActionService.deleteTrigger(trigger.uuid);
        $q.notify({
            type: 'positive',
            message: t('trigger.deletedToast'),
        });
        await loadTriggers();
    } catch {
        $q.notify({
            type: 'negative',
            message: t('trigger.deleteFailed'),
        });
    }
};

// Lifecycle
onMounted(async () => {
    currentUser.value = await getUser();
    void loadTriggers();
});
</script>
