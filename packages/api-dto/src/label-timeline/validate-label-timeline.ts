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

type Object_ = Record<string, unknown>;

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
const OBJECT_CATEGORIES = new Set([
    'grasp_target',
    'placement_location',
    'operated_object',
]);
const TRANSITION_STATUSES = new Set(['confirmed', 'indeterminate']);
const TARGET_FRAME_KINDS = new Set(['first_target', 'final_result']);
const TARGET_FRAME_STATUSES = new Set(['recorded', 'unavailable']);
const MULTIMODAL_MODALITIES = new Set(['depth', 'tactile', 'force_torque']);
const MULTIMODAL_REFERENCE_KINDS = new Set([
    'frame',
    'time_interval',
    'signal_segment',
]);
const PRODUCER_KINDS = new Set(['deterministic', 'model', 'human']);
const DIGEST = /^[0-9a-f]{64}$/;

function isObject(value: unknown): value is Object_ {
    return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function asObject(value: unknown, path: string, errors: string[]): Object_ {
    if (!isObject(value)) {
        errors.push(`${path} must be an object`);
        return {};
    }
    return value;
}

function requireKeys(
    value: Object_,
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
    const producer = asObject(value, path, errors);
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
        for (const [index, input] of producer.inputs.entries()) checkString(input, `${path}.inputs[${index}]`, errors)
        ;
    }
    checkString(producer.output, `${path}.output`, errors);
    checkString(
        producer.confidence_semantics,
        `${path}.confidence_semantics`,
        errors,
    );

    const provenance = asObject(producer.provenance, `${path}.provenance`, errors);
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
    const evidence = asObject(value, path, errors);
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
    if (Array.isArray(evidence.unresolved_references)) {
        for (const [index, item] of evidence.unresolved_references.entries()) checkString(
                item,
                `${path}.unresolved_references[${index}]`,
                errors,
            )
        ;
        if (
            evidence.resolved === false &&
            evidence.unresolved_references.length === 0
        ) {
            errors.push(
                `${path}.unresolved_references must explain an unresolved reference`,
            );
        }
    } else {
        errors.push(`${path}.unresolved_references must be an array`);
    }
}

function checkInterval(value: Object_, path: string, errors: string[]): void {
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
): Object_ {
    const item = asObject(value, path, errors);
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
    for (const [index, raw] of value.entries()) {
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
    }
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
    for (const [index, raw] of value.entries()) {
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
    }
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
    for (const [index, raw] of value.entries()) {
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
            continue;
        }
        const recoveryPath = `${path}.recovery`;
        const recovery = asObject(mistake.recovery, recoveryPath, errors);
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
    }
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
    for (const [index, raw] of value.entries()) {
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
    }
}

