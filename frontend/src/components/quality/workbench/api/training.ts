import { apiUrl, fetchWithAuth, request } from './client';

// ── 训练 ──────────────────────────────────────────────────────────────
//
// 训练跨整个语料, 所以走顶层的 /api/training/*, 不挂在某个 project 下面。

export type TrainingState =
    | 'pending'
    | 'launching'
    | 'running'
    | 'succeeded'
    | 'failed'
    | 'stopped'
    | 'lost';

export interface GpuInfo {
    index: number;
    uuid: string;
    name: string;
    memory_total_mb: number;
    memory_used_mb: number;
    memory_free_mb: number;
    utilization: number | null;
    processes: string[];
    reserved_by: string | null;
    eligible: boolean;
    reason: string | null;
}

export interface TrainingConfigInfo {
    config_id: string;
    path: string;
}

export interface TrainingCheckpoint {
    step: number;
    path: string;
    has_hf_ckpt: boolean;
    created_at: string | null;
}

export interface TrainingSpec {
    config_id: string;
    run_name: string;
    gpu_indexes: number[];
    max_steps: number;
    resume_from: string | null;
}

export interface TrainingJob {
    id: string;
    spec: TrainingSpec;
    project_ids: string[];
    state: TrainingState;
    run_dir: string;
    pid: number | null;
    pgid: number | null;
    boot_id: string | null;
    exit_code: number | null;
    log_offset: number;
    last_step: number | null;
    last_loss: number | null;
    checkpoints: TrainingCheckpoint[];
    error: string | null;
    created_at: string;
    updated_at: string;
}

export interface CreateTrainingJobRequest {
    config_id: string;
    run_name: string;
    gpu_count: number;
    max_steps: number;
    project_ids?: string[];
}

export interface TrainingLogChunk {
    text: string;
    offset: number;
}

export function listTrainingGpus() {
    return request<GpuInfo[]>('/api/training/gpus');
}

export function listTrainingConfigs() {
    return request<TrainingConfigInfo[]>('/api/training/configs');
}

export function listTrainingJobs() {
    return request<TrainingJob[]>('/api/training/jobs');
}

export function createTrainingJob(body: CreateTrainingJobRequest) {
    return request<TrainingJob>('/api/training/jobs', {
        method: 'POST',
        body: JSON.stringify(body),
    });
}

export function stopTrainingJob(jobId: string) {
    return request<TrainingJob>(`/api/training/jobs/${jobId}/stop`, {
        method: 'POST',
    });
}

/** 204 无正文, 所以不能走 request() —— 它一定会去 parse json。 */
export async function deleteTrainingJob(jobId: string): Promise<void> {
    const response = await fetchWithAuth(
        apiUrl(`/api/training/jobs/${jobId}`),
        {
            method: 'DELETE',
        },
    );
    if (!response.ok) {
        const body = await response
            .json()
            .catch(() => ({ detail: response.statusText }));
        throw new Error(body.detail ?? 'Request failed');
    }
}

export function getTrainingLogs(jobId: string, offset = 0) {
    return request<TrainingLogChunk>(
        `/api/training/jobs/${jobId}/logs?offset=${offset}`,
    );
}
