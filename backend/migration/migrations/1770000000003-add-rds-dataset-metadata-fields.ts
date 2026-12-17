import { MigrationInterface, QueryRunner } from 'typeorm';

export class AddRdsDatasetMetadataFields1770000000003 implements MigrationInterface {
    name = 'AddRdsDatasetMetadataFields1770000000003';

    public async up(queryRunner: QueryRunner): Promise<void> {
        await queryRunner.query(
            `ALTER TABLE "rds_dataset" ADD COLUMN IF NOT EXISTS "scene" character varying`,
        );
        await queryRunner.query(
            `ALTER TABLE "rds_dataset" ADD COLUMN IF NOT EXISTS "taskVersion" character varying`,
        );
        await queryRunner.query(
            `ALTER TABLE "rds_dataset" ADD COLUMN IF NOT EXISTS "generatorVersion" character varying`,
        );
    }

    public async down(queryRunner: QueryRunner): Promise<void> {
        await queryRunner.query(
            `ALTER TABLE "rds_dataset" DROP COLUMN IF EXISTS "generatorVersion"`,
        );
        await queryRunner.query(
            `ALTER TABLE "rds_dataset" DROP COLUMN IF EXISTS "taskVersion"`,
        );
        await queryRunner.query(
            `ALTER TABLE "rds_dataset" DROP COLUMN IF EXISTS "scene"`,
        );
    }
}
