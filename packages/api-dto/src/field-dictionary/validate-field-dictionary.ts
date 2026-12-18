/**
 * Pure structural and cross-field validation for the FieldDictionary v1
 * contract.
 *
 * Mirrors robot_data_studio.quality.field_dictionary and the shared fixtures
 * under contracts/field-dictionary/v1. Conflicting declarations are rejected
 * with the canonical path and conflicting property names.
 */

export interface FieldRange {
    min: number;
    max: number;
}

export interface FieldDeclaration {
    path: string;
    semantics: string;
    unit: string;
    axis: string;
    sampling_rate_hz: number;
    range: FieldRange;
    action_target: boolean;
}

export interface FieldDictionaryDocument {
    schema_version: '1.0';
    dictionary_id: string;
    version: string;
    fields: FieldDeclaration[];
}

export interface FieldDictionaryValidationResult {
    valid: boolean;
    errors: string[];
}

type UnknownRecord = Record<string, unknown>;

const SCHEMA_VERSION = '1.0';
const DICTIONARY_KEYS = ['schema_version', 'dictionary_id', 'version', 'fields'];
const DECLARATION_KEYS = [
    'path',
    'semantics',
    'unit',
    'axis',
    'sampling_rate_hz',
    'range',
    'action_target',
];
const RANGE_KEYS = ['min', 'max'];

function isRecord(value: unknown): value is UnknownRecord {
    return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function checkKeys(
    value: UnknownRecord,
    allowed: string[],
    path: string,
    errors: string[],
): void {
    for (const key of allowed) {
        if (!(key in value)) {
            errors.push(`${path}.${key} is required`);
        }
    }
    for (const key of Object.keys(value)) {
        if (!allowed.includes(key)) {
            errors.push(`${path}.${key} is not allowed`);
        }
    }
}

function checkText(
    value: unknown,
    path: string,
    errors: string[],
): string | null {
    if (typeof value !== 'string') {
        errors.push(`${path} must be a string`);
        return null;
    }
    const text = value.trim();
    if (text === '') {
        errors.push(`${path} must not be empty`);
        return null;
    }
    return text;
}

function checkNumber(
    value: unknown,
    path: string,
    errors: string[],
): number | null {
    if (typeof value !== 'number' || !Number.isFinite(value)) {
        errors.push(`${path} must be a finite number`);
        return null;
    }
    return value;
}

function parseRange(
    raw: unknown,
    path: string,
    errors: string[],
): FieldRange | null {
    if (!isRecord(raw)) {
        errors.push(`${path} must be an object`);
        return null;
    }
    const before = errors.length;
    checkKeys(raw, RANGE_KEYS, path, errors);
    const min =
        'min' in raw
            ? checkNumber(raw.min, `${path}.min`, errors)
            : null;
    const max =
        'max' in raw
            ? checkNumber(raw.max, `${path}.max`, errors)
            : null;
    if (min !== null && max !== null && min > max) {
        errors.push(`${path}.min must not exceed ${path}.max`);
    }
    if (errors.length !== before || min === null || max === null) {
        return null;
    }
    return { min, max };
}

function parseDeclaration(
    raw: unknown,
    index: number,
    errors: string[],
): FieldDeclaration | null {
    const path = `fields[${index}]`;
    if (!isRecord(raw)) {
        errors.push(`${path} must be an object`);
        return null;
    }
    const before = errors.length;
    checkKeys(raw, DECLARATION_KEYS, path, errors);
    const fieldPath =
        'path' in raw ? checkText(raw.path, `${path}.path`, errors) : null;
    const semantics =
        'semantics' in raw
            ? checkText(raw.semantics, `${path}.semantics`, errors)
            : null;
    const unit =
        'unit' in raw ? checkText(raw.unit, `${path}.unit`, errors) : null;
    const axis =
        'axis' in raw ? checkText(raw.axis, `${path}.axis`, errors) : null;
    let samplingRate =
        'sampling_rate_hz' in raw
            ? checkNumber(
                  raw.sampling_rate_hz,
                  `${path}.sampling_rate_hz`,
                  errors,
              )
            : null;
    if (samplingRate !== null && samplingRate <= 0) {
        errors.push(`${path}.sampling_rate_hz must be greater than zero`);
        samplingRate = null;
    }
    const range =
        'range' in raw
            ? parseRange(raw.range, `${path}.range`, errors)
            : null;
    let actionTarget: boolean | null = null;
    if ('action_target' in raw) {
        if (typeof raw.action_target === 'boolean') {
            actionTarget = raw.action_target;
        } else {
            errors.push(`${path}.action_target must be a boolean`);
        }
    }
    if (
        errors.length !== before ||
        fieldPath === null ||
        semantics === null ||
        unit === null ||
        axis === null ||
        samplingRate === null ||
        range === null ||
        actionTarget === null
    ) {
        return null;
    }
    return {
        path: fieldPath,
        semantics,
        unit,
        axis,
        sampling_rate_hz: samplingRate,
        range,
        action_target: actionTarget,
    };
}

function conflictingKeys(
    previous: FieldDeclaration,
    current: FieldDeclaration,
): string[] {
    const conflicts: string[] = [];
    if (previous.semantics !== current.semantics) {
        conflicts.push('semantics');
    }
    if (previous.unit !== current.unit) {
        conflicts.push('unit');
    }
    if (previous.axis !== current.axis) {
        conflicts.push('axis');
    }
    if (previous.sampling_rate_hz !== current.sampling_rate_hz) {
        conflicts.push('sampling_rate_hz');
    }
    if (
        previous.range.min !== current.range.min ||
        previous.range.max !== current.range.max
    ) {
        conflicts.push('range');
    }
    if (previous.action_target !== current.action_target) {
        conflicts.push('action_target');
    }
    return conflicts;
}

export function validateFieldDictionary(
    raw: unknown,
): FieldDictionaryValidationResult {
    const errors: string[] = [];
    if (!isRecord(raw)) {
        return { valid: false, errors: ['field dictionary must be an object'] };
    }
    checkKeys(raw, DICTIONARY_KEYS, 'field_dictionary', errors);
    if ('schema_version' in raw && raw.schema_version !== SCHEMA_VERSION) {
        errors.push(
            `field_dictionary.schema_version must be ${SCHEMA_VERSION}`,
        );
    }
    if ('dictionary_id' in raw) {
        checkText(
            raw.dictionary_id,
            'field_dictionary.dictionary_id',
            errors,
        );
    }
    if ('version' in raw) {
        checkText(raw.version, 'field_dictionary.version', errors);
    }
    if ('fields' in raw) {
        if (!Array.isArray(raw.fields) || raw.fields.length === 0) {
            errors.push('field_dictionary.fields must be a non-empty array');
        } else {
            const seen = new Map<string, FieldDeclaration>();
            for (const [index, item] of raw.fields.entries()) {
                const declaration = parseDeclaration(item, index, errors);
                if (declaration === null) {
                    continue;
                }
                const previous = seen.get(declaration.path);
                if (previous === undefined) {
                    seen.set(declaration.path, declaration);
                    continue;
                }
                const conflicts = conflictingKeys(previous, declaration);
                if (conflicts.length > 0) {
                    errors.push(
                        `fields[${index}] conflicts with a prior declaration for path '${declaration.path}' on ${conflicts.join(', ')}`,
                    );
                } else {
                    errors.push(
                        `fields[${index}] duplicates path '${declaration.path}'`,
                    );
                }
            }
        }
    }
    return { valid: errors.length === 0, errors };
}
