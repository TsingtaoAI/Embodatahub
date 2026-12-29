<template>
    <section class="linked-timeline" :aria-label="copy.title">
        <header class="timeline-head">
            <div>
                <strong>{{ copy.title }}</strong>
                <span class="timeline-description">{{ copy.description }}</span>
            </div>
            <Space wrap>
                <Button size="small" @click="togglePlay">{{
                    videoRef?.paused === false ? copy.pause : copy.play
                }}</Button>
                <Select
                    v-model:value="selectedCamera"
                    size="small"
                    :options="cameraOptions"
                    :placeholder="copy.noCamera"
                    style="min-width: 220px"
                />
                <Tag v-if="selectedCamera"
                    >{{ copy.camera }}: {{ selectedCamera }}</Tag
                >
            </Space>
        </header>

        <Alert v-if="videoError" type="error" :message="videoError" show-icon />
        <Alert
            v-if="boundaryNote"
            type="info"
            :message="boundaryNote"
            show-icon
        />
        <Alert
            v-if="seekReason"
            type="warning"
            :message="copy.reasons[seekReason] ?? copy.seekUnavailable"
            show-icon
        />

        <div class="timeline-media">
            <video
                v-if="videoUrl"
                ref="videoRef"
                :src="videoUrl"
                preload="metadata"
                class="timeline-video"
                @timeupdate="onVideoTime"
                @error="videoError = copy.videoUnavailable"
            />
            <Empty v-else :description="copy.videoUnavailable" :image="null" />
            <div class="timeline-curve">
                <div class="curve-label">{{ curveSourceLabel }}</div>
                <svg viewBox="0 0 720 120" role="img" :aria-label="copy.title">
                    <rect width="720" height="120" fill="#f8fafc" rx="6" />
                    <rect
                        v-if="selectedBand"
                        class="selected-band"
                        :x="bandX"
                        y="0"
                        :width="bandWidth"
                        height="120"
                        fill="rgba(250,204,21,0.3)"
                    />
                    <polyline
                        v-if="curvePolyline"
                        :points="curvePolyline"
                        fill="none"
                        stroke="#1677ff"
                        stroke-width="2"
                    />
                    <line
                        :x1="cursorX"
                        :x2="cursorX"
                        y1="0"
                        y2="120"
                        stroke="#dc2626"
                        stroke-width="2"
                    />
                </svg>
            </div>
        </div>

        <div class="timeline-ruler">
            <Slider
                :min="0"
                :max="duration ?? 0"
                :step="0.1"
                :value="clock.currentTime.value"
                :marks="rulerMarks"
                :disabled="!duration"
                @change="onSliderChange"
            />
            <span class="timeline-time"
                >{{ formatTime(clock.currentTime.value) }} /
                {{
                    duration
                        ? formatTime(duration)
                        : copy.reasons['duration-unavailable']
                }}</span
            >
        </div>

        <div ref="viewport" class="timeline-tracks" @scroll="onViewportScroll">
            <div class="timeline-canvas" :style="{ width: `${canvasWidth}px` }">
                <div
                    v-for="track in tracks"
                    :key="track.key"
                    class="timeline-track"
                >
                    <span class="track-label">{{ track.label }}</span>
                    <div class="track-lane">
                        <button
                            v-for="item in visibleItems(track.items)"
                            :key="item.key"
                            type="button"
                            class="track-item"
                            :class="{
                                selected: item.selection.key === selection?.key,
                            }"
                            :style="itemStyle(item)"
                            :title="item.label"
                            @click="() => selectItem(item)"
                        >
                            {{ item.label }}
                        </button>
                        <span
                            v-if="track.items.length === 0"
                            class="track-empty"
                        >
                            {{
                                track.key === 'event'
                                    ? copy.emptyEvents
                                    : copy.emptyTimeline
                            }}
                        </span>
                    </div>
                </div>
            </div>
        </div>
    </section>
</template>

