<template>
    <div class="h-full column">
        <div class="flex justify-between items-center q-mb-lg">
            <ButtonGroup>
                <q-toggle
                    v-model="showArchived"
                    :label="$t('action.showArchived')"
                    color="grey-7"
                    left-label
                    dense
                    class="text-grey-7 q-px-sm"
                />
            </ButtonGroup>

            <ButtonGroup>
                <app-search-bar
                    ref="searchInput"
                    v-model="searchTerm"
                    :placeholder="$t('action.searchTemplates')"
                >
                    <template #append-start>
                        <div class="row items-center"></div>
                    </template>
                </app-search-bar>

                <app-create-button :label="$t('action.newAction')" @click="handleCreate" />
            </ButtonGroup>
        </div>

        <div v-if="isLoading" class="flex flex-center col-grow">
            <q-spinner color="primary" size="3em" />
        </div>

        <q-table
            v-else-if="filteredTemplates.length > 0"
            :rows="filteredTemplates"
            :columns="columns"
            row-key="uuid"
            flat
            bordered
            separator="none"
            virtual-scroll
            :pagination="{ rowsPerPage: DEFAULT_PAGINATION_SIZE }"
            class="bg-white"
        >
            <template #body="props">
                <q-tr
                    :props="props"
                    class="cursor-pointer"
                    @click="() => handleRowClick(props.row)"
                >
                    <q-td
                        v-for="col in props.cols"
                        :key="col.name"
                        :props="props"
                    >
                        <div class="row items-center full-width">
                            <q-avatar
                                :color="
                                    props.row.archived ? 'grey-4' : 'grey-2'
                                "
                                :text-color="
                                    props.row.archived ? 'grey-7' : 'primary'
                                "
                                icon="sym_o_terminal"
                                class="q-mr-md"
                            />

                            <div class="column">
                                <div class="text-weight-bold">
                                    {{ props.row.name }}
                                    <q-badge
                                        v-if="props.row.archived"
                                        color="grey"
                                        :label="$t('action.archived')"
                                        class="q-ml-sm"
                                    />
                                </div>
                                <div class="text-caption text-grey-7">
                                    v{{ props.row.version }} •
                                    {{ props.row.creator?.name ?? $t('action.system') }}
                                </div>
                            </div>

                            <q-space />

                            <div
                                class="row q-gutter-x-md text-caption text-grey gt-xs q-mr-lg"
                            >
                                <span>
                                    <q-icon name="sym_o_memory" />
                                    {{ $t('action.coresSuffix', { n: props.row.cpuCores }) }}
                                </span>
                                <span
                                    v-if="props.row.gpuMemory > -1"
                                    class="text-deep-purple"
                                >
                                    <q-icon name="sym_o_grid_view" />
                                    GPU
                                </span>
                                <span>
                                    <q-icon name="sym_o_play_circle" />
                                    {{ $t('action.runCount', { n: props.row.executionCount }) }}
                                </span>
                                <span>
                                    <q-icon name="sym_o_schedule" />
                                    {{ $t('action.hours', { n: props.row.maxRuntime }) }}
                                </span>
                            </div>

                            <div class="row q-gutter-x-sm">
                                <q-btn
                                    flat
                                    round
                                    dense
                                    icon="sym_o_history"
                                    color="grey-7"
                                    @click.stop="
                                        () => handleRevisions(props.row)
                                    "
                                >
                                    <q-tooltip>{{ $t('action.versionHistory') }}</q-tooltip>
                                </q-btn>
                                <q-btn
                                    flat
                                    round
                                    dense
                                    icon="sym_o_edit"
                                    color="grey-7"
                                    @click.stop="() => handleEdit(props.row)"
                                >
                                    <q-tooltip>{{ $t('common.edit') }}</q-tooltip>
                                </q-btn>
                                <q-btn
                                    v-if="!props.row.archived"
                                    flat
                                    round
                                    dense
                                    icon="sym_o_play_arrow"
                                    color="primary"
                                    @click.stop="() => handleSelect(props.row)"
                                >
                                    <q-tooltip>{{ $t('action.launchShort') }}</q-tooltip>
                                </q-btn>
                                <q-btn
                                    v-if="!props.row.archived"
                                    flat
                                    round
                                    dense
                                    icon="sym_o_delete"
                                    color="negative"
                                    @click.stop="() => confirmDelete(props.row)"
                                >
                                    <q-tooltip>{{ $t('common.delete') }}</q-tooltip>
                                </q-btn>
                            </div>
                        </div>
                    </q-td>
                </q-tr>
            </template>
        </q-table>

        <div v-else class="flex flex-center q-pa-xl text-grey col-grow">
            <div class="column items-center text-center">
                <q-icon
                    :name="emptyState.icon"
                    size="4rem"
                    class="q-mb-md text-grey-4"
                />

                <span class="text-h6 text-grey-6">{{ emptyState.title }}</span>

                <span class="text-caption q-mb-md" style="max-width: 300px">
                    {{ emptyState.description }}
                </span>

                <q-btn
                    v-if="emptyState.actionLabel"
                    unelevated
                    color="primary"
                    :label="emptyState.actionLabel"
                    @click="emptyState.action"
                />
            </div>
        </div>
    </div>
</template>

