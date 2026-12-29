import { request } from '../client';
import { queryString, type RequestOptions } from './types';

export interface LabelWindowsResponse {
    status: string;
    reason?: string | null;
    episode_index: number;
    episode_id: string;
    fps?: number | null;
    frame_count?: number | null;
    duration_seconds?: number | null;
    window_seconds?: number | null;
    overlap_seconds?: number | null;
    planned_windows?: number;
    windows: Array<Record<string, unknown>>;
    ledger?: Record<string, unknown>;
    cost_records?: Record<string, unknown>;
    stitching?: Record<string, unknown>;
    [key: string]: unknown;
}

export interface SubgoalReportResponse {
    status: string;
    reason?: string | null;
    episode_index: number;
    episode_id: string;
    total_subgoals: number;
    evaluated_subgoals: number;
    unevaluated_subgoals: string[];
    completion_status_counts: Record<string, number>;
    aggregate_execution_quality?: number | null;
    aggregate_execution_quality_limitation?: string | null;
    aggregate_completion?: number | null;
    aggregate_completion_limitation?: string | null;
    subgoals: Array<Record<string, unknown>>;
    results_status?: string;
    results_reason?: string | null;
    [key: string]: unknown;
}

export function getLabelWindows(
    projectId: string,
    episodeIndex: number,
    options: RequestOptions & {
        windowSeconds?: number;
        overlapSeconds?: number;
    } = {},
) {
    const query = queryString({
        window_seconds: options.windowSeconds,
        overlap_seconds: options.overlapSeconds,
    });
    return request<LabelWindowsResponse>(
        `/api/projects/${encodeURIComponent(projectId)}/episodes/${episodeIndex}/label-windows${query}`,
        { signal: options.signal },
    );
}

export function getSubgoalReport(
    projectId: string,
    episodeIndex: number,
    options: RequestOptions = {},
) {
    return request<SubgoalReportResponse>(
        `/api/projects/${encodeURIComponent(projectId)}/episodes/${episodeIndex}/subgoal-report`,
        { signal: options.signal },
    );
}
