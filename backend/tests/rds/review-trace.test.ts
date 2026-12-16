import 'reflect-metadata';
import { plainToInstance } from 'class-transformer';
import { validate } from 'class-validator';
import { getMetadataArgsStorage } from 'typeorm';
import {
    CreateRdsCleaningResultDto,
    RdsCleaningResultDto,
    RdsReviewTraceDto,
    SaveRdsResultsDto,
} from '@rslstudio/api-dto';
import { RdsCleaningResultEntity } from '@rslstudio/backend-common';
import { RdsService } from '../../src/endpoints/rds/rds.service';
import { AddReviewTraceToRdsCleaningResult1770000000001 } from '../../migration/migrations/1770000000001-add-review-trace-to-rds-cleaning-result';

const HASH = 'a'.repeat(64);

function fullTrace(): RdsReviewTraceDto {
    return plainToInstance(RdsReviewTraceDto, {
        verification: {
            action: 'verify',
            actor: {
                uuid: 'u-1',
                name: 'Reviewer',
                email: 'reviewer@example.com',
                role: 'USER',
                anonymous: false,
            },
            at: '2026-01-02T03:04:05Z',
            note: 'checked',
            basis_event_ids: ['evt-1'],
            basis_events: [
                {
                    event_id: 'evt-1',
                    code: 'state_action_alignment',
                    severity: 'warn',
                    summary: 'drift',
                    start_seconds: 1,
                    end_seconds: 2,
                    producer: {
                        source: 'audit_event',
                        kind: 'vlm',
                        name: 'vlm-checker',
                        version: '2.0',
                        model_name: 'gpt-4o-mini',
                        model_version: '2026-01',
                        prompt_version: 'prompt-v3',
                    },
                },
            ],
            producer_snapshots: [
                {
                    source: 'audit_event',
                    kind: 'vlm',
                    name: 'vlm-checker',
                    version: '2.0',
                    model_name: 'gpt-4o-mini',
                    model_version: '2026-01',
                    prompt_version: 'prompt-v3',
                },
                {
                    source: 'label_timeline',
                    kind: 'model',
                    name: 'timeline-vlm',
                    version: 'tl-v1',
                    model_name: null,
                    model_version: null,
                    prompt_version: null,
                },
            ],
            vlm_snapshot: {
                provider: 'OpenAI',
                model: 'gpt-4o-mini',
                model_version: '2026-01',
                prompt_version: `sha256:${HASH}`,
            },
            effective_status: 'review',
            gate_denial_reasons: ['passed gate denied: origin=real'],
        },
        approval: null,
        manual: null,
    });
}

function cleaningResultPayload() {
    return {
        episodeIndex: 0,
        score: 0.5,
        status: 'review',
        source: 'manual',
        perAttributeScores: {},
        findings: [],
        reviewNote: 'kept note',
        reviewTrace: fullTrace(),
        scorerVersion: 'quality-rules-v2',
    };
}

