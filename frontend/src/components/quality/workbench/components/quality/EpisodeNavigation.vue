<template>
    <div class="episode-navigation">
        <template v-if="summary?.results.length">
            <section v-for="group in groups" :key="group.status" class="folder">
                <div class="folder-heading">
                    <div class="folder-heading-left">
                        <button
                            type="button"
                            class="folder-toggle"
                            :class="{
                                expanded: !collapsed.includes(group.status),
                            }"
                            :aria-expanded="!collapsed.includes(group.status)"
                            @click="() => toggleFolder(group.status)"
                        >
                            <span aria-hidden="true">▸</span>
                            <strong>{{ group.label }}</strong>
                        </button>
                    </div>
                    <div class="folder-actions">
                        <label class="folder-check">
                            <input
                                type="checkbox"
                                :aria-label="group.label"
                                :checked="
                                    group.episodes.length > 0 &&
                                    group.episodes.every((episode) =>
                                        checked.includes(episode.episode_index),
                                    )
                                "
                                :disabled="group.episodes.length === 0"
                                :indeterminate.prop="
                                    group.episodes.some((episode) =>
                                        checked.includes(episode.episode_index),
                                    ) &&
                                    !group.episodes.every((episode) =>
                                        checked.includes(episode.episode_index),
                                    )
                                "
                                @change="() => toggleGroup(group.episodes)"
                            />
                        </label>
                        <small>{{ group.episodes.length }}</small>
                    </div>
                </div>
                <ul
                    v-if="!collapsed.includes(group.status)"
                    class="episode-list"
                >
                    <li
                        v-for="episode in group.episodes"
                        :key="episode.episode_index"
                        class="episode-item"
                    >
                        <div
                            class="episode-row-shell"
                            :class="{
                                active: episode.episode_index === selected,
                            }"
                        >
                            <label class="episode-check">
                                <input
                                    type="checkbox"
                                    :aria-label="`Select episode ${episode.episode_index}`"
                                    :checked="
                                        checked.includes(episode.episode_index)
                                    "
                                    @change="
                                        toggleEpisode(
                                            episode.episode_index,
                                            ($event.target as HTMLInputElement)
                                                .checked,
                                        )
                                    "
                                />
                            </label>
                            <button
                                type="button"
                                class="episode-row"
                                :aria-current="
                                    episode.episode_index === selected
                                        ? 'true'
                                        : undefined
                                "
                                @click="
                                    () => emit('select', episode.episode_index)
                                "
                            >
                                <span>
                                    <strong
                                        >#{{
                                            String(
                                                episode.episode_index,
                                            ).padStart(6, '0')
                                        }}</strong
                                    >
                                    <small>{{ episodeSummary(episode) }}</small>
                                </span>
                                <em
                                    v-if="archiveBadge(episode.episode_index)"
                                    class="archive-badge"
                                    :class="archiveBadge(episode.episode_index)"
                                >
                                    {{
                                        archiveBadge(episode.episode_index) ===
                                        'archived'
                                            ? copy.archive.badgeArchived
                                            : copy.archive.badgeFailed
                                    }}
                                </em>
                                <b aria-hidden="true">›</b>
                            </button>
                        </div>
                    </li>
                </ul>
            </section>
        </template>
        <ul v-else class="episode-list">
            <li
                v-for="episode in episodes"
                :key="episode.episode_index"
                class="episode-item"
            >
                <div
                    class="episode-row-shell"
                    :class="{ active: episode.episode_index === selected }"
                >
                    <label class="episode-check">
                        <input
                            type="checkbox"
                            :aria-label="`Select episode ${episode.episode_index}`"
                            :checked="checked.includes(episode.episode_index)"
                            @change="
                                toggleEpisode(
                                    episode.episode_index,
                                    ($event.target as HTMLInputElement).checked,
                                )
                            "
                        />
                    </label>
                    <button
                        type="button"
                        class="episode-row"
                        :aria-current="
                            episode.episode_index === selected
                                ? 'true'
                                : undefined
                        "
                        @click="() => emit('select', episode.episode_index)"
                    >
                        <span>
                            <strong
                                >#{{
                                    String(episode.episode_index).padStart(
                                        6,
                                        '0',
                                    )
                                }}</strong
                            >
                            <small>{{ episodeSummary(episode) }}</small>
                        </span>
                        <em
                            v-if="archiveBadge(episode.episode_index)"
                            class="archive-badge"
                            :class="archiveBadge(episode.episode_index)"
                        >
                            {{
                                archiveBadge(episode.episode_index) ===
                                'archived'
                                    ? copy.archive.badgeArchived
                                    : copy.archive.badgeFailed
                            }}
                        </em>
                        <b aria-hidden="true">›</b>
                    </button>
                </div>
            </li>
        </ul>
    </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue';
import type {
    ArchiveEntry,
    CleaningStatus,
    CleaningSummary,
    Episode,
} from '../../api';
import type { Translation } from '../../i18n';

const props = defineProps<{
    copy: Translation;
    episodes: Episode[];
    summary: CleaningSummary | null;
    selected: number | null;
    checked: number[];
    archiveItems?: ArchiveEntry[];
}>();
const emit = defineEmits<{
    'update:checked': [value: number[]];
    select: [index: number];
}>();
const collapsed = ref<CleaningStatus[]>([]);
const groups = computed(() => {
    if (!props.summary) return [];
    return (['review', 'excluded', 'passed'] as CleaningStatus[]).map(
        (status) => ({
            status,
            label: props.copy.status[status],
            episodes: props.episodes.filter(
                (episode) =>
                    props.summary?.results.find(
                        (result) =>
                            result.episode_index === episode.episode_index,
                    )?.status === status,
            ),
        }),
    );
});

