<template>
    <q-page class="classroom-page">
        <iframe
            :src="classroomUrl"
            class="classroom-iframe"
            frameborder="0"
            allow="clipboard-read; clipboard-write"
            @load="loading = false"
        />
        <div v-if="loading" class="classroom-loading">
            <q-spinner size="48px" color="primary" class="q-mb-md" />
            <div class="text-grey-7">正在连接仿真课堂…</div>
        </div>
    </q-page>
</template>

<script setup lang="ts">
import { ref } from 'vue';
import environment from 'src/environment';

// 课堂应用自带登录页（学号 + 班级访问码），这里只负责把它嵌进主站
const classroomUrl = environment.CLASSROOM_URL;
const loading = ref(true);
</script>

<style scoped>
.classroom-page {
    display: flex;
    flex-direction: column;
    height: 100%;
    position: relative;
}

.classroom-iframe {
    width: 100%;
    height: 100%;
    border: none;
    flex: 1;
}

.classroom-loading {
    position: absolute;
    inset: 0;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    background: var(--q-background, #fff);
    z-index: 1;
}
</style>
