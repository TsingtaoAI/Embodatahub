import type { FilterDetail } from '../../api';
import type { EvidenceSelection } from './evidenceSelection';

export type SignalIntervalUnavailableReason =
    | 'no-selection'
    | 'no-range'
    | 'invalid-range'
    | 'fps-unavailable'
    | 'duration-unavailable'
    | 'out-of-range'
    | 'no-detail'
    | 'no-series'
    | 'no-signal-name'
    | 'signal-missing'
    | 'no-data';

export interface SignalWindow {
    startSeconds: number;
    endSeconds: number;
}

export interface SignalSlice {
    name: string;
    startIndex: number;
    endIndex: number;
    values: number[];
    min: number;
    max: number;
    pointCount: number;
}

export interface SignalIntervalSlice {
    available: boolean;
    reason: SignalIntervalUnavailableReason | null;
    bounds: SignalWindow | null;
    signals: SignalSlice[];
    signalNames: string[];
    missingSignalNames: string[];
}

export type SignalHighlightBand = SignalWindow & {
    startRatio: number;
    endRatio: number;
};

export interface SignalIntervalOptions {
    episodeDurationSeconds?: number | null;
    frameCount?: number | null;
    fps?: number | null;
}

function validPositive(value: number | null | undefined): number | null {
    return typeof value === 'number' && Number.isFinite(value) && value > 0
        ? value
        : null;
}

export function resolveEpisodeDuration(
    options: SignalIntervalOptions,
): number | null {
    const duration = validPositive(options.episodeDurationSeconds);
    if (duration !== null) return duration;
    const frameCount = validPositive(options.frameCount);
    const fps = validPositive(options.fps);
    if (frameCount !== null && fps !== null) return frameCount / fps;
    return null;
}

export function resolveSelectionTimeRange(
    selection: EvidenceSelection | null,
    options: SignalIntervalOptions,
): {
    range: SignalWindow | null;
    reason: SignalIntervalUnavailableReason | null;
} {
    if (!selection) return { range: null, reason: 'no-selection' };
    const { startSeconds, endSeconds, startFrame, endFrame } =
        selection.interval;
    let start: number | null = null;
    let end: number | null = null;
    if (
        typeof startSeconds === 'number' &&
        Number.isFinite(startSeconds) &&
        typeof endSeconds === 'number' &&
        Number.isFinite(endSeconds)
    ) {
        start = startSeconds;
        end = endSeconds;
    } else if (
        typeof startFrame === 'number' &&
        Number.isFinite(startFrame) &&
        typeof endFrame === 'number' &&
        Number.isFinite(endFrame)
    ) {
        let fps = validPositive(options.fps);
        if (fps === null) {
            const duration = validPositive(options.episodeDurationSeconds);
            const frameCount = validPositive(options.frameCount);
            if (duration !== null && frameCount !== null) {
                fps = frameCount / duration;
            }
        }
        if (fps === null) return { range: null, reason: 'fps-unavailable' };
        start = startFrame / fps;
        end = endFrame / fps;
    }
    if (start === null || end === null)
        return { range: null, reason: 'no-range' };
    if (start < 0 || end < start)
        return { range: null, reason: 'invalid-range' };
    return { range: { startSeconds: start, endSeconds: end }, reason: null };
}

export function timeRangeToIndices(
    length: number,
    range: SignalWindow,
    duration: number,
): { startIndex: number; endIndex: number } {
    const last = Math.max(length - 1, 0);
    if (length <= 1) return { startIndex: 0, endIndex: 0 };
    const startRatio = Math.min(1, Math.max(0, range.startSeconds / duration));
    const endRatio = Math.min(1, Math.max(0, range.endSeconds / duration));
    const startIndex = Math.min(
        last,
        Math.max(0, Math.floor(startRatio * last + 1e-9)),
    );
    const endIndex = Math.min(
        last,
        Math.max(startIndex, Math.ceil(endRatio * last - 1e-9)),
    );
    return { startIndex, endIndex };
}

const EMPTY_SLICE: Omit<SignalIntervalSlice, 'reason'> = {
    available: false,
    bounds: null,
    signals: [],
    signalNames: [],
    missingSignalNames: [],
};

export function buildSignalIntervalSlice(
    detail: FilterDetail | null | undefined,
    selection: EvidenceSelection | null,
    options: SignalIntervalOptions,
): SignalIntervalSlice {
    const resolved = resolveSelectionTimeRange(selection, options);
    if (!resolved.range) {
        return { ...EMPTY_SLICE, reason: resolved.reason };
    }
    const bounds = resolved.range;
    const duration = resolveEpisodeDuration(options);
    if (duration === null) {
        return { ...EMPTY_SLICE, bounds, reason: 'duration-unavailable' };
    }
    if (bounds.startSeconds < 0 || bounds.endSeconds > duration + 1e-9) {
        return { ...EMPTY_SLICE, bounds, reason: 'out-of-range' };
    }
    if (!detail) {
        return { ...EMPTY_SLICE, bounds, reason: 'no-detail' };
    }
    const series = detail.series ?? {};
    if (Object.keys(series).length === 0) {
        return { ...EMPTY_SLICE, bounds, reason: 'no-series' };
    }
    const signalNames = [...new Set(selection?.signalNames)];
    if (signalNames.length === 0) {
        return {
            ...EMPTY_SLICE,
            bounds,
            signalNames,
            reason: 'no-signal-name',
        };
    }
    const signals: SignalSlice[] = [];
    const missingSignalNames: string[] = [];
    for (const name of signalNames) {
        const values = series[name];
        if (!Array.isArray(values) || values.length === 0) {
            missingSignalNames.push(name);
            continue;
        }
        const { startIndex, endIndex } = timeRangeToIndices(
            values.length,
            bounds,
            duration,
        );
        const slice = values.slice(startIndex, endIndex + 1);
        if (slice.length === 0) {
            missingSignalNames.push(name);
            continue;
        }
        signals.push({
            name,
            startIndex,
            endIndex,
            values: slice,
            min: Math.min(...slice),
            max: Math.max(...slice),
            pointCount: slice.length,
        });
    }
    if (signals.length === 0) {
        return {
            ...EMPTY_SLICE,
            bounds,
            signalNames,
            missingSignalNames,
            reason:
                missingSignalNames.length > 0 ? 'signal-missing' : 'no-data',
        };
    }
    return {
        available: true,
        reason: null,
        bounds,
        signals,
        signalNames,
        missingSignalNames,
    };
}

export function buildSignalHighlightBand(
    selection: EvidenceSelection | null,
    options: SignalIntervalOptions,
): SignalHighlightBand | null {
    const resolved = resolveSelectionTimeRange(selection, options);
    if (!resolved.range) return null;
    const duration = resolveEpisodeDuration(options);
    if (duration === null) return null;
    const { startSeconds, endSeconds } = resolved.range;
    if (startSeconds < 0 || endSeconds > duration + 1e-9) return null;
    return {
        startSeconds,
        endSeconds,
        startRatio: Math.min(1, Math.max(0, startSeconds / duration)),
        endRatio: Math.min(1, Math.max(0, endSeconds / duration)),
    };
}

export function formatSignalWindow(window: SignalWindow | null): string {
    if (!window) return '';
    return `${window.startSeconds.toFixed(2)}–${window.endSeconds.toFixed(2)}s`;
}
