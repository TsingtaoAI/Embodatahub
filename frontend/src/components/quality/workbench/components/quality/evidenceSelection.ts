import type {
    FilterDetail,
    FilterStageId,
    LabelTimeline,
    NormalizedEventEntry,
    NormalizedEvidence,
    NormalizedProducer,
    QualityFinding,
    TimelineAnnotationBase,
    TimelineEvidence,
    TimelineProducer,
    TimelineRecovery,
    VisualQualityIncident,
} from '../../api';
import { isFilterStageId, isLegacyView } from '../../api';

export type EvidenceSource = 'finding' | 'event' | 'timeline';

export type EvidenceUnavailableReason =
    | 'confidence'
    | 'limitation'
    | 'producer'
    | 'producer-version'
    | 'evidence'
    | 'frame'
    | 'interval'
    | 'stage'
    | 'legacy-v1-fields'
    | 'location';

export interface EvidenceInterval {
    startSeconds: number | null;
    endSeconds: number | null;
    startFrame: number | null;
    endFrame: number | null;
}

export type SelectionEvidenceItem =
    | {
          kind: 'frame';
          camera: string;
          frame: number;
          timestampSeconds: number | null;
          artifactRef: string | null;
      }
    | {
          kind: 'artifact';
          artifactRef: string;
          camera: string | null;
          frame: number | null;
          timestampSeconds: number | null;
      }
    | {
          kind: 'interval';
          startSeconds: number;
          endSeconds: number;
          camera: string | null;
          signal: string | null;
      }
    | {
          kind: 'measurement';
          name: string;
          value: number;
          unit: string | null;
          threshold: number | null;
          signal: string | null;
          camera: string | null;
      }
    | {
          kind: 'timeline';
          frame: number | null;
          startFrame: number | null;
          endFrame: number | null;
          startSeconds: number | null;
          endSeconds: number | null;
          artifactRef: string | null;
          resolved: boolean;
          unresolvedReferences: string[];
      };

export interface EvidenceProducer {
    name: string | null;
    kind: string | null;
    version: string | null;
    model: string | null;
    modelVersion: string | null;
    promptVersion: string | null;
    taxonomyVersion: string | null;
    source: string | null;
}

export interface EvidenceRecovery {
    interval: EvidenceInterval;
    evidenceItems: SelectionEvidenceItem[];
    artifactRefs: string[];
}

export interface EvidenceSelection {
    source: EvidenceSource;
    key: string;
    eventId: string | null;
    code: string | null;
    category: string | null;
    severity: string | null;
    summary: string;
    detail: string | null;
    stageId: FilterStageId | null;
    interval: EvidenceInterval;
    frame: { camera: string; frame: number } | null;
    evidenceItems: SelectionEvidenceItem[];
    artifactRefs: string[];
    confidence: number | null;
    limitation: string | null;
    producer: EvidenceProducer | null;
    original: Record<string, unknown> | null;
    legacy: boolean;
    missingFields: string[];
    linkedEventIds: string[];
    signalNames: string[];
    recovery: EvidenceRecovery | null;
    unavailableReasons: EvidenceUnavailableReason[];
}

const EMPTY_INTERVAL: EvidenceInterval = {
    startSeconds: null,
    endSeconds: null,
    startFrame: null,
    endFrame: null,
};

