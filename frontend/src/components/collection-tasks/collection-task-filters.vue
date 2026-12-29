<template>
    <Flex
        class="toolbar"
        justify="space-between"
        align="center"
        :gap="12"
        wrap="wrap"
    >
        <Space :size="8" wrap>
            <Segmented v-model:value="category" :options="categoryOptions" />
            <InputSearch
                v-model:value="searchValue"
                class="search-input"
                placeholder="搜索任务名称、项目或任务 ID"
                allow-clear
            />
        </Space>
        <Space :size="8" align="center" wrap>
            <TypographyText type="secondary">
                <template v-if="hasActiveFilter">
                    显示 {{ filteredCount }} / {{ totalCount }} 个任务
                </template>
                <template v-else> 共 {{ totalCount }} 个任务 </template>
            </TypographyText>
            <Button
                v-if="hasActiveFilter"
                type="link"
                size="small"
                @click="emit('clear')"
            >
                清除筛选
            </Button>
        </Space>
    </Flex>
</template>

<script setup lang="ts">
import {
    Button,
    Flex,
    InputSearch,
    Segmented,
    Space,
    TypographyText,
} from 'antdv-next';
import type { TaskFilterCategory } from 'src/services/collection-task-display';
import { computed } from 'vue';

const props = defineProps<{
    filterCategory: TaskFilterCategory;
    categoryOptions: Array<{ label: string; value: TaskFilterCategory }>;
    search: string;
    totalCount: number;
    filteredCount: number;
    hasActiveFilter: boolean;
}>();

const emit = defineEmits<{
    'update:filterCategory': [value: TaskFilterCategory];
    'update:search': [value: string];
    clear: [];
}>();

const category = computed({
    get: () => props.filterCategory,
    set: (value: string | number) =>
        emit('update:filterCategory', value as TaskFilterCategory),
});
const searchValue = computed({
    get: () => props.search,
    set: (value: string) => emit('update:search', value),
});
</script>

<style scoped>
.toolbar {
    padding-bottom: 16px;
}

.search-input {
    width: 280px;
}

@media (max-width: 768px) {
    .search-input {
        width: 100%;
    }
}
</style>
