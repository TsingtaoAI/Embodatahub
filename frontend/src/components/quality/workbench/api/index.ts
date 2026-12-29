export * from './annotationOperators';
export * from './checkRuns';
export * from './client';
export * from './datasets';
export * from './filesystem';
export * from './labelTimeline';
export * from './motioncore';
export * from './normalizedEvents';
export * from './promptTemplates';
export * from './sidecarNotes';
export * from './training';
export * from './types';
export * from './videoInspection';

import {
    apiUrl,
    fetchWithAuth,
    normalizeFilesystemPath,
    request,
} from './client';
import type {
    BenefitReport,
    BudgetPaused,
    CleaningRuleConfig,
    CleaningRun,
    CleaningStatus,
    CleaningSummary,
    CostSettings,
    CostTableDownload,
    Episode,
    EpisodeDecisionResult,
    EpisodeVideoUrl,
    ExportResult,
    FilterConfig,
    FilterDetail,
    FilterRun,
    FilterStageId,
    FilterSummary,
    FormatInfo,
    Project,
    ReportSignals,
    ReviewAction,
    VlmSettings,
} from './types';

export function listFormats() {
    return request<FormatInfo[]>('/api/formats');
}

export function listDatasetPaths() {
    return request<string[]>('/api/dataset-paths');
}

export interface ReviewRefusalAlert {
    episode_index: number;
    attempted_action: string;
    reason: string;
    actor: { uuid?: string; name?: string; anonymous?: boolean };
    at: string;
    alert_type: string;
    status: string;
}

export interface ReviewAlertsResponse {
    items: ReviewRefusalAlert[];
    total: number;
    limit: number;
    offset: number;
}

export function getReviewAlerts(projectId: string) {
    return request<ReviewAlertsResponse>(
        `/api/projects/${encodeURIComponent(projectId)}/review-alerts`,
    );
}

export interface DatasetUploadResult {
    path: string;
    filename: string;
    extracted: boolean;
    format_hint: string | null;
}

export interface DatasetUploadProvenance {
    origin: 'real' | 'synthetic' | 'mixed';
    provenanceJson?: string;
    signalsJson?: string;
}

export async function uploadDataset(
    file: File,
    provenance: DatasetUploadProvenance,
    onProgress?: (pct: number) => void,
): Promise<DatasetUploadResult> {
    return new Promise((resolve, reject) => {
        const formData = new FormData();
        formData.append('file', file);
        formData.append('origin', provenance.origin);
        const provenanceJson = provenance.provenanceJson?.trim();
        if (provenanceJson) {
            const document = JSON.parse(provenanceJson) as Record<
                string,
                unknown
            >;
            document.asset_id = file.name;
            formData.append('provenance_json', JSON.stringify(document));
        }
        const signalsJson = provenance.signalsJson?.trim();
        if (signalsJson) formData.append('signals_json', signalsJson);
        const xhr = new XMLHttpRequest();
        xhr.open('POST', apiUrl('/api/datasets/upload'));
        xhr.upload.addEventListener('progress', (event) => {
            if (event.lengthComputable && onProgress) {
                onProgress(Math.round((event.loaded / event.total) * 100));
            }
        });
        xhr.addEventListener('load', () => {
            if (xhr.status >= 200 && xhr.status < 300) {
                resolve(JSON.parse(xhr.responseText));
            } else {
                try {
                    const body = JSON.parse(xhr.responseText);
                    reject(new Error(body.detail ?? '上传失败'));
                } catch {
                    reject(new Error(`上传失败 (${xhr.status})`));
                }
            }
        });
        xhr.addEventListener('error', () => {
            reject(new Error('网络错误，上传失败'));
        });
        xhr.send(formData);
    });
}

export interface FolderUploadResult {
    path: string;
    filename: string;
    folder: boolean;
    files_saved: number;
    errors: string[] | null;
}

