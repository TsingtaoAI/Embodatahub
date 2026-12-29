import { request } from './client';
import type { FilterStageId } from './types';

export interface NormalizedFrameEvidence {
    kind: 'frame';
    camera: string;
    frame: number;
    timestamp_seconds?: number;
    artifact_ref?: string;
}

export interface NormalizedArtifactEvidence {
    kind: 'artifact';
    artifact_ref: string;
    camera?: string;
    frame?: number;
    timestamp_seconds?: number;
}

export interface NormalizedIntervalEvidence {
    kind: 'interval';
    start_seconds: number;
    end_seconds: number;
    camera?: string;
    signal?: string;
}

export interface NormalizedMeasurementEvidence {
    kind: 'measurement';
    name: string;
    value: number;
    unit?: string;
    threshold?: number;
    signal?: string;
    camera?: string;
}

export type NormalizedEvidence =
    | NormalizedFrameEvidence
    | NormalizedArtifactEvidence
    | NormalizedIntervalEvidence
    | NormalizedMeasurementEvidence;

export interface NormalizedProducer {
    kind: 'deterministic' | 'vlm';
    name: string;
    version: string;
    model_name?: string;
    model_version?: string;
    prompt_version?: string;
}

export interface NormalizedDetailTarget {
    project_id: string;
    run_id: string;
    stage_id: string;
    episode_id?: string;
}

export interface NormalizedAuditEvent {
    schema_version: string;
    event_id: string;
    dataset_id: string;
    scope: 'dataset' | 'episode';
    episode_id?: string;
    code: string;
    category: string;
    severity: string;
    summary: string;
    start_seconds?: number;
    end_seconds?: number;
    detail_target: NormalizedDetailTarget;
    evidence: NormalizedEvidence[];
    confidence: number | null;
    limitation: string;
    producer: NormalizedProducer;
    created_at: string;
}

export interface NormalizedLegacyView {
    view: 'legacy';
    original: Record<string, unknown>;
    taxonomy_status: string;
    missing_fields: string[];
}

export type NormalizedEventDocument =
    | NormalizedAuditEvent
    | NormalizedLegacyView;

export interface NormalizedEventEntry {
    event: NormalizedEventDocument;
    original: Record<string, unknown>;
    notes: string[];
}

export type EpisodeMatch =
    | 'episode'
    | 'dataset'
    | 'other-episode'
    | 'unmatched';

export const FILTER_STAGE_IDS: readonly FilterStageId[] = [
    'visual_quality',
    'sudden_change',
    'state_action_alignment',
    'extreme_value',
    'kinematic_consistency',
    'orientation_alignment',
    'metadata_completeness',
    'multimodal_alignment',
];

const filterStageSet = new Set<string>(FILTER_STAGE_IDS);

export function isFilterStageId(value: unknown): value is FilterStageId {
    return typeof value === 'string' && filterStageSet.has(value);
}

export function isLegacyView(
    event: NormalizedEventDocument | null | undefined,
): event is NormalizedLegacyView {
    return Boolean(event && 'view' in event && event.view === 'legacy');
}

export function getNormalizedEvents(
    projectId: string,
): Promise<NormalizedEventEntry[]> {
    return request<unknown>(
        `/api/projects/${encodeURIComponent(projectId)}/filters/normalized`,
    ).then(validateNormalizedEventEntries);
}

export function getEpisodeNormalizedEvents(
    projectId: string,
    episodeIndex: number,
): Promise<NormalizedEventEntry[]> {
    return request<unknown>(
        `/api/projects/${encodeURIComponent(projectId)}/episodes/${episodeIndex}/normalized-events`,
    ).then(validateNormalizedEventEntries);
}

