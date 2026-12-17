import 'reflect-metadata';
import { plainToInstance } from 'class-transformer';
import { validate } from 'class-validator';
import { getMetadataArgsStorage } from 'typeorm';
import { BadRequestException } from '@nestjs/common';
import {
    CreateRdsDatasetDto,
    SaveRdsResultsDto,
} from '@rslstudio/api-dto';
import { RdsDatasetEntity } from '@rslstudio/backend-common';
import { RdsService } from '../../src/endpoints/rds/rds.service';
import { AddRdsDatasetMetadataFields1770000000003 } from '../../migration/migrations/1770000000003-add-rds-dataset-metadata-fields';

const HASH = 'a'.repeat(64);

function datasetPayload(overrides: Record<string, unknown> = {}) {
    return {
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
        ...overrides,
    };
}

function datasetRow(overrides: Record<string, unknown> = {}) {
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
        origin: 'real',
        provenanceRef: 'provenance/sample.json',
        provenanceSha256: HASH,
        scene: 'kitchen',
        taskVersion: 'task-v1',
        generatorVersion: 'generator-1.2.3',
        videoKeys: null,
        features: null,
        totalCost: null,
        episodes: [{ tasks: ['open drawer'] }],
        cleaningResults: [],
        filterResults: [],
        createdAt: new Date('2026-01-01T00:00:00Z'),
        updatedAt: new Date('2026-01-01T00:00:00Z'),
        ...overrides,
    };
}

function savePayload(dataset: Record<string, unknown> = {}) {
    return {
        dataset: datasetPayload(dataset),
        episodes: [],
        cleaningResults: [],
        filterResults: [],
    } as unknown as SaveRdsResultsDto;
}

