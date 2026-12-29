import { request } from '../client';
import {
    buildConfirmation,
    queryString,
    type GovernanceWritePayload,
    type RequestOptions,
} from './types';

export interface ModelGovernanceRunsResponse {
    status: string;
    reason?: string | null;
    count: number;
    runs: Array<Record<string, unknown>>;
    [key: string]: unknown;
}

export interface ModelGovernanceDiffResponse {
    status: string;
    reason?: string | null;
    added: string[];
    removed: string[];
    changed: Array<Record<string, unknown>>;
    unchanged: string[];
    version_sources?: Record<string, unknown>;
    [key: string]: unknown;
}

export interface GateConfigResponse {
    status: string;
    reason?: string | null;
    version?: string | null;
    current?: Record<string, unknown> | null;
    history?: Array<Record<string, unknown>>;
    audits?: Array<Record<string, unknown>>;
    [key: string]: unknown;
}

function base(projectId: string) {
    return `/api/projects/${encodeURIComponent(projectId)}/model-governance`;
}

export function getModelRuns(projectId: string, options: RequestOptions = {}) {
    return request<ModelGovernanceRunsResponse>(`${base(projectId)}/runs`, {
        signal: options.signal,
    });
}

export function getModelComparisons(
    projectId: string,
    runIds?: string[],
    options: RequestOptions = {},
) {
    const query = queryString({ run_ids: runIds?.join(',') });
    return request<Record<string, unknown>>(
        `${base(projectId)}/comparisons${query}`,
        {
            signal: options.signal,
        },
    );
}

export function getModelDiff(
    projectId: string,
    fromRun?: string | null,
    toRun?: string | null,
    options: RequestOptions = {},
) {
    const query = queryString({ from_run: fromRun, to_run: toRun });
    return request<ModelGovernanceDiffResponse>(
        `${base(projectId)}/diff${query}`,
        {
            signal: options.signal,
        },
    );
}

export function rerunModelVersion(
    projectId: string,
    payload: GovernanceWritePayload,
    options: RequestOptions = {},
) {
    return request<Record<string, unknown>>(`${base(projectId)}/reruns`, {
        method: 'POST',
        body: JSON.stringify(payload),
        signal: options.signal,
    });
}

export function runMultiModelBatch(
    projectId: string,
    payload: GovernanceWritePayload,
    options: RequestOptions = {},
) {
    return request<Record<string, unknown>>(
        `${base(projectId)}/multi-model-runs`,
        {
            method: 'POST',
            body: JSON.stringify(payload),
            signal: options.signal,
        },
    );
}

export function getModels(projectId: string, options: RequestOptions = {}) {
    return request<Record<string, unknown>>(`${base(projectId)}/models`, {
        signal: options.signal,
    });
}

export function registerModelVersion(
    projectId: string,
    payload: GovernanceWritePayload,
    options: RequestOptions = {},
) {
    return request<Record<string, unknown>>(`${base(projectId)}/models`, {
        method: 'POST',
        body: JSON.stringify(payload),
        signal: options.signal,
    });
}

export function deprecateModelVersion(
    projectId: string,
    modelId: string,
    version: string,
    payload: GovernanceWritePayload,
    options: RequestOptions = {},
) {
    return request<Record<string, unknown>>(
        `${base(projectId)}/models/${encodeURIComponent(modelId)}/versions/${encodeURIComponent(version)}/deprecate`,
        {
            method: 'POST',
            body: JSON.stringify(payload),
            signal: options.signal,
        },
    );
}

export function rollbackModel(
    projectId: string,
    modelId: string,
    payload: GovernanceWritePayload,
    options: RequestOptions = {},
) {
    return request<Record<string, unknown>>(
        `${base(projectId)}/models/${encodeURIComponent(modelId)}/rollback`,
        {
            method: 'POST',
            body: JSON.stringify(payload),
            signal: options.signal,
        },
    );
}

export function evaluateModelGate(
    projectId: string,
    payload: GovernanceWritePayload,
    options: RequestOptions = {},
) {
    return request<Record<string, unknown>>(`${base(projectId)}/gate`, {
        method: 'POST',
        body: JSON.stringify(payload),
        signal: options.signal,
    });
}

export function getGateConfig(projectId: string, options: RequestOptions = {}) {
    return request<GateConfigResponse>(`${base(projectId)}/gate-config`, {
        signal: options.signal,
    });
}

export interface GateConfigPayload {
    thresholds?: Record<string, number>;
    review_types?: string[];
    reason?: string;
    confirmation?: GovernanceWritePayload['confirmation'];
    [key: string]: unknown;
}

export function createGateConfigVersion(
    projectId: string,
    payload: GateConfigPayload,
    options: RequestOptions = {},
) {
    return request<GateConfigResponse>(
        `${base(projectId)}/gate-config/versions`,
        {
            method: 'POST',
            body: JSON.stringify(payload),
            signal: options.signal,
        },
    );
}

export function rollbackGateConfig(
    projectId: string,
    payload: GateConfigPayload,
    options: RequestOptions = {},
) {
    return request<GateConfigResponse>(
        `${base(projectId)}/gate-config/rollback`,
        {
            method: 'POST',
            body: JSON.stringify(payload),
            signal: options.signal,
        },
    );
}

export function gateConfigConfirmation(
    action: 'gate_config_update' | 'gate_config_rollback',
    target: string,
    acceptedEstimate?: number | null,
) {
    return buildConfirmation(action, target, acceptedEstimate);
}