export async function uploadFolder(
    files: File[],
    folderName: string,
    provenance: DatasetUploadProvenance,
    onProgress?: (pct: number) => void,
): Promise<FolderUploadResult> {
    return new Promise((resolve, reject) => {
        const formData = new FormData();
        for (const file of files) {
            // webkitRelativePath 形如 "topFolder/subdir/file.txt"
            const relPath =
                file.webkitRelativePath || `${folderName}/${file.name}`;
            formData.append('files', file, relPath);
        }
        formData.append('origin', provenance.origin);
        const provenanceJson = provenance.provenanceJson?.trim();
        if (provenanceJson) {
            const document = JSON.parse(provenanceJson) as Record<
                string,
                unknown
            >;
            document.asset_id = folderName;
            formData.append('provenance_json', JSON.stringify(document));
        }
        const signalsJson = provenance.signalsJson?.trim();
        if (signalsJson) formData.append('signals_json', signalsJson);
        const xhr = new XMLHttpRequest();
        xhr.open('POST', apiUrl('/api/datasets/upload-folder'));
        xhr.upload.addEventListener('progress', (event) => {
            if (event.lengthComputable && onProgress) {
                onProgress(Math.round((event.loaded / event.total) * 100));
            }
        });
        xhr.addEventListener('load', () => {
            if (xhr.status >= 200 && xhr.status < 300) {
                resolve(JSON.parse(xhr.responseText));
            } else {
                try {
                    const body = JSON.parse(xhr.responseText);
                    reject(new Error(body.detail ?? '上传失败'));
                } catch {
                    reject(new Error(`上传失败 (${xhr.status})`));
                }
            }
        });
        xhr.addEventListener('error', () => {
            reject(new Error('网络错误，上传失败'));
        });
        xhr.send(formData);
    });
}

export interface DatasetImportMetadata {
    scene?: string;
    task_version?: string;
    generator_version?: string;
}

export function importDataset(
    path: string,
    formatHint?: string,
    projectUuid?: string,
    metadata?: DatasetImportMetadata,
) {
    const normalizedPath = normalizeFilesystemPath(path);
    const body: Record<string, string> = { path: normalizedPath };
    if (formatHint && formatHint !== 'auto') body.format_hint = formatHint;
    if (metadata?.scene?.trim()) body.scene = metadata.scene.trim();
    if (metadata?.task_version?.trim())
        body.task_version = metadata.task_version.trim();
    if (metadata?.generator_version?.trim()) {
        body.generator_version = metadata.generator_version.trim();
    }
    const queryParameters = projectUuid
        ? `?project_uuid=${encodeURIComponent(projectUuid)}`
        : '';
    return request<Project>(`/api/projects${queryParameters}`, {
        method: 'POST',
        body: JSON.stringify(body),
    });
}

export function listEpisodes(projectId: string) {
    return request<Episode[]>(`/api/projects/${projectId}/episodes?limit=500`);
}

export function getEpisodeVideoUrl(
    projectId: string,
    episodeIndex: number,
    camera: string,
) {
    return request<EpisodeVideoUrl>(
        `/api/projects/${projectId}/episodes/${episodeIndex}/video-url?camera=${encodeURIComponent(camera)}`,
    );
}

export function getReportSignals(projectId: string, episodeIndex: number) {
    return request<ReportSignals>(
        `/api/projects/${projectId}/report-signals?episode_index=${episodeIndex}`,
    );
}

export function createRecording(projectId: string, episodeIndex: number) {
    return request<{ recording_url: string }>(
        `/api/projects/${projectId}/episodes/${episodeIndex}/recording`,
        { method: 'POST' },
    );
}

export function warmRecording(projectId: string, episodeIndex: number) {
    return request<{ status: 'warmed' }>(
        `/api/projects/${projectId}/episodes/${episodeIndex}/recording/warm`,
        { method: 'POST' },
    );
}

export function createMontage(projectId: string, episodeIndex: number) {
    return request<{ montage_url: string }>(
        `/api/projects/${projectId}/episodes/${episodeIndex}/montage`,
        { method: 'POST' },
    );
}

