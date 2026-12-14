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
const VALIDATOR_PATH = '../../../packages/api-dto/src/provenance/validate-provenance.ts';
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
    const { validateProvenanceDocument, validateMixedExportAudit } = await validator;
    const names = relevantFixtureNames('asset-provenance.schema.json').concat(
        relevantFixtureNames('mixed-export-audit.schema.json'),
    );
    assert.ok(names.length > 0);
    for (const name of names) {
        const raw = loadFixture(name);
        const validation = manifest.fixtures[name].schema === 'asset-provenance.schema.json'
            ? validateProvenanceDocument(raw)
            : validateMixedExportAudit(raw);
        assert.equal(
            validation.valid ? 'accept' : 'reject',
            manifest.fixtures[name].expected,
            `${name} disagrees with the shared manifest`,
        );
    }
});

test('validateRdsOriginDeclaration accepts new-write origins', async () => {
    const { validateRdsOriginDeclaration } = await validator;
    for (const origin of ['real', 'synthetic', 'mixed']) {
        const validation = validateRdsOriginDeclaration({ origin });
        assert.equal(validation.valid, true, `${origin}: ${validation.errors.join('; ')}`);
    }
});

test('validateRdsOriginDeclaration rejects unclassified on new writes', async () => {
    const { validateRdsOriginDeclaration } = await validator;
    const validation = validateRdsOriginDeclaration({ origin: 'unclassified' });
    assert.equal(validation.valid, false);
    assert.ok(validation.errors.some((error: string) => error.indexOf('origin') !== -1));
});

test('validateRdsOriginDeclaration rejects malformed provenanceSha256', async () => {
    const { validateRdsOriginDeclaration } = await validator;
    const invalid = validateRdsOriginDeclaration({
        origin: 'real',
        provenanceSha256: 'not-a-sha256',
    });
    assert.equal(invalid.valid, false);
    assert.ok(
        invalid.errors.some((error: string) => error.indexOf('provenanceSha256') !== -1),
    );

    const valid = validateRdsOriginDeclaration({
        origin: 'real',
        provenanceRef: 'provenance/ep-real-001.json',
        provenanceSha256: 'a'.repeat(64),
    });
    assert.equal(valid.valid, true, valid.errors.join('; '));
});