function checkFieldDictionary(
    value: unknown,
    path: string,
    errors: string[],
): void {
    const basis = asObject(value, path, errors);
    requireKeys(
        basis,
        [
            'dictionary_id',
            'dictionary_version',
            'dictionary_digest',
            'status',
            'limitation',
            'declarations',
        ],
        path,
        errors,
    );
    const identity = [
        basis.dictionary_id,
        basis.dictionary_version,
        basis.dictionary_digest,
    ];
    const present = identity.filter((item) => item !== null && item !== undefined);
    if (present.length > 0 && present.length < identity.length) {
        errors.push(
            `${path} dictionary_id, dictionary_version and dictionary_digest must be provided together`,
        );
    }
    for (const [index, key] of ['dictionary_id', 'dictionary_version', 'dictionary_digest'].entries()) {
            const field = identity[index];
            if (field !== null && field !== undefined) {
                checkString(field, `${path}.${key}`, errors);
            }
        }

    if (
        typeof basis.dictionary_digest === 'string' &&
        basis.dictionary_digest.trim() !== '' &&
        !DIGEST.test(basis.dictionary_digest)
    ) {
        errors.push(
            `${path}.dictionary_digest must be a 64 character sha256 digest`,
        );
    }
    const status = basis.status;
    if (
        typeof status !== 'string' ||
        !['resolved', 'missing_declaration', 'unavailable'].includes(status)
    ) {
        errors.push(
            `${path}.status must be one of ['missing_declaration', 'resolved', 'unavailable']`,
        );
    }
    if (typeof basis.limitation !== 'string') {
        errors.push(`${path}.limitation must be a string`);
    } else if (status !== 'resolved' && basis.limitation.trim() === '') {
        errors.push(`${path}.limitation must explain a non-resolved dictionary`);
    }
    if (
        status !== 'unavailable' &&
        identity.some((item) => item === null || item === undefined)
    ) {
        errors.push(
            `${path} status ${String(status)} requires a complete dictionary reference`,
        );
    }
    if (!Array.isArray(basis.declarations)) {
        errors.push(`${path}.declarations must be an array`);
        return;
    }
    if (status === 'unavailable' && basis.declarations.length > 0) {
        errors.push(
            `${path}.declarations must be empty when the dictionary is unavailable`,
        );
    }
    if (status === 'resolved' && basis.declarations.length === 0) {
        errors.push(
            `${path}.declarations must not be empty for a resolved dictionary`,
        );
    }
    const seen = new Set<string>();
    for (const [index, raw] of basis.declarations.entries()) {
        const declarationPath = `${path}.declarations[${index}]`;
        const declaration = asObject(raw, declarationPath, errors);
        requireKeys(
            declaration,
            ['path', 'unit', 'axis', 'sampling_rate_hz', 'action_target'],
            declarationPath,
            errors,
        );
        checkString(declaration.path, `${declarationPath}.path`, errors);
        checkString(declaration.unit, `${declarationPath}.unit`, errors);
        checkString(declaration.axis, `${declarationPath}.axis`, errors);
        checkNumber(
            declaration.sampling_rate_hz,
            `${declarationPath}.sampling_rate_hz`,
            errors,
        );
        if (
            typeof declaration.sampling_rate_hz === 'number' &&
            declaration.sampling_rate_hz <= 0
        ) {
            errors.push(
                `${declarationPath}.sampling_rate_hz must be greater than zero`,
            );
        }
        if (typeof declaration.action_target !== 'boolean') {
            errors.push(
                `${declarationPath}.action_target must be a boolean`,
            );
        }
        if (typeof declaration.path === 'string' && declaration.path.trim() !== '') {
            if (seen.has(declaration.path)) {
                errors.push(
                    `${declarationPath}.path duplicates '${declaration.path}'`,
                );
            }
            seen.add(declaration.path);
        }
    }
}

