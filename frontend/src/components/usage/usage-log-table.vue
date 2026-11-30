<template>
    <div>
        <!-- 顶部概览: 一眼看总量与头部用户/模块 -->
        <div class="row q-col-gutter-md q-mb-lg">
            <div class="col-12 col-md-4">
                <q-card flat bordered class="fit">
                    <q-card-section>
                        <div class="row items-center q-gutter-sm">
                            <div class="text-caption text-grey-7">
                                {{ t('usage.overview.total') }}
                            </div>
                            <q-space />
                            <q-btn-toggle
                                v-model="days"
                                dense
                                no-caps
                                unelevated
                                toggle-color="grey-10"
                                toggle-text-color="white"
                                color="white"
                                text-color="grey-7"
                                style="border: 1px solid #e0e0e0; border-radius: 4px"
                                :options="dayOptions"
                                @update:model-value="fetchStats"
                            />
                        </div>
                        <div class="text-h5 q-mt-sm">
                            {{ stats?.total ?? 0 }}
                        </div>
                    </q-card-section>
                </q-card>
            </div>

            <div class="col-12 col-md-4">
                <q-card flat bordered class="fit">
                    <q-card-section class="q-py-sm">
                        <div class="text-caption text-grey-7">
                            {{ t('usage.overview.topModules') }}
                        </div>
                        <div
                            v-if="(stats?.modules.length ?? 0) === 0"
                            class="text-grey-6 q-mt-sm"
                        >
                            {{ t('usage.overview.none') }}
                        </div>
                        <div
                            v-for="row in stats?.modules.slice(0, 5) ?? []"
                            :key="row.module"
                            class="row items-center q-gutter-sm q-mt-xs"
                        >
                            <div class="col text-ellipsis">
                                {{ moduleLabel(row.module) }}
                            </div>
                            <q-badge outline color="primary" :label="row.count" />
                        </div>
                    </q-card-section>
                </q-card>
            </div>

            <div class="col-12 col-md-4">
                <q-card flat bordered class="fit">
                    <q-card-section class="q-py-sm">
                        <div class="text-caption text-grey-7">
                            {{ t('usage.overview.topUsers') }}
                        </div>
                        <div
                            v-if="(stats?.users.length ?? 0) === 0"
                            class="text-grey-6 q-mt-sm"
                        >
                            {{ t('usage.overview.none') }}
                        </div>
                        <div
                            v-for="row in stats?.users.slice(0, 5) ?? []"
                            :key="row.userUuid ?? 'anon'"
                            class="row items-center q-gutter-sm q-mt-xs"
                        >
                            <div class="col text-ellipsis">
                                {{ row.userName ?? t('usage.anonymous') }}
                            </div>
                            <q-badge outline color="primary" :label="row.count" />
                        </div>
                    </q-card-section>
                </q-card>
            </div>
        </div>

        <!-- 筛选 -->
        <div class="row q-col-gutter-md q-mb-md items-end">
            <div class="col-12 col-md-3">
                <q-select
                    v-model="userFilter"
                    dense
                    outlined
                    clearable
                    use-input
                    emit-value
                    map-options
                    input-debounce="300"
                    :label="t('usage.filter.user')"
                    :options="userOptions"
                    @filter="onUserFilter"
                    @update:model-value="onFilterChanged"
                />
            </div>
            <div class="col-12 col-md-2">
                <q-select
                    v-model="moduleFilter"
                    dense
                    outlined
                    clearable
                    emit-value
                    map-options
                    :label="t('usage.filter.module')"
                    :options="moduleOptions"
                    @update:model-value="onFilterChanged"
                />
            </div>
            <div class="col-12 col-md-2">
                <q-select
                    v-model="sourceFilter"
                    dense
                    outlined
                    clearable
                    emit-value
                    map-options
                    :label="t('usage.filter.source')"
                    :options="sourceOptions"
                    @update:model-value="onFilterChanged"
                />
            </div>
            <div class="col-6 col-md-2">
                <q-input
                    :model-value="fromDate"
                    dense
                    outlined
                    readonly
                    :label="t('usage.filter.from')"
                    :placeholder="dateMask"
                >
                    <template #append>
                        <q-icon name="sym_o_event" class="cursor-pointer">
                            <q-popup-proxy
                                cover
                                transition-show="scale"
                                transition-hide="scale"
                            >
                                <q-date
                                    :model-value="fromDate"
                                    :mask="dateMask"
                                    @update:model-value="setFromDate"
                                >
                                    <div class="row items-center justify-end">
                                        <q-btn
                                            v-close-popup
                                            flat
                                            dense
                                            no-caps
                                            color="primary"
                                            :label="t('usage.filter.close')"
                                        />
                                    </div>
                                </q-date>
                            </q-popup-proxy>
                        </q-icon>
                    </template>
                </q-input>
            </div>
            <div class="col-6 col-md-2">
                <q-input
                    :model-value="toDate"
                    dense
                    outlined
                    readonly
                    :label="t('usage.filter.to')"
                    :placeholder="dateMask"
                >
                    <template #append>
                        <q-icon name="sym_o_event" class="cursor-pointer">
                            <q-popup-proxy
                                cover
                                transition-show="scale"
                                transition-hide="scale"
                            >
                                <q-date
                                    :model-value="toDate"
                                    :mask="dateMask"
                                    @update:model-value="setToDate"
                                >
                                    <div class="row items-center justify-end">
                                        <q-btn
                                            v-close-popup
                                            flat
                                            dense
                                            no-caps
                                            color="primary"
                                            :label="t('usage.filter.close')"
                                        />
                                    </div>
                                </q-date>
                            </q-popup-proxy>
                        </q-icon>
                    </template>
                </q-input>
            </div>
            <div class="col-12 col-md-1">
                <q-btn
                    flat
                    dense
                    no-caps
                    color="primary"
                    :label="t('usage.filter.reset')"
                    :disable="!hasFilter"
                    @click="resetFilters"
                />
            </div>
        </div>

        <q-table
            v-model:pagination="pagination"
            flat
            bordered
            wrap-cells
            separator="none"
            row-key="uuid"
            :rows="rows"
            :columns="columns"
            :rows-per-page-options="[20, 50, 100]"
            :loading="loading"
            @request="onRequest"
        >
            <template #body-cell-userName="props">
                <q-td :props="props">
                    {{ props.row.userName ?? t('usage.anonymous') }}
                </q-td>
            </template>
            <template #body-cell-createdAt="props">
                <q-td :props="props">
                    {{ formatDate(new Date(props.row.createdAt), true) }}
                </q-td>
            </template>
            <template #body-cell-module="props">
                <q-td :props="props">
                    {{ moduleLabel(props.row.module) }}
                </q-td>
            </template>
            <template #body-cell-source="props">
                <q-td :props="props">
                    <q-badge
                        :color="
                            props.row.source === 'action' ? 'primary' : 'grey-7'
                        "
                        :label="t(`usage.source.${props.row.source}`)"
                    />
                </q-td>
            </template>
            <template #body-cell-target="props">
                <q-td :props="props">
                    <code style="font-size: 12px">{{ props.row.target }}</code>
                </q-td>
            </template>

            <template #no-data>
                <div class="full-width row flex-center text-grey-7 q-pa-lg">
                    {{ loadFailed ? t('usage.loadFailed') : t('usage.empty') }}
                </div>
            </template>
        </q-table>
    </div>
