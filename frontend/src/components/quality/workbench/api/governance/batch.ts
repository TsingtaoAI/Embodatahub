import { request } from '../client';
import {
    queryString,
    type GovernanceWritePayload,
    type RequestOptions,
} from './types';

export interface BatchJobsResponse {
    status: string;
    reason?: string | null;
    count: number;
    jobs: Array<Record<string, unknown>>;
    [key: string]: unknown;
}

export interface BatchJobResponse {
    status: string;
    reason?: string | null;
    job_id?: string;
    job?: Record<string, unknown>;
    records?: Array<Record<string, unknown>>;
    completed_episode_ids?: string[];
    pending_episode_ids?: string[];
    cost_total?: number;
    executor_state?: string;
    execution_boundary?: Record<string, unknown>;
    budget_pause?: Record<string, unknown> | null;
    cancellation?: Record<string, unknown> | null;
    audits?: Array<Record<string, unknown>>;
    audit?: Record<string, unknown>;
    [key: string]: unknown;
}

function base(projectId: string) {
    return `/api/projects/${encodeURIComponent(projectId)}/batch-jobs`;
}

export function listBatchJobs(
    projectId: string,
    options: RequestOptions & { status?: string } = {},
) {
    const query = queryString({ status: options.status });
    return request<BatchJobsResponse>(`${base(projectId)}${query}`, {
        signal: options.signal,
    });
}

export function createBatchJob(
    projectId: string,
    payload: GovernanceWritePayload,
    options: RequestOptions = {},
) {
    return request<BatchJobResponse>(base(projectId), {
        method: 'POST',
        body: JSON.stringify(payload),
        signal: options.signal,
    });
}

export function getBatchJob(
    projectId: string,
    jobId: string,
    options: RequestOptions = {},
) {
    return request<BatchJobResponse>(
        `${base(projectId)}/${encodeURIComponent(jobId)}`,
        {
            signal: options.signal,
        },
    );
}

export function resumeBatchJob(
    projectId: string,
    jobId: string,
    payload: GovernanceWritePayload,
    options: RequestOptions = {},
) {
    return request<BatchJobResponse>(
        `${base(projectId)}/${encodeURIComponent(jobId)}/resume`,
        {
            method: 'POST',
            body: JSON.stringify(payload),
            signal: options.signal,
        },
    );
}

export function continueBatchJob(
    projectId: string,
    jobId: string,
    payload: GovernanceWritePayload,
    options: RequestOptions = {},
) {
    return request<BatchJobResponse>(
        `${base(projectId)}/${encodeURIComponent(jobId)}/continue`,
        {
            method: 'POST',
            body: JSON.stringify(payload),
            signal: options.signal,
        },
    );
}

export function cancelBatchJob(
    projectId: string,
    jobId: string,
    payload: GovernanceWritePayload,
    options: RequestOptions = {},
) {
    return request<BatchJobResponse>(
        `${base(projectId)}/${encodeURIComponent(jobId)}/cancel`,
        {
            method: 'POST',
            body: JSON.stringify(payload),
            signal: options.signal,
        },
    );
}