function checkObjectStates(
    value: unknown,
    errors: string[],
    context: LabelTimelineContext,
): void {
    if (!Array.isArray(value)) {
        errors.push('timeline.object_states must be an array');
        return;
    }
    const seenObjects = new Set<string>();
    for (const [index, rawRecord] of value.entries()) {
        const path = `timeline.object_states[${index}]`;
        const record = asObject(rawRecord, path, errors);
        requireKeys(record, ['object_id', 'category', 'transitions'], path, errors);
        checkString(record.object_id, `${path}.object_id`, errors);
        if (typeof record.object_id === 'string' && record.object_id.trim() !== '') {
            const normalized = record.object_id.trim();
            if (seenObjects.has(normalized)) {
                errors.push(`${path}.object_id duplicates '${normalized}'`);
            }
            seenObjects.add(normalized);
        }
        if (
            typeof record.category !== 'string' ||
            !OBJECT_CATEGORIES.has(record.category)
        ) {
            errors.push(
                `${path}.category must be one of ['grasp_target', 'operated_object', 'placement_location']`,
            );
        }
        if (!Array.isArray(record.transitions) || record.transitions.length === 0) {
            errors.push(`${path}.transitions must be a non-empty array`);
            continue;
        }
        for (const [transitionIndex, rawTransition] of record.transitions.entries()) {
            const transitionPath = `${path}.transitions[${transitionIndex}]`;
            const transition = checkAnnotation(
                rawTransition,
                transitionPath,
                errors,
                context,
            );
            requireKeys(
                transition,
                [
                    'from_state',
                    'to_state',
                    'status',
                    'start_frame',
                    'end_frame',
                    'start_seconds',
                    'end_seconds',
                ],
                transitionPath,
                errors,
            );
            checkInterval(transition, transitionPath, errors);
            const status = transition.status;
            if (
                typeof status !== 'string' ||
                !TRANSITION_STATUSES.has(status)
            ) {
                errors.push(
                    `${transitionPath}.status must be one of ['confirmed', 'indeterminate']`,
                );
            }
            const fromState = transition.from_state;
            const toState = transition.to_state;
            if (status === 'confirmed') {
                for (const [key, state] of [
                    ['from_state', fromState],
                    ['to_state', toState],
                ] as const) {
                    if (typeof state !== 'string' || state.trim() === '') {
                        errors.push(
                            `${transitionPath}.${key} must be a non-empty string for a confirmed transition`,
                        );
                    }
                }
                if (
                    typeof fromState === 'string' &&
                    typeof toState === 'string' &&
                    fromState.trim() !== '' &&
                    fromState.trim() === toState.trim()
                ) {
                    errors.push(
                        `${transitionPath} from_state and to_state must differ`,
                    );
                }
                const evidence = isObject(transition.evidence)
                    ? transition.evidence
                    : undefined;
                if (evidence?.resolved !== true) {
                    errors.push(
                        `${transitionPath}.evidence.resolved must be true for a confirmed transition`,
                    );
                }
                const producer = isObject(transition.producer)
                    ? transition.producer
                    : undefined;
                if (
                    !producer ||
                    (producer.kind !== 'deterministic' &&
                        producer.kind !== 'human')
                ) {
                    errors.push(
                        `${transitionPath}.producer.kind must be deterministic or human for a confirmed transition`,
                    );
                }
            } else if (status === 'indeterminate') {
                for (const [key, state] of [
                    ['from_state', fromState],
                    ['to_state', toState],
                ] as const) {
                    if (state !== null && state !== undefined) {
                        checkString(state, `${transitionPath}.${key}`, errors);
                    }
                }
                if (
                    typeof fromState === 'string' &&
                    typeof toState === 'string' &&
                    fromState.trim() !== '' &&
                    fromState.trim() === toState.trim()
                ) {
                    errors.push(
                        `${transitionPath} states must differ when both are recorded`,
                    );
                }
                if (
                    typeof transition.limitation !== 'string' ||
                    transition.limitation.trim() === ''
                ) {
                    errors.push(
                        `${transitionPath}.limitation must explain why the transition is indeterminate`,
                    );
                }
            }
        }
    }
}

function checkTargetFrames(
    value: unknown,
    errors: string[],
    context: LabelTimelineContext,
): void {
    if (!Array.isArray(value)) {
        errors.push('timeline.target_frames must be an array');
        return;
    }
    const seenFrames = new Set<string>();
    for (const [index, rawItem] of value.entries()) {
        const path = `timeline.target_frames[${index}]`;
        const item = checkAnnotation(rawItem, path, errors, context);
        requireKeys(item, ['object_id', 'kind', 'status', 'frame'], path, errors);
        checkString(item.object_id, `${path}.object_id`, errors);
        const kind = item.kind;
        if (typeof kind !== 'string' || !TARGET_FRAME_KINDS.has(kind)) {
            errors.push(
                `${path}.kind must be one of ['final_result', 'first_target']`,
            );
        }
        const status = item.status;
        if (typeof status !== 'string' || !TARGET_FRAME_STATUSES.has(status)) {
            errors.push(
                `${path}.status must be one of ['recorded', 'unavailable']`,
            );
        }
        if (
            typeof item.object_id === 'string' &&
            item.object_id.trim() !== '' &&
            typeof kind === 'string'
        ) {
            const pair = `${item.object_id.trim()}\u0000${kind}`;
            if (seenFrames.has(pair)) {
                errors.push(
                    `${path} duplicates target frame kind '${kind}' for object '${item.object_id.trim()}'`,
                );
            }
            seenFrames.add(pair);
        }
        const frame = item.frame;
        if (frame !== null && frame !== undefined) {
            checkInteger(frame, `${path}.frame`, errors);
            if (typeof frame === 'number') {
                if (frame < 0) {
                    errors.push(`${path}.frame must be non-negative`);
                } else if (
                    context.frameCount !== undefined &&
                    frame >= context.frameCount
                ) {
                    errors.push(
                        `${path}.frame ${frame} is outside the episode's ${context.frameCount} frames`,
                    );
                }
            }
        }
        const evidence = isObject(item.evidence) ? item.evidence : undefined;
        if (status === 'recorded') {
            if (typeof frame !== 'number' || !Number.isInteger(frame)) {
                errors.push(
                    `${path}.frame must be an integer when status is recorded`,
                );
            }
            if (evidence?.resolved !== true) {
                errors.push(
                    `${path}.evidence.resolved must be true when status is recorded`,
                );
            }
        } else if (status === 'unavailable') {
            if (frame !== null && frame !== undefined) {
                errors.push(
                    `${path}.frame must be null when status is unavailable`,
                );
            }
            if (typeof item.limitation !== 'string' || item.limitation.trim() === '') {
                errors.push(
                    `${path}.limitation must explain why the target frame is unavailable`,
                );
            }
        }
    }
}