</template>

<script setup lang="ts">
import type {
    UsageEventDto,
    UsageQueryDto,
    UsageSource,
} from '@rslstudio/api-dto/types/usage/usage-event.dto';
import type { UsageStatsDto } from '@rslstudio/api-dto/types/usage/usage-stats.dto';
import type { QTableColumn } from 'quasar';
import { useUserSearch } from 'src/hooks/query-hooks';
import { formatDate } from 'src/services/date-formating';
import {
    getUsageEvents,
    getUsageModules,
    getUsageStats,
} from 'src/services/usage';
import { computed, onMounted, ref } from 'vue';
import { useI18n } from 'vue-i18n';

const { t, te } = useI18n();

const dateMask = 'YYYY-MM-DD';

const days = ref(7);
const dayOptions = computed(() => [
    { label: t('usage.days', { n: 1 }), value: 1 },
    { label: t('usage.days', { n: 7 }), value: 7 },
    { label: t('usage.days', { n: 30 }), value: 30 },
]);

const stats = ref<UsageStatsDto | null>(null);

const rows = ref<UsageEventDto[]>([]);
const loading = ref(false);
const loadFailed = ref(false);

const pagination = ref({
    page: 1,
    rowsPerPage: 20,
    rowsNumber: 0,
});

const userFilter = ref<string | null>(null);
const moduleFilter = ref<string | null>(null);
const sourceFilter = ref<UsageSource | null>(null);
const fromDate = ref('');
const toDate = ref('');

const hasFilter = computed(
    () =>
        userFilter.value !== null ||
        moduleFilter.value !== null ||
        sourceFilter.value !== null ||
        fromDate.value !== '' ||
        toDate.value !== '',
);

