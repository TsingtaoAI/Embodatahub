<template>
    <section class="visual-quality">
        <div class="summary">
            <strong>{{ summary }}</strong>
            <div class="summary-metrics">
                <span>{{
                    copy.filterDetail.visualIssueIntervals(
                        evidence.incidents.length,
                    )
                }}</span>
                <span>{{
                    copy.filterDetail.visualAffectedCameras(
                        evidence.affected_camera_count,
                        evidence.camera_count,
                    )
                }}</span>
                <span>{{
                    copy.filterDetail.visualSampledFrames(
                        evidence.sampled_frame_count,
                    )
                }}</span>
                <span>{{
                    copy.filterDetail.visualFlaggedRate(issueRate)
                }}</span>
            </div>
        </div>
        <section
            v-if="evidence.incidents.length > 0"
            :aria-label="copy.filterDetail.visualTimeline"
        >
            <h4>{{ copy.filterDetail.visualTimeline }}</h4>
            <div class="timeline">
                <button
                    v-for="(incident, incidentIndex) in evidence.incidents"
                    :key="incident.id"
                    type="button"
                    class="marker"
                    :style="
                        markerStyle(
                            incident.start_timestamp,
                            incident.end_timestamp,
                        )
                    "
                    :aria-label="`${issueLabel(incident.issue)} ${incident.start_timestamp.toFixed(2)}s`"
                    @click="() => openIncident(incident, incidentIndex)"
                />
            </div>
        </section>
        <div v-if="evidence.incidents.length > 0" class="filters">
            <label
                >{{ copy.filterDetail.visualCamera }}
                <select v-model="camera">
                    <option value="all">
                        {{ copy.filterDetail.visualAllCameras }}
                    </option>
                    <option v-for="name in cameras" :key="name">
                        {{ name }}
                    </option>
                </select>
            </label>
            <label
                >{{ copy.filterDetail.visualIssueType }}
                <select v-model="issue">
                    <option value="all">
                        {{ copy.filterDetail.visualAllIssues }}
                    </option>
                    <option v-for="name in issues" :key="name" :value="name">
                        {{ issueLabel(name) }}
                    </option>
                </select>
            </label>
        </div>
        <p v-for="(row, index) in systemIssues" :key="index">
            {{ copy.filterDetail.visualSystemIssue }}: {{ row.camera }} ·
            {{ issueLabel(String(row.issue)) }}
        </p>
        <p v-if="evidence.incidents.length === 0 && systemIssues.length === 0">
            {{ copy.filterDetail.visualClean }}
        </p>
        <article
            v-for="(incident, incidentIndex) in visibleIncidents"
            :id="incidentId(incident.id)"
            :key="incident.id"
            class="incident"
        >
            <strong
                >{{ incident.camera }} ·
                {{ issueLabel(incident.issue) }}</strong
            >
            <p>
                {{ copy.filterDetail.visualFrame }}
                {{ incident.start_frame }}–{{ incident.end_frame }} ·
                {{ incident.start_timestamp.toFixed(2) }}–{{
                    incident.end_timestamp.toFixed(2)
                }}s · {{ incident.sample_count }}
                {{ copy.filterDetail.visualSamples }}
            </p>
            <button
                v-for="frame in incident.representative_frames"
                :key="frame.frame"
                type="button"
                @click="() => showPreview(incident, frame, incidentIndex)"
            >
                <span
                    v-if="
                        failedImages.has(
                            frameUrl(incident.camera, frame.frame, 640),
                        )
                    "
                    >{{ copy.filterDetail.visualImageUnavailable }}</span
                >
                <img
                    v-else
                    :src="frameUrl(incident.camera, frame.frame, 640)"
                    :alt="`${incident.camera} frame ${frame.frame}`"
                    @error="
                        () =>
                            markFailed(
                                frameUrl(incident.camera, frame.frame, 640),
                            )
                    "
                />
                <small
                    >{{ copy.filterDetail.visualFrame }}
                    {{ frame.frame }}</small
                >
            </button>
            <p>
                {{ copy.filterDetail.visualObserved }}:
                {{ incident.worst_value }} ·
                {{ copy.filterDetail.visualThreshold }}:
                {{ incident.threshold }}
            </p>
        </article>
        <section v-if="Object.keys(evidence.metrics).length > 0">
            <button
                type="button"
                :aria-expanded="metricsOpen"
                @click="metricsOpen = !metricsOpen"
            >
                {{ copy.filterDetail.visualMetrics }}
            </button>
            <VisualMetrics
                v-if="metricsOpen"
                :metrics="evidence.metrics"
                :thresholds="detail.thresholds.visual_quality ?? {}"
                :duration="evidence.episode_duration_seconds"
            />
        </section>
        <Modal
            :open="Boolean(preview)"
            :title="preview?.alt"
            :footer="null"
            @cancel="preview = null"
        >
            <img
                v-if="preview"
                :src="preview.url"
                :alt="preview.alt"
                class="preview-image"
            />
            <p v-if="preview">
                {{ copy.filterDetail.visualFrame }} {{ preview.frame }}
            </p>
        </Modal>
    </section>
