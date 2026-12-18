<template>
  <section class="filter-detail">
    <h3>{{ detail.title }}</h3>
    <p>{{ detail.status }} <span v-if="detail.skipped_reason">· {{ detail.skipped_reason }}</span></p>
    <VisualQuality
      v-if="detail.visual_quality"
      :copy="copy"
      :project-id="projectId"
      :detail="detail"
      @select="emit('select', $event)"
    />
    <MetadataInspection v-else-if="detail.stage_id === 'metadata_completeness'" :copy="copy" :detail="detail" />
    <template v-else>
      <div v-if="detail.stage_id === 'orientation_alignment'" class="axis-scene" aria-label="Orientation axes">
        <span>x</span><span>y</span><span>z</span>
      </div>
      <SignalChart :detail="detail" :highlight="highlight ?? null" />
      <p v-if="detail.table_rows.length === 0">{{ detail.skipped_reason ? copy.filterDetail.needsConfig : copy.filterDetail.noFlaggedFrames }}</p>
      <table v-else>
        <tbody>
          <tr v-for="(row, index) in detail.table_rows" :key="index">
            <td v-for="(value, key) in row" :key="key"><strong>{{ key }}</strong>: {{ value }}</td>
          </tr>
        </tbody>
      </table>
    </template>
    <ul>
      <li v-for="finding in detail.findings" :key="`${finding.code}-${finding.message}`">{{ finding.message }}</li>
    </ul>
  </section>
</template>

<script setup lang="ts">
import type { FilterDetail } from '../../api'
import type { Translation } from '../../i18n'
import type { EvidenceSelection } from './evidenceSelection'
import MetadataInspection from './MetadataInspection.vue'
import VisualQuality from './visual/VisualQuality.vue'
import SignalChart from './SignalChart.vue'
import type { SignalHighlightBand } from './signalInterval'

defineProps<{
  copy: Translation
  projectId: string
  detail: FilterDetail
  highlight?: SignalHighlightBand | null
}>()

const emit = defineEmits<{ select: [selection: EvidenceSelection] }>()

</script>

<style scoped>
.filter-detail { padding: 16px; }
.axis-scene { display: flex; gap: 16px; color: #1677ff; }
td { padding: 8px; border-bottom: 1px solid #eee; }
</style>