export function exportDataset(
    projectId: string,
    episodeIndexes: number[],
    format: string,
    outputDir = '',
) {
    const normalizedOutputDir = normalizeFilesystemPath(outputDir);
    return request<ExportResult>(`/api/projects/${projectId}/exports`, {
        method: 'POST',
        body: JSON.stringify({
            episode_indexes: episodeIndexes,
            format,
            options: normalizedOutputDir
                ? { output_dir: normalizedOutputDir }
                : {},
        }),
    });
}

export interface MissionOption {
    uuid: string;
    name: string;
}

/** 归档的结局。skipped = 结果没变过, 不必重传。 */
export type ArchiveItemStatus = 'archived' | 'failed' | 'skipped';

export type ArchiveBundleStatus =
    | 'complete'
    | 'incomplete'
    | 'legacy_unverified';

export interface ArchiveItem {
    episode_index: number;
    status: ArchiveItemStatus;
    filename: string;
    file_uuid: string | null;
    error: string | null;
    bundle_ref?: string | null;
    bundle_sha256?: string | null;
    bundle_status?: ArchiveBundleStatus;
    bundle_error?: string | null;
    missing_members?: string[];
    label_version?: string | null;
    label_package_ref?: string | null;
}

/** 落盘的那一份。字段比 ArchiveItem 多, 因为它是「上次传的到底是哪个文件」的凭据。 */
export interface ArchiveEntry {
    episode_index: number;
    status: 'archived' | 'failed';
    filename: string;
    mission_uuid: string | null;
    file_uuid: string | null;
    md5: string | null;
    source_updated_at: string | null;
    archived_at: string | null;
    error: string | null;
    bundle_ref: string | null;
    bundle_sha256: string | null;
    bundle_status: ArchiveBundleStatus;
    bundle_error: string | null;
    missing_members: string[];
    label_version: string | null;
    label_package_ref: string | null;
}

export interface ArchiveState {
    mission_uuid: string | null;
    dataset_name: string;
    items: ArchiveEntry[];
    summary: {
        archived: number;
        failed: number;
        passed: number;
        archived_episodes: number;
        complete_bundles: number;
        legacy_unverified: number;
        artifact_completeness: number | null;
    };
}

export function listProjectMissions(
    projectId: string,
    projectUuid?: string | null,
) {
    const query = projectUuid
        ? `?project_uuid=${encodeURIComponent(projectUuid)}`
        : '';
    return request<{ project_uuid: string | null; missions: MissionOption[] }>(
        `/api/projects/${projectId}/missions${query}`,
    );
}

export function getArchiveState(projectId: string) {
    return request<ArchiveState>(`/api/projects/${projectId}/archive`);
}

export interface ArchiveEvidenceMember {
    role: string;
    ref?: string | null;
    sha256?: string | null;
    valid: boolean;
    errors?: string[];
}

export interface ArchiveEvidence {
    episode_index: number;
    bundle_status: ArchiveBundleStatus;
    bundle_ref?: string | null;
    bundle_sha256?: string | null;
    manifest?: Record<string, unknown> | null;
    members?: ArchiveEvidenceMember[];
    verification?: { valid?: boolean; errors?: string[] };
}

export function getArchiveEvidence(
    projectId: string,
    episodeIndex: number,
    signal?: AbortSignal,
) {
    return request<ArchiveEvidence>(
        `/api/projects/${encodeURIComponent(projectId)}/archive/evidence/${episodeIndex}`,
        { signal },
    );
}

export function setArchiveMission(projectId: string, missionUuid: string) {
    return request<{ mission_uuid: string; dataset_name: string }>(
        `/api/projects/${projectId}/archive/config`,
        { method: 'PUT', body: JSON.stringify({ mission_uuid: missionUuid }) },
    );
}

export function archiveEpisodes(
    projectId: string,
    episodeIndexes: number[],
    missionUuid: string,
    options: { projectUuid?: string | null; force?: boolean } = {},
) {
    return request<{ mission_uuid: string; results: ArchiveItem[] }>(
        `/api/projects/${projectId}/archive`,
        {
            method: 'POST',
            body: JSON.stringify({
                episode_indexes: episodeIndexes,
                mission_uuid: missionUuid,
                ...(options.projectUuid
                    ? { project_uuid: options.projectUuid }
                    : {}),
                ...(options.force ? { force: true } : {}),
            }),
        },
    );
}