function checkMultimodalEvidence(
    value: unknown,
    errors: string[],
    context: LabelTimelineContext,
): void {
    if (!Array.isArray(value)) {
        errors.push('timeline.multimodal_evidence must be an array');
        return;
    }
    const seenIds = new Set<string>();
    for (const [index, rawItem] of value.entries()) {
        const path = `timeline.multimodal_evidence[${index}]`;
        const item = asObject(rawItem, path, errors);
        requireKeys(
            item,
            [
                'evidence_id',
                'modality',
                'sensor_id',
                'reference_kind',
                'signal_path',
                'evidence',
            ],
            path,
            errors,
        );
        checkString(item.evidence_id, `${path}.evidence_id`, errors);
        if (
            typeof item.evidence_id === 'string' &&
            item.evidence_id.trim() !== ''
        ) {
            const normalizedId = item.evidence_id.trim();
            if (seenIds.has(normalizedId)) {
                errors.push(`${path}.evidence_id duplicates '${normalizedId}'`);
            }
            seenIds.add(normalizedId);
        }
        if (
            typeof item.modality !== 'string' ||
            !MULTIMODAL_MODALITIES.has(item.modality)
        ) {
            errors.push(
                `${path}.modality must be one of ['depth', 'force_torque', 'tactile']`,
            );
        }
        checkString(item.sensor_id, `${path}.sensor_id`, errors);
        const referenceKind = item.reference_kind;
        if (
            typeof referenceKind !== 'string' ||
            !MULTIMODAL_REFERENCE_KINDS.has(referenceKind)
        ) {
            errors.push(
                `${path}.reference_kind must be one of ['frame', 'signal_segment', 'time_interval']`,
            );
        }
        const signalPath = item.signal_path;
        if (referenceKind === 'signal_segment') {
            checkString(signalPath, `${path}.signal_path`, errors);
        } else if (signalPath !== null && signalPath !== undefined) {
            errors.push(
                `${path}.signal_path must be null unless reference_kind is signal_segment`,
            );
        }
        const evidencePath = `${path}.evidence`;
        checkEvidence(item.evidence, evidencePath, errors, context);
        if (!isObject(item.evidence)) {
            continue;
        }
        const evidence = item.evidence;
        if (evidence.resolved !== true) {
            errors.push(
                `${evidencePath}.resolved must be true for multimodal evidence`,
            );
        }
        if (
            typeof evidence.artifact_ref !== 'string' ||
            evidence.artifact_ref.trim() === ''
        ) {
            errors.push(
                `${evidencePath}.artifact_ref is required for multimodal evidence`,
            );
        }
        const startFrame = evidence.start_frame;
        const endFrame = evidence.end_frame;
        const frameMissing = (candidate: unknown) =>
            candidate === null || candidate === undefined;
        if (frameMissing(startFrame) !== frameMissing(endFrame)) {
            errors.push(
                `${evidencePath}.start_frame and end_frame must be provided together`,
            );
        }
        const startSeconds = evidence.start_seconds;
        const endSeconds = evidence.end_seconds;
        if (frameMissing(startSeconds) !== frameMissing(endSeconds)) {
            errors.push(
                `${evidencePath}.start_seconds and end_seconds must be provided together`,
            );
        }
        if (referenceKind === 'frame') {
            if (
                typeof evidence.frame !== 'number' ||
                !Number.isInteger(evidence.frame)
            ) {
                errors.push(
                    `${evidencePath}.frame must be an integer for a frame reference`,
                );
            }
        } else if (referenceKind === 'time_interval') {
            const hasFrames = !frameMissing(startFrame) && !frameMissing(endFrame);
            const hasSeconds =
                !frameMissing(startSeconds) && !frameMissing(endSeconds);
            if (!hasFrames && !hasSeconds) {
                errors.push(
                    `${evidencePath} must provide a complete frame or seconds interval for a time_interval reference`,
                );
            }
        }
    }
}

