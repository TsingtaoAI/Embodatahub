/**
 * Structural and cross-field validation for the LabelTimeline v1 contract.
 *
 * This mirrors robot_data_studio.labeling.validator and uses only the standard
 * library. External facts are supplied by the caller through the context.
 */
export interface LabelTimelineContext {
    knownEventIds?: string[];
    availableArtifacts?: string[];
    frameCount?: number;
}

export interface ValidationResult {
    valid: boolean;
    errors: string[];
}

type Obj = Record<string, unknown>;

const SUBGOAL_STATUSES = new Set([
    'achieved',
    'partial',
    'failed',
    'indeterminate',
]);
const MISTAKE_TYPES = new Set([
    'drop',
    'slip',
    'missed_grasp',
    'ineffective_attempt',
    'repeated_attempt',
    'collision',
    'indeterminate',
]);
const VERDICTS = new Set([
    'match',
    'partial_match',
    'mismatch',
    'indeterminate',
]);
const OUTCOMES = new Set(['success', 'partial', 'failure', 'indeterminate']);
const PRODUCER_KINDS = new Set(['deterministic', 'model', 'human']);
const DIGEST = /^[0-9a-f]{64}$/;

function isObj(value: unknown): value is Obj {
    return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function asObj(value: unknown, path: string, errors: string[]): Obj {
    if (!isObj(value)) {
        errors.push(`${path} must be an object`);
        return {};
    }
    return value;
}

function requireKeys(
    value: Obj,
    keys: string[],
    path: string,
    errors: string[],
): void {
    for (const key of keys) {
        if (!(key in value)) {
            errors.push(`${path}.${key} is required`);
        }
    }
}

function checkString(
    value: unknown,
    path: string,
    errors: string[],
    allowEmpty = false,
): void {
    if (typeof value !== 'string') {
        errors.push(`${path} must be a string`);
    } else if (!allowEmpty && value.trim() === '') {
        errors.push(`${path} must not be empty`);
    }
}

function checkNumber(value: unknown, path: string, errors: string[]): void {
    if (typeof value !== 'number' || !Number.isFinite(value)) {
        errors.push(`${path} must be a finite number`);
    }
}

function checkInteger(value: unknown, path: string, errors: string[]): void {
    if (!Number.isInteger(value)) {
        errors.push(`${path} must be an integer`);
    }
}

function checkConfidence(value: unknown, path: string, errors: string[]): void {
    if (value === null) {
        return;
    }
    checkNumber(value, path, errors);
    if (typeof value === 'number' && (value < 0 || value > 1)) {
        errors.push(`${path} must be between 0 and 1`);
    }
}

function checkProducer(value: unknown, path: string, errors: string[]): void {
    const producer = asObj(value, path, errors);
    requireKeys(
        producer,
        [
            'name',
            'kind',
            'inputs',
            'output',
            'confidence_semantics',
            'provenance',
        ],
        path,
        errors,
    );
    checkString(producer.name, `${path}.name`, errors);
    const kind = producer.kind;
    if (typeof kind !== 'string' || !PRODUCER_KINDS.has(kind)) {
        errors.push(`${path}.kind must be a supported producer kind`);
    }
    if (!Array.isArray(producer.inputs) || producer.inputs.length === 0) {
        errors.push(`${path}.inputs must be a non-empty array`);
    } else {
        producer.inputs.forEach((input, index) =>
            checkString(input, `${path}.inputs[${index}]`, errors),
        );
    }
    checkString(producer.output, `${path}.output`, errors);
    checkString(
        producer.confidence_semantics,
        `${path}.confidence_semantics`,
        errors,
    );

    const provenance = asObj(producer.provenance, `${path}.provenance`, errors);
    requireKeys(
        provenance,
        [
            'source',
            'model',
            'model_version',
            'prompt_version',
            'taxonomy_version',
        ],
        `${path}.provenance`,
        errors,
    );
    checkString(provenance.source, `${path}.provenance.source`, errors);
    checkString(
        provenance.taxonomy_version,
        `${path}.provenance.taxonomy_version`,
        errors,
    );
    const versionKeys = ['model', 'model_version', 'prompt_version'];
    if (kind === 'model') {
        for (const key of versionKeys) {
            checkString(provenance[key], `${path}.provenance.${key}`, errors);
        }
    } else if (kind === 'deterministic' || kind === 'human') {
        for (const key of versionKeys) {
            if (provenance[key] !== null) {
                errors.push(
                    `${path}.provenance.${key} must be null for a ${kind} producer`,
                );
            }
        }
    }
}

function checkEvidence(
    value: unknown,
    path: string,
    errors: string[],
    context: LabelTimelineContext,
): void {
    const evidence = asObj(value, path, errors);
    requireKeys(
        evidence,
        [
            'frame',
            'start_frame',
            'end_frame',
            'start_seconds',
            'end_seconds',
            'artifact_ref',
            'resolved',
            'unresolved_references',
        ],
        path,
        errors,
    );
    const frames: number[] = [];
    for (const key of ['frame', 'start_frame', 'end_frame']) {
        const item = evidence[key];
        if (item !== null && item !== undefined) {
            checkInteger(item, `${path}.${key}`, errors);
            if (typeof item === 'number' && item < 0) {
                errors.push(`${path}.${key} must be non-negative`);
            }
            if (typeof item === 'number') {
                frames.push(item);
            }
        }
    }
    if (context.frameCount !== undefined) {
        for (const item of frames) {
            if (item >= context.frameCount) {
                errors.push(
                    `${path} frame ${item} is outside the episode's ${context.frameCount} frames`,
                );
            }
        }
    }
    for (const key of ['start_seconds', 'end_seconds']) {
        const item = evidence[key];
        if (item !== null && item !== undefined) {
            checkNumber(item, `${path}.${key}`, errors);
            if (typeof item === 'number' && item < 0) {
                errors.push(`${path}.${key} must be non-negative`);
            }
        }
    }
    if (
        typeof evidence.start_frame === 'number' &&
        typeof evidence.end_frame === 'number' &&
        evidence.start_frame > evidence.end_frame
    ) {
        errors.push(`${path}.start_frame must not exceed end_frame`);
    }
    if (
        typeof evidence.start_seconds === 'number' &&
        typeof evidence.end_seconds === 'number' &&
        evidence.start_seconds > evidence.end_seconds
    ) {
        errors.push(`${path}.start_seconds must not exceed end_seconds`);
    }
    if (evidence.artifact_ref !== null && evidence.artifact_ref !== undefined) {
        checkString(evidence.artifact_ref, `${path}.artifact_ref`, errors);
        if (
            context.availableArtifacts !== undefined &&
            typeof evidence.artifact_ref === 'string' &&
            !context.availableArtifacts.includes(evidence.artifact_ref)
        ) {
            errors.push(
                `${path}.artifact_ref does not resolve: ${evidence.artifact_ref}`,
            );
        }
    }
    if (typeof evidence.resolved !== 'boolean') {
        errors.push(`${path}.resolved must be a boolean`);
    }
    if (!Array.isArray(evidence.unresolved_references)) {
        errors.push(`${path}.unresolved_references must be an array`);
    } else {
        evidence.unresolved_references.forEach((item, index) =>
            checkString(
                item,
                `${path}.unresolved_references[${index}]`,
                errors,
            ),
        );
        if (
            evidence.resolved === false &&
            evidence.unresolved_references.length === 0
        ) {
            errors.push(
                `${path}.unresolved_references must explain an unresolved reference`,
            );
        }
    }
}

function checkInterval(value: Obj, path: string, errors: string[]): void {
    for (const key of ['start_frame', 'end_frame']) {
        const item = value[key];
        checkInteger(item, `${path}.${key}`, errors);
        if (typeof item === 'number' && item < 0) {
            errors.push(`${path}.${key} must be non-negative`);
        }
    }
    for (const key of ['start_seconds', 'end_seconds']) {
        const item = value[key];
        checkNumber(item, `${path}.${key}`, errors);
        if (typeof item === 'number' && item < 0) {
            errors.push(`${path}.${key} must be non-negative`);
        }
    }
    if (
        typeof value.start_frame === 'number' &&
        typeof value.end_frame === 'number' &&
        value.start_frame > value.end_frame
    ) {
        errors.push(`${path}.start_frame must not exceed end_frame`);
    }
    if (
        typeof value.start_seconds === 'number' &&
        typeof value.end_seconds === 'number' &&
        value.start_seconds > value.end_seconds
    ) {
        errors.push(`${path}.start_seconds must not exceed end_seconds`);
    }
}

function checkAnnotation(
    value: unknown,
    path: string,
    errors: string[],
    context: LabelTimelineContext,
): Obj {
    const item = asObj(value, path, errors);
    requireKeys(
        item,
        ['confidence', 'limitation', 'producer', 'evidence'],
        path,
        errors,
    );
    checkConfidence(item.confidence, `${path}.confidence`, errors);
    if (typeof item.limitation !== 'string') {
        errors.push(`${path}.limitation must be a string`);
    } else if (item.confidence === null && item.limitation.trim() === '') {
        errors.push(`${path}.limitation must explain why confidence is null`);
    }
    checkProducer(item.producer, `${path}.producer`, errors);
    checkEvidence(item.evidence, `${path}.evidence`, errors, context);
    return item;
}

function checkStages(
    value: unknown,
    errors: string[],
    context: LabelTimelineContext,
): void {
    if (!Array.isArray(value)) {
        errors.push('timeline.stages must be an array');
        return;
    }
    let previousSecondsEnd: number | undefined;
    let previousFrameEnd: number | undefined;
    value.forEach((raw, index) => {
        const path = `timeline.stages[${index}]`;
        const stage = checkAnnotation(raw, path, errors, context);
        checkString(stage.name, `${path}.name`, errors);
        checkInterval(stage, path, errors);
        if (
            previousSecondsEnd !== undefined &&
            typeof stage.start_seconds === 'number' &&
            stage.start_seconds < previousSecondsEnd
        ) {
            errors.push(
                `${path} overlaps the previous stage or is out of order in seconds`,
            );
        }
        if (
            previousFrameEnd !== undefined &&
            typeof stage.start_frame === 'number' &&
            stage.start_frame < previousFrameEnd
        ) {
            errors.push(
                `${path} overlaps the previous stage or is out of order in frames`,
            );
        }
        if (typeof stage.end_seconds === 'number') {
            previousSecondsEnd = stage.end_seconds;
        }
        if (typeof stage.end_frame === 'number') {
            previousFrameEnd = stage.end_frame;
        }
    });
}

function checkSubgoals(
    value: unknown,
    errors: string[],
    context: LabelTimelineContext,
): void {
    if (!Array.isArray(value)) {
        errors.push('timeline.subgoals must be an array');
        return;
    }
    value.forEach((raw, index) => {
        const path = `timeline.subgoals[${index}]`;
        const subgoal = checkAnnotation(raw, path, errors, context);
        checkString(subgoal.name, `${path}.name`, errors);
        if (
            typeof subgoal.status !== 'string' ||
            !SUBGOAL_STATUSES.has(subgoal.status)
        ) {
            errors.push(`${path}.status is not a supported subgoal status`);
        }
        checkInterval(subgoal, path, errors);
    });
}

function checkMistakes(
    value: unknown,
    errors: string[],
    context: LabelTimelineContext,
): void {
    if (!Array.isArray(value)) {
        errors.push('timeline.mistakes must be an array');
        return;
    }
    value.forEach((raw, index) => {
        const path = `timeline.mistakes[${index}]`;
        const mistake = checkAnnotation(raw, path, errors, context);
        if (
            typeof mistake.type !== 'string' ||
            !MISTAKE_TYPES.has(mistake.type)
        ) {
            errors.push(`${path}.type is not a supported mistake type`);
        }
        checkInterval(mistake, path, errors);
        if (mistake.recovery === null || mistake.recovery === undefined) {
            return;
        }
        const recoveryPath = `${path}.recovery`;
        const recovery = asObj(mistake.recovery, recoveryPath, errors);
        requireKeys(
            recovery,
            [
                'start_frame',
                'end_frame',
                'start_seconds',
                'end_seconds',
                'evidence',
            ],
            recoveryPath,
            errors,
        );
        checkInterval(recovery, recoveryPath, errors);
        checkEvidence(
            recovery.evidence,
            `${recoveryPath}.evidence`,
            errors,
            context,
        );
    });
}

function checkVerifications(
    value: unknown,
    errors: string[],
    context: LabelTimelineContext,
): void {
    if (!Array.isArray(value)) {
        errors.push('timeline.instruction_verifications must be an array');
        return;
    }
    value.forEach((raw, index) => {
        const path = `timeline.instruction_verifications[${index}]`;
        const item = checkAnnotation(raw, path, errors, context);
        checkString(item.reference, `${path}.reference`, errors);
        if (typeof item.verdict !== 'string' || !VERDICTS.has(item.verdict)) {
            errors.push(
                `${path}.verdict is not a supported instruction verdict`,
            );
        }
        if (typeof item.reason !== 'string') {
            errors.push(`${path}.reason must be a string`);
        }
        for (const key of ['declared_language', 'declared_task_type']) {
            const field = item[key];
            if (
                field !== null &&
                field !== undefined &&
                typeof field !== 'string'
            ) {
                errors.push(`${path}.${key} must be a string or null`);
            }
        }
    });
}

function checkTimeline(
    value: Obj,
    errors: string[],
    context: LabelTimelineContext,
): void {
    requireKeys(
        value,
        [
            'view',
            'episode_id',
            'label_version',
            'artifact_ref',
            'producer_identity',
            'canonical_inputs',
            'stages',
            'subgoals',
            'mistakes',
            'outcome',
            'execution_score',
            'linked_event_ids',
            'instruction_verifications',
        ],
        'timeline',
        errors,
    );
    checkString(value.episode_id, 'timeline.episode_id', errors);
    if (
        typeof value.label_version !== 'string' ||
        !DIGEST.test(value.label_version)
    ) {
        errors.push(
            'timeline.label_version must be a 64 character sha256 digest',
        );
    }
    checkString(value.artifact_ref, 'timeline.artifact_ref', errors);
    checkString(value.producer_identity, 'timeline.producer_identity', errors);
    if (!Array.isArray(value.canonical_inputs)) {
        errors.push('timeline.canonical_inputs must be an array');
    } else {
        value.canonical_inputs.forEach((input, index) =>
            checkString(input, `timeline.canonical_inputs[${index}]`, errors),
        );
    }

    checkStages(value.stages, errors, context);
    checkSubgoals(value.subgoals, errors, context);
    checkMistakes(value.mistakes, errors, context);
    checkVerifications(value.instruction_verifications, errors, context);

    const outcome = checkAnnotation(
        value.outcome,
        'timeline.outcome',
        errors,
        context,
    );
    if (typeof outcome.status !== 'string' || !OUTCOMES.has(outcome.status)) {
        errors.push(
            'timeline.outcome.status is not a supported outcome status',
        );
    }
    checkNumber(outcome.progress, 'timeline.outcome.progress', errors);
    if (
        typeof outcome.progress === 'number' &&
        (outcome.progress < 0 || outcome.progress > 1)
    ) {
        errors.push('timeline.outcome.progress must be between 0 and 1');
    }

    const score = asObj(
        value.execution_score,
        'timeline.execution_score',
        errors,
    );
    requireKeys(
        score,
        ['value', 'producer_name', 'limitation'],
        'timeline.execution_score',
        errors,
    );
    if (score.value === null) {
        if (score.producer_name !== null) {
            errors.push(
                'timeline.execution_score.producer_name must be null when value is null',
            );
        }
        if (
            typeof score.limitation !== 'string' ||
            score.limitation.trim() === ''
        ) {
            errors.push(
                'timeline.execution_score.limitation must explain a missing score',
            );
        }
    } else if (score.value !== undefined) {
        checkNumber(score.value, 'timeline.execution_score.value', errors);
        checkString(
            score.producer_name,
            'timeline.execution_score.producer_name',
            errors,
        );
    }

    if (!Array.isArray(value.linked_event_ids)) {
        errors.push('timeline.linked_event_ids must be an array');
        return;
    }
    const seen = new Set<string>();
    value.linked_event_ids.forEach((eventId, index) => {
        const path = `timeline.linked_event_ids[${index}]`;
        checkString(eventId, path, errors);
        if (typeof eventId !== 'string') {
            return;
        }
        if (seen.has(eventId)) {
            errors.push(`${path} is duplicated`);
        }
        seen.add(eventId);
        if (
            context.knownEventIds !== undefined &&
            !context.knownEventIds.includes(eventId)
        ) {
            errors.push(`${path} does not resolve: ${eventId}`);
        }
    });
}

function checkLegacy(value: Obj, errors: string[]): void {
    requireKeys(
        value,
        ['view', 'episode_id', 'subtasks', 'missing_v1_fields'],
        'legacy',
        errors,
    );
    checkString(value.episode_id, 'legacy.episode_id', errors);
    if (!Array.isArray(value.subtasks)) {
        errors.push('legacy.subtasks must be an array');
    } else {
        value.subtasks.forEach((raw, index) => {
            const path = `legacy.subtasks[${index}]`;
            const item = asObj(raw, path, errors);
            requireKeys(
                item,
                [
                    'start_frame',
                    'end_frame',
                    'start_seconds',
                    'end_seconds',
                    'prompt',
                ],
                path,
                errors,
            );
            checkInterval(item, path, errors);
            if (typeof item.prompt !== 'string') {
                errors.push(`${path}.prompt must be a string`);
            }
        });
    }
    if (!Array.isArray(value.missing_v1_fields)) {
        errors.push('legacy.missing_v1_fields must be an array');
    } else {
        value.missing_v1_fields.forEach((field, index) =>
            checkString(field, `legacy.missing_v1_fields[${index}]`, errors),
        );
        if (
            Array.isArray(value.subtasks) &&
            value.subtasks.length > 0 &&
            value.missing_v1_fields.length === 0
        ) {
            errors.push(
                'legacy.missing_v1_fields must list the fields absent from v1',
            );
        }
    }
}

export function validateLabelTimeline(
    raw: unknown,
    context: LabelTimelineContext = {},
): ValidationResult {
    const errors: string[] = [];
    const value = asObj(raw, 'document', errors);
    if (value.view === 'v1') {
        checkTimeline(value, errors, context);
    } else if (value.view === 'legacy') {
        checkLegacy(value, errors);
    } else {
        errors.push("document.view must be 'v1' or 'legacy'");
    }
    return { valid: errors.length === 0, errors };
}
