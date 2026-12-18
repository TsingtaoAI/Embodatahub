/**
 * Cross-service contract check for FieldDictionary v1 fixtures.
 *
 * The expected outcomes in the shared manifest are produced by the Python
 * fixture validator, so asserting the TypeScript validator against the same
 * manifest verifies that both sides agree. Run locally with:
 *   node --experimental-strip-types --test backend/tests/field-dictionary/validate-fixtures.ts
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
    validateFieldDictionary(raw: unknown): ValidationResult;
}

// An explicit .ts specifier is required by Node type stripping; keeping it in
// a variable avoids a build-time TS extension error while CI type-checks.
const VALIDATOR_PATH =
    '../../../packages/api-dto/src/field-dictionary/validate-field-dictionary.ts';
const validator = import(VALIDATOR_PATH) as Promise<ValidatorModule>;

const FIXTURES_DIR = path.resolve(
    process.cwd(),
    process.env.FIELD_DICTIONARY_FIXTURES_DIR ??
        'contracts/field-dictionary/v1/fixtures',
);
const manifest = JSON.parse(
    fs.readFileSync(path.join(FIXTURES_DIR, 'manifest.json'), 'utf8'),
) as { fixtures: Record<string, ManifestEntry> };

function loadFixture(name: string): unknown {
    return JSON.parse(fs.readFileSync(path.join(FIXTURES_DIR, name), 'utf8'));
}

test('TypeScript agrees with the shared manifest on every field dictionary fixture', async () => {
    const { validateFieldDictionary } = await validator;
    const names = Object.keys(manifest.fixtures);
    assert.ok(names.length > 0, 'manifest has no field dictionary fixtures');
    for (const name of names) {
        const entry = manifest.fixtures[name];
        assert.equal(
            entry.schema,
            'field-dictionary.schema.json',
            `${name}: unexpected schema ${entry.schema}`,
        );
        const result = validateFieldDictionary(loadFixture(name));
        assert.equal(
            result.valid ? 'accept' : 'reject',
            entry.expected,
            `${name}: expected ${entry.expected}, got ${result.valid ? 'accept' : 'reject'} (${result.errors.join('; ')})`,
        );
    }
});

test('complete declaration fixture validates and preserves action-target semantics', async () => {
    const { validateFieldDictionary } = await validator;
    const document = loadFixture('field_dictionary_valid_complete.json') as {
        fields: { path: string; action_target: boolean }[];
    };
    const result = validateFieldDictionary(document);
    assert.equal(result.valid, true, result.errors.join('; '));
    assert.deepEqual(result.errors, []);
    assert.equal(document.fields[0].action_target, false);
    assert.equal(document.fields[1].action_target, true);
});

test('incomplete declarations report the missing properties', async () => {
    const { validateFieldDictionary } = await validator;
    for (const [fixture, property] of [
        ['field_dictionary_invalid_missing_unit.json', 'unit'],
        ['field_dictionary_invalid_missing_axis.json', 'axis'],
        [
            'field_dictionary_invalid_missing_sampling_rate.json',
            'sampling_rate_hz',
        ],
    ] as [string, string][]) {
        const result = validateFieldDictionary(loadFixture(fixture));
        assert.equal(result.valid, false, `${fixture} should be rejected`);
        assert.ok(
            result.errors.some((error) => error.includes(property)),
            `${fixture}: expected an error mentioning ${property}`,
        );
    }
});

test('conflicting declarations report the path and conflicting fields', async () => {
    const { validateFieldDictionary } = await validator;
    const conflictCases: [string, string[]][] = [
        [
            'field_dictionary_invalid_conflicting_unit.json',
            ['observation.state', 'unit'],
        ],
        [
            'field_dictionary_invalid_conflicting_axis.json',
            ['observation.state', 'axis'],
        ],
    ];
    for (const [fixture, fragments] of conflictCases) {
        const result = validateFieldDictionary(loadFixture(fixture));
        assert.equal(result.valid, false, `${fixture} should be rejected`);
        for (const fragment of fragments) {
            assert.ok(
                result.errors.some((error) => error.includes(fragment)),
                `${fixture}: expected an error mentioning ${fragment}`,
            );
        }
    }
});
