import { MigrationInterface, QueryRunner } from 'typeorm';

export class AddCostAccountingFields1770000000002 implements MigrationInterface {
    name = 'AddCostAccountingFields1770000000002';

    public async up(queryRunner: QueryRunner): Promise<void> {
        await queryRunner.query(
            `ALTER TABLE "rds_cleaning_result" ADD COLUMN IF NOT EXISTS "cost" json`,
        );
        await queryRunner.query(
            `ALTER TABLE "rds_dataset" ADD COLUMN IF NOT EXISTS "totalCost" double precision`,
        );
    }

    public async down(queryRunner: QueryRunner): Promise<void> {
        await queryRunner.query(
            `ALTER TABLE "rds_dataset" DROP COLUMN IF EXISTS "totalCost"`,
        );
        await queryRunner.query(
            `ALTER TABLE "rds_cleaning_result" DROP COLUMN IF EXISTS "cost"`,
        );
    }
}