const FINDING_STAGE_BY_CODE: Record<string, FilterStageId> = {
    visual_quality: 'visual_quality',
    video_missing: 'visual_quality',
    bad_frame: 'visual_quality',
    freeze: 'visual_quality',
    blur: 'visual_quality',
    dark: 'visual_quality',
    bright: 'visual_quality',
    low_contrast: 'visual_quality',
    low_visual_quality: 'visual_quality',
    video_blur: 'visual_quality',
    video_dark: 'visual_quality',
    video_bright: 'visual_quality',
    video_low_contrast: 'visual_quality',
    video_freeze: 'visual_quality',
    video_file_missing: 'visual_quality',
    decode_failed: 'visual_quality',
    camera_stream_swap: 'visual_quality',
    camera_stream_duplicate: 'visual_quality',
    video_repeated_frames: 'visual_quality',
    sudden_change: 'sudden_change',
    action_jump: 'sudden_change',
    gripper_frozen: 'sudden_change',
    low_sudden_change: 'sudden_change',
    state_action_alignment: 'state_action_alignment',
    time_sync: 'state_action_alignment',
    low_state_action_alignment: 'state_action_alignment',
    video_speed_change: 'state_action_alignment',
    video_dropped_frames: 'state_action_alignment',
    non_monotonic_timestamp: 'state_action_alignment',
    extreme_value: 'extreme_value',
    low_extreme_value: 'extreme_value',
    non_finite_signal: 'extreme_value',
    kinematic_consistency: 'kinematic_consistency',
    kinematic_consistency_unconfigured: 'kinematic_consistency',
    urdf_missing: 'kinematic_consistency',
    eef_pose_missing: 'kinematic_consistency',
    fk_failed: 'kinematic_consistency',
    orientation_alignment: 'orientation_alignment',
    orientation_alignment_unconfigured: 'orientation_alignment',
    extrinsic_mismatch: 'orientation_alignment',
    field_axis_mismatch: 'orientation_alignment',
    low_orientation_alignment: 'orientation_alignment',
    metadata_completeness: 'metadata_completeness',
    resolution_unknown: 'metadata_completeness',
    resolution_inconsistent: 'metadata_completeness',
    single_view: 'metadata_completeness',
    action_missing: 'metadata_completeness',
    action_names_missing: 'metadata_completeness',
    dimension_metadata_mismatch: 'metadata_completeness',
    episode_incomplete: 'metadata_completeness',
    field_unit_mismatch: 'metadata_completeness',
    field_metadata_missing: 'metadata_completeness',
    empty_episode: 'metadata_completeness',
    dimension_mismatch: 'metadata_completeness',
    task_description_missing: 'metadata_completeness',
    instruction_language_mismatch: 'metadata_completeness',
    instruction_task_mismatch: 'metadata_completeness',
    instruction_conflict: 'metadata_completeness',
    instruction_mismatch: 'metadata_completeness',
    camera_naming: 'metadata_completeness',
    low_task_success: 'metadata_completeness',
    multimodal_alignment: 'multimodal_alignment',
    low_multimodal_alignment: 'multimodal_alignment',
    temporal_timestamp_gap: 'multimodal_alignment',
    temporal_coverage_insufficient: 'multimodal_alignment',
    temporal_low_frequency: 'multimodal_alignment',
    temporal_clock_drift: 'multimodal_alignment',
    cross_modal_mismatch: 'multimodal_alignment',
};

export function stageForFindingCode(
    code: string | null | undefined,
): FilterStageId | null {
    if (!code) return null;
    const normalized = code.trim().toLowerCase();
    if (!normalized) return null;
    if (isFilterStageId(normalized)) return normalized;
    const mapped = FINDING_STAGE_BY_CODE[normalized];
    if (mapped) return mapped;
    if (normalized.startsWith('low_')) {
        return FINDING_STAGE_BY_CODE[normalized.slice(4)] ?? null;
    }
    return null;
}

