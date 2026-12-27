import {
    CreateRdsCleaningResultDto,
    RdsCleaningResultDto,
    RdsCostEntryDto,
    SaveRdsResultsDto,
} from '@rslstudio/api-dto';
import {
    RdsCleaningResultEntity,
    RdsDatasetEntity,
} from '@rslstudio/backend-common';
import { plainToInstance } from 'class-transformer';
import { validate } from 'class-validator';
import 'reflect-metadata';
import { getMetadataArgsStorage } from 'typeorm';
import { AddCostAccountingFields1770000000002 } from '../../migration/migrations/1770000000002-add-cost-accounting-fields';
import { RdsService } from '../../src/endpoints/rds/rds.service';

const HASH = 'a'.repeat(64);
const NUMERIC_COST_FIELDS = [
    'episodeIndex',
    'imageCount',
    'durationSeconds',
    'inputTokens',
    'outputTokens',
    'inputPricePerMillion',
    'outputPricePerMillion',
    'cost',
] as const;

function costPayload(episodeIndex = 0, cost = 0.0021) {
    return {
        episodeIndex,
        score: 0.5,
        status: 'review',
        source: 'auto',
        origin: 'synthetic',
        provenanceRef: 'provenance/episode.json',
        provenanceSha256: HASH,
        fidelityValue: 0.92,
        fidelityStatus: 'recorded',
        fidelityReason: null,
        perAttributeScores: {},
        findings: [],
        reviewNote: 'note kept',
        reviewTrace: {
            verification: {
                action: 'verify',
                actor: { anonymous: true },
                at: '2026-01-02T03:04:05Z',
                effective_status: 'review',
            },
            approval: null,
            manual: null,
        },
        cost: {
            episodeIndex,
            imageCount: 4,
            durationSeconds: 2.5,
            inputTokens: 1000,
            outputTokens: 200,
            inputPricePerMillion: 1.5,
            outputPricePerMillion: 3,
            cost,
            costSource: 'measured',
        },
        scorerVersion: 'quality-rules-v2',
    };
}

function savePayload(cleaningResults: unknown[] = [costPayload()]) {
    return {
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
        cleaningResults,
        filterResults: [],
    } as unknown as SaveRdsResultsDto;
}

function datasetFixture(cleaningResults: RdsCleaningResultEntity[] = []) {
    return {
        uuid: 'ds-uuid',
        name: 'sample',
        path: '/tmp/sample',
        format: 'act_hdf5',
        version: '1.0',
        totalEpisodes: 1,
        totalFrames: 10,
        fps: 10,
        robotType: 'unknown',
        project: { uuid: 'project-uuid', rdsAuthorizationGrade: null },
        origin: 'real',
        provenanceRef: 'provenance/sample.json',
        provenanceSha256: HASH,
        videoKeys: null,
        features: null,
        episodes: [],
        filterResults: [],
        cleaningResults,
        createdAt: new Date('2026-01-01T00:00:00Z'),
        updatedAt: new Date('2026-01-01T00:00:00Z'),
    };
}

function createSaveHarness(
    initialCleaningResults: RdsCleaningResultEntity[] = [],
) {
    const savedCleaningResults = [...initialCleaningResults];
    const dataset = datasetFixture(savedCleaningResults);
    const manager = {
        findOneOrFail: jest.fn(async () => dataset),
        delete: jest.fn(async (entity: unknown) => {
            if (entity === RdsCleaningResultEntity) {
                savedCleaningResults.splice(0);
            }
        }),
        save: jest.fn(async (entity: unknown, value: any) => {
            if (entity === RdsCleaningResultEntity) {
                savedCleaningResults.splice(
                    0,
                    savedCleaningResults.length,
                    ...value,
                );
            }
            return value;
        }),
    };
    const transaction = jest.fn(
        async (callback: (manager: unknown) => unknown) => callback(manager),
    );
    const dataSource = { transaction };
    const service = new RdsService(
        {} as any,
        {} as any,
        {} as any,
        dataSource as any,
    );
    return { service, manager, transaction, dataset, savedCleaningResults };
}

