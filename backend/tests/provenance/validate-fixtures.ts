/**
 * Cross-service contract check for v1 provenance fixtures.
 *
 * The expected outcomes in the shared manifest are produced by the Python
 * fixture validator, so asserting the TypeScript validators against the same
 * manifest verifies that both sides agree. Run locally with:
 *   node --experimental-strip-types --test backend/tests/provenance/validate-fixtures.ts
 */
import * as assert from 'node:assert/strict';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { test } from 'node:test';

interface ManifestEntry {
    schema: string;
    expected: 'accept' | 'reject';
}

interface ValidationResult {
    valid: boolean;
    errors: string[];
}

interface ValidatorModule {
    validateProvenanceDocument(raw: unknown): ValidationResult;
    validateMixedExportAudit(raw: unknown): ValidationResult;
    validateRdsOriginDeclaration(raw: unknown): ValidationResult;
}

// An explicit .ts specifier is required by Node type stripping; keeping it in
// a variable avoids a build-time TS extension error while CI type-checks.
const VALIDATOR_PATH =
    '../../../packages/api-dto/src/provenance/validate-provenance.ts';
const validator = import(VALIDATOR_PATH) as Promise<ValidatorModule>;

const FIXTURES_DIR = path.resolve(
    process.cwd(),
    'contracts/audit-provenance/v1/fixtures',
);
const manifest = JSON.parse(
    fs.readFileSync(path.join(FIXTURES_DIR, 'manifest.json'), 'utf8'),
) as { fixtures: Record<string, ManifestEntry> };

function loadFixture(name: string): unknown {
    return JSON.parse(fs.readFileSync(path.join(FIXTURES_DIR, name), 'utf8'));
}

function relevantFixtureNames(schema: string): string[] {
    return Object.keys(manifest.fixtures).filter(
        (name: string) => manifest.fixtures[name].schema === schema,
    );
}

const AUDIT_EVENT_SCHEMA_PATH = path.resolve(
    process.cwd(),
    'contracts/audit-provenance/v1/audit-event.schema.json',
);

test('asset provenance fixtures match the shared manifest outcomes', async () => {
    const { validateProvenanceDocument } = await validator;
    const names = relevantFixtureNames('asset-provenance.schema.json');
    assert.ok(names.length > 0, 'manifest has no asset provenance fixtures');
    for (const name of names) {
        const expected = manifest.fixtures[name].expected;
        const validation = validateProvenanceDocument(loadFixture(name));
        const actual = validation.valid ? 'accept' : 'reject';
        assert.equal(
            actual,
            expected,
            `${name}: expected ${expected}, got ${actual} (${validation.errors.join('; ')})`,
        );
    }
});

test('mixed export audit fixtures match the shared manifest outcomes', async () => {
    const { validateMixedExportAudit } = await validator;
    const names = relevantFixtureNames('mixed-export-audit.schema.json');
    assert.ok(names.length > 0, 'manifest has no mixed export audit fixtures');
    for (const name of names) {
        const expected = manifest.fixtures[name].expected;
        const validation = validateMixedExportAudit(loadFixture(name));
        const actual = validation.valid ? 'accept' : 'reject';
        assert.equal(
            actual,
            expected,
            `${name}: expected ${expected}, got ${actual} (${validation.errors.join('; ')})`,
        );
    }
});

test('TypeScript agrees with the Python-validated manifest on every provenance fixture', async () => {
    const { validateProvenanceDocument, validateMixedExportAudit } =
        await validator;
    const names = relevantFixtureNames('asset-provenance.schema.json').concat(
        relevantFixtureNames('mixed-export-audit.schema.json'),
    );
    assert.ok(names.length > 0);
    for (const name of names) {
        const raw = loadFixture(name);
        const validation =
            manifest.fixtures[name].schema === 'asset-provenance.schema.json'
                ? validateProvenanceDocument(raw)
                : validateMixedExportAudit(raw);
        assert.equal(
            validation.valid ? 'accept' : 'reject',
            manifest.fixtures[name].expected,
            `${name} disagrees with the shared manifest`,
        );
    }
});

interface AuditEventSchemaEnums {
    canonical: Set<string>;
    legacy: Set<string>;
    statusOnly: Set<string>;
}

function loadAuditEventSchemaEnums(): AuditEventSchemaEnums {
    const schema = JSON.parse(
        fs.readFileSync(AUDIT_EVENT_SCHEMA_PATH, 'utf8'),
    ) as { $defs: Record<string, { enum?: string[] }> };
    const pick = (name: string): string[] => {
        const codes = schema.$defs[name]?.enum;
        assert.ok(Array.isArray(codes), `schema $defs.${name} has no enum`);
        return codes;
    };
    return {
        canonical: new Set(pick('CanonicalCode')),
        legacy: new Set(pick('LegacyCode')),
        statusOnly: new Set(pick('StatusOnlyCode')),
    };
}

test('audit-event schema keeps canonical, legacy and status-only codes disjoint', () => {
    const schema = JSON.parse(
        fs.readFileSync(AUDIT_EVENT_SCHEMA_PATH, 'utf8'),
    ) as { $defs: Record<string, { enum?: string[] }> };
    const groups: [string, string[]][] = [
        'CanonicalCode',
        'LegacyCode',
        'StatusOnlyCode',
    ].map((name) => {
        const codes = schema.$defs[name]?.enum ?? [];
        assert.ok(codes.length > 0, `schema $defs.${name} enum is empty`);
        assert.equal(
            new Set(codes).size,
            codes.length,
            `schema $defs.${name} has duplicates`,
        );
        return [name, codes];
    });
    const canonical = new Set(groups[0][1]);
    for (const [name, codes] of groups.slice(1)) {
        for (const code of codes) {
            assert.ok(
                !canonical.has(code),
                `${name} code ${code} is also canonical`,
            );
        }
    }
});

