import { apiUrl, fetchWithAuth, request } from './client';

export type LabelTimelineExportFormat = 'json' | 'jsonl' | 'lerobot';

export interface TimelineEvidence {
    frame: number | null;
    start_frame: number | null;
    end_frame: number | null;
    start_seconds: number | null;
    end_seconds: number | null;
    artifact_ref: string | null;
    resolved: boolean;
    unresolved_references: string[];
}

export interface TimelineProducerProvenance {
    source: string | null;
    model: string | null;
    model_version: string | null;
    prompt_version: string | null;
    taxonomy_version: string;
}

export interface TimelineProducer {
    name: string;
    kind: string;
    inputs: string[];
    output: string;
    confidence_semantics: string;
    provenance: TimelineProducerProvenance;
}

export interface TimelineAnnotationBase {
    confidence: number | null;
    limitation: string;
    producer: TimelineProducer;
    evidence: TimelineEvidence;
    start_frame?: number | null;
    end_frame?: number | null;
    start_seconds?: number | null;
    end_seconds?: number | null;
}

export type TimelineStage = TimelineAnnotationBase & {
    name: string;
};

export type TimelineSubgoal = TimelineAnnotationBase & {
    name: string;
    status: 'achieved' | 'partial' | 'failed' | 'indeterminate';
};

export interface TimelineRecovery {
    start_frame: number;
    end_frame: number;
    start_seconds: number;
    end_seconds: number;
    evidence: TimelineEvidence;
}

export type TimelineMistake = TimelineAnnotationBase & {
    type: string;
    recovery?: TimelineRecovery | null;
};

export type TimelineOutcome = TimelineAnnotationBase & {
    status: string;
    progress: number;
};

export interface TimelineExecutionScore {
    value: number | null;
    producer_name: string | null;
    limitation: string;
}

export type TimelineInstructionVerification = TimelineAnnotationBase & {
    reference: string;
    verdict: string;
    reason: string;
    declared_language: string | null;
    declared_task_type: string | null;
};

export interface LabelTimeline {
    view: 'v1';
    episode_id: string;
    label_version: string;
    artifact_ref: string;
    producer_identity: string;
    canonical_inputs: string[];
    stages: TimelineStage[];
    subgoals: TimelineSubgoal[];
    mistakes: TimelineMistake[];
    outcome: TimelineOutcome;
    execution_score: TimelineExecutionScore;
    linked_event_ids: string[];
    instruction_verifications: TimelineInstructionVerification[];
}

export interface LabelTimelineProduction {
    timeline: LabelTimeline;
    reference: string;
    label_version: string;
    artifact: Record<string, unknown>;
    evidence_paths: string[];
    writeback: Record<string, unknown>;
}

export interface LabelTimelineReplayRequest {
    reference?: string;
    model?: string;
    model_version?: string;
    prompt_version?: string;
    taxonomy_version?: string;
}

export interface LabelTimelineReplayPlan {
    producer_name: string;
    version: string;
    inputs: string[];
    available: boolean;
    unavailable_reason: string | null;
}

export interface LabelTimelineReplayResponse {
    reference: string;
    current_ref: string | null;
    replay: LabelTimelineReplayPlan;
    semantic: {
        available: boolean;
        reason?: string | null;
    };
}

export interface LegacySubtask {
    start_frame: number;
    end_frame: number;
    start_seconds: number;
    end_seconds: number;
    prompt: string;
    skill: string | null;
    track: string | null;
    is_mistake: boolean;
}

export interface LegacySubtasksView {
    view: 'legacy';
    episode_id: string;
    subtasks: LegacySubtask[];
    missing_v1_fields: string[];
}

export interface LabelTimelineExportArtifact {
    blob: Blob;
    filename: string;
    mediaType: string;
}

async function responseError(response: Response): Promise<Error> {
    const body = await response
        .json()
        .catch(() => ({ detail: response.statusText }));
    return new Error(body.detail ?? 'Request failed');
}

function timelineBase(projectId: string, episodeIndex: number): string {
    return `/api/projects/${encodeURIComponent(projectId)}/episodes/${episodeIndex}/label-timeline`;
}

export async function getLabelTimeline(
    projectId: string,
    episodeIndex: number,
    options: { signal?: AbortSignal } = {},
): Promise<LabelTimeline | null> {
    const response = await fetchWithAuth(
        apiUrl(timelineBase(projectId, episodeIndex)),
        {
            signal: options.signal,
        },
    );
    if (response.status === 404) return null;
    if (!response.ok) throw await responseError(response);
    return response.json() as Promise<LabelTimeline>;
}

export function produceLabelTimeline(
    projectId: string,
    episodeIndex: number,
    denseScopes: string[] = [],
) {
    return request<LabelTimelineProduction>(
        timelineBase(projectId, episodeIndex),
        {
            method: 'POST',
            body: JSON.stringify({ dense_scopes: denseScopes }),
        },
    );
}

export function replayLabelTimeline(
    projectId: string,
    episodeIndex: number,
    payload: LabelTimelineReplayRequest = {},
) {
    return request<LabelTimelineReplayResponse>(
        `${timelineBase(projectId, episodeIndex)}/replay`,
        {
            method: 'POST',
            body: JSON.stringify(payload),
        },
    );
}

export function getLegacySubtasks(projectId: string, episodeIndex: number) {
    return request<LegacySubtasksView>(
        `/api/projects/${encodeURIComponent(projectId)}/episodes/${episodeIndex}/subtasks/legacy`,
    );
}

export async function exportLabelTimeline(
    projectId: string,
    episodeIndex: number,
    options: { format: LabelTimelineExportFormat; reference?: string },
): Promise<LabelTimelineExportArtifact> {
    const query = new URLSearchParams({ format: options.format });
    if (options.reference) query.set('reference', options.reference);
    const response = await fetchWithAuth(
        apiUrl(
            `${timelineBase(projectId, episodeIndex)}/export?${query.toString()}`,
        ),
    );
    if (!response.ok) throw await responseError(response);
    const disposition = response.headers.get('content-disposition') ?? '';
    const match = /filename="?([^";]+)"?/i.exec(disposition);
    const fallbackExtension =
        options.format === 'lerobot' ? 'csv' : options.format;
    return {
        blob: await response.blob(),
        filename:
            match?.[1] ??
            `label-timeline-ep-${episodeIndex}.${fallbackExtension}`,
        mediaType: response.headers.get('content-type') ?? '',
    };
}