function checkTimeline(
    value: Object_,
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
    if (Array.isArray(value.canonical_inputs)) {
        for (const [index, input] of value.canonical_inputs.entries()) checkString(input, `timeline.canonical_inputs[${index}]`, errors)
        ;
    } else {
        errors.push('timeline.canonical_inputs must be an array');
    }
    if ('field_dictionary' in value) {
        checkFieldDictionary(
            value.field_dictionary,
            'timeline.field_dictionary',
            errors,
        );
    }

    if ('object_states' in value) {
        checkObjectStates(value.object_states, errors, context);
    }
    if ('target_frames' in value) {
        checkTargetFrames(value.target_frames, errors, context);
    }
    if ('multimodal_evidence' in value) {
        checkMultimodalEvidence(value.multimodal_evidence, errors, context);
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

    const score = asObject(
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
    for (const [index, eventId] of value.linked_event_ids.entries()) {
        const path = `timeline.linked_event_ids[${index}]`;
        checkString(eventId, path, errors);
        if (typeof eventId !== 'string') {
            continue;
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
    }
}

function checkLegacy(value: Object_, errors: string[]): void {
    requireKeys(
        value,
        ['view', 'episode_id', 'subtasks', 'missing_v1_fields'],
        'legacy',
        errors,
    );
    checkString(value.episode_id, 'legacy.episode_id', errors);
    if (Array.isArray(value.subtasks)) {
        for (const [index, raw] of value.subtasks.entries()) {
            const path = `legacy.subtasks[${index}]`;
            const item = asObject(raw, path, errors);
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
        }
    } else {
        errors.push('legacy.subtasks must be an array');
    }
    if (Array.isArray(value.missing_v1_fields)) {
        for (const [index, field] of value.missing_v1_fields.entries()) checkString(field, `legacy.missing_v1_fields[${index}]`, errors)
        ;
        if (
            Array.isArray(value.subtasks) &&
            value.subtasks.length > 0 &&
            value.missing_v1_fields.length === 0
        ) {
            errors.push(
                'legacy.missing_v1_fields must list the fields absent from v1',
            );
        }
    } else {
        errors.push('legacy.missing_v1_fields must be an array');
    }
}

export function validateLabelTimeline(
    raw: unknown,
    context: LabelTimelineContext = {},
): ValidationResult {
    const errors: string[] = [];
    const value = asObject(raw, 'document', errors);
    if (value.view === 'v1') {
        checkTimeline(value, errors, context);
    } else if (value.view === 'legacy') {
        checkLegacy(value, errors);
    } else {
        errors.push("document.view must be 'v1' or 'legacy'");
    }
    return { valid: errors.length === 0, errors };
}

export interface DenseFieldRead {
    status: 'not_recorded' | 'recorded';
    items: Record<string, unknown>[];
}

export interface DenseLabelTimelineFields {
    object_states: DenseFieldRead;
    target_frames: DenseFieldRead;
    multimodal_evidence: DenseFieldRead;
}

export function readDenseLabelTimelineFields(
    raw: unknown,
): DenseLabelTimelineFields {
    if (!isObject(raw)) {
        throw new TypeError('timeline document must be an object');
    }
    const fields = [
        'object_states',
        'target_frames',
        'multimodal_evidence',
    ] as const;
    const result = {} as DenseLabelTimelineFields;
    for (const field of fields) {
        if (!(field in raw)) {
            result[field] = { status: 'not_recorded', items: [] };
            continue;
        }
        const value = raw[field];
        if (!Array.isArray(value)) {
            throw new TypeError(`timeline.${field} must be an array`);
        }
        result[field] = {
            status: value.length > 0 ? 'recorded' : 'not_recorded',
            items: structuredClone(value) as Record<string, unknown>[],
        };
    }
    return result;
}