function episodeQuality(episodeIndex: number) {
    return (
        props.summary?.results.find(
            (result) => result.episode_index === episodeIndex,
        ) ?? null
    );
}

function episodeSummary(episode: Episode) {
    const quality = episodeQuality(episode.episode_index);
    if (quality) {
        const score =
            quality.score === null || quality.score === undefined
                ? props.copy.quality.notScored
                : `${Math.round(quality.score * 100)} / 100`;
        return `${score} · ${props.copy.status[quality.status]} · ${quality.findings?.length ?? 0} ${props.copy.quality.issues}`;
    }
    const length = episode.length ?? 0;
    const duration = (episode.duration_seconds ?? 0).toFixed(1);
    return `${length} ${props.copy.viewer.frames} · ${duration} s`;
}

function archiveBadge(episodeIndex: number) {
    const status = props.archiveItems?.find(
        (item) => item.episode_index === episodeIndex,
    )?.status;
    if (status === 'archived') return 'archived';
    if (status === 'failed') return 'failed';
    return null;
}

function toggleEpisode(index: number, checked: boolean) {
    const next = new Set(props.checked);
    if (checked) next.add(index);
    else next.delete(index);
    emit('update:checked', [...next]);
}

function toggleGroup(episodes: Episode[]) {
    const indexes = episodes.map((episode) => episode.episode_index);
    const next = new Set(props.checked);
    const allChecked = indexes.every((index) => next.has(index));
    for (const index of indexes) {
        if (allChecked) next.delete(index);
        else next.add(index);
    }
    emit('update:checked', [...next]);
}

function toggleFolder(status: CleaningStatus) {
    collapsed.value = collapsed.value.includes(status)
        ? collapsed.value.filter((item) => item !== status)
        : [...collapsed.value, status];
}
</script>

<style scoped>
.episode-navigation {
    display: flex;
    flex-direction: column;
    gap: 4px;
    min-width: 0;
}
.folder {
    display: grid;
    gap: 4px;
    min-width: 0;
    padding-bottom: 10px;
}
.folder-heading {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    padding: 9px 8px 5px;
    color: #868e96;
    font-size: 11px;
    font-weight: 850;
}
.folder-heading-left {
    display: inline-flex;
    align-items: center;
    min-width: 0;
}
.folder-toggle {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
    padding: 0;
    border: 0;
    background: transparent;
    color: inherit;
    font: inherit;
    cursor: pointer;
}
.folder-toggle:hover {
    color: #212529;
}
.folder-toggle span {
    flex: 0 0 auto;
    color: #868e96;
    font-size: 10px;
    transition: transform 0.15s ease;
}
.folder-toggle.expanded span {
    transform: rotate(90deg);
}
.folder-toggle strong {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}
.folder-actions {
    display: inline-flex;
    align-items: center;
    gap: 8px;
}
.folder-check {
    display: grid;
    width: 18px;
    height: 18px;
    place-items: center;
}
.folder-check input,
.episode-check input {
    width: 13px;
    height: 13px;
    margin: 0;
    accent-color: #1976d2;
    cursor: pointer;
}
.episode-list {
    display: flex;
    flex-direction: column;
    gap: 2px;
    margin: 0;
    padding: 0;
    list-style: none;
}
.episode-item {
    min-width: 0;
    margin: 0;
}
.episode-row-shell {
    width: 100%;
    display: flex;
    align-items: center;
    border: 1px solid transparent;
    border-radius: 7px;
}
.episode-check {
    width: 30px;
    display: grid;
    place-items: center;
    align-self: stretch;
}
.episode-row {
    min-width: 0;
    flex: 1;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    padding: 8px 10px 8px 4px;
    border: 0;
    border-radius: 7px;
    background: transparent;
    color: #495057;
    text-align: left;
    cursor: pointer;
}
.episode-row > span {
    display: grid;
    gap: 4px;
    min-width: 0;
}
.episode-row strong {
    overflow: hidden;
    font-size: 12px;
    text-overflow: ellipsis;
    white-space: nowrap;
}
.episode-row small {
    overflow: hidden;
    color: #868e96;
    font-size: 10px;
    text-overflow: ellipsis;
    white-space: nowrap;
}
.episode-row b {
    color: #868e96;
    font-weight: 400;
}
.episode-row-shell:hover {
    background: #eef2f7;
}
.episode-row-shell.active {
    border-color: #1976d2;
    background: #bbdefb;
}
.episode-row-shell.active .episode-row {
    color: #ffffff;
}
.episode-row-shell.active .episode-row strong {
    color: #ffffff;
}
.episode-row-shell.active .episode-row small {
    color: #42a5f5;
}
.episode-row-shell.active .episode-row b {
    color: #ffffff;
}
.archive-badge {
    flex: 0 0 auto;
    padding: 1px 5px;
    border-radius: 999px;
    font-size: 9px;
    font-style: normal;
    font-weight: 700;
}
.archive-badge.archived {
    background: #e8f5e9;
    color: #2e7d32;
}
.archive-badge.failed {
    background: #ffebee;
    color: #d32f2f;
}
</style>
