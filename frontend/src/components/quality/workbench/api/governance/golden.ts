import { request } from '../client';
import { queryString, type RequestOptions } from './types';

export interface GoldenMetric {
    metric: string;
    target: Record<string, number>;
    value: number | null;
    sample_size: number;
    status: string;
    verification: string;
    met: boolean | null;
    reason?: string | null;
    scope?: string;
    production_accuracy_claim?: boolean;
    note?: string | null;
    details?: Record<string, unknown>;
}

export interface GoldenStatusResponse {
    status: string;
    verification: string;
    reason?: string | null;
    corpus_id: string | null;
    version: string | null;
    frozen: boolean;
    sample_size: number;
    metrics: GoldenMetric[];
    report_status: string;
    report_available: boolean;
    report_reason?: string | null;
    dictionary_version?: string | null;
    fidelity?: Record<string, unknown>;
    fixture_validation?: Record<string, unknown>;
    selection?: Record<string, unknown>;
    candidates?: Array<Record<string, unknown>>;
    [key: string]: unknown;
}

export function getGoldenStatus(
    projectId: string,
    options: RequestOptions & { corpusId?: string; version?: string } = {},
) {
    const query = queryString({
        corpus_id: options.corpusId,
        version: options.version,
    });
    return request<GoldenStatusResponse>(
        `/api/projects/${encodeURIComponent(projectId)}/golden${query}`,
        { signal: options.signal },
    );
}
