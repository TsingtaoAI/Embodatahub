<template>
    <q-page class="egodata-page">
        <iframe
            ref="egodataIframeRef"
            :src="egodataUrl"
            class="egodata-iframe"
            frameborder="0"
            allow="clipboard-read; clipboard-write"
            @load="loaded = true"
        />
        <div v-if="!loaded" class="egodata-loading-overlay">
            <q-spinner size="48px" color="primary" class="q-mb-md" />
            <div class="text-grey-7">正在加载{{ isVideo ? '视频加工' : '第一视角（Egodata）' }}工作台...</div>
        </div>
    </q-page>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue';
import { useRoute } from 'vue-router';

const route = useRoute();
const loaded = ref(false);
const egodataIframeRef = ref<HTMLIFrameElement | null>(null);

// 同一工作台的两个入口: / 是数据集体检, /videos 是视频加工。
const isVideo = computed(() => route.name === 'EgodataVideoPage');

// 生产: 主站 nginx 同源挂 /egodata/; dev: 指向独立启动的 Egodata 前端
const egodataUrl = computed(() => {
    const root = import.meta.env.DEV
        ? ((import.meta.env.VITE_EGODATA_URL as string | undefined) ??
          'http://localhost:8097/egodata/')
        : `${globalThis.location.origin}/egodata/`;
    const base = root.endsWith('/') ? root : `${root}/`;
    return isVideo.value ? `${base}videos?embed=1` : `${base}?embed=1`;
});
</script>

<style scoped>
.egodata-page {
    display: flex;
    flex-direction: column;
    height: 100%;
    position: relative;
}

.egodata-iframe {
    width: 100%;
    height: 100%;
    border: none;
    flex: 1;
}

.egodata-loading-overlay {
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
