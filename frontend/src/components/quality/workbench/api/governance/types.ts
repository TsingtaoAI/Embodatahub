export type GovernanceStatus =
    | 'recorded'
    | 'not_recorded'
    | 'unavailable'
    | 'unverified'
    | 'blocked'
    | 'pending'
    | 'indeterminate'
    | 'insufficient'
    | 'available'
    | 'unrecorded'
    | (string & {});

export type GovernanceObject = Record<string, unknown>;

export interface RequestOptions {
    signal?: AbortSignal;
}

export interface GovernanceConfirmation {
    action: string;
    target: string;
    acknowledged: boolean;
    accepted_estimate?: number;
}

export interface GovernanceWritePayload {
    reason?: string;
    confirmation: GovernanceConfirmation;
    [key: string]: unknown;
}

export interface GovernanceAuditRecord {
    action: string;
    actor?: string;
    at?: string;
    reason?: string;
    before?: unknown;
    after?: unknown;
    confirmation_action?: string;
    details?: Record<string, unknown>;
    [key: string]: unknown;
}

export function buildConfirmation(
    action: string,
    target: string,
    acceptedEstimate?: number | null,
): GovernanceConfirmation {
    return {
        action,
        target,
        acknowledged: true,
        ...(acceptedEstimate !== undefined && acceptedEstimate !== null
            ? { accepted_estimate: acceptedEstimate }
            : {}),
    };
}

export function buildWritePayload(
    action: string,
    target: string,
    options: {
        reason?: string;
        acceptedEstimate?: number | null;
        extra?: Record<string, unknown>;
    } = {},
): GovernanceWritePayload {
    return {
        reason: options.reason ?? '',
        confirmation: buildConfirmation(
            action,
            target,
            options.acceptedEstimate,
        ),
        ...options.extra,
    };
}

export function queryString(
    params: Record<string, string | number | boolean | null | undefined>,
): string {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(params)) {
        if (value === undefined || value === null || value === '') continue;
        query.set(key, String(value));
    }
    const rendered = query.toString();
    return rendered ? `?${rendered}` : '';
}