<script setup lang="ts">
import { useI18n } from 'vue-i18n';
import type { ActionTemplateDto } from '@rslstudio/api-dto/types/actions/action-template.dto';
import ButtonGroup from 'components/buttons/button-group.vue';
import AppCreateButton from 'components/common/app-create-button.vue';
import AppSearchBar from 'components/common/app-search-bar.vue';
import { Dialog, Notify } from 'quasar';
import { useDeleteTemplate } from 'src/composables/use-action-mutations';
import { useTemplateList } from 'src/composables/use-actions-queries';
import { DEFAULT_PAGINATION_SIZE } from 'src/constants';
import DeleteActionTemplateDialog from 'src/dialogs/delete-action-template-dialog.vue';
import { computed, onMounted, onUnmounted, ref } from 'vue';

import { useRoute, useRouter } from 'vue-router';

const emits = defineEmits<{
    (event: 'select' | 'edit' | 'revisions', template: ActionTemplateDto): void;
    (event: 'create'): void;
}>();

const router = useRouter();
const route = useRoute();

// --- State ---
const searchTerm = ref('');
const showArchived = ref(route.query.showArchived === 'true');
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const searchInput = ref<any>(null);

import { QTableColumn } from 'quasar';

const { t } = useI18n();

const columns = computed<QTableColumn[]>(() => [
    {
        name: 'template',
        label: t('action.template'),
        field: 'name',
        align: 'left',
    },
]);

// --- Keyboard Shortcuts ---
const handleKeydown = (event: KeyboardEvent): void => {
    if ((event.metaKey || event.ctrlKey) && event.key === 'k') {
        event.preventDefault();
        // eslint-disable-next-line @typescript-eslint/no-unsafe-call, @typescript-eslint/no-unsafe-member-access
        searchInput.value?.focus();
    }
};

onMounted(() => {
    globalThis.addEventListener('keydown', handleKeydown);
});
onUnmounted(() => {
    globalThis.removeEventListener('keydown', handleKeydown);
});

// --- URL Persistence ---
import { watch } from 'vue';

watch(showArchived, (value) => {
    const query = { ...route.query };
    if (value) {
        query.showArchived = 'true';
    } else {
        delete query.showArchived;
    }
    void router.replace({ query });
});

// --- Composable Hooks ---
const { data: templatesResult, isLoading } = useTemplateList(
    computed(() => ({
        search: '',
        includeArchived: showArchived.value,
    })),
);

// Delete mutation
const { mutateAsync: removeTemplate } = useDeleteTemplate();

// --- Client-Side Filtering & Grouping ---
const templates = computed(() => templatesResult.value?.data ?? []);

const latestTemplates = computed(() => {
    const groups: Record<string, ActionTemplateDto> = {};
    for (const tpl of templates.value) {
        const existing = groups[tpl.name];
        if (!existing || tpl.version > existing.version) {
            groups[tpl.name] = tpl;
        }
    }
    return Object.values(groups);
});

const filteredTemplates = computed(() => {
    if (!searchTerm.value) return latestTemplates.value;
    const lower = searchTerm.value.toLowerCase();
    return latestTemplates.value.filter((tpl) =>
        tpl.name.toLowerCase().includes(lower),
    );
});

// --- Event Handlers (Extracted to avoid inline handlers) ---
const clearSearch = (): void => {
    searchTerm.value = '';
};

const handleCreate = (): void => {
    emits('create');
};

const handleSelect = (template: ActionTemplateDto): void => {
    emits('select', template);
};

const handleRowClick = async (template: ActionTemplateDto): Promise<void> => {
    await router.push({
        path: '/actions/runs',
        query: {
            name: template.name,
            sortBy: 'createdAt',
            descending: 'true',
            projectUuid: '',
            missionUuid: '',
        },
    });
};

const handleEdit = (template: ActionTemplateDto): void => {
    emits('edit', template);
};

const handleRevisions = (template: ActionTemplateDto): void => {
    emits('revisions', template);
};

// --- Smart Empty State Logic ---
const emptyState = computed(() => {
    if (searchTerm.value) {
        return {
            icon: 'sym_o_search_off',
            title: t('action.noMatch'),
            description: t('action.noSearchMatch', { term: searchTerm.value }),
            actionLabel: t('action.clearSearch'),
            action: clearSearch,
        };
    }

    if (showArchived.value) {
        return {
            icon: 'sym_o_archive',
            title: t('action.noArchived'),
            description: t('action.noArchivedHint'),
            actionLabel: t('action.viewUnarchived'),
            action: (): boolean => (showArchived.value = false),
        };
    }

    return {
        icon: 'sym_o_rocket_launch',
        title: t('action.noActions'),
        description:
            t('action.noActionsHint'),
        actionLabel: t('action.newAction'),
        action: handleCreate,
    };
});

// --- Delete Handler ---
// --- Delete Handler ---
const executeDelete = async (template: ActionTemplateDto): Promise<void> => {
    try {
        await removeTemplate(template.uuid);
        Notify.create({
            message: t('action.templateDeletedOrArchived'),
            color: 'positive',
            icon: 'sym_o_delete',
        });
    } catch (error: unknown) {
        const message =
            error instanceof Error ? error.message : t('errors.unknown');
        Notify.create({
            message: t('action.deleteFailed', { message }),
            color: 'negative',
            icon: 'sym_o_error',
        });
    }
};

const confirmDelete = (template: ActionTemplateDto): void => {
    Dialog.create({
        component: DeleteActionTemplateDialog,
        componentProps: {
            template: template,
        },
    }).onOk(() => {
        void executeDelete(template);
    });
};
</script>