<script setup lang="ts">
import { Alert, Button, Empty, Select, Slider, Space, Tag } from 'antdv-next';
import {
    computed,
    nextTick,
    onBeforeUnmount,
    onMounted,
    ref,
    watch,
} from 'vue';
import {
    apiUrl,
    getEpisodeVideoUrl,
    type Episode,
    type FilterStageId,
    type LabelTimeline,
    type NormalizedEventEntry,
    type ReportSignals,
} from '../../api';
import type {
    AnnotationClock,
    ClockRange,
    ClockUnavailableReason,
} from '../../composables/useAnnotationClock';
import type { Translation } from '../../i18n';
import {
    buildAnnotationTracks,
    cameraStart,
    locateItem,
    type AnnotationTrackItem,
} from './annotationTracks';
import type { EvidenceSelection } from './evidenceSelection';

const props = defineProps<{
    projectId: string;
    episode: Episode | null;
    timeline: LabelTimeline | null;
    events: NormalizedEventEntry[];
    reportSignals: ReportSignals | null;
    selection: EvidenceSelection | null;
    clock: AnnotationClock;
    copy: Translation;
}>();
const emit = defineEmits<{
    select: [selection: EvidenceSelection];
    stage: [stage: FilterStageId];
}>();

const copy = computed(() => props.copy.linkedTimeline);
const videoRef = ref<HTMLVideoElement | null>(null);
const viewport = ref<HTMLElement | null>(null);
const selectedCamera = ref<string | null>(null);
const videoUrl = ref<string | null>(null);
const videoError = ref<string | null>(null);
const boundaryNote = ref<string | null>(null);
const seekReason = ref<ClockUnavailableReason | null>(null);
const highlightOverride = ref<ClockRange | null>(null);
const selectionBlocked = ref(false);
const scrollLeft = ref(0);
const viewportWidth = ref(720);
const pixelsPerSecond = 6;
let seekFrame: number | null = null;
let pendingSeek: number | null = null;
let mediaRequest = 0;

const tracks = computed(() =>
    buildAnnotationTracks({
        timeline: props.timeline,
        events: props.events,
        projectId: props.projectId,
        episode: props.episode,
        labels: copy.value.tracks,
    }),
);
const duration = computed(() => props.clock.duration.value);
const cameraOptions = computed(() =>
    Object.keys(props.episode?.video_files ?? {}).map((value) => ({
        label: value,
        value,
    })),
);
const canvasWidth = computed(() =>
    Math.max(720, Math.ceil((duration.value ?? 0) * pixelsPerSecond)),
);
const curveSource = computed(() => {
    if (props.selection?.stageId) return 'detail';
    if (props.reportSignals?.gripper_series?.length) return 'report';
    return 'unavailable';
});
const curveSourceLabel = computed(() => {
    if (curveSource.value === 'detail') return copy.value.curveFromDetail;
    if (curveSource.value === 'report') return copy.value.curveFromReport;
    return copy.value.curveUnavailable;
});
const rulerMarks = computed<Record<number, string>>(() => {
    if (!duration.value) return {};
    return [0, 0.25, 0.5, 0.75, 1].reduce<Record<number, string>>(
        (marks, ratio) => {
            const seconds = duration.value! * ratio;
            marks[seconds] = formatTime(seconds);
            return marks;
        },
        {},
    );
});

function formatTime(seconds: number): string {
    const minutes = Math.floor(seconds / 60);
    const rest = Math.floor(seconds % 60);
    return `${String(minutes).padStart(2, '0')}:${String(rest).padStart(2, '0')}`;
}

function resolveSelectionBand(): ClockRange | null {
    if (!props.selection) return null;
    const camera =
        props.selection.frame?.camera ??
        (Object.keys(props.episode?.video_files ?? {}).length === 1
            ? Object.keys(props.episode?.video_files ?? {})[0]
            : null);
    const offset =
        camera && props.episode
            ? (props.episode.video_start_seconds?.[camera] ?? 0)
            : 0;
    return props.clock.resolveRange(
        {
            startSeconds: props.selection.interval.startSeconds,
            endSeconds: props.selection.interval.endSeconds,
            startFrame: props.selection.interval.startFrame,
            endFrame: props.selection.interval.endFrame,
        },
        offset,
    ).range;
}

