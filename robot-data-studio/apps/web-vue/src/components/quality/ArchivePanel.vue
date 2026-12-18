<template>
  <section class="archive-panel">
    <label>
      <span>{{ copy.archive.mission }}</span>
      <select
        :value="missionUuid ?? ''"
        :disabled="loading || missions.length === 0"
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
      <p v-if="completeness">{{ completeness }}</p>
      <ul v-if="state?.items.length" class="bundle-entries">
        <li v-for="entry in state.items" :key="`bundle-${entry.episode_index}`">
          Episode {{ entry.episode_index }}: {{ bundleStatusLabel(entry.bundle_status) }}
          <template v-if="entry.status === 'failed'">
            — {{ copy.archive.badgeFailed }}
          </template>
          <template
            v-if="entry.bundle_status === 'incomplete' && (entry.missing_members?.length ?? 0)"
          >
            — {{ copy.archive.missingMembers(entry.missing_members.join(', ')) }}
          </template>
          <template v-if="entry.bundle_error || (entry.status === 'failed' && entry.error)">
            — {{ entry.bundle_error ?? entry.error }}
          </template>
        </li>
      </ul>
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

<script setup lang="ts">
import { computed } from 'vue'
import { Alert, Button } from 'antdv-next'
import type {
  ArchiveBundleStatus,
  ArchiveItem,
  ArchiveState,
  MissionOption,
} from '../../api'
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

const completeness = computed(() => {
  const summary = props.state?.summary
  if (!summary) return null
  return props.copy.archive.completeness(
    summary.artifact_completeness,
    summary.complete_bundles ?? 0,
    summary.archived_episodes ?? summary.archived,
  )
})

function bundleStatusLabel(status: ArchiveBundleStatus | undefined) {
  return props.copy.archive.bundleStatus[status ?? 'legacy_unverified']
}
</script>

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
