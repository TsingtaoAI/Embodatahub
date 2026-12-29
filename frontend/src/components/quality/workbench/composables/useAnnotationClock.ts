import { computed, ref, type Ref } from 'vue';

export type ClockUnavailableReason =
    | 'fps-unavailable'
    | 'duration-unavailable'
    | 'no-range'
    | 'invalid-range'
    | 'out-of-range'
    | 'camera-unavailable';

export interface ClockRange {
    startSeconds: number;
    endSeconds: number;
}

export interface ClockRangeResult {
    range: ClockRange | null;
    reason: ClockUnavailableReason | null;
}

export interface ClockIntervalInput {
    startSeconds?: number | null;
    endSeconds?: number | null;
    startFrame?: number | null;
    endFrame?: number | null;
}

function positive(value: number | null | undefined): number | null {
    return typeof value === 'number' && Number.isFinite(value) && value > 0
        ? value
        : null;
}

function nonNegative(value: number | null | undefined): number | null {
    return typeof value === 'number' && Number.isFinite(value) && value >= 0
        ? value
        : null;
}

export function useAnnotationClock(options: {
    durationSeconds: Ref<number | null>;
    frameCount: Ref<number | null>;
    fps: Ref<number | null>;
}) {
    const currentTime = ref(0);
    const duration = computed(() => {
        const explicit = positive(options.durationSeconds.value);
        if (explicit !== null) return explicit;
        const frames = positive(options.frameCount.value);
        const fps = positive(options.fps.value);
        return frames !== null && fps !== null ? frames / fps : null;
    });

    function seek(value: number): boolean {
        const next = nonNegative(value);
        if (next === null) return false;
        const limit = duration.value;
        if (limit !== null && next > limit) return false;
        currentTime.value = next;
        return true;
    }

    function reset(): void {
        currentTime.value = 0;
    }

    function frameToTime(
        frame: number | null | undefined,
        cameraStart = 0,
    ): number | null {
        const index = nonNegative(frame);
        const fps = positive(options.fps.value);
        const offset = nonNegative(cameraStart);
        const limit = duration.value;
        if (index === null || fps === null || offset === null || limit === null)
            return null;
        const result = offset + index / fps;
        return Number.isFinite(result) && result <= limit ? result : null;
    }

    function resolveRange(
        item: ClockIntervalInput | null | undefined,
        cameraStart = 0,
    ): ClockRangeResult {
        const explicitStart = nonNegative(item?.startSeconds);
        const explicitEnd = nonNegative(item?.endSeconds);
        if (explicitStart !== null && explicitEnd !== null) {
            if (explicitEnd < explicitStart)
                return { range: null, reason: 'invalid-range' };
            if (duration.value !== null && explicitEnd > duration.value)
                return { range: null, reason: 'out-of-range' };
            return {
                range: { startSeconds: explicitStart, endSeconds: explicitEnd },
                reason: null,
            };
        }
        const startFrame = nonNegative(item?.startFrame);
        const endFrame = nonNegative(item?.endFrame);
        if (startFrame === null || endFrame === null)
            return { range: null, reason: 'no-range' };
        const fps = positive(options.fps.value);
        const offset = nonNegative(cameraStart);
        if (fps === null || offset === null)
            return { range: null, reason: 'fps-unavailable' };
        if (endFrame < startFrame)
            return { range: null, reason: 'invalid-range' };
        const startSeconds = offset + startFrame / fps;
        const endSeconds = offset + endFrame / fps;
        if (duration.value !== null && endSeconds > duration.value)
            return { range: null, reason: 'out-of-range' };
        return { range: { startSeconds, endSeconds }, reason: null };
    }

    return { currentTime, duration, seek, reset, frameToTime, resolveRange };
}

export type AnnotationClock = ReturnType<typeof useAnnotationClock>;
