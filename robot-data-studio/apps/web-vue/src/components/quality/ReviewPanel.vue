<script setup lang="ts">
import { computed } from 'vue'
import { Button } from 'antdv-next'
import type { EpisodeQualityResult, FilterStageId, ReviewAction, StageDecision } from '../../api'
import type { Translation } from '../../i18n'

const props = defineProps<{ copy: Translation; quality: EpisodeQualityResult; pending: boolean; requiresRerun?: boolean }>()
const emit = defineEmits<{ review: [action: ReviewAction]; open: [stage: FilterStageId] }>()

function stageForFinding(code: string): FilterStageId | undefined {
  const stages: Record<string, FilterStageId> = {
    visual_quality: 'visual_quality', video_missing: 'visual_quality',
    action_jump: 'sudden_change', sudden_change: 'sudden_change',
    time_sync: 'state_action_alignment', state_action_alignment: 'state_action_alignment',
    extreme_value: 'extreme_value', kinematic_consistency: 'kinematic_consistency',
    kinematic_consistency_unconfigured: 'kinematic_consistency',
    orientation_alignment: 'orientation_alignment', orientation_alignment_unconfigured: 'orientation_alignment',
    metadata_completeness: 'metadata_completeness',
  }
  return stages[code]
}
const stage = computed(() => props.quality.review?.stage ?? 'pending')
const entries = computed(() => {
  const result: Array<{ label: string; decision: StageDecision }> = []
  const review = props.quality.review
  if (review?.verification) {
    result.push({
      label:
        review.verification.action === 'reject'
          ? props.copy.review.rejectedAtVerification
          : props.copy.review.verifiedBy,
      decision: review.verification,
    })
  }
  if (review?.approval) {
    result.push({
      label:
        review.approval.action === 'reject'
          ? props.copy.review.rejectedAtApproval
          : props.copy.review.approvedBy,
      decision: review.approval,
    })
  }
  if (review?.manual) {
    result.push({
      label:
        review.manual.action === 'reject'
          ? props.copy.review.stageRejected
          : props.copy.review.decidedDirectly,
      decision: review.manual,
    })
  }
  return result
})
</script>

<template>
  <section class="review-panel">
    <div v-if="requiresRerun">
      <strong>{{ copy.quality.rerunRequired }}</strong>
      <p>{{ copy.quality.rerunExplanation }}</p>
    </div>
    <p>
      {{ copy.status[quality.status] }} · {{ quality.score == null ? copy.status.unscored : `${Math.round(quality.score * 100)} / 100` }} · {{ quality.source }}
    </p>
    <dl>
      <dt>{{ copy.quality.dataQuality }}</dt>
      <dd>{{ quality.data_quality_score == null ? copy.quality.notEvaluated : Math.round(quality.data_quality_score * 100) }}</dd>
      <dt>{{ copy.quality.taskSuccess }}</dt>
      <dd>{{ quality.task_success_score == null ? copy.quality.notEvaluated : Math.round(quality.task_success_score * 100) }}</dd>
      <template v-for="(value, name) in quality.per_attribute_scores" :key="name">
        <dt>{{ String(name).replaceAll('_', ' ') }}</dt><dd>{{ Math.round(value * 100) }}</dd>
      </template>
    </dl>
    <h3>{{ copy.quality.issuesFound(quality.findings.length) }}</h3>
    <p v-if="!quality.findings.length">{{ copy.quality.noFindings }}</p>
    <ul v-else>
      <li v-for="finding in quality.findings" :key="`${finding.code}-${finding.message}`">
        <button v-if="stageForFinding(finding.code)" type="button" @click="emit('open', stageForFinding(finding.code)!)">
          {{ finding.message }}
        </button>
        <span v-else>{{ finding.message }}</span>
      </li>
    </ul>
    <div v-if="stage === 'pending' || stage === 'verified'" class="review-actions">
      <Button v-if="stage === 'pending'" :disabled="pending" @click="emit('review', 'verify')">
        {{ copy.review.verify }}
      </Button>
      <Button v-else :disabled="pending" @click="emit('review', 'approve')">
        {{ copy.review.approve }}
      </Button>
      <Button :disabled="pending" danger @click="emit('review', 'reject')">
        {{ copy.review.reject }}
      </Button>
    </div>
    <p v-else>{{ stage === 'approved' ? copy.review.stageApproved : copy.review.stageRejected }}</p>
    <p v-if="!entries.length">{{ copy.review.neverReviewed }}</p>
    <div v-else>
      <h3>{{ copy.review.trail }}</h3>
      <p v-for="entry in entries" :key="`${entry.label}-${entry.decision.at}`">
        <strong>{{ entry.label }}</strong>
        {{
          entry.decision.actor.anonymous
            ? copy.review.anonymous
            : entry.decision.actor.name || entry.decision.actor.email || entry.decision.actor.uuid
        }}
        <small>{{ new Date(entry.decision.at).toLocaleString() }}</small>
        <em v-if="entry.decision.note">{{ entry.decision.note }}</em>
      </p>
      <small v-if="quality.review?.manual">{{ copy.review.directHint }}</small>
    </div>
  </section>
</template>

<style scoped>
.review-panel {
  padding: 16px;
  border-left: 1px solid #eee;
}
dl { display: grid; grid-template-columns: 1fr auto; gap: 4px 12px; }
dd { margin: 0; }
.review-actions {
  display: flex;
  gap: 8px;
}
</style>
