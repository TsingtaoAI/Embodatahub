import { request } from './client';

export interface MotionCoreSignalsResponse {
    signals?: Array<Record<string, unknown>>;
    mode?: string;
    lineage?: Record<string, unknown>;
    status?: string;
    reason?: string | null;
}

export interface MotionCoreTaskRecord {
    client_task_id: string;
    task_id?: string | null;
    state?: string | null;
    progress?: number | null;
    error?: Record<string, unknown> | null;
    artifacts?: Array<Record<string, unknown>>;
    mode?: string;
    cancellation?: Record<string, unknown> | null;
    transport_error?: Record<string, unknown> | null;
}

export interface MotionCoreRuntimeResponse {
    mode?: string;
    status?: string;
    reason?: string | null;
    endpoint_configured?: boolean;
    credential_configured?: boolean;
    protocol_confirmed?: boolean;
    tasks?: MotionCoreTaskRecord[];
}

export function listMotionCoreSignals(projectId: string, signal?: AbortSignal) {
    return request<MotionCoreSignalsResponse>(
        `/api/projects/${encodeURIComponent(projectId)}/motioncore/signals`,
        { signal },
    );
}

export function getEpisodeMotionCoreSignals(
    projectId: string,
    episodeIndex: number,
    signal?: AbortSignal,
) {
    return request<MotionCoreSignalsResponse>(
        `/api/projects/${encodeURIComponent(projectId)}/episodes/${episodeIndex}/motioncore/signals`,
        { signal },
    );
}

export function importMotionCoreSignals(
    projectId: string,
    payload: Record<string, unknown>,
) {
    return request<MotionCoreSignalsResponse>(
        `/api/projects/${encodeURIComponent(projectId)}/motioncore/signals/import`,
        { method: 'POST', body: JSON.stringify(payload) },
    );
}

export function getMotionCoreRuntime(projectId: string, signal?: AbortSignal) {
    return request<MotionCoreRuntimeResponse>(
        `/api/projects/${encodeURIComponent(projectId)}/motioncore/runtime`,
        { signal },
    );
}
