<template>
    <div class="file-topic-table">
        <div class="flex justify-between items-center q-mb-md">
            <h2 class="text-h4 q-my-none flex items-center">
                Messages
                <q-badge
                    color="orange-7"
                    text-color="white"
                    label="BETA"
                    class="text-weight-bold cursor-help q-ml-sm"
                    style="
                        font-size: 10px;
                        padding: 2px 6px;
                        vertical-align: middle;
                    "
                >
                    <q-tooltip>
                        Preview functionality is currently in beta.
                    </q-tooltip>
                </q-badge>
            </h2>
            <app-search-bar v-model="search" placeholder="Search topics..." />
        </div>

        <q-table
            :rows="filteredTopics"
            :columns="columns"
            :loading="isLoading"
            row-key="name"
            flat
            bordered
            :pagination="{ rowsPerPage: 15 }"
        >
            <template #body="props">
                <q-tr :props="props" class="hover:bg-grey-1">
                    <q-td
                        v-for="col in props.cols"
                        :key="col.name"
                        :props="props"
                    >
                        <template v-if="col.name === 'count'">
                            <q-btn
                                flat
                                dense
                                no-caps
                                color="primary"
                                :label="String(col.value)"
                                :aria-label="
                                    t('fileTopic.openMessages', {
                                        count: props.row.nrMessages,
                                    })
                                "
                                :disable="props.row.nrMessages <= 0"
                                @click.stop="openMessages(props.row)"
                            />
                        </template>

                        <template v-else>
                            {{ col.value }}
                        </template>
                    </q-td>
                </q-tr>
            </template>
        </q-table>

        <q-dialog
            v-model="messagesDrawerOpen"
            position="right"
            full-height
            @hide="pauseActiveTopic"
        >
            <q-card v-if="activeTopic" class="message-drawer column no-wrap">
                <q-card-section
                    class="row items-center justify-between q-pb-sm"
                >
                    <div class="message-drawer__heading">
                        <div class="text-h6">{{ activeTopic.name }}</div>
                        <div class="text-caption text-grey-7">
                            {{ activeTopic.type }} ·
                            {{
                                t('fileTopic.openMessages', {
                                    count: activeTopic.nrMessages,
                                })
                            }}
                        </div>
                    </div>
                    <q-btn
                        v-close-popup
                        flat
                        round
                        dense
                        icon="sym_o_close"
                        :aria-label="t('common.close')"
                    />
                </q-card-section>
                <q-separator />
                <q-card-section class="col scroll q-pa-md">
                    <MessageViewer
                        v-if="readerReady"
                        :topic-name="activeTopic.name"
                        :message-type="activeTopic.type"
                        :total-count="activeTopic.nrMessages"
                        :messages="previews[activeTopic.name] || []"
                        :is-loading="loadingState[activeTopic.name] || false"
                        :error="topicErrors[activeTopic.name] || null"
                        :topic-size="activeTopic.size"
                        :protocol="activeTopic.protocol"
                        @load-more="() => loadMore(activeTopic!.name)"
                        @pause-preview="
                            () => emit('pause-preview', activeTopic!.name)
                        "
                    />
                    <div
                        v-else-if="readerError"
                        role="alert"
                        class="text-negative bg-red-1 rounded-borders q-pa-md"
                    >
                        {{
                            t('fileTopic.previewUnavailable', {
                                reason: readerError,
                            })
                        }}
                    </div>
                    <div v-else class="column items-center q-pa-lg text-grey-7">
                        <q-spinner-dots size="2em" color="primary" />
                        <span class="q-mt-sm">{{
                            t('fileTopic.previewLoading')
                        }}</span>
                    </div>
                </q-card-section>
            </q-card>
        </q-dialog>
    </div>
</template>

<script setup lang="ts">
import AppSearchBar from 'components/common/app-search-bar.vue';
import type { QTableColumn } from 'quasar';
import { computed, ref, watch } from 'vue';
import { useI18n } from 'vue-i18n';
import { detectPreviewType, PreviewType } from '../../services/message-factory';
import MessageViewer from './message-viewer.vue';

const { t } = useI18n();

export interface TopicRow {
    name: string;
    type: string;
    nrMessages: number;
    size?: number;
    protocol?: string;
}

const properties = defineProps<{
    topics: TopicRow[];
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    previews: Record<string, any[]>;
    loadingState: Record<string, boolean>;
    topicErrors: Record<string, string | null>;
    isLoading: boolean;
    readerReady: boolean;
    readerError: string | null;
}>();

