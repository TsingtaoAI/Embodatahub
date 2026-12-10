<script setup lang="ts">
import { Alert, Button } from 'antdv-next'
import type { ArchiveItem, ArchiveState, MissionOption } from '../../api'
import type { Translation } from '../../i18n'

const props = defineProps<{
  copy: Translation
  missions: MissionOption[]
  missionUuid: string | null
  loading: boolean
  pending: boolean
  checkedCount: number
  state: ArchiveState | null
  results: ArchiveItem[] | null
  error: string | null
}>()
const emit = defineEmits<{ mission: [value: string]; archive: [] }>()
</script>

<template>
  <section class="archive-panel">
    <label>
      <span>{{ copy.archive.mission }}</span>
      <select
        :value="missionUuid ?? ''"
        :disabled="loading || !missions.length"
        @change="emit('mission', ($event.target as HTMLSelectElement).value)"
      >
        <option value="">
          {{ loading ? copy.archive.loadingMissions : copy.archive.chooseMission }}
        </option>
        <option v-for="mission in missions" :key="mission.uuid" :value="mission.uuid">
          {{ mission.name || mission.uuid }}
        </option>
      </select>
    </label>
    <Button :disabled="!missionUuid || !checkedCount" :loading="pending" @click="emit('archive')">
      {{ copy.archive.archiveChecked(checkedCount) }}
    </Button>
    <div aria-live="polite">
      <span>{{ copy.archive.hint }}</span>
      <p v-if="state">
        {{
          copy.archive.summary(state.summary.passed, state.summary.archived, state.summary.failed)
        }}
      </p>
      <p v-if="results">
        {{
          copy.archive.lastRun(
            results.filter((item) => item.status === 'archived').length,
            results.filter((item) => item.status === 'failed').length,
            results.filter((item) => item.status === 'skipped').length,
          )
        }}
      </p>
      <ul v-if="results">
        <li
          v-for="item in results.filter((entry) => entry.status === 'failed')"
          :key="item.episode_index"
        >
          Episode {{ item.episode_index }}: {{ item.error }}
        </li>
      </ul>
    </div>
    <Alert v-if="props.error" type="error" :title="props.error" />
  </section>
</template>

<style scoped>
.archive-panel {
  display: flex;
  flex-wrap: wrap;
  align-items: end;
  gap: 12px;
  padding: 16px;
}
label {
  display: grid;
  gap: 6px;
}
</style>
