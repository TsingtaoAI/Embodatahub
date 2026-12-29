import {
    isActiveStatus,
    sourceLabel,
    type CollectionTaskStat,
    type TaskFilterCategory,
} from 'src/services/collection-task-display';
import {
    getAllCollectionTasks,
    type CollectionTaskRow,
} from 'src/services/queries/collection-task';
import { computed, ref } from 'vue';

export function useCollectionTasks() {
    const tasks = ref<CollectionTaskRow[]>([]);
    const loading = ref(false);
    const error = ref('');
    const search = ref('');
    const filterCategory = ref<TaskFilterCategory>('all');
    const qualityDrawerOpen = ref(false);
    const activeTaskUuid = ref('');
    const activeTaskName = ref('');

    const activeTasks = computed(() =>
        tasks.value.filter((task) => isActiveStatus(task.status)),
    );
    const inspectableTasks = computed(() =>
        tasks.value.filter((task) => task.datasetStatus === 'ready'),
    );
    const failedTasks = computed(() =>
        tasks.value.filter((task) => task.status === 'failed'),
    );

    const stats = computed<CollectionTaskStat[]>(() => [
        { key: 'all', label: '全部任务', count: tasks.value.length },
        { key: 'active', label: '进行中', count: activeTasks.value.length },
        {
            key: 'inspectable',
            label: '可质检',
            count: inspectableTasks.value.length,
        },
        { key: 'failed', label: '失败', count: failedTasks.value.length },
    ]);

    const categoryOptions = computed(() => [
        { label: `全部 (${tasks.value.length})`, value: 'all' as const },
        {
            label: `进行中 (${activeTasks.value.length})`,
            value: 'active' as const,
        },
        {
            label: `可质检 (${inspectableTasks.value.length})`,
            value: 'inspectable' as const,
        },
        {
            label: `失败 (${failedTasks.value.length})`,
            value: 'failed' as const,
        },
    ]);

    const hasActiveFilter = computed(
        () => filterCategory.value !== 'all' || !!search.value.trim(),
    );

    const filteredTasks = computed(() => {
        const keyword = search.value.trim().toLowerCase();
        return tasks.value.filter((task) => {
            if (
                filterCategory.value === 'active' &&
                !isActiveStatus(task.status)
            ) {
                return false;
            }
            if (
                filterCategory.value === 'inspectable' &&
                task.datasetStatus !== 'ready'
            ) {
                return false;
            }
            if (filterCategory.value === 'failed' && task.status !== 'failed') {
                return false;
            }
            if (!keyword) return true;
            return [
                task.name,
                task.projectName,
                task.taskUuid,
                sourceLabel(task.sourceType),
            ]
                .filter(Boolean)
                .some((value) => value.toLowerCase().includes(keyword));
        });
    });

    async function loadTasks() {
        loading.value = true;
        error.value = '';
        try {
            tasks.value = await getAllCollectionTasks();
        } catch (error_) {
            error.value =
                error_ instanceof Error ? error_.message : '加载采集任务失败';
        } finally {
            loading.value = false;
        }
    }

    function clearFilters() {
        search.value = '';
        filterCategory.value = 'all';
    }

    function openQuality(task: CollectionTaskRow) {
        activeTaskUuid.value = task.taskUuid;
        activeTaskName.value = task.name;
        qualityDrawerOpen.value = true;
    }

    return {
        tasks,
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
        loadTasks,
        clearFilters,
        openQuality,
    };
}