const emit = defineEmits(['load-preview', 'pause-preview', 'resume-preview']);
const search = ref('');
const activeTopic = ref<TopicRow | null>(null);
const messagesDrawerOpen = ref(false);

const filteredTopics = computed(() => {
    if (!search.value) return properties.topics;
    const s = search.value.toLowerCase();
    return properties.topics.filter(
        (t) =>
            t.name.toLowerCase().includes(s) ||
            t.type.toLowerCase().includes(s),
    );
});

const columns = computed<QTableColumn[]>(() => [
    {
        name: 'name',
        label: t('fileTopic.topic'),
        field: 'name',
        align: 'left',
        sortable: true,
    },
    {
        name: 'type',
        label: t('fileTopic.dataType'),
        field: 'type',
        align: 'left',
        sortable: true,
    },
    {
        name: 'count',
        label: t('fileTopic.messageCount'),
        field: 'nrMessages',
        align: 'right',
        sortable: true,
    },
    {
        name: 'freq',
        label: t('fileTopic.frequency'),
        field: 'frequency',
        format: (v: number): string => (v ? v.toFixed(1) : '-'),
        align: 'right',
    },
]);

const getSmartLimit = (row: TopicRow): number => {
    const type = detectPreviewType(row.type);

    // 1. Full Load (Visual Plots / Images)
    if (type === PreviewType.CAMERA_INFO) {
        return 1;
    }
    // 1. Full Load (Visual Plots / Images)
    if (
        type === PreviewType.TWIST ||
        type === PreviewType.TEMPERATURE ||
        type === PreviewType.IMU ||
        type === PreviewType.STATISTICS ||
        type === PreviewType.ODOMETRY ||
        type === PreviewType.POSE_STAMPED ||
        type === PreviewType.PATH ||
        type === PreviewType.TRANSFORM_STAMPED
    ) {
        return row.nrMessages;
    }

    // 2. Medium Load (Logs)
    if (type === PreviewType.ROS_LOG || type === PreviewType.STRING) {
        return 100;
    }

    // 2.5 Sequence Viewer Streaming (Video)
    if (type === PreviewType.IMAGE) {
        return 1;
    }

    // 3. Light Load (TimeReference)
    if (type === PreviewType.TIME_REFERENCE) {
        return 20;
    }

    // 3. Strict Load (Heavy Binary)
    if (type === PreviewType.POINT_CLOUD || type === PreviewType.GRID_MAP) {
        return 1;
    }

    // 4. Default
    return 5;
};

const openMessages = (row: TopicRow): void => {
    if (activeTopic.value?.name !== row.name && activeTopic.value) {
        emit('pause-preview', activeTopic.value.name);
    }

    activeTopic.value = row;
    messagesDrawerOpen.value = true;
    requestTopicPreview(row);
};

const pauseActiveTopic = (): void => {
    if (activeTopic.value) emit('pause-preview', activeTopic.value.name);
    activeTopic.value = null;
};

const requestTopicPreview = (row: TopicRow): void => {
    if (!properties.readerReady) return;

    const type = detectPreviewType(row.type);
    const hasData = (properties.previews[row.name]?.length ?? 0) > 0;
    if (type === PreviewType.IMAGE) {
        emit('resume-preview', row.name, 50);
    }
    if (!hasData && !properties.loadingState[row.name]) {
        loadSmart(row);
    }
};

watch(
    () => properties.readerReady,
    (readerReady) => {
        const row = activeTopic.value;
        if (
            !readerReady ||
            !messagesDrawerOpen.value ||
            !row ||
            properties.previews[row.name]?.length ||
            properties.loadingState[row.name]
        ) {
            return;
        }
        requestTopicPreview(row);
    },
);

// Directly load specific count (Base function)
const loadData = (topic: string, count: number, append = false): void => {
    emit('load-preview', topic, { limit: count, append });
};

// In file-topic-table.vue > script > loadSmart

const loadSmart = (row: TopicRow): void => {
    const limit = getSmartLimit(row);
    loadData(row.name, limit);
};

// Incremental Load (Load More button)
const loadMore = (topicName: string): void => {
    // If it's an image stream, load a larger background buffer, else default back to 20
    const topic = properties.topics.find((x) => x.name === topicName);
    const type = topic ? detectPreviewType(topic.type) : PreviewType.STRING;
    const limit = type === PreviewType.IMAGE ? 50 : 20;
    loadData(topicName, limit, true);
};
</script>

<style scoped>
.message-drawer {
    width: min(860px, 82vw);
    max-width: 100vw;
    height: 100vh;
}

.message-drawer__heading {
    min-width: 0;
    overflow-wrap: anywhere;
}
</style>
