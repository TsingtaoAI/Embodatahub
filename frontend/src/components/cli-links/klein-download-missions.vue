<template>
    <div class="q-pa-sm">
        <div class="button-border">
            <div class="q-ml-sm row items-center no-wrap">
                <div
                    class="text-truncate"
                    style="
                        flex: 1 1 auto;
                        white-space: nowrap;
                        overflow: hidden;
                        text-overflow: ellipsis;
                        color: white;
                    "
                >
                    <span style="opacity: 0.9">
                        {{ $t('cli.batchDownloadCommand') }}
                    </span>
                </div>
                <q-btn
                    icon="sym_o_content_copy"
                    flat
                    style="padding: 3px; color: white; rotate: 180deg"
                    @click.stop="copyCommandAction"
                >
                    <q-tooltip style="max-width: 480px; word-break: break-all">
                        echo {{ echoCommand }} | xargs -n 1 klein download
                        --dest=. -m
                    </q-tooltip>
                </q-btn>
            </div>
        </div>
    </div>
</template>

<script setup lang="ts">
import type { FlatMissionDto } from '@rslstudio/api-dto/types/mission/mission.dto';
import { computed } from 'vue';

const { missions } = defineProps<{
    missions: FlatMissionDto[];
}>();

const echoCommand = computed(() => {
    return missions.map((mission) => mission.uuid).join(' ');
});

const copyCommandAction = async (): Promise<void> => {
    const text = `echo ${echoCommand.value} | xargs -n 1 klein download --dest=. -m`;
    await navigator.clipboard.writeText(text);
};
</script>
