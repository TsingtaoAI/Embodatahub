<template>
    <Row :gutter="[16, 16]" class="stats-row">
        <Col v-for="stat in stats" :key="stat.key" :xs="12" :md="6">
            <Card
                size="small"
                class="stat-card"
                :class="`stat-card--${stat.key}`"
            >
                <Statistic :title="stat.label" :value="stat.count" />
            </Card>
        </Col>
    </Row>
</template>

<script setup lang="ts">
import { Card, Col, Row, Statistic } from 'antdv-next';
import type { CollectionTaskStat } from 'src/services/collection-task-display';

defineProps<{ stats: CollectionTaskStat[] }>();
</script>

<style scoped>
.stats-row {
    margin-bottom: 20px;
}

.stat-card {
    height: 100%;
    border-radius: 12px;
    overflow: hidden;
}

.stat-card--all {
    border-left: 3px solid #8c8c8c;
}

.stat-card--active {
    border-left: 3px solid #0f62fe;
}

.stat-card--inspectable {
    border-left: 3px solid #52c41a;
}

.stat-card--failed {
    border-left: 3px solid #ff4d4f;
}
</style>
