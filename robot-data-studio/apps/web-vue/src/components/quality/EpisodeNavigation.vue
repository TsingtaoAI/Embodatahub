<template>
  <div class="episode-navigation">
    <Input
      :value="search"
      :placeholder="copy.filters.search"
      :aria-label="copy.filters.search"
      @update:value="emit('update:search', $event)"
    />
    <template v-if="summary?.results.length">
      <section v-for="group in groups" :key="group.status">
        <div class="folder-heading">
          <input
            type="checkbox"
            :aria-label="group.label"
            :checked="
              group.episodes.length > 0 &&
              group.episodes.every((episode) => checked.includes(episode.episode_index))
            "
            :disabled="group.episodes.length === 0"
            :indeterminate.prop="group.episodes.some((episode) => checked.includes(episode.episode_index)) && !group.episodes.every((episode) => checked.includes(episode.episode_index))"
            @change="() => toggleGroup(group.episodes)"
          />
          <Button
            type="link"
            :aria-expanded="!collapsed.includes(group.status)"
            @click="() => toggleFolder(group.status)"
          >
            {{ group.label }} ({{ group.episodes.length }})
          </Button>
        </div>
        <ul v-if="!collapsed.includes(group.status)">
          <li v-for="episode in group.episodes" :key="episode.episode_index">
            <input
              type="checkbox"
              :aria-label="`Select episode ${episode.episode_index}`"
              :checked="checked.includes(episode.episode_index)"
              @change="
                toggleEpisode(episode.episode_index, ($event.target as HTMLInputElement).checked)
              "
            />
            <Button
              type="link"
              :aria-current="episode.episode_index === selected ? 'true' : undefined"
              @click="() => emit('select', episode.episode_index)"
            >
              Episode {{ String(episode.episode_index).padStart(6, '0') }}
            </Button>
            <span v-if="archiveItems?.find((item) => item.episode_index === episode.episode_index)?.status === 'archived'">{{ copy.archive.badgeArchived }}</span>
            <span v-else-if="archiveItems?.find((item) => item.episode_index === episode.episode_index)?.status === 'failed'">{{ copy.archive.badgeFailed }}</span>
          </li>
        </ul>
      </section>
    </template>
    <ul v-else>
      <li v-for="episode in episodes" :key="episode.episode_index">
        <input
          type="checkbox"
          :aria-label="`Select episode ${episode.episode_index}`"
          :checked="checked.includes(episode.episode_index)"
          @change="
            toggleEpisode(episode.episode_index, ($event.target as HTMLInputElement).checked)
          "
        />
        <Button
          type="link"
          :aria-current="episode.episode_index === selected ? 'true' : undefined"
          @click="() => emit('select', episode.episode_index)"
        >
          Episode {{ String(episode.episode_index).padStart(6, '0') }}
        </Button>
      </li>
    </ul>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Button, Input } from 'antdv-next'
import type { ArchiveEntry, CleaningStatus, CleaningSummary, Episode } from '../../api'
import type { Translation } from '../../i18n'

const props = defineProps<{
  copy: Translation
  episodes: Episode[]
  summary: CleaningSummary | null
  selected: number | null
  checked: number[]
  search: string
  archiveItems?: ArchiveEntry[]
}>()
const emit = defineEmits<{
  'update:search': [value: string]
  'update:checked': [value: number[]]
  select: [index: number]
}>()
const collapsed = ref<CleaningStatus[]>([])
const groups = computed(() => {
  if (!props.summary) return []
  return (['review', 'excluded', 'passed'] as CleaningStatus[]).map((status) => ({
    status,
    label: props.copy.status[status],
    episodes: props.episodes.filter(
      (episode) =>
        props.summary?.results.find((result) => result.episode_index === episode.episode_index)
          ?.status === status,
    ),
  }))
})

function toggleEpisode(index: number, checked: boolean) {
  const next = new Set(props.checked)
  if (checked) next.add(index)
  else next.delete(index)
  emit('update:checked', [...next])
}

function toggleGroup(episodes: Episode[]) {
  const indexes = episodes.map((episode) => episode.episode_index)
  const next = new Set(props.checked)
  const allChecked = indexes.every((index) => next.has(index))
  for (const index of indexes) {
    if (allChecked) next.delete(index)
    else next.add(index)
  }
  emit('update:checked', [...next])
}

function toggleFolder(status: CleaningStatus) {
  collapsed.value = collapsed.value.includes(status)
    ? collapsed.value.filter((item) => item !== status)
    : [...collapsed.value, status]
}
</script>

<style scoped>
ul {
  list-style: none;
  margin: 8px 0;
  padding: 0;
}
.folder-heading {
  display: flex;
  align-items: center;
}
</style>