function numberOrNull(value: unknown): number | null {
    return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function textOrNull(value: unknown): string | null {
    if (typeof value !== 'string') return null;
    const text = value.trim();
    return text || null;
}

function uniqueStrings(values: (string | null | undefined)[]): string[] {
    const result: string[] = [];
    for (const value of values) {
        if (value && !result.includes(value)) result.push(value);
    }
    return result;
}

export function isPreviewableImageReference(
    reference: string | null | undefined,
): boolean {
    return Boolean(reference && /\.(jpe?g|png|webp)$/i.test(reference));
}

function hasInterval(interval: EvidenceInterval): boolean {
    return (
        interval.startSeconds !== null ||
        interval.endSeconds !== null ||
        interval.startFrame !== null ||
        interval.endFrame !== null
    );
}

function producerFromEvent(
    producer: NormalizedProducer | null | undefined,
): EvidenceProducer | null {
    if (!producer) return null;
    return {
        name: textOrNull(producer.name),
        kind: textOrNull(producer.kind),
        version: textOrNull(producer.version),
        model: textOrNull(producer.model_name),
        modelVersion: textOrNull(producer.model_version),
        promptVersion: textOrNull(producer.prompt_version),
        taxonomyVersion: null,
        source: null,
    };
}

function producerFromTimeline(
    producer: TimelineProducer | null | undefined,
): EvidenceProducer | null {
    if (!producer) return null;
    const provenance = producer.provenance;
    return {
        name: textOrNull(producer.name),
        kind: textOrNull(producer.kind),
        version: null,
        model: textOrNull(provenance?.model),
        modelVersion: textOrNull(provenance?.model_version),
        promptVersion: textOrNull(provenance?.prompt_version),
        taxonomyVersion: textOrNull(provenance?.taxonomy_version),
        source: textOrNull(provenance?.source),
    };
}

function producerVersionUnavailable(
    producer: EvidenceProducer | null,
): boolean {
    if (!producer) return false;
    if (producer.kind === 'vlm') {
        return (
            !producer.model || !producer.modelVersion || !producer.promptVersion
        );
    }
    return !producer.version && !producer.taxonomyVersion;
}

function itemFromNormalizedEvidence(
    evidence: NormalizedEvidence,
): SelectionEvidenceItem {
    if (evidence.kind === 'frame') {
        return {
            kind: 'frame',
            camera: evidence.camera,
            frame: evidence.frame,
            timestampSeconds: numberOrNull(evidence.timestamp_seconds),
            artifactRef: textOrNull(evidence.artifact_ref),
        };
    }
    if (evidence.kind === 'artifact') {
        return {
            kind: 'artifact',
            artifactRef: evidence.artifact_ref,
            camera: textOrNull(evidence.camera),
            frame: numberOrNull(evidence.frame),
            timestampSeconds: numberOrNull(evidence.timestamp_seconds),
        };
    }
    if (evidence.kind === 'interval') {
        return {
            kind: 'interval',
            startSeconds: evidence.start_seconds,
            endSeconds: evidence.end_seconds,
            camera: textOrNull(evidence.camera),
            signal: textOrNull(evidence.signal),
        };
    }
    return {
        kind: 'measurement',
        name: evidence.name,
        value: evidence.value,
        unit: textOrNull(evidence.unit),
        threshold: numberOrNull(evidence.threshold),
        signal: textOrNull(evidence.signal),
        camera: textOrNull(evidence.camera),
    };
}

function itemFromTimelineEvidence(
    evidence: TimelineEvidence | null | undefined,
): SelectionEvidenceItem | null {
    if (!evidence) return null;
    return {
        kind: 'timeline',
        frame: numberOrNull(evidence.frame),
        startFrame: numberOrNull(evidence.start_frame),
        endFrame: numberOrNull(evidence.end_frame),
        startSeconds: numberOrNull(evidence.start_seconds),
        endSeconds: numberOrNull(evidence.end_seconds),
        artifactRef: textOrNull(evidence.artifact_ref),
        resolved: Boolean(evidence.resolved),
        unresolvedReferences: [...(evidence.unresolved_references ?? [])],
    };
}

function artifactReferencesFromItems(items: SelectionEvidenceItem[]): string[] {
    const references: string[] = [];
    for (const item of items) {
        const reference =
            item.kind === 'frame'
                ? item.artifactRef
                : item.kind === 'artifact'
                  ? item.artifactRef
                  : item.kind === 'timeline'
                    ? item.artifactRef
                    : null;
        if (reference && !references.includes(reference))
            references.push(reference);
    }
    return references;
}

function signalNamesFromItems(items: SelectionEvidenceItem[]): string[] {
    return uniqueStrings(
        items.map((item) =>
            item.kind === 'interval' || item.kind === 'measurement'
                ? item.signal
                : null,
        ),
    );
}

function frameFromItems(
    items: SelectionEvidenceItem[],
): { camera: string; frame: number } | null {
    for (const item of items) {
        if (item.kind === 'frame') {
            return { camera: item.camera, frame: item.frame };
        }
        if (item.kind === 'artifact' && item.camera && item.frame !== null) {
            return { camera: item.camera, frame: item.frame };
        }
    }
    return null;
}

function unavailableReasons(input: {
    confidence: number | null;
    limitation: string | null;
    producer: EvidenceProducer | null;
    evidenceItems: SelectionEvidenceItem[];
    frame: { camera: string; frame: number } | null;
    artifactRefs: string[];
    interval: EvidenceInterval;
    stageId: FilterStageId | null;
    legacy: boolean;
}): EvidenceUnavailableReason[] {
    const reasons: EvidenceUnavailableReason[] = [];
    if (input.confidence === null) reasons.push('confidence');
    if (!input.limitation) reasons.push('limitation');
    if (!input.producer) reasons.push('producer');
    if (producerVersionUnavailable(input.producer))
        reasons.push('producer-version');
    if (input.evidenceItems.length === 0) reasons.push('evidence');
    if (!input.frame) reasons.push('frame');
    if (!hasInterval(input.interval)) reasons.push('interval');
    if (!input.stageId) reasons.push('stage');
    if (input.legacy) reasons.push('legacy-v1-fields');
    const hasPreview = Boolean(
        input.frame ||
        input.artifactRefs.some((reference) =>
            isPreviewableImageReference(reference),
        ),
    );
    if (!hasPreview && !hasInterval(input.interval)) reasons.push('location');
    return reasons;
}

export function selectionFromNormalizedEvent(
    entry: NormalizedEventEntry,
): EvidenceSelection {
    const event = entry.event;
    if (isLegacyView(event)) {
        const original = event.original ?? {};
        const mergedOriginal: Record<string, unknown> = {
            ...entry.original,
            ...original,
        };
        const code =
            textOrNull(mergedOriginal.code) ?? textOrNull(mergedOriginal.type);
        const stageId =
            (isFilterStageId(mergedOriginal.stage_id)
                ? mergedOriginal.stage_id
                : null) ??
            (isFilterStageId(mergedOriginal.stage)
                ? mergedOriginal.stage
                : null) ??
            stageForFindingCode(code);
        const summary =
            textOrNull(mergedOriginal.message) ??
            textOrNull(mergedOriginal.summary) ??
            textOrNull(mergedOriginal.reason) ??
            code ??
            'legacy';
        const interval: EvidenceInterval = {
            startSeconds: numberOrNull(mergedOriginal.start_seconds),
            endSeconds: numberOrNull(mergedOriginal.end_seconds),
            startFrame: numberOrNull(mergedOriginal.start_frame),
            endFrame: numberOrNull(mergedOriginal.end_frame),
        };
        const selection: EvidenceSelection = {
            source: 'event',
            key: `event:legacy:${event.taxonomy_status}:${entry.notes.join('|')}:${summary}`,
            eventId: null,
            code,
            category: textOrNull(mergedOriginal.category),
            severity: textOrNull(mergedOriginal.severity),
            summary,
            detail: null,
            stageId,
            interval,
            frame: null,
            evidenceItems: [],
            artifactRefs: [],
            confidence: null,
            limitation: textOrNull(mergedOriginal.limitation),
            producer: null,
            original: mergedOriginal,
            legacy: true,
            missingFields: [...(event.missing_fields ?? [])],
            linkedEventIds: [],
            signalNames: [],
            recovery: null,
            unavailableReasons: [],
        };
        selection.unavailableReasons = unavailableReasons(selection);
        return selection;
    }

    const evidenceItems = (event.evidence ?? []).map(
        itemFromNormalizedEvidence,
    );
    const intervalEvidence = (event.evidence ?? []).find(
        (item) => item.kind === 'interval',
    );
    const interval: EvidenceInterval = {
        startSeconds:
            numberOrNull(event.start_seconds) ??
            (intervalEvidence?.kind === 'interval'
                ? intervalEvidence.start_seconds
                : null),
        endSeconds:
            numberOrNull(event.end_seconds) ??
            (intervalEvidence?.kind === 'interval'
                ? intervalEvidence.end_seconds
                : null),
        startFrame: null,
        endFrame: null,
    };
    const frame = frameFromItems(evidenceItems);
    const artifactReferences = artifactReferencesFromItems(evidenceItems);
    const stageId = isFilterStageId(event.detail_target?.stage_id)
        ? event.detail_target.stage_id
        : null;
    const selection: EvidenceSelection = {
        source: 'event',
        key: `event:${event.event_id}`,
        eventId: event.event_id,
        code: event.code,
        category: event.category,
        severity: event.severity,
        summary: event.summary,
        detail: null,
        stageId,
        interval,
        frame,
        evidenceItems,
        artifactRefs: artifactReferences,
        confidence: event.confidence,
        limitation: textOrNull(event.limitation),
        producer: producerFromEvent(event.producer),
        original: null,
        legacy: false,
        missingFields: [],
        linkedEventIds: [],
        signalNames: signalNamesFromItems(evidenceItems),
        recovery: null,
        unavailableReasons: [],
    };
    selection.unavailableReasons = unavailableReasons(selection);
    return selection;
}

export function selectionFromQualityFinding(
    finding: QualityFinding,
    index = 0,
): EvidenceSelection {
    const selection: EvidenceSelection = {
        source: 'finding',
        key: `finding:${finding.code}:${index}:${finding.message}`,
        eventId: null,
        code: finding.code,
        category: null,
        severity: finding.severity,
        summary: finding.message,
        detail: null,
        stageId: stageForFindingCode(finding.code),
        interval: { ...EMPTY_INTERVAL },
        frame: null,
        evidenceItems: [],
        artifactRefs: [],
        confidence: null,
        limitation: null,
        producer: null,
        original: null,
        legacy: false,
        missingFields: [],
        linkedEventIds: [],
        signalNames: [],
        recovery: null,
        unavailableReasons: [],
    };
    selection.unavailableReasons = unavailableReasons(selection);
    return selection;
}

export function selectionFromVisualIncident(
    detail: FilterDetail,
    incident: VisualQualityIncident,
    frame: { frame: number; timestamp: number } | null,
    index = 0,
): EvidenceSelection {
    const evidenceItems: SelectionEvidenceItem[] = frame
        ? [
              {
                  kind: 'frame',
                  camera: incident.camera,
                  frame: frame.frame,
                  timestampSeconds: numberOrNull(frame.timestamp),
                  artifactRef: null,
              },
          ]
        : [];
    const selection: EvidenceSelection = {
        source: 'finding',
        key: `visual:${detail.episode_index}:${incident.id}:${frame ? frame.frame : 'incident'}:${index}`,
        eventId: null,
        code: incident.issue,
        category: null,
        severity: null,
        summary: `${incident.issue} · ${incident.camera}`,
        detail: null,
        stageId: 'visual_quality',
        interval: {
            startSeconds: numberOrNull(incident.start_timestamp),
            endSeconds: numberOrNull(incident.end_timestamp),
            startFrame: numberOrNull(incident.start_frame),
            endFrame: numberOrNull(incident.end_frame),
        },
        frame: frame ? { camera: incident.camera, frame: frame.frame } : null,
        evidenceItems,
        artifactRefs: [],
        confidence: null,
        limitation: null,
        producer: null,
        original: null,
        legacy: false,
        missingFields: [],
        linkedEventIds: [],
        signalNames: [],
        recovery: null,
        unavailableReasons: [],
    };
    selection.unavailableReasons = unavailableReasons(selection);
    return selection;
}

export type TimelineSelectionKind =
    | 'stage'
    | 'subgoal'
    | 'mistake'
    | 'instruction'
    | 'outcome';

export type TimelineSelectionInput = TimelineAnnotationBase & {
    name?: string | null;
    status?: string | null;
    type?: string | null;
    reference?: string | null;
    verdict?: string | null;
    reason?: string | null;
    progress?: number | null;
    recovery?: TimelineRecovery | null;
};

function timelineInterval(
    item:
        | {
              start_frame?: number | null;
              end_frame?: number | null;
              start_seconds?: number | null;
              end_seconds?: number | null;
          }
        | null
        | undefined,
    evidence: TimelineEvidence | null | undefined,
): EvidenceInterval {
    const hasTopLevel =
        (item?.start_frame !== null && item?.start_frame !== undefined) ||
        (item?.end_frame !== null && item?.end_frame !== undefined) ||
        (item?.start_seconds !== null && item?.start_seconds !== undefined) ||
        (item?.end_seconds !== null && item?.end_seconds !== undefined);
    const source = hasTopLevel ? item : evidence;
    return {
        startSeconds: numberOrNull(source?.start_seconds),
        endSeconds: numberOrNull(source?.end_seconds),
        startFrame: numberOrNull(
            (source as { start_frame?: number | null } | null | undefined)
                ?.start_frame,
        ),
        endFrame: numberOrNull(
            (source as { end_frame?: number | null } | null | undefined)
                ?.end_frame,
        ),
    };
}

export function selectionFromTimelineAnnotation(
    kind: TimelineSelectionKind,
    item: TimelineSelectionInput,
    timeline: LabelTimeline,
    index: number,
): EvidenceSelection {
    const interval = timelineInterval(item, item.evidence);
    const evidenceItem = itemFromTimelineEvidence(item.evidence);
    const evidenceItems = evidenceItem ? [evidenceItem] : [];
    const artifactReferences = artifactReferencesFromItems(evidenceItems);
    let recovery: EvidenceRecovery | null = null;
    if (item.recovery) {
        const recoveryEvidence = itemFromTimelineEvidence(
            item.recovery.evidence,
        );
        const recoveryItems = recoveryEvidence ? [recoveryEvidence] : [];
        const recoveryReferences = artifactReferencesFromItems(recoveryItems);
        recovery = {
            interval: timelineInterval(item.recovery, item.recovery.evidence),
            evidenceItems: recoveryItems,
            artifactRefs: recoveryReferences,
        };
        for (const reference of recoveryReferences) {
            if (!artifactReferences.includes(reference))
                artifactReferences.push(reference);
        }
    }

    let summary = '';
    let detail: string | null = null;
    switch (kind) {
        case 'stage': {
            summary = item.name ?? '';

            break;
        }
        case 'subgoal': {
            summary = item.name ?? '';
            detail = item.status ?? null;

            break;
        }
        case 'mistake': {
            summary = item.type ?? '';

            break;
        }
        case 'instruction': {
            summary = item.reference ?? '';
            detail = item.reason ?? null;

            break;
        }
        default: {
            summary = item.status ?? '';
            detail =
                item.progress !== null && item.progress !== undefined
                    ? String(item.progress)
                    : null;
        }
    }

    const selection: EvidenceSelection = {
        source: 'timeline',
        key: `timeline:${timeline.episode_id}:${kind}:${index}`,
        eventId: null,
        code: null,
        category: null,
        severity: null,
        summary: summary || 'unavailable',
        detail,
        stageId: null,
        interval,
        frame: null,
        evidenceItems,
        artifactRefs: artifactReferences,
        confidence: numberOrNull(item.confidence),
        limitation: textOrNull(item.limitation),
        producer: producerFromTimeline(item.producer),
        original: null,
        legacy: false,
        missingFields: [],
        linkedEventIds: [...(timeline.linked_event_ids ?? [])],
        signalNames: signalNamesFromItems(evidenceItems),
        recovery,
        unavailableReasons: [],
    };
    selection.unavailableReasons = unavailableReasons(selection);
    return selection;
}
