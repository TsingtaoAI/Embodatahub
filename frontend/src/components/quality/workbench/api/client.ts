import type { BudgetPaused } from './types';

export function normalizeFilesystemPath(path: string) {
    return path
        .trim()
        .replace(/^(['"])(.*)\1$/, '$2')
        .trim();
}

export interface RequestError extends Error {
    budgetPaused?: BudgetPaused;
    status?: number;
    code?: string;
    field?: string;
    missing?: string[];
    conflicts?: string[];
    reasons?: string[];
    formatId?: string;
    registeredFormats?: string[];
}

function asRecord(value: unknown): Record<string, unknown> | null {
    return value !== null && typeof value === 'object' && !Array.isArray(value)
        ? (value as Record<string, unknown>)
        : null;
}

function errorDetail(detail: unknown, fallback: string): string {
    if (typeof detail === 'string' && detail.trim()) return detail;
    const record = asRecord(detail);
    if (!record) return fallback;
    const message = [record.message, record.error, record.detail].find(
        (value): value is string =>
            typeof value === 'string' && value.trim().length > 0,
    );
    if (message) return message;
    try {
        return JSON.stringify(detail) ?? fallback;
    } catch {
        return fallback;
    }
}

function finiteNumber(value: unknown): number | undefined {
    const parsed = typeof value === 'number' ? value : Number(value);
    return Number.isFinite(parsed) ? parsed : undefined;
}

function requestError(
    body: unknown,
    fallback: string,
    status?: number,
): RequestError {
    const root = asRecord(body);
    const detail = root?.detail;
    const detailRecord = asRecord(detail);
    const source = detailRecord ?? root;
    const error = new Error(
        errorDetail(detail ?? root?.message ?? fallback, fallback),
    ) as RequestError;
    if (status !== undefined) error.status = status;
    if (typeof source?.error === 'string') error.code = source.error;
    if (typeof source?.field === 'string') error.field = source.field;
    if (Array.isArray(source?.missing)) {
        error.missing = source.missing.filter(
            (item): item is string => typeof item === 'string',
        );
    }
    if (Array.isArray(source?.conflicts)) {
        error.conflicts = source.conflicts.filter(
            (item): item is string => typeof item === 'string',
        );
    }
    if (Array.isArray(source?.reasons)) {
        error.reasons = source.reasons.filter(
            (item): item is string => typeof item === 'string',
        );
    }
    if (typeof source?.format_id === 'string')
        error.formatId = source.format_id;
    if (Array.isArray(source?.registered_formats)) {
        error.registeredFormats = source.registered_formats.filter(
            (item): item is string => typeof item === 'string',
        );
    }
    const estimatedCost = finiteNumber(source?.estimated_cost);
    const budget = finiteNumber(source?.budget);
    if (estimatedCost !== undefined && budget !== undefined) {
        error.budgetPaused = {
            message: error.message,
            estimated_cost: estimatedCost,
            budget,
        };
    }
    return error;
}

/** Standalone RDS builds follow their Vite base; the host overrides this for embedded use. */
let apiBase = import.meta.env.BASE_URL.replace(/\/$/, '');

/** Set by the host when RDS is mounted directly into the main Vue application. */
export function configureApiBase(base: string) {
    apiBase = base.replace(/\/$/, '');
}

export function apiUrl(path: string): string {
    return `${apiBase}${path}`;
}

let refreshInFlight: Promise<boolean> | null = null;

/**
 * Refresh the shared same-origin host session once after a 401. Concurrent requests
 * reuse the same refresh call before retrying their RDS API request.
 */
function refreshSession(): Promise<boolean> {
    if (!refreshInFlight) {
        refreshInFlight = fetch('/auth/refresh-token', { method: 'POST' })
            .then((response) => response.ok)
            .catch(() => false)
            .finally(() => {
                refreshInFlight = null;
            });
    }
    return refreshInFlight;
}

/**
 * 401 时续期一次并重试。"/auth/refresh-token" 是刻意用根绝对路径 ——
 * 它就该命中主站 NestJS(不是 RDS 后端),这也正是本函数存在的理由。
 * 其余所有后端调用仍必须走 apiUrl()。
 */
type WorkbenchRequestInit = Omit<RequestInit, 'signal'> & {
    signal?: AbortSignal | null | undefined;
};

function toFetchInit(init?: WorkbenchRequestInit): RequestInit | undefined {
    if (!init) return undefined;
    const normalized: WorkbenchRequestInit = { ...init };
    if (normalized.signal === undefined) delete normalized.signal;
    return normalized as RequestInit;
}

export async function fetchWithAuth(
    input: string,
    init?: WorkbenchRequestInit,
): Promise<Response> {
    const normalized = toFetchInit(init);
    const response = await fetch(input, normalized);
    if (response.status !== 401 || !(await refreshSession())) {
        return response;
    }
    return fetch(input, normalized);
}

export async function request<T>(
    url: string,
    options?: WorkbenchRequestInit,
): Promise<T> {
    const response = await fetchWithAuth(apiUrl(url), {
        headers: { 'Content-Type': 'application/json' },
        ...options,
    });
    if (!response.ok) {
        const body = await response
            .json()
            .catch(() => ({ detail: response.statusText }));
        throw requestError(
            body,
            response.statusText || 'Request failed',
            response.status,
        );
    }
    return response.json();
}
