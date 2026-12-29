<template>
    <Empty
        class="empty-state"
        :description="
            hasTasks && hasActiveFilter
                ? '没有符合条件的任务'
                : '还没有采集任务'
        "
    >
        <template v-if="hasTasks && hasActiveFilter">
            <TypographyText type="secondary">
                调整搜索关键词或筛选条件后再试。
            </TypographyText>
            <div class="empty-action">
                <Button @click="emit('clear-filters')">清除筛选</Button>
            </div>
        </template>
        <template v-else>
            <TypographyText type="secondary">
                创建一个采集任务，上传或接入数据后即可在此跟踪进度并进入质检。
            </TypographyText>
            <div class="empty-action">
                <Button type="primary" @click="emit('create')">
                    新建采集任务
                </Button>
            </div>
        </template>
    </Empty>
</template>

<script setup lang="ts">
import { Button, Empty, TypographyText } from 'antdv-next';

defineProps<{
    hasTasks: boolean;
    hasActiveFilter: boolean;
}>();

const emit = defineEmits<{
    create: [];
    'clear-filters': [];
}>();
</script>

<style scoped>
.empty-state {
    margin: 32px 0;
}

.empty-action {
    margin-top: 12px;
}
</style>