export function runCleaning(
    projectId: string,
    vlm?: VlmSettings,
    episodeIndexes?: number[],
    ruleConfig?: CleaningRuleConfig,
) {
    return request<CleaningRun>(`/api/projects/${projectId}/cleaning/runs`, {
        method: 'POST',
        body: JSON.stringify({
            pass_threshold: 0.8,
            review_threshold: 0.6,
            ...ruleConfig,
            ...(vlm ? { vlm: writableVlmSettings(vlm) } : {}),
            ...(episodeIndexes ? { episode_indexes: episodeIndexes } : {}),
        }),
    });
}

export function getCleaningSummary(projectId: string) {
    return request<CleaningSummary>(
        `/api/projects/${encodeURIComponent(projectId)}/cleaning`,
    );
}

export function getFilterSummary(projectId: string) {
    return request<FilterSummary>(
        `/api/projects/${encodeURIComponent(projectId)}/filters`,
    );
}

export function fetchBenefitReport(projectId: string) {
    return request<BenefitReport>(`/api/projects/${projectId}/benefit`);
}

export function saveVlmSettings(projectId: string, settings: VlmSettings) {
    return request<VlmSettings>(`/api/projects/${projectId}/vlm-settings`, {
        method: 'PATCH',
        body: JSON.stringify(writableVlmSettings(settings)),
    });
}

export function getVlmSettings(projectId: string) {
    return request<VlmSettings>(`/api/projects/${projectId}/vlm-settings`);
}

export function getCostSettings(projectId: string) {
    return request<CostSettings>(`/api/projects/${projectId}/cost-settings`);
}

export function saveCostSettings(projectId: string, settings: CostSettings) {
    return request<CostSettings>(`/api/projects/${projectId}/cost-settings`, {
        method: 'PATCH',
        body: JSON.stringify(settings),
    });
}

export function continueBudget(projectId: string, estimate: number) {
    return request<{ status: string; estimate: number }>(
        `/api/projects/${projectId}/cost-continue`,
        { method: 'POST', body: JSON.stringify({ estimate }) },
    );
}

export function getCostTable(projectId: string, format: 'json' | 'csv') {
    return request<CostTableDownload>(
        `/api/projects/${projectId}/cost-table?format=${format}`,
    );
}

function writableVlmSettings(settings: VlmSettings) {
    const { api_key_configured: _apiKeyConfigured, ...writable } = settings;
    return writable;
}

export function updateEpisodeDecision(
    projectId: string,
    episodeIndex: number,
    decision:
        | { action: ReviewAction; note?: string; basis_event_ids?: string[] }
        | {
              status: Exclude<CleaningStatus, 'unscored'>;
              note?: string;
              basis_event_ids?: string[];
          },
) {
    return request<EpisodeDecisionResult>(
        `/api/projects/${projectId}/episodes/${episodeIndex}/decision`,
        {
            method: 'PATCH',
            body: JSON.stringify(decision),
        },
    );
}

export function runFilters(projectId: string) {
    return request<FilterRun>(`/api/projects/${projectId}/filters/runs`, {
        method: 'POST',
    });
}

export interface PipelineProgress {
    phase: 'cleaning' | 'filters';
    completed: number;
    total: number;
}

export interface PipelineRunResult {
    cleaning: CleaningRun;
    filters: FilterRun;
}