const selectedBand = computed(() =>
    selectionBlocked.value
        ? null
        : (highlightOverride.value ?? resolveSelectionBand()),
);
const bandX = computed(() =>
    selectedBand.value && duration.value
        ? (selectedBand.value.startSeconds / duration.value) * 720
        : 0,
);
const bandWidth = computed(() => {
    if (!selectedBand.value || !duration.value) return 0;
    return Math.max(
        2,
        ((selectedBand.value.endSeconds - selectedBand.value.startSeconds) /
            duration.value) *
            720,
    );
});
const cursorX = computed(() =>
    duration.value ? (props.clock.currentTime.value / duration.value) * 720 : 0,
);
const curvePolyline = computed(() => {
    const points = props.reportSignals?.gripper_series?.[0]?.points ?? [];
    if (points.length === 0 || !duration.value) return '';
    const width = Math.max(2, Math.ceil(canvasWidth.value / 6));
    const stride = Math.max(1, Math.ceil(points.length / width));
    const values = points.filter(
        (_, index) => index % stride === 0 || index === points.length - 1,
    );
    const minimum = Math.min(...values.map((point) => point.value));
    const maximum = Math.max(...values.map((point) => point.value));
    const span = Math.max(maximum - minimum, 1e-9);
    return values
        .map((point) => {
            const x = Math.min(
                720,
                Math.max(0, (point.timestamp / duration.value!) * 720),
            );
            const y = 110 - ((point.value - minimum) / span) * 90;
            return `${x.toFixed(1)},${y.toFixed(1)}`;
        })
        .join(' ');
});

function onSliderChange(value: number | [number, number]): void {
    pendingSeek = Array.isArray(value) ? value[0] : value;
    if (seekFrame !== null) return;
    const schedule =
        globalThis.requestAnimationFrame ??
        ((callback: FrameRequestCallback) =>
            globalThis.setTimeout(() => {
                callback(performance.now());
            }, 16) as unknown as number);
    seekFrame = -1;
    const scheduled = schedule(() => {
        const next = pendingSeek;
        pendingSeek = null;
        seekFrame = null;
        if (next !== null) props.clock.seek(next);
    });
    if (seekFrame !== null) seekFrame = scheduled;
}

function onVideoTime(): void {
    const time = videoRef.value?.currentTime;
    if (
        typeof time === 'number' &&
        Math.abs(props.clock.currentTime.value - time) > 0.3
    ) {
        props.clock.seek(time);
    }
}

function togglePlay(): void {
    const video = videoRef.value;
    if (!video) return;
    if (video.paused) void video.play().catch(() => {});
    else video.pause();
}

function selectItem(item: AnnotationTrackItem): void {
    emit('select', item.selection);
    const located = locateItem(item, props.episode, props.clock);
    if (!located.range) {
        seekReason.value = located.reason;
        return;
    }
    seekReason.value = null;
    selectionBlocked.value = false;
    if (located.camera) selectedCamera.value = located.camera;
    props.clock.seek(located.range.startSeconds);
    highlightOverride.value = located.range;
    if (item.stageId) emit('stage', item.stageId);
    void nextTick(() => {
        if (videoRef.value)
            videoRef.value.currentTime = located.range!.startSeconds;
    });
}

function visibleItems(items: AnnotationTrackItem[]): AnnotationTrackItem[] {
    if (!duration.value) return items;
    const start = scrollLeft.value / pixelsPerSecond;
    const end = (scrollLeft.value + viewportWidth.value) / pixelsPerSecond;
    return items.filter((item) => {
        const resolved = props.clock.resolveRange(
            item.interval,
            cameraStart(item, props.episode),
        );
        if (!resolved.range) return true;
        return (
            resolved.range.endSeconds >= start &&
            resolved.range.startSeconds <= end
        );
    });
}

function itemStyle(item: AnnotationTrackItem): Record<string, string> {
    const resolved = props.clock.resolveRange(
        item.interval,
        cameraStart(item, props.episode),
    );
    const ratio =
        resolved.range && duration.value
            ? Math.min(
                  1,
                  Math.max(0, resolved.range.startSeconds / duration.value),
              )
            : 0;
    return { left: `${(ratio * 100).toFixed(2)}%` };
}

