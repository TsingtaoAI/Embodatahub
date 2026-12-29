import { request } from '../client';
import { queryString, type RequestOptions } from './types';

export interface AdapterFixtureStatus {
    fixture_id?: string;
    status: string;
    available: boolean;
    path?: string | null;
    reason?: string | null;
    production_claim?: boolean;
    [key: string]: unknown;
}

export interface AdapterCapabilityEntry {
    format_id: string;
    label?: string;
    format_version?: string | null;
    contract_version?: string | null;
    can_import: boolean;
    can_export: boolean;
    capabilities?: Record<string, boolean>;
    validation_rules?: Array<Record<string, unknown> | string>;
    metadata_output?: Record<string, unknown>;
    normalized_metadata?: Record<string, unknown>;
    sidecar_requirements?: Array<Record<string, unknown>>;
    fixture?: AdapterFixtureStatus;
    [key: string]: unknown;
}

export interface AdapterCatalogResponse {
    status: string;
    count: number;
    registered_formats: string[];
    adapters: AdapterCapabilityEntry[];
    [key: string]: unknown;
}

export interface AdapterSingleResponse {
    status: string;
    format_id: string;
    registered_formats: string[];
    adapter: AdapterCapabilityEntry;
    [key: string]: unknown;
}

export function listAdapters(options: RequestOptions = {}) {
    return request<AdapterCatalogResponse>('/api/adapters', {
        signal: options.signal,
    });
}

export function getAdapter(formatId: string, options: RequestOptions = {}) {
    const query = queryString({ format_id: formatId });
    return request<AdapterSingleResponse>(`/api/adapters${query}`, {
        signal: options.signal,
    });
}
