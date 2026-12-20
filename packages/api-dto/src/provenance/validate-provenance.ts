/**
 * Pure TypeScript validation for the versioned provenance contracts.
 *
 * Mirrors contracts/audit-provenance/v1 and v2 validate_fixtures.py plus the
 * Python domain validator. v1 ignores unknown optional fields for forward
 * compatibility; the repo-owned v2 profile rejects them. `unclassified` is a
 * legacy read representation and is never accepted as a new declaration.
 */

export interface GeneratorProvenance {
    name: string;
    version: string;
    asset_refs: string[];
}

export interface SignalProducer {
    name: string;
    version: string;
}

export interface SignalProvenance {
    signal: string;
    derivation: 'recorded' | 'estimated' | 'distilled' | 'absent';
    producer?: SignalProducer;
    teacher_dataset_refs?: string[];
    calibration_refs?: string[];
    human_review_status?: 'pending' | 'approved' | 'rejected' | 'not_reviewed';
}

export interface ProvenanceDocument {
    schema_version: '1.0' | '2.0';
    profile?: 'rds-repo-owned-v2';
    asset_type: 'dataset' | 'episode';
    asset_id: string;
    source: 'real' | 'synthetic' | 'mixed';
    generators?: GeneratorProvenance[];
    signals: SignalProvenance[];
}

export interface OriginCountsDocument {
    real: number;
    synthetic: number;
    mixed: number;
    unclassified: number;
}

export interface MixedExportAuditDocument {
    profile?: 'rds-repo-owned-v2';
    audit_id: string;
    export_id: string;
    actor_id: string;
    confirmed_at: string;
    destination: string;
    total_episodes: number;
    origin_counts: OriginCountsDocument;
    selection_digest: string;
    origin_proportions: OriginCountsDocument;
}

export interface ValidationResult {
    valid: boolean;
    errors: string[];
}

type UnknownRecord = Record<string, unknown>;

const SCHEMA_VERSION = '1.0';
const V2_SCHEMA_VERSION = '2.0';
const V2_PROFILE_ID = 'rds-repo-owned-v2';
const ASSET_TYPES = ['dataset', 'episode'];
const NEW_ORIGINS = ['real', 'synthetic', 'mixed'];
const SYNTHETIC_ORIGINS = ['synthetic', 'mixed'];
const DERIVATIONS = ['recorded', 'estimated', 'distilled', 'absent'];
const REVIEW_STATUSES = ['pending', 'approved', 'rejected', 'not_reviewed'];
const ORIGIN_KEYS = ['real', 'synthetic', 'mixed', 'unclassified'];
const PROFILE_DECLARATION_KEYS = [
    'profile',
    'provenance_profile',
    'schema_profile',
    'contract_profile',
    'spec_profile',
    'standard_profile',
];
const V2_CONTRACT_GAP_REASON =
    `v2 provenance profile is not registered: the only supported v2 profile is ` +
    `'${V2_PROFILE_ID}' with schema_version '${V2_SCHEMA_VERSION}'; rejecting without mapping`;
const SHA256_PATTERN = /^[0-9a-f]{64}$/;
const RFC3339_PATTERN =
    /^\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[Zz]|[+-]\d{2}:\d{2})$/;

