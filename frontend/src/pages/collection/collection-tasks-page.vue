<template>
    <PageContainer
        :title="pageTitle"
        sub-title="所有采集方式共用同一份任务列表，来源类型与数据集状态一目了然。"
        :breadcrumb-render="false"
    >
        <template #extra>
            <Space :size="8" wrap>
                <Button :loading="loading" @click="loadTasks">刷新</Button>
                <Button type="primary" @click="goToWizard">
                    新建采集任务
                </Button>
            </Space>
        </template>

        <div class="collection-tasks-page">
            <CollectionTaskStats :stats="stats" />

            <Card class="tasks-card">
                <CollectionTaskFilters
                    v-model:filter-category="filterCategory"
                    v-model:search="search"
                    :category-options="categoryOptions"
                    :total-count="tasks.length"
                    :filtered-count="filteredTasks.length"
                    :has-active-filter="hasActiveFilter"
                    @clear="clearFilters"
                />
                <Divider class="toolbar-divider" />

                <Alert
                    v-if="error"
                    type="error"
                    show-icon
                    class="error-alert"
                    :title="error"
                >
                    <template #action>
                        <Button size="small" @click="loadTasks">重试</Button>
                    </template>
                </Alert>

                <div
                    v-if="loading && tasks.length === 0"
                    class="loading-skeleton"
                >
                    <Skeleton
                        v-for="index in 4"
                        :key="index"
                        active
                        :title="false"
                        :paragraph="{ rows: 2 }"
                    />
                </div>
                <CollectionTaskTable
                    v-else-if="filteredTasks.length > 0"
                    :tasks="filteredTasks"
                    :loading="loading"
                    @open-quality="openQuality"
                />
                <CollectionTaskEmptyState
                    v-else
                    :has-tasks="tasks.length > 0"
                    :has-active-filter="hasActiveFilter"
                    @create="goToWizard"
                    @clear-filters="clearFilters"
                />
            </Card>

            <QualityInspectionDrawer
                v-model:open="qualityDrawerOpen"
                :task-uuid="activeTaskUuid"
                :task-name="activeTaskName"
            />
        </div>
    </PageContainer>
</template>

<script setup lang="ts">
import { PageContainer } from '@antdv-vue/pro-layout';
import { Alert, Button, Card, Divider, Skeleton, Space } from 'antdv-next';
import CollectionTaskEmptyState from 'components/collection-tasks/collection-task-empty-state.vue';
import CollectionTaskFilters from 'components/collection-tasks/collection-task-filters.vue';
import CollectionTaskStats from 'components/collection-tasks/collection-task-stats.vue';
import CollectionTaskTable from 'components/collection-tasks/collection-task-table.vue';
import QualityInspectionDrawer from 'components/quality/quality-inspection-drawer.vue';
import { useCollectionTasks } from 'src/composables/use-collection-tasks';
import ROUTES from 'src/router/routes';
import { computed, onMounted } from 'vue';
import { useRoute, useRouter } from 'vue-router';

const PAGE_TITLES = new Map<string, string>([
    ['/data-collection/tasks', '采集任务'],
    ['/data-collection/egodata', '采集任务'],
    ['/data-collection/egodata/videos', '视频加工'],
    ['/data-collection/teleop', '真机遥操作'],
    ['/data-collection/umi', '手持夹爪（UMI）'],
    ['/data-collection/mocap', '动捕与数据手套'],
    ['/data-collection/simulation', '仿真合成数据'],
    ['/data-collection/open-datasets', '开源数据集接入'],
    ['/data-collection/alignment', '多模态对齐'],
]);

const SOURCE_ROUTES = new Map<string, string>([
    ['video_pipeline', '/data-collection/egodata/videos'],
    ['teleop', '/data-collection/teleop'],
    ['umi', '/data-collection/umi'],
    ['mocap', '/data-collection/mocap'],
    ['simulation', '/data-collection/simulation'],
    ['open_dataset', '/data-collection/open-datasets'],
    ['alignment', '/data-collection/alignment'],
]);

const route = useRoute();
const router = useRouter();
const pageTitle = computed(() => PAGE_TITLES.get(route.path) ?? '采集任务');

const {
    loading,
    error,
    search,
    filterCategory,
    qualityDrawerOpen,
    activeTaskUuid,
    activeTaskName,
    stats,
    categoryOptions,
    hasActiveFilter,
    filteredTasks,
    tasks,
    loadTasks,
    clearFilters,
    openQuality,
} = useCollectionTasks();

function goToWizard() {
    void router.push(ROUTES.COLLECTION_TASK_WIZARD.path);
}

onMounted(() => {
    const sourceType = route.query.sourceType;
    const categoryPath =
        typeof sourceType === 'string'
            ? SOURCE_ROUTES.get(sourceType)
            : undefined;
    if (route.path === ROUTES.DATA_COLLECTION_TASKS.path && categoryPath) {
        void router.replace(categoryPath);
    }
    void loadTasks();
});
</script>

<style scoped>
.collection-tasks-page {
    max-width: 1440px;
    margin: 0 auto;
    color: #1f2329;
}

.tasks-card {
    border-radius: 12px;
}

.toolbar-divider {
    margin: 0 0 16px;
}

.error-alert {
    margin-bottom: 16px;
}

.loading-skeleton {
    display: flex;
    flex-direction: column;
    gap: 20px;
    padding: 8px 0;
}
</style>
