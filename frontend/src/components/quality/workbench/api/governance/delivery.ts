import { request } from '../client';
import {
    queryString,
    type GovernanceWritePayload,
    type RequestOptions,
} from './types';

function base(projectId: string) {
    return `/api/projects/${encodeURIComponent(projectId)}/delivery`;
}

export function getDeliveryAuditDashboard(
    projectId: string,
    filters: {
        source?: string;
        task?: string;
        scene?: string;
        severity?: string;
    } = {},
    options: RequestOptions = {},
) {
    const query = queryString(filters);
    return request<Record<string, unknown>>(
        `${base(projectId)}/audit-dashboard${query}`,
        { signal: options.signal },
    );
}

export function getDeliveryDataCard(
    projectId: string,
    options: RequestOptions = {},
) {
    return request<Record<string, unknown>>(`${base(projectId)}/data-card`, {
        signal: options.signal,
    });
}

export function getDeliverySelfCheck(
    projectId: string,
    options: RequestOptions = {},
) {
    return request<Record<string, unknown>>(`${base(projectId)}/self-check`, {
        signal: options.signal,
    });
}

export function getDeliveryAuthorization(
    projectId: string,
    options: RequestOptions = {},
) {
    return request<Record<string, unknown>>(
        `${base(projectId)}/authorization`,
        {
            signal: options.signal,
        },
    );
}

export function updateDeliveryAuthorization(
    projectId: string,
    payload: GovernanceWritePayload & { grade: string },
    options: RequestOptions = {},
) {
    return request<Record<string, unknown>>(
        `${base(projectId)}/authorization`,
        {
            method: 'PUT',
            body: JSON.stringify(payload),
            signal: options.signal,
        },
    );
}

export function getDeliveryGradingBasis(
    projectId: string,
    options: RequestOptions = {},
) {
    return request<Record<string, unknown>>(
        `${base(projectId)}/grading-basis`,
        {
            signal: options.signal,
        },
    );
}

export function getDeliveryPackage(
    projectId: string,
    options: RequestOptions = {},
) {
    return request<Record<string, unknown>>(`${base(projectId)}/package`, {
        signal: options.signal,
    });
}

export function assembleDeliveryPackage(
    projectId: string,
    payload: GovernanceWritePayload,
    options: RequestOptions = {},
) {
    return request<Record<string, unknown>>(`${base(projectId)}/package`, {
        method: 'POST',
        body: JSON.stringify(payload),
        signal: options.signal,
    });
}
