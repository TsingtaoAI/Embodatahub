<template>
    <div>
        <template v-if="urlHandler.isListingMissions">
            <h2 class="text-h6 q-mb-xs">{{ $t('explorer.browseProjectMissions') }}</h2>
            <HelpMessage
                :text="$t('explorer.projectMissionsPermissionHint')"
                link="https://docs.datasets.leggedrobotics.com/usage/getting-started.html"
            />
        </template>

        <template v-if="urlHandler.isListingFiles">
            <h2 class="text-h6 q-mb-xs">{{ $t('explorer.browseMissionFiles') }}</h2>
            <HelpMessage
                :text="$t('explorer.missionFilesPermissionHint')"
                link="https://docs.datasets.leggedrobotics.com/usage/getting-started.html"
            />
        </template>
    </div>
</template>

<script setup lang="ts">
import HelpMessage from 'components/help-message.vue';
import { QueryHandler } from 'src/services/query-handler';
defineProps({
    urlHandler: {
        type: QueryHandler,
        required: true,
    },
});
</script>