function isRecord(value: unknown): value is Record<string, unknown> {
    return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isNonEmptyString(value: unknown): value is string {
    return typeof value === 'string' && value.length > 0;
}

function isOptionalString(value: unknown): boolean {
    return value === undefined || typeof value === 'string';
}

function isEventDocument(value: unknown): value is NormalizedEventDocument {
    if (!isRecord(value)) return false;
    if (value.view === 'legacy') {
        return (
            isRecord(value.original) &&
            isNonEmptyString(value.taxonomy_status) &&
            Array.isArray(value.missing_fields) &&
            value.missing_fields.every((field) => typeof field === 'string')
        );
    }
    const detailTarget = value.detail_target;
    const producer = value.producer;
    return (
        isNonEmptyString(value.schema_version) &&
        isNonEmptyString(value.event_id) &&
        isNonEmptyString(value.dataset_id) &&
        (value.scope === 'episode' || value.scope === 'dataset') &&
        isNonEmptyString(value.code) &&
        isNonEmptyString(value.category) &&
        isNonEmptyString(value.severity) &&
        isNonEmptyString(value.summary) &&
        isRecord(detailTarget) &&
        isNonEmptyString(detailTarget.project_id) &&
        isNonEmptyString(detailTarget.run_id) &&
        isNonEmptyString(detailTarget.stage_id) &&
        isOptionalString(detailTarget.episode_id) &&
        Array.isArray(value.evidence) &&
        value.evidence.every(isRecord) &&
        (value.confidence === null ||
            (typeof value.confidence === 'number' &&
                Number.isFinite(value.confidence))) &&
        typeof value.limitation === 'string' &&
        isRecord(producer) &&
        isNonEmptyString(producer.name) &&
        isNonEmptyString(producer.version) &&
        (producer.kind === 'deterministic' || producer.kind === 'vlm') &&
        isOptionalString(producer.model_name) &&
        isOptionalString(producer.model_version) &&
        isOptionalString(producer.prompt_version) &&
        isNonEmptyString(value.created_at) &&
        isOptionalString(value.episode_id) &&
        (value.start_seconds === undefined ||
            (typeof value.start_seconds === 'number' &&
                Number.isFinite(value.start_seconds))) &&
        (value.end_seconds === undefined ||
            (typeof value.end_seconds === 'number' &&
                Number.isFinite(value.end_seconds)))
    );
}

export function validateNormalizedEventEntries(
    payload: unknown,
): NormalizedEventEntry[] {
    if (!Array.isArray(payload)) {
        throw new TypeError(
            'Normalized audit events response must be an array',
        );
    }
    return payload.map((item, index) => {
        if (
            !isRecord(item) ||
            !isEventDocument(item.event) ||
            !isRecord(item.original) ||
            !Array.isArray(item.notes) ||
            !item.notes.every((note) => typeof note === 'string')
        ) {
            throw new Error(
                `Normalized audit events entry ${index} is malformed`,
            );
        }
        return item as unknown as NormalizedEventEntry;
    });
}

interface EpisodeTokenResult {
    matched: boolean;
    foreign: boolean;
}

function explicitEpisodeIndex(text: string): number | null {
    if (/^\d+$/.test(text)) return Number(text);
    const match = /(?:^|[/_-])ep(?:isode)?[-_]?(\d+)$/i.exec(text);
    return match ? Number(match[1]) : null;
}

function episodeTokenMatch(
    values: unknown[],
    projectId: string,
    episodeIndex: number,
): EpisodeTokenResult {
    const canonical = `${projectId}/ep-${episodeIndex}`;
    const short = `ep-${episodeIndex}`;
    let matched = false;
    let foreign = false;
    for (const value of values) {
        if (value === null || value === undefined || value === '') continue;
        if (typeof value === 'number') {
            if (!Number.isInteger(value)) continue;
            if (value === episodeIndex) matched = true;
            else foreign = true;
            continue;
        }
        if (typeof value !== 'string') continue;
        const text = value.trim();
        if (!text) continue;
        if (text === canonical || text === short) {
            matched = true;
            continue;
        }
        const parsed = explicitEpisodeIndex(text);
        if (parsed === null) continue;
        if (parsed === episodeIndex) matched = true;
        else foreign = true;
    }
    return { matched, foreign };
}

export function classifyNormalizedEventEpisode(
    entry: NormalizedEventEntry,
    projectId: string,
    episodeIndex: number,
): EpisodeMatch {
    const event = entry.event;
    const original = entry.original ?? {};
    if (isLegacyView(event)) {
        const legacyOriginal = event.original ?? {};
        const result = episodeTokenMatch(
            [
                legacyOriginal.episode_id,
                legacyOriginal.episode_index,
                original.episode_id,
                original.episode_index,
            ],
            projectId,
            episodeIndex,
        );
        if (result.foreign) return 'other-episode';
        if (result.matched) return 'episode';
        return 'unmatched';
    }

    if (event.dataset_id !== projectId) {
        return 'other-episode';
    }
    const result = episodeTokenMatch(
        [
            event.episode_id,
            event.detail_target?.episode_id,
            original.episode_id,
            original.episode_index,
        ],
        projectId,
        episodeIndex,
    );
    if (result.foreign) return 'other-episode';
    if (result.matched) return 'episode';
    if (event.scope === 'dataset') return 'dataset';
    return 'unmatched';
}

export function entryMatchesEpisode(
    entry: NormalizedEventEntry,
    projectId: string,
    episodeIndex: number,
): boolean {
    return (
        classifyNormalizedEventEpisode(entry, projectId, episodeIndex) ===
        'episode'
    );
}
