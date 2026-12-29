import { apiUrl, request } from './client';

export interface VideoRun {
    id: string;
    status: 'queued' | 'running' | 'completed' | 'failed';
    outcome: 'passed' | 'review' | 'excluded' | null;
    score: number | null;
    findings: {
        code: string;
        severity: string;
        message: string;
        start_seconds: number | null;
        end_seconds: number | null;
        frame: number | null;
    }[];
    error: string | null;
}

export interface VideoArchiveRecord {
    id: string;
    item_id: string;
    project_uuid: string;
    mission_uuid: string;
    status: 'in_progress' | 'archived' | 'failed';
    error: string | null;
}

export type VideoArchiveOutcome = Partial<VideoArchiveRecord> & {
    item_id: string;
    status: 'in_progress' | 'archived' | 'failed';
    error?: string | null;
};

export interface VideoItem {
    id: string;
    batch_id: string | null;
    display_name: string;
    relative_path: string;
    size_bytes: number;
    content_sha256: string;
    archive_project_uuid: string | null;
    archive_mission_uuid: string | null;
    duration_seconds: number | null;
    width: number | null;
    height: number | null;
    frame_rate: number | null;
    latest_run: VideoRun | null;
    can_archive: boolean;
    archive_records: VideoArchiveRecord[];
}

export interface VideoBatch {
    id: string;
    display_name: string;
    uploaded_by: string;
    uploader_uuid: string | null;
    item_ids: string[];
    created_at: string;
    file_issues: {
        relative_path: string;
        status: 'skipped' | 'failed';
        message: string;
        created_at: string;
    }[];
}

export interface VideoBatchSummary {
    batch: VideoBatch;
    item_count: number;
    file_issue_count: number;
    inspection_counts: Record<
        'queued' | 'running' | 'completed' | 'failed',
        number
    >;
    outcome_counts: Record<'passed' | 'review' | 'excluded', number>;
}

export interface VideoBatchDetail {
    batch: VideoBatch;
    items: VideoItem[];
}

export interface VideoProjectOption {
    uuid: string;
    name: string;
}
export interface VideoMissionOption {
    uuid: string;
    name: string;
}

function upload<T>(
    path: string,
    form: FormData,
    onProgress?: (pct: number) => void,
) {
    return new Promise<T>((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        xhr.open('POST', apiUrl(path));
        xhr.withCredentials = true;
        xhr.upload.addEventListener('progress', (event) => {
            if (event.lengthComputable)
                onProgress?.(Math.round((event.loaded / event.total) * 100));
        });
        xhr.addEventListener('load', () => {
            if (xhr.status >= 200 && xhr.status < 300) {
                try {
                    resolve(JSON.parse(xhr.responseText) as T);
                } catch {
                    reject(new Error('Invalid upload response'));
                }
                return;
            }
            try {
                const body = JSON.parse(xhr.responseText) as {
                    detail?: string;
                };
                reject(
                    new Error(body.detail ?? `Upload failed (${xhr.status})`),
                );
            } catch {
                reject(new Error(`Upload failed (${xhr.status})`));
            }
        });
        xhr.addEventListener('error', () => {
            reject(new Error('Network error during upload'));
        });
        xhr.send(form);
    });
}

export function createVideoBatch(displayName: string) {
    return request<VideoBatch>(
        `/api/video-batches?display_name=${encodeURIComponent(displayName)}`,
        {
            method: 'POST',
        },
    );
}

export function uploadVideo(
    file: File,
    target: { project_uuid: string; mission_uuid: string },
    onProgress?: (pct: number) => void,
) {
    const form = new FormData();
    form.append('file', file);
    form.append('archive_project_uuid', target.project_uuid);
    form.append('archive_mission_uuid', target.mission_uuid);
    return upload<{ batch: VideoBatch; item: VideoItem }>(
        '/api/videos/upload',
        form,
        onProgress,
    );
}

export function uploadVideoBatchItem(
    batchId: string,
    file: File,
    relativePath: string,
    target: { project_uuid: string; mission_uuid: string },
    onProgress?: (pct: number) => void,
) {
    const form = new FormData();
    form.append('file', file);
    const path = `/api/video-batches/${encodeURIComponent(batchId)}/items?${new URLSearchParams(
        {
            relative_path: relativePath,
            archive_project_uuid: target.project_uuid,
            archive_mission_uuid: target.mission_uuid,
        },
    )}`;
    return upload<VideoItem>(path, form, onProgress);
}

export function getVideoBatch(batchId: string) {
    return request<VideoBatchDetail>(
        `/api/video-batches/${encodeURIComponent(batchId)}`,
    );
}

export function listVideoBatches() {
    return request<{ batches: VideoBatchSummary[] }>('/api/video-batches');
}

export function inspectVideoItem(itemId: string) {
    return request<VideoItem>(
        `/api/video-items/${encodeURIComponent(itemId)}/inspections`,
        {
            method: 'POST',
        },
    );
}

export function listVideoProjects() {
    return request<{ projects: VideoProjectOption[] }>(
        '/api/video-archive/projects',
    );
}

export function listVideoMissions(projectUuid: string) {
    return request<{ missions: VideoMissionOption[] }>(
        `/api/video-archive/projects/${encodeURIComponent(projectUuid)}/missions`,
    );
}

export function archiveVideoItems(itemIds: string[]) {
    return request<{ results: VideoArchiveOutcome[] }>('/api/video-archive', {
        method: 'POST',
        body: JSON.stringify({ item_ids: itemIds }),
    });
}
