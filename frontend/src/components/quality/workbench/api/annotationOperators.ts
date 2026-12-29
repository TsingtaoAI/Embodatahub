import { request } from './client';

export interface AnnotationOperatorVersion extends Record<string, unknown> {
    operator_id?: string;
    version?: string;
    active: boolean;
    capabilities?: Record<string, unknown>;
    manifest?: Record<string, unknown>;
    completeness?: Record<string, unknown>;
}

export interface AnnotationOperatorGroup {
    operator_id: string;
    versions: Record<string, AnnotationOperatorVersion>;
}

export interface AnnotationOperatorsResponse {
    operators: AnnotationOperatorGroup[];
    refusals?: Array<Record<string, unknown>>;
}

const base = (projectId: string) =>
    `/api/projects/${encodeURIComponent(projectId)}/annotation-operators`;

export function listAnnotationOperators(
    projectId: string,
    signal?: AbortSignal,
) {
    return request<AnnotationOperatorsResponse>(base(projectId), { signal });
}

export function registerAnnotationOperator(
    projectId: string,
    manifest: Record<string, unknown>,
) {
    return request<AnnotationOperatorVersion>(base(projectId), {
        method: 'POST',
        body: JSON.stringify(manifest),
    });
}

export function setAnnotationOperatorActive(
    projectId: string,
    operatorId: string,
    version: string,
    active: boolean,
) {
    return request<AnnotationOperatorVersion>(
        `${base(projectId)}/${encodeURIComponent(operatorId)}/versions/${encodeURIComponent(version)}/${active ? 'activate' : 'deactivate'}`,
        { method: 'POST' },
    );
}