function isRecord(value: unknown): value is UnknownRecord {
    return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isNonEmptyString(value: unknown): value is string {
    return typeof value === 'string' && value.length > 0;
}

function isOneOf(value: unknown, allowed: string[]): boolean {
    return typeof value === 'string' && allowed.includes(value);
}

function isInteger(value: unknown): value is number {
    return typeof value === 'number' && Number.isInteger(value);
}

function isNonNegativeInteger(value: unknown): value is number {
    return isInteger(value) && value >= 0;
}

function result(errors: string[]): ValidationResult {
    return { valid: errors.length === 0, errors };
}

function majorVersion(value: unknown): number | null {
    if (typeof value === 'number') {
        return Number.isFinite(value) ? Math.trunc(value) : null;
    }
    if (typeof value === 'string') {
        const match = /^(\d+)/.exec(
            value.trim().toLowerCase().replace(/^v/, ''),
        );
        return match ? Number.parseInt(match[1], 10) : null;
    }
    return null;
}

function profileTextDeclaresV2(value: unknown): boolean {
    if (typeof value === 'number') {
        const major = majorVersion(value);
        return major !== null && major >= 2;
    }
    if (typeof value === 'string') {
        const text = value.trim().toLowerCase();
        if (text.length === 0) {
            return false;
        }
        const normalized = text.replaceAll(/[^a-z0-9]+/g, ' ').trim();
        if (normalized.length === 0) {
            return false;
        }
        if (
            normalized.includes('appendix c') ||
            normalized.includes('appendixc')
        ) {
            return true;
        }
        if (/(^|[^a-z0-9])v2([^0-9]|$)/.test(normalized)) {
            return true;
        }
        return /(^|[^a-z0-9])2(?:\.0+)*(?![0-9])/.test(text);
    }
    if (Array.isArray(value)) {
        return value.some((item: unknown) => profileTextDeclaresV2(item));
    }
    if (isRecord(value)) {
        return Object.values(value).some((item: unknown) =>
            profileTextDeclaresV2(item),
        );
    }
    return false;
}

function isV2SchemaVersion(value: unknown): boolean {
    if (value === undefined || value === null) {
        return false;
    }
    if (typeof value === 'string' && value.trim() === SCHEMA_VERSION) {
        return false;
    }
    const major = majorVersion(value);
    if (major !== null && major >= 2) {
        return true;
    }
    return profileTextDeclaresV2(value);
}

function unsupportedProfileMessage(
    declaration: Record<string, unknown>,
): string {
    const detail = Object.keys(declaration)
        .sort()
        .map((key: string) => `${key}=${JSON.stringify(declaration[key])}`)
        .join(', ');
    return `${V2_CONTRACT_GAP_REASON} (declared profile: ${detail})`;
}

function declaredV2Fields(raw: UnknownRecord): Record<string, unknown> {
    const declaration: Record<string, unknown> = {};
    if ('schema_version' in raw && isV2SchemaVersion(raw.schema_version)) {
        declaration.schema_version = raw.schema_version;
    }
    for (const key of PROFILE_DECLARATION_KEYS) {
        if (key in raw && profileTextDeclaresV2(raw[key])) {
            declaration[key] = raw[key];
        }
    }
    return declaration;
}

function registeredProfileValues(raw: UnknownRecord): unknown[] {
    return PROFILE_DECLARATION_KEYS.filter(
        (key: string) => key in raw && profileTextDeclaresV2(raw[key]),
    ).map((key: string) => raw[key]);
}

function detectProvenanceProfile(raw: UnknownRecord): 'v1' | 'v2' {
    const declaration = declaredV2Fields(raw);
    if (Object.keys(declaration).length === 0) {
        return 'v1';
    }
    const schemaOk =
        !('schema_version' in raw) || raw.schema_version === V2_SCHEMA_VERSION;
    const profileValues = registeredProfileValues(raw);
    const profileOk =
        profileValues.length > 0 &&
        profileValues.every((value: unknown) => value === V2_PROFILE_ID);
    if (schemaOk && profileOk) {
        return 'v2';
    }
    throw new Error(unsupportedProfileMessage(declaration));
}

function requireExactKeys(
    raw: UnknownRecord,
    allowed: string[],
    path: string,
    errors: string[],
): void {
    const unknown = Object.keys(raw).filter(
        (key: string) => !allowed.includes(key),
    );
    if (unknown.length > 0) {
        errors.push(
            `${path} has unknown field(s): ${unknown.sort().join(', ')}`,
        );
    }
}

function requireNonEmptyString(
    value: unknown,
    path: string,
    errors: string[],
): void {
    if (!isNonEmptyString(value)) {
        errors.push(`${path} must be a non-empty string`);
    }
}

function requireEnum(
    value: unknown,
    allowed: string[],
    path: string,
    errors: string[],
): void {
    if (!isOneOf(value, allowed)) {
        errors.push(`${path} must be one of ${allowed.join(', ')}`);
    }
}

function requireStringList(
    value: unknown,
    path: string,
    errors: string[],
): void {
    if (!Array.isArray(value) || value.length === 0) {
        errors.push(`${path} must be a non-empty array of strings`);
        return;
    }
    value.forEach((item: unknown, index: number) => {
        requireNonEmptyString(item, `${path}[${index}]`, errors);
    });
}

function validateGenerator(
    raw: unknown,
    path: string,
    errors: string[],
    strict: boolean,
): void {
    if (!isRecord(raw)) {
        errors.push(`${path} must be an object`);
        return;
    }
    if (strict) {
        requireExactKeys(raw, ['name', 'version', 'asset_refs'], path, errors);
    }
    requireNonEmptyString(raw.name, `${path}.name`, errors);
    requireNonEmptyString(raw.version, `${path}.version`, errors);
    requireStringList(raw.asset_refs, `${path}.asset_refs`, errors);
}

function validateSignal(
    raw: unknown,
    path: string,
    errors: string[],
    strict: boolean,
): void {
    if (!isRecord(raw)) {
        errors.push(`${path} must be an object`);
        return;
    }
    if (strict) {
        requireExactKeys(
            raw,
            [
                'signal',
                'derivation',
                'producer',
                'teacher_dataset_refs',
                'calibration_refs',
                'human_review_status',
            ],
            path,
            errors,
        );
    }
    requireNonEmptyString(raw.signal, `${path}.signal`, errors);
    requireEnum(raw.derivation, DERIVATIONS, `${path}.derivation`, errors);
    if (raw.derivation !== 'distilled') {
        return;
    }
    if (isRecord(raw.producer)) {
        if (strict) {
            requireExactKeys(
                raw.producer,
                ['name', 'version'],
                `${path}.producer`,
                errors,
            );
        }
        requireNonEmptyString(
            raw.producer.name,
            `${path}.producer.name`,
            errors,
        );
        requireNonEmptyString(
            raw.producer.version,
            `${path}.producer.version`,
            errors,
        );
    } else {
        errors.push(`${path}.producer is required for a distilled signal`);
    }
    requireStringList(
        raw.teacher_dataset_refs,
        `${path}.teacher_dataset_refs`,
        errors,
    );
    requireStringList(raw.calibration_refs, `${path}.calibration_refs`, errors);
    requireEnum(
        raw.human_review_status,
        REVIEW_STATUSES,
        `${path}.human_review_status`,
        errors,
    );
}

/** Validate a v1 or registered v2 AssetProvenance document. */
export function validateProvenanceDocument(raw: unknown): ValidationResult {
    const errors: string[] = [];
    if (!isRecord(raw)) {
        return result(['provenance document must be an object']);
    }
    let profile: 'v1' | 'v2';
    try {
        profile = detectProvenanceProfile(raw);
    } catch (error) {
        return result([error instanceof Error ? error.message : String(error)]);
    }
    const strict = profile === 'v2';
    const allowed = [
        'schema_version',
        'asset_type',
        'asset_id',
        'source',
        'generators',
        'signals',
        'profile',
    ];
    if (strict) {
        requireExactKeys(raw, allowed, 'asset provenance', errors);
    }
    const expectedSchema = strict ? V2_SCHEMA_VERSION : SCHEMA_VERSION;
    if (raw.schema_version !== expectedSchema) {
        errors.push(`schema_version must be ${expectedSchema}`);
    }
    if (strict && raw.profile !== V2_PROFILE_ID) {
        errors.push(`profile must be ${V2_PROFILE_ID}`);
    }
    requireEnum(raw.asset_type, ASSET_TYPES, 'asset_type', errors);
    requireNonEmptyString(raw.asset_id, 'asset_id', errors);
    requireEnum(raw.source, NEW_ORIGINS, 'source', errors);

    if (raw.generators !== undefined) {
        if (!Array.isArray(raw.generators) || raw.generators.length === 0) {
            errors.push('generators must be a non-empty array when present');
        } else {
            raw.generators.forEach((generator: unknown, index: number) => {
                validateGenerator(
                    generator,
                    `generators[${index}]`,
                    errors,
                    strict,
                );
            });
        }
    } else if (isOneOf(raw.source, SYNTHETIC_ORIGINS)) {
        errors.push('generators are required for synthetic or mixed assets');
    }

    if (Array.isArray(raw.signals)) {
        const paths: string[] = [];
        raw.signals.forEach((signal: unknown, index: number) => {
            validateSignal(signal, `signals[${index}]`, errors, strict);
            if (isRecord(signal) && typeof signal.signal === 'string') {
                if (paths.includes(signal.signal)) {
                    errors.push(
                        `signals[${index}].signal duplicates an earlier signal path`,
                    );
                } else {
                    paths.push(signal.signal);
                }
            }
        });
    } else {
        errors.push('signals must be an array');
    }
    return result(errors);
}

function requireExactOriginKeys(
    value: unknown,
    path: string,
    errors: string[],
): value is UnknownRecord {
    if (!isRecord(value)) {
        errors.push(`${path} must be an object`);
        return false;
    }
    ORIGIN_KEYS.forEach((key: string) => {
        if (!(key in value)) {
            errors.push(`${path}.${key} is required`);
        }
    });
    const unknownKeys = Object.keys(value).filter(
        (key: string) => !ORIGIN_KEYS.includes(key),
    );
    if (unknownKeys.length > 0) {
        errors.push(`${path} has unknown field(s): ${unknownKeys.join(', ')}`);
    }
    return true;
}

function isClose(actual: number, expected: number): boolean {
    return (
        Math.abs(actual - expected) <=
        Math.max(1e-12, 1e-9 * Math.max(Math.abs(actual), Math.abs(expected)))
    );
}

/** Validate a v1 or registered v2 MixedExportAudit confirmation record. */
export function validateMixedExportAudit(raw: unknown): ValidationResult {
    const errors: string[] = [];
    if (!isRecord(raw)) {
        return result(['mixed export audit must be an object']);
    }
    let profile: 'v1' | 'v2';
    try {
        profile = detectProvenanceProfile(raw);
    } catch (error) {
        return result([error instanceof Error ? error.message : String(error)]);
    }
    if (profile === 'v2') {
        requireExactKeys(
            raw,
            [
                'profile',
                'audit_id',
                'export_id',
                'actor_id',
                'confirmed_at',
                'destination',
                'total_episodes',
                'origin_counts',
                'selection_digest',
                'origin_proportions',
            ],
            'mixed export audit',
            errors,
        );
        if (raw.profile !== V2_PROFILE_ID) {
            errors.push(`profile must be ${V2_PROFILE_ID}`);
        }
    }
    requireNonEmptyString(raw.audit_id, 'audit_id', errors);
    requireNonEmptyString(raw.export_id, 'export_id', errors);
    requireNonEmptyString(raw.actor_id, 'actor_id', errors);
    if (
        !isNonEmptyString(raw.confirmed_at) ||
        !RFC3339_PATTERN.test(raw.confirmed_at) ||
        !Number.isFinite(Date.parse(raw.confirmed_at))
    ) {
        errors.push('confirmed_at must be an RFC 3339 timestamp with timezone');
    }
    requireNonEmptyString(raw.destination, 'destination', errors);

    if (!isInteger(raw.total_episodes) || raw.total_episodes <= 0) {
        errors.push('total_episodes must be an integer greater than zero');
    }
    const total: number =
        isInteger(raw.total_episodes) && raw.total_episodes > 0
            ? raw.total_episodes
            : 0;

    let counts: number[] | null = null;
    const countsRaw = raw.origin_counts;
    if (requireExactOriginKeys(countsRaw, 'origin_counts', errors)) {
        const collected: number[] = [];
        ORIGIN_KEYS.forEach((key: string) => {
            const value = countsRaw[key];
            if (isNonNegativeInteger(value)) {
                collected.push(value);
            } else {
                errors.push(
                    `origin_counts.${key} must be a non-negative integer`,
                );
                collected.push(0);
            }
        });
        counts = collected;
        if (
            total > 0 &&
            counts.reduce((sum: number, value: number) => sum + value, 0) !==
                total
        ) {
            errors.push('origin_counts must sum to total_episodes');
        }
    }

    if (
        !isNonEmptyString(raw.selection_digest) ||
        !SHA256_PATTERN.test(raw.selection_digest)
    ) {
        errors.push('selection_digest must be a lowercase SHA-256 hex string');
    }

    const proportionsRaw = raw.origin_proportions;
    if (requireExactOriginKeys(proportionsRaw, 'origin_proportions', errors)) {
        ORIGIN_KEYS.forEach((key: string) => {
            const value = proportionsRaw[key];
            if (typeof value !== 'number' || !Number.isFinite(value)) {
                errors.push(
                    `origin_proportions.${key} must be a finite number`,
                );
                return;
            }
            if (value < 0 || value > 1) {
                errors.push(`origin_proportions.${key} must be in [0, 1]`);
                return;
            }
            if (total > 0 && counts !== null) {
                const expected = counts[ORIGIN_KEYS.indexOf(key)] / total;
                if (!isClose(value, expected)) {
                    errors.push(
                        `origin_proportions.${key} must equal its count divided by total_episodes`,
                    );
                }
            }
        });
    }
    return result(errors);
}

/** Validate a new RDS origin declaration at the ingestion boundary. */
export function validateRdsOriginDeclaration(raw: unknown): ValidationResult {
    const errors: string[] = [];
    if (!isRecord(raw)) {
        return result(['origin declaration must be an object']);
    }
    if (raw.origin === 'unclassified') {
        errors.push(
            'origin=unclassified is a legacy read representation only and cannot be declared on new writes',
        );
    } else {
        requireEnum(raw.origin, NEW_ORIGINS, 'origin', errors);
    }
    if (
        raw.provenanceRef !== undefined &&
        raw.provenanceRef !== null &&
        !isNonEmptyString(raw.provenanceRef)
    ) {
        errors.push('provenanceRef must be a non-empty string or null');
    }
    if (
        raw.provenanceSha256 !== undefined &&
        raw.provenanceSha256 !== null &&
        (typeof raw.provenanceSha256 !== 'string' ||
            !SHA256_PATTERN.test(raw.provenanceSha256))
    ) {
        errors.push(
            'provenanceSha256 must be a lowercase 64-character hex string or null',
        );
    }
    return result(errors);
}