describe('RDS review trace DTO and migration', () => {
    test('entity maps reviewTrace as nullable simple-json', () => {
        const column = getMetadataArgsStorage().columns.find(
            (item) =>
                item.target === RdsCleaningResultEntity &&
                item.propertyName === 'reviewTrace',
        );
        expect(column?.options.type).toBe('simple-json');
        expect(column?.options.nullable).toBe(true);
    });

    test('migration up/down only add and drop reviewTrace', async () => {
        const queries: string[] = [];
        const runner = {
            query: jest.fn(async (sql: string) => {
                queries.push(sql);
            }),
        } as any;
        const migration = new AddReviewTraceToRdsCleaningResult1770000000001();
        await migration.up(runner);
        await migration.down(runner);
        expect(queries).toEqual([
            'ALTER TABLE "rds_cleaning_result" ADD "reviewTrace" json',
            'ALTER TABLE "rds_cleaning_result" DROP COLUMN "reviewTrace"',
        ]);
    });

    test('validates full, partial and null trace payloads', async () => {
        const full = plainToInstance(
            CreateRdsCleaningResultDto,
            cleaningResultPayload(),
        );
        expect(await validate(full, { whitelist: true, forbidNonWhitelisted: true })).toEqual([]);

        const partial = plainToInstance(CreateRdsCleaningResultDto, {
            ...cleaningResultPayload(),
            reviewTrace: {
                manual: {
                    action: 'approve',
                    actor: { anonymous: true },
                    at: '2026-01-01T00:00:00Z',
                    note: 'legacy note',
                },
            },
        });
        expect(await validate(partial, { whitelist: true, forbidNonWhitelisted: true })).toEqual([]);

        const legacy = plainToInstance(CreateRdsCleaningResultDto, {
            ...cleaningResultPayload(),
            reviewTrace: null,
        });
        expect(await validate(legacy, { whitelist: true, forbidNonWhitelisted: true })).toEqual([]);
    });

    test('rejects invalid trace fields and unknown nested keys', async () => {
        const invalid = plainToInstance(CreateRdsCleaningResultDto, {
            ...cleaningResultPayload(),
            reviewTrace: {
                verification: {
                    action: 'publish',
                    actor: { anonymous: false },
                    at: '2026-01-01T00:00:00Z',
                    effective_status: 'real',
                    extra: true,
                },
            },
        });
        const errors = await validate(invalid, {
            whitelist: true,
            forbidNonWhitelisted: true,
        });
        expect(errors.length).toBeGreaterThan(0);
    });

    test('saveResults persists and reads reviewTrace without touching reviewNote', async () => {
        const savedCleaningResults: RdsCleaningResultEntity[] = [];
        const dataset: any = {
            uuid: 'ds-uuid',
            name: 'sample',
            path: '/tmp/sample',
            format: 'act_hdf5',
            version: '1.0',
            totalEpisodes: 1,
            totalFrames: 10,
            fps: 10,
            robotType: 'unknown',
            origin: 'real',
            provenanceRef: 'provenance/sample.json',
            provenanceSha256: HASH,
            videoKeys: null,
            features: null,
            episodes: [],
            filterResults: [],
            cleaningResults: savedCleaningResults,
            createdAt: new Date('2026-01-01T00:00:00Z'),
            updatedAt: new Date('2026-01-01T00:00:00Z'),
        };
        const manager = {
            findOneOrFail: jest.fn(async () => ({
                ...dataset,
                cleaningResults: savedCleaningResults,
            })),
            delete: jest.fn(async () => undefined),
            save: jest.fn(async (entity: unknown, value: any) => {
                if (entity === RdsCleaningResultEntity) {
                    savedCleaningResults.splice(0, savedCleaningResults.length, ...value);
                }
                return value;
            }),
        };
        const dataSource = {
            transaction: jest.fn(async (callback: (m: any) => unknown) => callback(manager)),
        };
        const service = new RdsService({} as any, {} as any, {} as any, dataSource as any);
        const payload = {
            dataset: {
                name: 'sample',
                path: '/tmp/sample',
                format: 'act_hdf5',
                version: '1.0',
                totalEpisodes: 1,
                totalFrames: 10,
                fps: 10,
                robotType: 'unknown',
                origin: 'real',
                provenanceRef: 'provenance/sample.json',
                provenanceSha256: HASH,
                projectUuid: '11111111-1111-4111-8111-111111111111',
            },
            episodes: [
                {
                    episodeIndex: 0,
                    durationSeconds: 1,
                    length: 10,
                    tasks: [],
                    dataFile: 'episode_0.parquet',
                    origin: 'real',
                    provenanceRef: 'provenance/sample.json',
                    provenanceSha256: HASH,
                },
            ],
            cleaningResults: [cleaningResultPayload()],
            filterResults: [],
        } as unknown as SaveRdsResultsDto;

        const savedDto = await service.saveResults('ds-uuid', payload);
        expect(savedDto.cleaningResults?.[0]?.reviewNote).toBe('kept note');
        expect(savedDto.cleaningResults?.[0]?.reviewTrace?.verification?.basis_event_ids).toEqual([
            'evt-1',
        ]);
        expect(savedCleaningResults[0]?.reviewTrace?.verification?.effective_status).toBe('review');

        const datasetRepository = {
            findOneOrFail: jest.fn(async () => ({
                ...dataset,
                cleaningResults: savedCleaningResults,
            })),
        };
        const readService = new RdsService(
            datasetRepository as any,
            {} as any,
            {} as any,
            {} as any,
        );
        const summary = await readService.getCleaningSummary('ds-uuid');
        expect(summary.results?.[0]?.reviewNote).toBe('kept note');
        expect(summary.results?.[0]?.reviewTrace).toEqual(savedDto.cleaningResults?.[0]?.reviewTrace);
    });

    test('legacy row without reviewTrace reads as null', async () => {
        const dataset = {
            uuid: 'ds-legacy',
            cleaningResults: [
                {
                    uuid: '22222222-2222-4222-8222-222222222222',
                    episodeIndex: 0,
                    score: 0.5,
                    status: 'review',
                    source: 'auto',
                    perAttributeScores: {},
                    findings: [],
                    reviewNote: 'legacy',
                    reviewTrace: null,
                    scorerVersion: 'v1',
                },
            ],
        };
        const repository = { findOneOrFail: jest.fn(async () => dataset) };
        const service = new RdsService(repository as any, {} as any, {} as any, {} as any);
        const summary = await service.getCleaningSummary('ds-legacy');
        expect(summary.results?.[0]?.reviewTrace ?? null).toBeNull();
        expect(summary.results?.[0]?.reviewNote).toBe('legacy');
        const readDto = plainToInstance(RdsCleaningResultDto, {
            ...summary.results?.[0],
            reviewTrace: null,
        });
        expect(await validate(readDto)).toEqual([]);
    });
});
