import { request } from '../client';
import {
    queryString,
    type GovernanceWritePayload,
    type RequestOptions,
} from './types';

function base(projectId: string) {
    return `/api/projects/${encodeURIComponent(projectId)}`;
}

export function getArbitration(
    projectId: string,
    episodeIndex: number,
    options: RequestOptions = {},
) {
    return request<Record<string, unknown>>(
        `${base(projectId)}/episodes/${episodeIndex}/arbitration`,
        { signal: options.signal },
    );
}

export function openArbitration(
    projectId: string,
    episodeIndex: number,
    payload: GovernanceWritePayload,
    options: RequestOptions = {},
) {
    return request<Record<string, unknown>>(
        `${base(projectId)}/episodes/${episodeIndex}/arbitration`,
        {
            method: 'POST',
            body: JSON.stringify(payload),
            signal: options.signal,
        },
    );
}

export function concludeArbitration(
    projectId: string,
    episodeIndex: number,
    payload: GovernanceWritePayload,
    options: RequestOptions = {},
) {
    return request<Record<string, unknown>>(
        `${base(projectId)}/episodes/${episodeIndex}/arbitration/conclude`,
        {
            method: 'POST',
            body: JSON.stringify(payload),
            signal: options.signal,
        },
    );
}

export function listReviewQueue(
    projectId: string,
    filters: { status?: string; assignee?: string } = {},
    options: RequestOptions = {},
) {
    const query = queryString({
        status: filters.status,
        assignee: filters.assignee,
    });
    return request<Record<string, unknown>>(
        `${base(projectId)}/review-queue${query}`,
        {
            signal: options.signal,
        },
    );
}

export function createReviewQueueItem(
    projectId: string,
    payload: GovernanceWritePayload,
    options: RequestOptions = {},
) {
    return request<Record<string, unknown>>(`${base(projectId)}/review-queue`, {
        method: 'POST',
        body: JSON.stringify(payload),
        signal: options.signal,
    });
}

export function transitionReviewQueueItem(
    projectId: string,
    itemId: string,
    payload: GovernanceWritePayload,
    options: RequestOptions = {},
) {
    return request<Record<string, unknown>>(
        `${base(projectId)}/review-queue/${encodeURIComponent(itemId)}/transitions`,
        {
            method: 'POST',
            body: JSON.stringify(payload),
            signal: options.signal,
        },
    );
}

export function getSamplingConfig(
    projectId: string,
    options: RequestOptions = {},
) {
    return request<Record<string, unknown>>(
        `${base(projectId)}/review-sampling/config`,
        {
            signal: options.signal,
        },
    );
}

export function createSamplingVersion(
    projectId: string,
    payload: GovernanceWritePayload,
    options: RequestOptions = {},
) {
    return request<Record<string, unknown>>(
        `${base(projectId)}/review-sampling/config/versions`,
        {
            method: 'POST',
            body: JSON.stringify(payload),
            signal: options.signal,
        },
    );
}

export function rollbackSamplingConfig(
    projectId: string,
    payload: GovernanceWritePayload,
    options: RequestOptions = {},
) {
    return request<Record<string, unknown>>(
        `${base(projectId)}/review-sampling/config/rollback`,
        {
            method: 'POST',
            body: JSON.stringify(payload),
            signal: options.signal,
        },
    );
}

export function getSamplingReport(
    projectId: string,
    month: string,
    options: RequestOptions = {},
) {
    const query = queryString({ month });
    return request<Record<string, unknown>>(
        `${base(projectId)}/review-sampling/report${query}`,
        { signal: options.signal },
    );
}