describe('RDS dataset metadata fields and filtering', () => {
    test('entity exposes nullable scene, taskVersion and generatorVersion columns', () => {
        const columns = getMetadataArgsStorage().columns;
        for (const propertyName of ['scene', 'taskVersion', 'generatorVersion']) {
            const column = columns.find(
                (item) =>
                    item.target === RdsDatasetEntity && item.propertyName === propertyName,
            );
            expect(column?.options.nullable).toBe(true);
            expect(column?.options.type).toBe('character varying');
        }
    });

    test('migration up/down adds and drops metadata columns idempotently', async () => {
        const queries: string[] = [];
        const runner = {
            query: jest.fn(async (sql: string) => {
                queries.push(sql);
            }),
        } as any;
        const migration = new AddRdsDatasetMetadataFields1770000000003();
        await migration.up(runner);
        await migration.down(runner);
        expect(queries).toEqual([
            'ALTER TABLE "rds_dataset" ADD COLUMN IF NOT EXISTS "scene" character varying',
            'ALTER TABLE "rds_dataset" ADD COLUMN IF NOT EXISTS "taskVersion" character varying',
            'ALTER TABLE "rds_dataset" ADD COLUMN IF NOT EXISTS "generatorVersion" character varying',
            'ALTER TABLE "rds_dataset" DROP COLUMN IF EXISTS "generatorVersion"',
            'ALTER TABLE "rds_dataset" DROP COLUMN IF EXISTS "taskVersion"',
            'ALTER TABLE "rds_dataset" DROP COLUMN IF EXISTS "scene"',
        ]);
    });

    test('validates optional metadata strings on dataset DTOs', async () => {
        const full = plainToInstance(
            CreateRdsDatasetDto,
            datasetPayload({
                scene: 'kitchen',
                taskVersion: 'task-v1',
                generatorVersion: 'generator-1.2.3',
            }),
        );
        expect(await validate(full, { whitelist: true, forbidNonWhitelisted: true })).toEqual([]);

        const legacy = plainToInstance(CreateRdsDatasetDto, datasetPayload());
        expect(await validate(legacy, { whitelist: true, forbidNonWhitelisted: true })).toEqual(
            [],
        );

        const invalid = plainToInstance(
            CreateRdsDatasetDto,
            datasetPayload({ scene: 123 }),
        );
        expect(await validate(invalid)).not.toEqual([]);
    });

    test('createDataset persists metadata and exposes source alias on reads', async () => {
        const datasetRepository = {
            create: jest.fn((value: Record<string, unknown>) => ({
                ...value,
                uuid: 'ds-uuid',
                createdAt: new Date('2026-01-01T00:00:00Z'),
                updatedAt: new Date('2026-01-01T00:00:00Z'),
            })),
            save: jest.fn(async (entity: unknown) => entity),
        };
        const projectRepository = {
            findOneOrFail: jest.fn(async () => ({ uuid: 'project-uuid' })),
        };
        const service = new RdsService(
            datasetRepository as any,
            {} as any,
            projectRepository as any,
            {} as any,
        );

        const dto = await service.createDataset(
            datasetPayload({
                scene: '  kitchen  ',
                taskVersion: ' task-v1 ',
                generatorVersion: ' generator-1.2.3 ',
            }) as CreateRdsDatasetDto,
        );

        expect(datasetRepository.create).toHaveBeenCalledWith(
            expect.objectContaining({
                origin: 'real',
                scene: 'kitchen',
                taskVersion: 'task-v1',
                generatorVersion: 'generator-1.2.3',
            }),
        );
        expect(dto.origin).toBe('real');
        expect(dto.source).toBe('real');
        expect(dto.scene).toBe('kitchen');
        expect(dto.taskVersion).toBe('task-v1');
        expect(dto.generatorVersion).toBe('generator-1.2.3');
    });

    test('createDataset normalizes blank metadata to null', async () => {
        const datasetRepository = {
            create: jest.fn((value: Record<string, unknown>) => ({
                ...value,
                uuid: 'ds-uuid',
                createdAt: new Date('2026-01-01T00:00:00Z'),
                updatedAt: new Date('2026-01-01T00:00:00Z'),
            })),
            save: jest.fn(async (entity: unknown) => entity),
        };
        const projectRepository = {
            findOneOrFail: jest.fn(async () => ({ uuid: 'project-uuid' })),
        };
        const service = new RdsService(
            datasetRepository as any,
            {} as any,
            projectRepository as any,
            {} as any,
        );

        const dto = await service.createDataset(
            datasetPayload({ scene: '   ', taskVersion: '', generatorVersion: null }) as CreateRdsDatasetDto,
        );

        expect(dto.scene).toBeNull();
        expect(dto.taskVersion).toBeNull();
        expect(dto.generatorVersion).toBeNull();
    });

    test('saveResults updates metadata only when supplied and preserves omitted values', async () => {
        const dataset = datasetRow({
            scene: 'existing-scene',
            taskVersion: 'existing-task',
            generatorVersion: 'existing-generator',
        });
        const manager = {
            findOneOrFail: jest.fn(async () => dataset),
            delete: jest.fn(async () => undefined),
            save: jest.fn(async (_entity: unknown, value: unknown) => value),
        };
        const dataSource = {
            transaction: jest.fn(async (callback: (manager: unknown) => unknown) =>
                callback(manager),
            ),
        };
        const service = new RdsService({} as any, {} as any, {} as any, dataSource as any);

        const updated = await service.saveResults(
            'ds-uuid',
            savePayload({
                scene: 'new-scene',
                taskVersion: 'task-v2',
                generatorVersion: 'generator-2.0.0',
            }),
        );
        expect(updated.scene).toBe('new-scene');
        expect(updated.taskVersion).toBe('task-v2');
        expect(updated.generatorVersion).toBe('generator-2.0.0');

        const preserved = await service.saveResults('ds-uuid', savePayload());
        expect(preserved.scene).toBe('new-scene');
        expect(preserved.taskVersion).toBe('task-v2');
        expect(preserved.generatorVersion).toBe('generator-2.0.0');

        const cleared = await service.saveResults(
            'ds-uuid',
            savePayload({ scene: null }),
        );
        expect(cleared.scene).toBeNull();
        expect(cleared.taskVersion).toBe('task-v2');
    });

    test('getDatasetsByProject filters by source, scene and task', async () => {
        const rows = [
            datasetRow({
                uuid: 'ds-real',
                origin: 'real',
                scene: 'Kitchen',
                episodes: [{ tasks: ['Open drawer'] }],
            }),
            datasetRow({
                uuid: 'ds-synthetic',
                origin: 'synthetic',
                scene: 'office',
                episodes: [{ tasks: ['Pick cube'] }],
            }),
            datasetRow({
                uuid: 'ds-legacy',
                origin: null,
                scene: null,
                episodes: [{ tasks: ['Pick cube'] }],
            }),
        ];
        const datasetRepository = {
            find: jest.fn(async () => rows),
        };
        const projectRepository = {
            findOneOrFail: jest.fn(async () => ({ uuid: 'project-uuid' })),
        };
        const service = new RdsService(
            datasetRepository as any,
            {} as any,
            projectRepository as any,
            {} as any,
        );

        const all = await service.getDatasetsByProject('project-uuid');
        expect(all.map((item) => item.uuid)).toEqual(['ds-real', 'ds-synthetic', 'ds-legacy']);
        expect(all[0]?.source).toBe('real');
        expect(all[2]?.source).toBe('unclassified');

        expect(
            (await service.getDatasetsByProject('project-uuid', { source: 'real' })).map(
                (item) => item.uuid,
            ),
        ).toEqual(['ds-real']);
        expect(
            (
                await service.getDatasetsByProject('project-uuid', {
                    source: 'unclassified',
                })
            ).map((item) => item.uuid),
        ).toEqual(['ds-legacy']);
        expect(
            (await service.getDatasetsByProject('project-uuid', { scene: 'kitchen' })).map(
                (item) => item.uuid,
            ),
        ).toEqual(['ds-real']);
        expect(
            (await service.getDatasetsByProject('project-uuid', { task: 'cube' })).map(
                (item) => item.uuid,
            ),
        ).toEqual(['ds-synthetic', 'ds-legacy']);
        expect(
            (
                await service.getDatasetsByProject('project-uuid', {
                    source: 'real',
                    scene: 'kitchen',
                    task: 'drawer',
                })
            ).map((item) => item.uuid),
        ).toEqual(['ds-real']);
        expect(
            await service.getDatasetsByProject('project-uuid', { scene: 'missing' }),
        ).toEqual([]);
    });

    test('getDatasetsByProject rejects invalid source filter', async () => {
        const service = new RdsService({} as any, {} as any, {} as any, {} as any);
        await expect(
            service.getDatasetsByProject('project-uuid', { source: 'bogus' }),
        ).rejects.toBeInstanceOf(BadRequestException);
    });
});