function onViewportScroll(event: Event): void {
    scrollLeft.value = (event.target as HTMLElement).scrollLeft;
}

watch(
    () => props.episode,
    (episode) => {
        props.clock.reset();
        selectionBlocked.value = true;
        const keys = Object.keys(episode?.video_files ?? {});
        selectedCamera.value = keys[0] ?? null;
        highlightOverride.value = null;
        seekReason.value = null;
        videoUrl.value = null;
        videoError.value = null;
        boundaryNote.value = null;
    },
    { immediate: true },
);
watch(
    () => props.selection?.key ?? null,
    () => {
        const camera = props.selection?.frame?.camera;
        if (
            camera &&
            props.episode?.video_files &&
            camera in props.episode.video_files
        ) {
            selectedCamera.value = camera;
        }
        selectionBlocked.value = false;
        highlightOverride.value = null;
    },
);
watch(
    () => props.clock.currentTime.value,
    (time) => {
        const video = videoRef.value;
        if (video && Math.abs(video.currentTime - time) > 0.3)
            video.currentTime = time;
    },
);
watch(
    [() => props.projectId, () => props.episode?.episode_index, selectedCamera],
    async ([projectId, episodeIndex, camera]) => {
        const requestId = ++mediaRequest;
        videoUrl.value = null;
        videoError.value = null;
        boundaryNote.value = null;
        if (!projectId || episodeIndex === undefined || !camera) return;
        try {
            const response = await getEpisodeVideoUrl(
                projectId,
                episodeIndex,
                camera,
            );
            if (requestId !== mediaRequest) return;
            videoUrl.value = apiUrl(response.url);
            boundaryNote.value = response.boundary;
        } catch (error) {
            if (requestId !== mediaRequest) return;
            videoError.value =
                error instanceof Error
                    ? error.message
                    : copy.value.videoUnavailable;
        }
    },
    { immediate: true },
);

onMounted(() => {
    viewportWidth.value = viewport.value?.clientWidth || viewportWidth.value;
});
onBeforeUnmount(() => {
    if (seekFrame !== null) {
        const cancel =
            globalThis.cancelAnimationFrame ?? globalThis.clearTimeout;
        cancel(seekFrame);
        seekFrame = null;
    }
});
defineExpose({ onSliderChange });
</script>

<style scoped>
.linked-timeline {
    border: 1px solid #e2e8f0;
    border-radius: 8px;
    padding: 12px;
    display: grid;
    gap: 10px;
}
.timeline-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
}
.timeline-description {
    margin-left: 8px;
    color: #64748b;
    font-size: 12px;
}
.timeline-media {
    display: grid;
    grid-template-columns: minmax(240px, 1fr) minmax(240px, 1fr);
    gap: 12px;
}
.timeline-video {
    width: 100%;
    max-height: 240px;
    background: #0f172a;
    border-radius: 6px;
}
.timeline-curve svg {
    width: 100%;
    max-height: 140px;
}
.curve-label {
    color: #64748b;
    font-size: 12px;
    margin-bottom: 4px;
}
.timeline-ruler {
    display: grid;
    grid-template-columns: 1fr auto;
    align-items: center;
    gap: 12px;
}
.timeline-time {
    font-variant-numeric: tabular-nums;
    font-size: 12px;
}
.timeline-tracks {
    overflow-x: auto;
}
.timeline-track {
    display: grid;
    grid-template-columns: 96px 1fr;
    align-items: center;
    min-height: 32px;
    border-top: 1px solid #f1f5f9;
}
.track-label {
    font-size: 12px;
    color: #475569;
}
.track-lane {
    position: relative;
    height: 28px;
}
.track-item {
    position: absolute;
    top: 3px;
    max-width: 160px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    border: 1px solid #94a3b8;
    border-radius: 4px;
    background: #fff;
    font-size: 11px;
    cursor: pointer;
}
.track-item.selected {
    border-color: #1677ff;
    background: #e6f4ff;
}
.track-empty {
    color: #94a3b8;
    font-size: 12px;
}
</style>
