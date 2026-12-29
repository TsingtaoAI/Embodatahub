<template>
    <section class="archive-panel tool-card">
        <header class="tool-card-head">
            <h3>{{ copy.archive.title }}</h3>
            <p>{{ copy.archive.hint }}</p>
        </header>
        <div class="archive-controls">
            <div class="tool-field archive-target">
                <span class="field-label">{{ copy.archive.mission }}</span>
                <span class="mission-target" :aria-label="copy.archive.mission">
                    {{ missionUuid ?? copy.archive.missionUnbound }}
                </span>
            </div>
            <Button
                :disabled="!missionUuid || !checkedCount"
                :loading="pending"
                @click="emit('archive')"
            >
                {{ copy.archive.archiveChecked(checkedCount) }}
            </Button>
        </div>
        <div v-if="state || results" class="archive-info" aria-live="polite">
            <p v-if="state">
                {{
                    copy.archive.summary(
                        state.summary.passed,
                        state.summary.archived,
                        state.summary.failed,
                    )
                }}
            </p>
            <p v-if="completeness">{{ completeness }}</p>
            <ul v-if="state?.items.length" class="bundle-entries">
                <li
                    v-for="entry in state.items"
                    :key="`bundle-${entry.episode_index}`"
                >
                    Episode {{ entry.episode_index }}:
                    {{ bundleStatusLabel(entry.bundle_status) }}
                    <template v-if="entry.status === 'failed'">
                        — {{ copy.archive.badgeFailed }}
                    </template>
                    <template
                        v-if="
                            entry.bundle_status === 'incomplete' &&
                            (entry.missing_members?.length ?? 0)
                        "
                    >
                        —
                        {{
                            copy.archive.missingMembers(
                                entry.missing_members.join(', '),
                            )
                        }}
                    </template>
                    <template
                        v-if="
                            entry.bundle_error ||
                            (entry.status === 'failed' && entry.error)
                        "
                    >
                        — {{ entry.bundle_error ?? entry.error }}
                    </template>
                </li>
            </ul>
            <p v-if="results">
                {{
                    copy.archive.lastRun(
                        results.filter((item) => item.status === 'archived')
                            .length,
                        results.filter((item) => item.status === 'failed')
                            .length,
                        results.filter((item) => item.status === 'skipped')
                            .length,
                    )
                }}
            </p>
            <ul v-if="results">
                <li
                    v-for="item in results.filter(
                        (entry) => entry.status === 'failed',
                    )"
                    :key="item.episode_index"
                >
                    Episode {{ item.episode_index }}: {{ item.error }}
                </li>
            </ul>
        </div>
        <Alert v-if="props.error" type="error" :title="props.error" />
    </section>
</template>

<script setup lang="ts">
import { Alert, Button } from 'antdv-next';
import { computed } from 'vue';
import type { ArchiveBundleStatus, ArchiveItem, ArchiveState } from '../../api';
import type { Translation } from '../../i18n';

const props = defineProps<{
    copy: Translation;
    missionUuid: string | null;
    pending: boolean;
    checkedCount: number;
    state: ArchiveState | null;
    results: ArchiveItem[] | null;
    error: string | null;
}>();
const emit = defineEmits<{ archive: [] }>();

const completeness = computed(() => {
    const summary = props.state?.summary;
    if (!summary) return null;
    return props.copy.archive.completeness(
        summary.artifact_completeness,
        summary.complete_bundles ?? 0,
        summary.archived_episodes ?? summary.archived,
    );
});

function bundleStatusLabel(status: ArchiveBundleStatus | undefined) {
    return props.copy.archive.bundleStatus[status ?? 'legacy_unverified'];
}
</script>

<style scoped>
.tool-card {
    display: flex;
    flex-wrap: wrap;
    align-items: flex-end;
    gap: 12px;
    min-width: 0;
    padding: 12px 18px;
    border-bottom: 1px solid #dee2e6;
    background: #f3f4f6;
}
.tool-card-head {
    display: none;
}
.archive-controls {
    display: flex;
    flex: 1 1 520px;
    flex-wrap: wrap;
    align-items: flex-end;
    gap: 10px 12px;
}
.tool-field {
    display: flex;
    flex: 1 1 220px;
    flex-direction: column;
    gap: 5px;
    min-width: 0;
}
.field-label {
    color: #868e96;
    font-size: 11px;
    font-weight: 850;
    line-height: 1.3;
}
.field-control {
    width: 100%;
}
.mission-target {
    min-height: 32px;
    padding: 7px 10px;
    border: 1px solid #dee2e6;
    border-radius: 6px;
    background: #ffffff;
    color: #495057;
    font-size: 12px;
}
.archive-info {
    display: flex;
    flex: 1 1 100%;
    flex-direction: column;
    gap: 5px;
    padding: 8px 10px;
    border: 1px solid #dee2e6;
    border-radius: 7px;
    background: #ffffff;
    color: #495057;
    font-size: 11px;
    line-height: 1.45;
}
.archive-info p {
    margin: 0;
}
.archive-info ul {
    display: flex;
    flex-direction: column;
    gap: 4px;
    margin: 0;
    padding-left: 16px;
}
</style>