export async function runPipelineStream(
    projectId: string,
    vlm: VlmSettings | undefined,
    episodeIndexes: number[] | undefined,
    ruleConfig: CleaningRuleConfig | undefined,
    onProgress: (progress: PipelineProgress) => void,
    onBudgetPaused?: (pause: BudgetPaused) => void,
): Promise<PipelineRunResult> {
    const response = await fetchWithAuth(
        apiUrl(`/api/projects/${projectId}/pipeline/runs/stream`),
        {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                pass_threshold: 0.8,
                review_threshold: 0.6,
                ...ruleConfig,
                ...(vlm ? { vlm: writableVlmSettings(vlm) } : {}),
                ...(episodeIndexes ? { episode_indexes: episodeIndexes } : {}),
            }),
        },
    );
    if (!response.ok) {
        const body = await response
            .json()
            .catch(() => ({ detail: response.statusText }));
        throw new Error(body.detail ?? 'Pipeline stream failed');
    }
    if (!response.body) {
        return (await response.json()) as PipelineRunResult;
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let result: PipelineRunResult | null = null;
    let errorMessage: string | null = null;
    let paused: BudgetPaused | null = null;

    while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let frameEnd = buffer.indexOf('\n\n');
        while (frameEnd !== -1) {
            const frame = buffer.slice(0, frameEnd);
            buffer = buffer.slice(frameEnd + 2);
            const event = parseSseFrame(frame);
            if (event) {
                switch (event.name) {
                    case 'progress': {
                        onProgress({
                            phase: event.data.phase as 'cleaning' | 'filters',
                            completed: Number(event.data.completed),
                            total: Number(event.data.total),
                        });

                        break;
                    }
                    case 'done': {
                        result = {
                            cleaning: event.data.cleaning as CleaningRun,
                            filters: event.data.filters as FilterRun,
                        };

                        break;
                    }
                    case 'budget_paused': {
                        paused = {
                            message: String(
                                event.data.message ?? 'Pipeline paused',
                            ),
                            estimated_cost: Number(event.data.estimated_cost),
                            budget: Number(event.data.budget),
                        };
                        if (onBudgetPaused) onBudgetPaused(paused);

                        break;
                    }
                    case 'error': {
                        errorMessage = String(
                            event.data.message ?? 'Pipeline failed',
                        );

                        break;
                    }
                    // No default
                }
            }
            frameEnd = buffer.indexOf('\n\n');
        }
    }

    if (errorMessage) throw new Error(errorMessage);
    if (paused && !result) {
        const error = new Error(paused.message) as Error & {
            budgetPaused?: BudgetPaused;
        };
        error.budgetPaused = paused;
        throw error;
    }
    if (!result) throw new Error('Pipeline stream ended without result');
    return result;
}

function parseSseFrame(
    frame: string,
): { name: string; data: Record<string, unknown> } | null {
    let name = 'message';
    let dataLine = '';
    for (const line of frame.split('\n')) {
        if (line.startsWith('event:')) {
            name = line.slice(6).trim();
        } else if (line.startsWith('data:')) {
            dataLine += line.slice(5).trim();
        }
    }
    if (!dataLine) return null;
    try {
        return { name, data: JSON.parse(dataLine) as Record<string, unknown> };
    } catch {
        return null;
    }
}

export function getFilterDetail(
    projectId: string,
    stageId: FilterStageId,
    episodeIndex: number,
) {
    return request<FilterDetail>(
        `/api/projects/${projectId}/filters/${stageId}/episodes/${episodeIndex}`,
    );
}

export function saveFilterConfig(
    projectId: string,
    config: Partial<FilterConfig>,
) {
    return request<FilterConfig>(`/api/projects/${projectId}/filters/config`, {
        method: 'PATCH',
        body: JSON.stringify(config),
    });
}

export async function uploadKinematicsUrdf(projectId: string, file: File) {
    const response = await fetchWithAuth(
        apiUrl(
            `/api/projects/${projectId}/filters/kinematics/urdf?filename=${encodeURIComponent(file.name)}`,
        ),
        {
            method: 'POST',
            headers: { 'Content-Type': 'application/octet-stream' },
            body: await file.arrayBuffer(),
        },
    );
    if (!response.ok) {
        const body = await response
            .json()
            .catch(() => ({ detail: response.statusText }));
        throw new Error(body.detail ?? 'Request failed');
    }
    return response.json() as Promise<{ filename: string; path: string }>;
}
