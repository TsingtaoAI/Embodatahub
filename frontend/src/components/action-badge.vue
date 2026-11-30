<template>
    <q-badge
        :color="
            isArtifactUploading ? 'transparent' : getActionColor(action.state)
        "
        :style="isArtifactUploading ? 'color: #000;' : ''"
        class="q-pa-sm button-border"
    >
        <q-tooltip
            v-if="isArtifactUploading"
            anchor="top middle"
            self="bottom middle"
        >
            {{ $t('actionBadge.attachmentUploading') }}
        </q-tooltip>
        {{ actionStateLabelMap[action.state] ?? action.state }}
    </q-badge>
</template>
<script setup lang="ts">
import { ArtifactState } from '@rslstudio/shared';
import { actionStateLabelMap, getActionColor } from 'src/services/generic';
import { computed } from 'vue';

import type { ActionDto } from '@rslstudio/api-dto/types/actions/action.dto';

const properties = defineProps<{ action: ActionDto }>();

const isArtifactUploading = computed(
    () =>
        ArtifactState.AWAITING_ACTION < properties.action.artifacts &&
        properties.action.artifacts < ArtifactState.UPLOADED,
);
</script>
<style scoped></style>
