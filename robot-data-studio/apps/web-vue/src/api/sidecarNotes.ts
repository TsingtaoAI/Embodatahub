import { request } from './client';

export interface SidecarNote {
    source_path: string;
    source_sha256: string;
    scope: 'dataset' | 'episode';
    episode_index: number | null;
    format: string;
    text: string;
    frame: unknown;
    start_seconds: unknown;
    end_seconds: unknown;
    camera: unknown;
    extra_fields: Record<string, unknown>;
}

export interface SidecarIssue {
    source_path: string;
    reason: string;
    line: number | null;
}

export interface SidecarNotesResponse {
    notes: SidecarNote[];
    issues: SidecarIssue[];
}

function isRecord(value: unknown): value is Record<string, unknown> {
    return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function validateResponse(value: unknown): SidecarNotesResponse {
    if (
        !isRecord(value) ||
        !Array.isArray(value.notes) ||
        !Array.isArray(value.issues)
    ) {
        throw new Error('Invalid sidecar notes response');
    }
    return value as unknown as SidecarNotesResponse;
}

export async function getDatasetSidecarNotes(
    projectId: string,
): Promise<SidecarNotesResponse> {
    const response = await request<unknown>(
        `/api/projects/${encodeURIComponent(projectId)}/sidecar-notes`,
    );
    return validateResponse(response);
}

export async function getEpisodeSidecarNotes(
    projectId: string,
    episodeIndex: number,
): Promise<SidecarNotesResponse> {
    const response = await request<unknown>(
        `/api/projects/${encodeURIComponent(projectId)}/episodes/${episodeIndex}/sidecar-notes`,
    );
    return validateResponse(response);
}
