import { request } from './client';

export const LABEL_TIMELINE_PROMPT_ID = 'label-timeline-vlm';

export interface PromptTemplateRevision {
    template_id: string;
    version: string;
    content: string;
    content_hash: string;
    status: 'registered' | 'active' | 'inactive';
    created_by: string;
    created_at: string;
}

export interface PromptTemplateCatalog {
    templates: Array<{
        template_id: string;
        versions: Record<
            string,
            Omit<PromptTemplateRevision, 'template_id' | 'version'>
        >;
    }>;
    audits: Array<Record<string, unknown>>;
}

function base(projectId: string) {
    return `/api/projects/${encodeURIComponent(projectId)}/prompt-templates`;
}

export function getPromptTemplates(projectId: string) {
    return request<PromptTemplateCatalog>(base(projectId));
}

export function registerPromptTemplate(
    projectId: string,
    payload: { template_id: string; version: string; content: string },
) {
    return request<PromptTemplateRevision>(base(projectId), {
        method: 'POST',
        body: JSON.stringify(payload),
    });
}

export function setPromptTemplateActive(
    projectId: string,
    version: string,
    active: boolean,
) {
    return request<PromptTemplateRevision>(
        `${base(projectId)}/${LABEL_TIMELINE_PROMPT_ID}/versions/${encodeURIComponent(version)}/${active ? 'activate' : 'deactivate'}`,
        { method: 'POST' },
    );
}
