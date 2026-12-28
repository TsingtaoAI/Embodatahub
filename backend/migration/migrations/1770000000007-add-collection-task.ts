import { MigrationInterface, QueryRunner } from 'typeorm';

export class AddCollectionTask1770000000007 implements MigrationInterface {
    name = 'AddCollectionTask1770000000007';

    public async up(queryRunner: QueryRunner): Promise<void> {
        await queryRunner.query(`
            CREATE TABLE "collection_task" (
                "uuid" uuid NOT NULL DEFAULT uuid_generate_v4(),
                "createdAt" TIMESTAMP NOT NULL DEFAULT now(),
                "updatedAt" TIMESTAMP NOT NULL DEFAULT now(),
                "deletedAt" TIMESTAMP,
                "name" character varying NOT NULL,
                "projectUuid" uuid NOT NULL,
                "sourceType" character varying NOT NULL,
                "sourceRef" jsonb,
                "config" jsonb NOT NULL DEFAULT '{}'::jsonb,
                "manifest" jsonb,
                "status" character varying NOT NULL DEFAULT 'draft',
                "progress" double precision NOT NULL DEFAULT 0,
                "error" text,
                "archiveMissionUuid" uuid,
                "requestKey" character varying,
                "creatorUuid" uuid,
                CONSTRAINT "PK_collection_task_uuid" PRIMARY KEY ("uuid"),
                CONSTRAINT "FK_collection_task_project" FOREIGN KEY ("projectUuid")
                    REFERENCES "project"("uuid") ON DELETE CASCADE,
                CONSTRAINT "FK_collection_task_archive_mission" FOREIGN KEY ("archiveMissionUuid")
                    REFERENCES "mission"("uuid") ON DELETE SET NULL,
                CONSTRAINT "FK_collection_task_creator" FOREIGN KEY ("creatorUuid")
                    REFERENCES "user"("uuid") ON DELETE SET NULL
            )
        `);
        await queryRunner.query(
            `CREATE INDEX "IDX_collection_task_deletedAt" ON "collection_task" ("deletedAt")`,
        );
        await queryRunner.query(
            `CREATE INDEX "IDX_collection_task_projectUuid" ON "collection_task" ("projectUuid")`,
        );
        await queryRunner.query(
            `CREATE UNIQUE INDEX "unique_collection_task_request_key" ON "collection_task" ("requestKey") WHERE "requestKey" IS NOT NULL`,
        );

        await queryRunner.query(
            `ALTER TABLE "rds_dataset" ADD "status" character varying NOT NULL DEFAULT 'ready'`,
        );
        await queryRunner.query(
            `ALTER TABLE "rds_dataset" ADD "collectionTaskUuid" uuid`,
        );
        await queryRunner.query(
            `ALTER TABLE "rds_dataset" ALTER COLUMN "path" DROP NOT NULL`,
        );
        await queryRunner.query(
            `ALTER TABLE "rds_dataset" ALTER COLUMN "format" DROP NOT NULL`,
        );
        await queryRunner.query(
            `ALTER TABLE "rds_dataset" ALTER COLUMN "version" DROP NOT NULL`,
        );

        await queryRunner.query(`
            INSERT INTO "collection_task" (
                "uuid", "createdAt", "updatedAt", "name", "projectUuid",
                "sourceType", "sourceRef", "config", "status", "progress"
            )
            SELECT uuid_generate_v4(), dataset."createdAt", dataset."updatedAt",
                   dataset."name", dataset."projectUuid", 'legacy',
                   jsonb_build_object('datasetUuid', dataset."uuid"), '{}'::jsonb,
                   'ready', 100
            FROM "rds_dataset" dataset
        `);
        await queryRunner.query(`
            UPDATE "rds_dataset" dataset
            SET "collectionTaskUuid" = task."uuid"
            FROM "collection_task" task
            WHERE task."sourceType" = 'legacy'
              AND task."sourceRef"->>'datasetUuid' = dataset."uuid"::text
        `);
        await queryRunner.query(
            `ALTER TABLE "rds_dataset" ALTER COLUMN "collectionTaskUuid" SET NOT NULL`,
        );
        await queryRunner.query(
            `CREATE UNIQUE INDEX "REL_rds_dataset_collectionTaskUuid" ON "rds_dataset" ("collectionTaskUuid")`,
        );
        await queryRunner.query(`
            ALTER TABLE "rds_dataset"
            ADD CONSTRAINT "FK_rds_dataset_collection_task"
            FOREIGN KEY ("collectionTaskUuid") REFERENCES "collection_task"("uuid") ON DELETE CASCADE
        `);
    }

    public async down(queryRunner: QueryRunner): Promise<void> {
        await queryRunner.query(`
            DELETE FROM "collection_task"
            WHERE "sourceType" <> 'legacy' AND "status" <> 'ready'
        `);
        await queryRunner.query(
            `ALTER TABLE "rds_dataset" DROP CONSTRAINT "FK_rds_dataset_collection_task"`,
        );
        await queryRunner.query(
            `DROP INDEX "REL_rds_dataset_collectionTaskUuid"`,
        );
        await queryRunner.query(
            `ALTER TABLE "rds_dataset" DROP COLUMN "collectionTaskUuid"`,
        );
        await queryRunner.query(
            `ALTER TABLE "rds_dataset" DROP COLUMN "status"`,
        );
        await queryRunner.query(
            `ALTER TABLE "rds_dataset" ALTER COLUMN "path" SET NOT NULL`,
        );
        await queryRunner.query(
            `ALTER TABLE "rds_dataset" ALTER COLUMN "format" SET NOT NULL`,
        );
        await queryRunner.query(
            `ALTER TABLE "rds_dataset" ALTER COLUMN "version" SET NOT NULL`,
        );
        await queryRunner.query(
            `DROP INDEX "unique_collection_task_request_key"`,
        );
        await queryRunner.query(`DROP INDEX "IDX_collection_task_projectUuid"`);
        await queryRunner.query(`DROP INDEX "IDX_collection_task_deletedAt"`);
        await queryRunner.query(`DROP TABLE "collection_task"`);
    }
}
