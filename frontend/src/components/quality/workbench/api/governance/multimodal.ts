import { request } from '../client';
import { queryString, type RequestOptions } from './types';

export interface MultimodalEvidenceResponse {
    status: string;
    reason?: string | null;
    episode_index: number;
    episode_id: string;
    adapter?: Record<string, unknown>;
    thresholds?: Record<string, unknown>;
    alignment?: Record<string, unknown>;
    contact?: Record<string, unknown>;
    slip?: Record<string, unknown>;
    selection?: Record<string, unknown>;
    [key: string]: unknown;
}

export function getMultimodalEvidence(
    projectId: string,
    episodeIndex: number,
    options: RequestOptions & { adapterId?: string; version?: string } = {},
) {
    const query = queryString({
        adapter_id: options.adapterId,
        version: options.version,
    });
    return request<MultimodalEvidenceResponse>(
        `/api/projects/${encodeURIComponent(projectId)}/episodes/${episodeIndex}/multimodal-evidence${query}`,
        { signal: options.signal },
    );
}
