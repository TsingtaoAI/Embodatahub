import {
    CollectionTaskEntity,
    RdsDatasetEntity,
} from '@rslstudio/backend-common';
import 'reflect-metadata';
import { getMetadataArgsStorage } from 'typeorm';
import { AddCollectionTask1770000000007 } from '../../migration/migrations/1770000000007-add-collection-task';

describe('CollectionTask entity and migration', () => {
    test('enforces unique request keys and one dataset per task', () => {
        const indices = getMetadataArgsStorage().indices;
        expect(
            indices.some(
                (index) =>
                    index.target === CollectionTaskEntity &&
                    index.name === 'unique_collection_task_request_key' &&
                    index.unique,
            ),
        ).toBe(true);

        const datasetRelation = getMetadataArgsStorage().relations.find(
            (relation) =>
                relation.target === RdsDatasetEntity &&
                relation.propertyName === 'collectionTask',
        );
        expect(datasetRelation?.relationType).toBe('one-to-one');
        expect(datasetRelation?.options.nullable).toBe(false);
    });

    test('backfills every existing dataset as a ready legacy task and is reversible', async () => {
        const queries: string[] = [];
        const runner = {
            query: jest.fn(async (sql: string) => {
                queries.push(sql.replace(/\s+/g, ' ').trim());
            }),
        } as any;
        const migration = new AddCollectionTask1770000000007();

        await migration.up(runner);
        expect(
            queries.find((query) =>
                query.includes('INSERT INTO "collection_task"'),
            ),
        ).toContain('FROM "rds_dataset" dataset');
        expect(queries.find((query) => query.includes("'legacy'"))).toContain(
            "'ready', 100",
        );
        expect(
            queries.find((query) =>
                query.includes('UPDATE "rds_dataset" dataset'),
            ),
        ).toContain('task."sourceRef"->>');
        expect(
            queries.find((query) =>
                query.includes('collectionTaskUuid" SET NOT NULL'),
            ),
        ).toBeDefined();

        const upQueryCount = queries.length;
        await migration.down(runner);
        expect(queries[upQueryCount]).toContain(
            'DELETE FROM "collection_task"',
        );
        expect(queries.at(-1)).toBe('DROP TABLE "collection_task"');
        expect(queries).toContain(
            'ALTER TABLE "rds_dataset" ALTER COLUMN "path" SET NOT NULL',
        );
    });
});
