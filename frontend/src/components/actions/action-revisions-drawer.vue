<template>
    <q-drawer
        v-model="_open"
        side="right"
        :width="500"
        bordered
        behavior="desktop"
        overlay
    >
        <div
            class="q-pa-lg flex row justify-between items-center"
            style="height: 84px"
        >
            <h3 class="text-h4 q-ma-none">{{ $t('action.versionHistory') }}</h3>
            <q-btn
                flat
                dense
                padding="6px"
                class="button-border"
                icon="sym_o_close"
                @click="closeDrawer"
            />
        </div>

        <q-separator />

        <div class="q-pa-md">
            <div class="text-subtitle2 q-mb-md">
                {{ $t('action.versionHistoryOf', { name: currentName }) }}
            </div>

            <q-timeline color="primary">
                <q-timeline-entry
                    v-for="ver in sortedVersions"
                    :key="ver.uuid"
                    :title="$t('action.versionLabel', { version: ver.version })"
                    :subtitle="formatDate(ver.createdAt)"
                    :icon="
                        ver.version === currentVersion && !ver.archived
                            ? 'sym_o_check_circle'
                            : 'sym_o_circle'
                    "
                    :color="
                        ver.version === currentVersion && !ver.archived
                            ? 'positive'
                            : 'grey'
                    "
                >
                    <template #title>
                        <div class="row items-center q-gutter-x-sm">
                            <span>{{ $t('action.versionLabel', { version: ver.version }) }}</span>
                            <q-badge color="grey-3" text-color="grey-9">
                                <q-icon
                                    name="sym_o_play_circle"
                                    class="q-mr-xs"
                                />
                                {{ $t('action.runCount', { n: ver.executionCount }) }}
                            </q-badge>
                        </div>
                    </template>

                    <div class="text-caption text-grey-8 q-mb-xs">
                        <div>
                            <strong>{{ $t('action.authorPrefix') }}</strong>
                            {{ ver.creator?.name ?? $t('action.system') }}
                        </div>
                        <div class="q-mt-xs text-grey-6">
                            {{ ver.description }}
                        </div>
                        <q-separator class="q-my-xs" />
                        <div>
                            <code>{{ ver.imageName }}</code>
                        </div>
                    </div>

                    <div
                        v-if="ver.version === currentVersion"
                        class="text-caption text-weight-bold"
                        :class="ver.archived ? 'text-grey' : 'text-positive'"
                    >
                        {{ ver.archived ? $t('action.archived') : $t('action.currentVersion') }}
                    </div>

                    <div
                        v-if="ver.version !== currentVersion || ver.archived"
                        class="row q-gutter-x-sm q-mt-sm"
                    >
                        <q-btn
                            outline
                            size="sm"
                            color="primary"
                            :label="$t('action.restoreThisVersion')"
                            icon="sym_o_restore"
                            @click="() => $emit('restore', ver)"
                        />
                    </div>
                </q-timeline-entry>
            </q-timeline>
        </div>
    </q-drawer>
</template>

<script setup lang="ts">
import { useI18n } from 'vue-i18n';
import type { ActionTemplatesDto } from '@rslstudio/api-dto/types/actions/action-templates.dto';
import { computed, ref, watch } from 'vue';

const { t } = useI18n();

const props = defineProps<{
    open: boolean;
    versions: ActionTemplatesDto;
}>();

const emits = defineEmits(['close', 'restore']);

const _open = ref(false);

watch(
    () => props.open,
    (value) => (_open.value = value),
);
watch(
    () => _open.value,
    (value) => {
        if (!value) emits('close');
    },
);

// Sort Descending (Newest first)
const sortedVersions = computed(() => {
    return [...props.versions.data].toSorted(
        // eslint-disable-next-line @typescript-eslint/no-unnecessary-condition
        (a, b) => Number(b.version ?? 0) - Number(a.version ?? 0),
    );
});

const currentVersion = computed(() => sortedVersions.value[0]?.version);
const currentName = computed(() => sortedVersions.value[0]?.name);

const formatDate = (dateString?: string | Date): string => {
    if (!dateString) return t('action.unknownDate');
    return new Date(dateString).toLocaleDateString();
};

const closeDrawer = (): void => {
    _open.value = false;
};
</script>