describe('RDS cost accounting DTO and migration', () => {
    test('entity maps cost as nullable simple-json and totalCost as nullable float', () => {
        const columns = getMetadataArgsStorage().columns;
        const cost = columns.find(
            (item) =>
                item.target === RdsCleaningResultEntity &&
                item.propertyName === 'cost',
        );
        expect(cost?.options.type).toBe('simple-json');
        expect(cost?.options.nullable).toBe(true);
        const total = columns.find(
            (item) =>
                item.target === RdsDatasetEntity &&
                item.propertyName === 'totalCost',
        );
        expect(total?.options.nullable).toBe(true);
        expect(total?.options.type).toBe('float');
        for (const propertyName of [
            'origin',
            'provenanceRef',
            'provenanceSha256',
            'fidelityValue',
            'fidelityStatus',
            'fidelityReason',
        ]) {
            const column = columns.find(
                (item) =>
                    item.target === RdsCleaningResultEntity &&
                    item.propertyName === propertyName,
            );
            expect(column?.options.nullable).toBe(true);
        }
        const lookupIndex = getMetadataArgsStorage().indices.find(
            (item) =>
                item.target === RdsCleaningResultEntity &&
                item.name === 'IDX_rds_cleaning_result_origin_fidelityStatus',
        );
        expect(lookupIndex?.columns).toEqual(['origin', 'fidelityStatus']);
    });

    test('migration up/down only add and drop cost columns idempotently', async () => {
        const queries: string[] = [];
        const runner = {
            query: jest.fn(async (sql: string) => {
                queries.push(sql);
            }),
        } as any;
        const migration = new AddCostAccountingFields1770000000002();
        await migration.up(runner);
        await migration.down(runner);
        expect(queries).toEqual([
            'ALTER TABLE "rds_cleaning_result" ADD COLUMN IF NOT EXISTS "cost" json',
            'ALTER TABLE "rds_dataset" ADD COLUMN IF NOT EXISTS "totalCost" double precision',
            'ALTER TABLE "rds_dataset" DROP COLUMN IF EXISTS "totalCost"',
            'ALTER TABLE "rds_cleaning_result" DROP COLUMN IF EXISTS "cost"',
        ]);
    });

    test('validates full, partial and null cost payloads', async () => {
        const full = plainToInstance(CreateRdsCleaningResultDto, costPayload());
        expect(
            await validate(full, {
                whitelist: true,
                forbidNonWhitelisted: true,
            }),
        ).toEqual([]);

        const partial = plainToInstance(CreateRdsCleaningResultDto, {
            ...costPayload(),
            cost: { episodeIndex: 0, costSource: 'estimated' },
        });
        expect(
            await validate(partial, {
                whitelist: true,
                forbidNonWhitelisted: true,
            }),
        ).toEqual([]);

        const legacy = plainToInstance(CreateRdsCleaningResultDto, {
            ...costPayload(),
            cost: null,
        });
        expect(
            await validate(legacy, {
                whitelist: true,
                forbidNonWhitelisted: true,
            }),
        ).toEqual([]);
    });

    test('accepts zero-valued cost fields', async () => {
        const entry = plainToInstance(RdsCostEntryDto, {
            episodeIndex: 0,
            imageCount: 0,
            durationSeconds: 0,
            inputTokens: 0,
            outputTokens: 0,
            inputPricePerMillion: 0,
            outputPricePerMillion: 0,
            cost: 0,
        });
        expect(await validate(entry)).toEqual([]);
    });

    test.each(NUMERIC_COST_FIELDS)('rejects negative %s', async (field) => {
        const entry = plainToInstance(RdsCostEntryDto, {
            episodeIndex: 0,
            [field]: -1,
        });
        expect(await validate(entry)).not.toEqual([]);
    });

    test.each([Number.NaN, Number.POSITIVE_INFINITY, Number.NEGATIVE_INFINITY])(
        'rejects non-finite numeric value %s',
        async (value) => {
            for (const field of NUMERIC_COST_FIELDS) {
                const entry = plainToInstance(RdsCostEntryDto, {
                    episodeIndex: 0,
                    [field]: value,
                });
                expect(await validate(entry)).not.toEqual([]);
            }
        },
    );

    test('rejects invalid cost source and unknown nested keys', async () => {
        const invalid = plainToInstance(CreateRdsCleaningResultDto, {
            ...costPayload(),
            cost: { episodeIndex: 0, costSource: 'guessed', surprise: true },
        });
        const errors = await validate(invalid, {
            whitelist: true,
            forbidNonWhitelisted: true,
        });
        expect(errors.length).toBeGreaterThan(0);
    });

    test('rejects a cost episodeIndex that differs from the cleaning result', async () => {
        const { service, transaction } = createSaveHarness();
        const mismatched = {
            ...costPayload(0),
            cost: { ...costPayload(0).cost, episodeIndex: 1 },
        };

        await expect(
            service.saveResults('ds-uuid', savePayload([mismatched])),
        ).rejects.toThrow(
            'cleaningResults[0].cost.episodeIndex must match cleaningResults[0].episodeIndex',
        );
        expect(transaction).not.toHaveBeenCalled();
    });

    test('saveResults persists cost and reviewTrace together without touching reviewNote', async () => {
        const { service, savedCleaningResults } = createSaveHarness();
        const savedDto = await service.saveResults('ds-uuid', savePayload());

        expect(savedDto.cleaningResults?.[0]?.reviewNote).toBe('note kept');
        expect(savedDto.cleaningResults?.[0]?.origin).toBe('synthetic');
        expect(savedDto.cleaningResults?.[0]?.provenanceRef).toBe(
            'provenance/episode.json',
        );
        expect(savedDto.cleaningResults?.[0]?.provenanceSha256).toBe(HASH);
        expect(savedDto.cleaningResults?.[0]?.fidelityValue).toBe(0.92);
        expect(savedDto.cleaningResults?.[0]?.fidelityStatus).toBe('recorded');
        expect(savedDto.cleaningResults?.[0]?.cost?.costSource).toBe(
            'measured',
        );
        expect(
            savedDto.cleaningResults?.[0]?.reviewTrace?.verification
                ?.effective_status,
        ).toBe('review');
        expect(savedDto.totalCost).toBeCloseTo(0.0021);
        expect(savedCleaningResults[0]?.cost).toEqual(costPayload().cost);
        expect(savedCleaningResults[0]?.reviewTrace).toEqual(
            costPayload().reviewTrace,
        );
        expect(savedCleaningResults[0]?.origin).toBe('synthetic');
        expect(savedCleaningResults[0]?.provenanceRef).toBe(
            'provenance/episode.json',
        );
        expect(savedCleaningResults[0]?.fidelityStatus).toBe('recorded');
    });

    test('empty cleaningResults replace old rows and reset totalCost to zero', async () => {
        const oldResult = Object.assign(new RdsCleaningResultEntity(), {
            episodeIndex: 0,
            cost: { cost: 5 },
        });
        const { service, manager, savedCleaningResults } = createSaveHarness([
            oldResult,
        ]);

        const savedDto = await service.saveResults('ds-uuid', savePayload([]));

        expect(manager.delete).toHaveBeenCalledWith(RdsCleaningResultEntity, {
            dataset: { uuid: 'ds-uuid' },
        });
        expect(savedCleaningResults).toEqual([]);
        expect(savedDto.cleaningResults).toEqual([]);
        expect(savedDto.totalCost).toBe(0);
    });

    test('totalCost rounds the persisted sum to eight decimals like Python', async () => {
        const { service } = createSaveHarness();
        const results = [
            costPayload(0, 0.1),
            costPayload(1, 0.2),
            costPayload(2, 0.000_000_004),
        ];

        const savedDto = await service.saveResults(
            'ds-uuid',
            savePayload(results),
        );

        expect(savedDto.totalCost).toBe(0.3);
    });

    test('legacy dataset rows expose totalCost as null in detail and summary reads', async () => {
        const legacyDataset = datasetFixture();
        const detailService = new RdsService(
            { findOne: jest.fn(async () => legacyDataset) } as any,
            {} as any,
            {
                findOneOrFail: jest.fn(async () => ({ rdsAuthorizationGrade: null })),
            } as any,
            {} as any,
        );
        expect(
            (await detailService.getDataset('ds-uuid')).totalCost,
        ).toBeNull();

        const listService = new RdsService(
            { find: jest.fn(async () => [legacyDataset]) } as any,
            {} as any,
            {
                findOneOrFail: jest.fn(async () => ({ uuid: 'project-uuid' })),
            } as any,
            {} as any,
        );
        const summaries =
            await listService.getDatasetsByProject('project-uuid');
        expect(summaries[0]?.totalCost).toBeNull();
    });

    test('legacy row without cost reads as null', async () => {
        const legacyResult = {
            uuid: '22222222-2222-4222-8222-222222222222',
            episodeIndex: 0,
            score: 0.5,
            status: 'review',
            source: 'auto',
            reviewNote: 'legacy',
            cost: null,
            scorerVersion: 'v1',
        };
        const service = new RdsService(
            {
                findOne: jest.fn(async () =>
                    datasetFixture([legacyResult as RdsCleaningResultEntity]),
                ),
            } as any,
            {} as any,
            {
                findOneOrFail: jest.fn(async () => ({ rdsAuthorizationGrade: null })),
            } as any,
            {} as any,
        );
        const summary = await service.getCleaningSummary('ds-legacy');
        expect(summary.results?.[0]?.origin).toBe('unclassified');
        expect(summary.results?.[0]?.fidelityStatus).toBe('unrecorded');
        const row = plainToInstance(RdsCleaningResultDto, summary.results?.[0]);
        expect(await validate(row)).toEqual([]);
        expect(row.cost ?? null).toBeNull();
        const entry = plainToInstance(RdsCostEntryDto, { episodeIndex: 0 });
        expect(await validate(entry)).toEqual([]);
    });
});
