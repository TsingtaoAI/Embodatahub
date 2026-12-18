/**
 * Cross-service contract check for LabelTimeline v1 fixtures.
 *
 * Run with:
 *   node --experimental-strip-types --test backend/tests/label-timeline/validate-fixtures.ts
 */
import * as assert from 'node:assert/strict';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { test } from 'node:test';

interface ManifestEntry {
    schema: string;
    expected: 'accept' | 'reject';
    file?: string;
    fixture_id?: string;
    known_event_ids?: string[];
    available_artifacts?: string[];
    frame_count?: number;
}

interface NamedManifestEntry extends ManifestEntry {
    name: string;
}

interface DenseFieldRead {
    status: 'not_recorded' | 'recorded';
    items: Record<string, unknown>[];
}

interface ValidatorModule {
    validateLabelTimeline(
        raw: unknown,
        context?: {
            knownEventIds?: string[];
            availableArtifacts?: string[];
            frameCount?: number;
        },
    ): { valid: boolean; errors: string[] };
    readDenseLabelTimelineFields(raw: unknown): {
        object_states: DenseFieldRead;
        target_frames: DenseFieldRead;
        multimodal_evidence: DenseFieldRead;
    };
}

const VALIDATOR_PATH =
    '../../../packages/api-dto/src/label-timeline/validate-label-timeline.ts';
const validator = import(VALIDATOR_PATH) as Promise<ValidatorModule>;

const FIXTURES_DIR = path.resolve(
    process.cwd(),
    process.env.LABEL_TIMELINE_FIXTURES_DIR ??
        'contracts/label-timeline/v1/fixtures',
);
const manifest = JSON.parse(
    fs.readFileSync(path.join(FIXTURES_DIR, 'manifest.json'), 'utf8'),
) as { fixtures: Record<string, ManifestEntry> | ManifestEntry[] };
const entries: NamedManifestEntry[] = Array.isArray(manifest.fixtures)
    ? manifest.fixtures.map((entry) => ({
          ...entry,
          name: entry.file ?? entry.fixture_id ?? '',
      }))
    : Object.entries(manifest.fixtures).map(([name, entry]) => ({
          ...entry,
          name,
      }));

function loadFixture(name: string): unknown {
    return JSON.parse(fs.readFileSync(path.join(FIXTURES_DIR, name), 'utf8'));
}

function contextFor(entry: ManifestEntry) {
    return {
        knownEventIds: entry.known_event_ids,
        availableArtifacts: entry.available_artifacts,
        frameCount: entry.frame_count,
    };
}

test('TypeScript agrees with the shared manifest on every LabelTimeline fixture', async () => {
    const { validateLabelTimeline } = await validator;
    assert.ok(entries.length > 0, 'manifest has no LabelTimeline fixtures');
    for (const entry of entries) {
        assert.ok(entry.name, 'manifest has a fixture without a file name');
        assert.equal(
            entry.schema,
            'label-timeline.schema.json',
            `${entry.name}: unexpected schema ${entry.schema}`,
        );
        const result = validateLabelTimeline(
            loadFixture(entry.name),
            contextFor(entry),
        );
        const actual = result.valid ? 'accept' : 'reject';
        assert.equal(
            actual,
            entry.expected,
            `${entry.name}: expected ${entry.expected}, got ${actual} (${result.errors.join('; ')})`,
        );
    }
});

test('legacy v1 fixtures read dense fields as not_recorded', async () => {
    const { readDenseLabelTimelineFields } = await validator;
    const legacy = readDenseLabelTimelineFields(
        loadFixture('timeline_valid_full.json'),
    );
    for (const field of [
        'object_states',
        'target_frames',
        'multimodal_evidence',
    ] as const) {
        assert.deepEqual(legacy[field], { status: 'not_recorded', items: [] });
    }
    const dense = readDenseLabelTimelineFields({
        object_states: [
            {
                object_id: 'cup-1',
                category: 'grasp_target',
                transitions: [],
            },
        ],
    });
    assert.equal(dense.object_states.status, 'recorded');
    assert.ok(dense.object_states.items.length > 0);
    assert.deepEqual(dense.target_frames, {
        status: 'not_recorded',
        items: [],
    });
    assert.deepEqual(dense.multimodal_evidence, {
        status: 'not_recorded',
        items: [],
    });
});

test('cross-field rejections are enforced without external lookups', async () => {
    const { validateLabelTimeline } = await validator;
    const entriesByName = new Map(entries.map((entry) => [entry.name, entry]));
    const crossFieldNames = [
        'timeline_invalid_inverted_stage.json',
        'timeline_invalid_overlapping_stages.json',
        'timeline_invalid_recovery_bounds.json',
        'timeline_invalid_execution_score.json',
        'timeline_invalid_placeholder_semantics.json',
        'legacy_invalid_missing_fields.json',
    ].filter((name) => entriesByName.has(name));
    assert.ok(
        crossFieldNames.length > 0,
        'manifest has no cross-field rejections',
    );
    for (const name of crossFieldNames) {
        const entry = entriesByName.get(name);
        if (!entry) {
            continue;
        }
        const result = validateLabelTimeline(
            loadFixture(name),
            contextFor(entry),
        );
        assert.equal(
            result.valid,
            false,
            `${name} should be rejected by cross-field rules`,
        );
    }
});