test('accepted audit-event fixtures use codes declared by the schema', () => {
    const { canonical, legacy, statusOnly } = loadAuditEventSchemaEnums();
    const names = relevantFixtureNames('audit-event.schema.json');
    assert.ok(names.length > 0, 'manifest has no audit event fixtures');
    for (const name of names) {
        if (manifest.fixtures[name].expected !== 'accept') {
            continue;
        }
        const raw = loadFixture(name) as {
            view?: string;
            code?: string;
            original?: { code?: string };
        };
        if (raw.view === 'legacy') {
            const code = raw.original?.code;
            assert.ok(
                code !== undefined &&
                    (canonical.has(code) ||
                        legacy.has(code) ||
                        statusOnly.has(code)),
                `${name}: legacy view code ${String(code)} is not declared by the schema`,
            );
        } else {
            assert.ok(
                raw.code !== undefined && canonical.has(raw.code),
                `${name}: accepted code ${String(raw.code)} is not in the canonical enum`,
            );
        }
    }
});

test('validateRdsOriginDeclaration accepts new-write origins', async () => {
    const { validateRdsOriginDeclaration } = await validator;
    for (const origin of ['real', 'synthetic', 'mixed']) {
        const validation = validateRdsOriginDeclaration({ origin });
        assert.equal(
            validation.valid,
            true,
            `${origin}: ${validation.errors.join('; ')}`,
        );
    }
});

test('validateRdsOriginDeclaration rejects unclassified on new writes', async () => {
    const { validateRdsOriginDeclaration } = await validator;
    const validation = validateRdsOriginDeclaration({ origin: 'unclassified' });
    assert.equal(validation.valid, false);
    assert.ok(
        validation.errors.some((error: string) => error.includes('origin')),
    );
});

test('registered repo-owned v2 profile is accepted', async () => {
    const { validateProvenanceDocument, validateMixedExportAudit } =
        await validator;
    const registeredDocument = {
        schema_version: '2.0',
        profile: 'rds-repo-owned-v2',
        asset_type: 'dataset',
        asset_id: 'v2-ds',
        source: 'synthetic',
        generators: [{ name: 'g', version: '1', asset_refs: ['v2-ds'] }],
        signals: [{ signal: 'action', derivation: 'estimated' }],
    };
    const document = validateProvenanceDocument(registeredDocument);
    assert.equal(document.valid, true, document.errors.join('; '));

    const unknownField = validateProvenanceDocument({
        ...registeredDocument,
        appendix_c: { timestamp_basis: 'unverified' },
    });
    assert.equal(unknownField.valid, false);
    assert.ok(
        unknownField.errors.some((error: string) =>
            error.includes('unknown field'),
        ),
    );

    const audit = validateMixedExportAudit({
        profile: 'rds-repo-owned-v2',
        audit_id: 'audit-v2',
        export_id: 'export-v2',
        actor_id: 'user-42',
        confirmed_at: '2026-12-20T10:30:00+08:00',
        destination: 's3://exports/v2',
        total_episodes: 1,
        origin_counts: { real: 1, synthetic: 0, mixed: 0, unclassified: 0 },
        selection_digest: 'd'.repeat(64),
        origin_proportions: {
            real: 1,
            synthetic: 0,
            mixed: 0,
            unclassified: 0,
        },
    });
    assert.equal(audit.valid, true, audit.errors.join('; '));
});

test('unregistered v2 profiles fail closed with an explicit contract gap', async () => {
    const { validateProvenanceDocument, validateMixedExportAudit } =
        await validator;
    const schemaDeclared = validateProvenanceDocument({
        schema_version: '2.0',
        asset_type: 'dataset',
        asset_id: 'v2-ds',
        source: 'synthetic',
        generators: [{ name: 'g', version: '1', asset_refs: ['v2-ds'] }],
        signals: [],
    });
    assert.equal(schemaDeclared.valid, false);
    assert.ok(
        schemaDeclared.errors.some(
            (error: string) =>
                error.includes('v2 provenance profile is not registered') &&
                error.includes('rds-repo-owned-v2'),
        ),
        schemaDeclared.errors.join('; '),
    );

    const profileDeclared = validateProvenanceDocument({
        schema_version: '1.0',
        asset_type: 'dataset',
        asset_id: 'v2-profile-ds',
        source: 'real',
        signals: [],
        profile: 'v2-appendix-c',
    });
    assert.equal(profileDeclared.valid, false);
    assert.ok(
        profileDeclared.errors.some((error: string) =>
            error.includes('v2 provenance profile is not registered'),
        ),
    );

    const audit = validateMixedExportAudit({ profile: 'v2-appendix-c' });
    assert.equal(audit.valid, false);
    assert.ok(
        audit.errors.some((error: string) =>
            error.includes('v2 provenance profile is not registered'),
        ),
    );
});

test('validateRdsOriginDeclaration rejects malformed provenanceSha256', async () => {
    const { validateRdsOriginDeclaration } = await validator;
    const invalid = validateRdsOriginDeclaration({
        origin: 'real',
        provenanceSha256: 'not-a-sha256',
    });
    assert.equal(invalid.valid, false);
    assert.ok(
        invalid.errors.some((error: string) =>
            error.includes('provenanceSha256'),
        ),
    );

    const valid = validateRdsOriginDeclaration({
        origin: 'real',
        provenanceRef: 'provenance/ep-real-001.json',
        provenanceSha256: 'a'.repeat(64),
    });
    assert.equal(valid.valid, true, valid.errors.join('; '));
});
