<template>
    <title-section :title="$t('uploadPage.pendingFiles')" />
    <QueueItems />
</template>
<script setup lang="ts">
import QueueItems from 'components/queue-items.vue';
import TitleSection from 'components/title-section.vue';
</script>
