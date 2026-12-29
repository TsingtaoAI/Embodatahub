import { request } from './client';

export interface CheckRun {
    run_id: string;
    status: string;
    reason?: string | null;
    checks: Array<Record<string, unknown>>;
    events: Array<Record<string, unknown>>;
}

export interface CheckRunsResponse {
    project_id: string;
    episode_index: number | null;
    episode_id?: string;
    runs: CheckRun[];
    total: number;
    limit: number;
    offset: number;
}

export function getEpisodeCheckRuns(
    projectId: string,
    episodeIndex: number,
    signal?: AbortSignal,
) {
    return request<CheckRunsResponse>(
        `/api/projects/${encodeURIComponent(projectId)}/episodes/${episodeIndex}/check-runs`,
        { signal },
    );
}