const moduleIds = ref<string[]>([]);
const moduleOptions = computed(() =>
    moduleIds.value.map((id) => ({ label: moduleLabel(id), value: id })),
);

const sourceOptions = computed(() => [
    { label: t('usage.source.page'), value: 'page' },
    { label: t('usage.source.action'), value: 'action' },
]);

// 用户筛选是「输入即搜索」: useUserSearch 为空串时直接返回空表, 不打扰后端。
const userSearch = ref('');
const { data: foundUsers } = useUserSearch(userSearch);
const userOptions = computed(() =>
    (foundUsers.value?.users ?? []).map((user) => ({
        label: user.name,
        value: user.uuid,
    })),
);
const onUserFilter = (value: string, update: (cb: () => void) => void): void => {
    userSearch.value = value;
    update(() => undefined);
};

/** 缺 key 时回落显示 id 原文 —— 后端加了新模块而文案没跟上时不至于空白。 */
const moduleLabel = (id: string): string => {
    const key = `usage.module.${id}`;
    return te(key) ? t(key) : id;
};

const columns = computed<QTableColumn[]>(() => [
    {
        name: 'createdAt',
        label: t('usage.column.time'),
        field: 'createdAt',
        align: 'left',
        sortable: false,
    },
    {
        name: 'userName',
        label: t('usage.column.user'),
        field: 'userName',
        align: 'left',
    },
    {
        name: 'module',
        label: t('usage.column.module'),
        field: 'module',
        align: 'left',
    },
    {
        name: 'source',
        label: t('usage.column.source'),
        field: 'source',
        align: 'left',
    },
    {
        name: 'target',
        label: t('usage.column.target'),
        field: 'target',
        align: 'left',
    },
    {
        name: 'statusCode',
        label: t('usage.column.status'),
        field: 'statusCode',
        align: 'left',
    },
    {
        name: 'durationMs',
        label: t('usage.column.duration'),
        field: 'durationMs',
        align: 'left',
    },
]);

/** 把日期(q-date 的 `YYYY-MM-DD`)补成后端要的完整时刻: from 起日, to 当日 23:59:59。 */
const buildQuery = (): UsageQueryDto => {
    const query: UsageQueryDto = {
        skip: (pagination.value.page - 1) * pagination.value.rowsPerPage,
        take: pagination.value.rowsPerPage,
    };
    if (userFilter.value !== null) query.userUuid = userFilter.value;
    if (moduleFilter.value !== null) query.module = moduleFilter.value;
    if (sourceFilter.value !== null) query.source = sourceFilter.value;
    if (fromDate.value !== '')
        query.from = new Date(`${fromDate.value}T00:00:00`);
    if (toDate.value !== '') query.to = new Date(`${toDate.value}T23:59:59.999`);
    return query;
};

const fetchEvents = async (): Promise<void> => {
    loading.value = true;
    loadFailed.value = false;
    try {
        const result = await getUsageEvents(buildQuery());
        rows.value = result.data;
        pagination.value = {
            ...pagination.value,
            rowsNumber: result.count,
        };
    } catch {
        rows.value = [];
        loadFailed.value = true;
    } finally {
        loading.value = false;
    }
};

const fetchStats = async (): Promise<void> => {
    try {
        stats.value = await getUsageStats(days.value);
    } catch {
        stats.value = null;
    }
};

const fetchModules = async (): Promise<void> => {
    try {
        const { ids } = await getUsageModules();
        moduleIds.value = ids;
    } catch {
        moduleIds.value = [];
    }
};

const onRequest = (request: {
    pagination: { page: number; rowsPerPage: number };
}): void => {
    pagination.value = {
        ...pagination.value,
        page: request.pagination.page,
        rowsPerPage: request.pagination.rowsPerPage,
    };
    void fetchEvents();
};

/** 改筛选条件要回第一页, 否则会停在越界的页码上看到空表。 */
const onFilterChanged = (): void => {
    pagination.value = { ...pagination.value, page: 1 };
    void fetchEvents();
};

const setFromDate = (value: string | null): void => {
    fromDate.value = value ?? '';
    onFilterChanged();
};

const setToDate = (value: string | null): void => {
    toDate.value = value ?? '';
    onFilterChanged();
};

const resetFilters = (): void => {
    userFilter.value = null;
    moduleFilter.value = null;
    sourceFilter.value = null;
    fromDate.value = '';
    toDate.value = '';
    onFilterChanged();
};

onMounted(() => {
    void fetchStats();
    void fetchModules();
    void fetchEvents();
});
</script>

<style scoped>
.text-ellipsis {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}
</style>