</template>

<script setup lang="ts">
import { Modal } from 'antdv-next';
import { computed, ref, watch } from 'vue';
import {
    apiUrl,
    type FilterDetail,
    type VisualQualityIncident,
} from '../../../api';
import type { Translation } from '../../../i18n';
import type { EvidenceSelection } from '../evidenceSelection';
import { selectionFromVisualIncident } from '../evidenceSelection';
import VisualMetrics from './VisualMetrics.vue';

const props = defineProps<{
    copy: Translation;
    projectId: string;
    detail: FilterDetail;
}>();
const emit = defineEmits<{ select: [selection: EvidenceSelection] }>();
const camera = ref('all');
const issue = ref('all');
const metricsOpen = ref(false);
const preview = ref<{ url: string; alt: string; frame: number } | null>(null);
const failedImages = ref<Set<string>>(new Set());
const evidence = computed(() => props.detail.visual_quality!);
const cameras = computed(() =>
    [...new Set(evidence.value.incidents.map((item) => item.camera))].sort(),
);
const issues = computed(() =>
    [...new Set(evidence.value.incidents.map((item) => item.issue))].sort(),
);
const visibleIncidents = computed(() =>
    evidence.value.incidents.filter(
        (item) =>
            (camera.value === 'all' || item.camera === camera.value) &&
            (issue.value === 'all' || item.issue === issue.value),
    ),
);
const systemIssues = computed(() =>
    props.detail.table_rows.filter((row) =>
        ['video_missing', 'decode_failed'].includes(String(row.issue ?? '')),
    ),
);
const issueRate = computed(() =>
    evidence.value.sampled_frame_count
        ? (
              (evidence.value.issue_sample_count /
                  evidence.value.sampled_frame_count) *
              100
          ).toFixed(1)
        : '0.0',
);
const summary = computed(() => {
    if (props.detail.status === 'skipped')
        return props.copy.filterDetail.visualSystemIssue;
    if (props.detail.status === 'passed' && evidence.value.issue_sample_count)
        return props.copy.filterDetail.visualPassWithIssues(
            evidence.value.issue_sample_count,
        );
    if (props.detail.status === 'review')
        return props.copy.filterDetail.visualReviewSummary(
            evidence.value.issue_sample_count,
        );
    return props.copy.filterDetail.visualClean;
});
watch(
    () => props.detail.episode_index,
    () => {
        camera.value = 'all';
        issue.value = 'all';
        metricsOpen.value = false;
        preview.value = null;
        failedImages.value = new Set();
    },
);

function issueLabel(value: string) {
    return props.copy.filterDetail.visualIssueLabels[value] ?? value;
}
function frameUrl(cameraName: string, frame: number, width: number) {
    const base = `/api/projects/${encodeURIComponent(props.projectId)}/episodes/${props.detail.episode_index}/visual-quality/frame`;
    return apiUrl(
        `${base}?camera=${encodeURIComponent(cameraName)}&frame=${frame}&width=${width}`,
    );
}
function markFailed(url: string) {
    failedImages.value = new Set(failedImages.value).add(url);
}
function incidentId(id: string) {
    return `visual-incident-${id.replaceAll(/[^a-zA-Z0-9_-]/g, '-')}`;
}
function openIncident(incident: VisualQualityIncident, index: number) {
    emit(
        'select',
        selectionFromVisualIncident(props.detail, incident, null, index),
    );
    document
        .querySelector(`#${incidentId(incident.id)}`)
        ?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}
function markerStyle(start: number, end: number) {
    const duration = Math.max(evidence.value.episode_duration_seconds, 0.001);
    const left = Math.min(100, Math.max(0, (start / duration) * 100));
    const width = Math.min(
        Math.max(0.8, ((end - start) / duration) * 100),
        100 - left,
    );
    return { left: `${left}%`, width: `${width}%` };
}
function showPreview(
    incident: VisualQualityIncident,
    frame: { frame: number; timestamp: number },
    index: number,
) {
    preview.value = {
        url: frameUrl(incident.camera, frame.frame, 1600),
        alt: `${issueLabel(incident.issue)} evidence at frame ${frame.frame} from ${incident.camera}`,
        frame: frame.frame,
    };
    emit(
        'select',
        selectionFromVisualIncident(props.detail, incident, frame, index),
    );
}
</script>

<style scoped>
.summary,
.incident {
    padding: 12px;
    border: 1px solid #e2e8f0;
    margin-bottom: 12px;
}
.summary-metrics,
.filters {
    display: flex;
    flex-wrap: wrap;
    gap: 16px;
}
.filters label {
    display: grid;
    gap: 6px;
}
.timeline {
    position: relative;
    height: 12px;
    background: #e2e8f0;
}
.marker {
    position: absolute;
    height: 12px;
    border: 0;
    background: #ef4444;
    cursor: pointer;
}
.incident button {
    display: inline-grid;
    gap: 4px;
}
.incident img {
    max-width: 180px;
}
.preview-image {
    max-width: 100%;
    max-height: 75vh;
}
</style>
