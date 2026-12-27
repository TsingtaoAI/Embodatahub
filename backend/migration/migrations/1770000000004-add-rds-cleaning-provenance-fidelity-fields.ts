import { MigrationInterface, QueryRunner } from 'typeorm';

export class AddRdsCleaningProvenanceFidelityFields1770000000004
    implements MigrationInterface
{
    name = 'AddRdsCleaningProvenanceFidelityFields1770000000004';

    public async up(queryRunner: QueryRunner): Promise<void> {
        await queryRunner.query(
            `ALTER TABLE "rds_cleaning_result" ADD "origin" character varying`,
        );
        await queryRunner.query(
            `ALTER TABLE "rds_cleaning_result" ADD "provenanceRef" character varying`,
        );
        await queryRunner.query(
            `ALTER TABLE "rds_cleaning_result" ADD "provenanceSha256" character varying`,
        );
        await queryRunner.query(
            `ALTER TABLE "rds_cleaning_result" ADD "fidelityValue" double precision`,
        );
        await queryRunner.query(
            `ALTER TABLE "rds_cleaning_result" ADD "fidelityStatus" character varying`,
        );
        await queryRunner.query(
            `ALTER TABLE "rds_cleaning_result" ADD "fidelityReason" text`,
        );
        await queryRunner.query(
            `CREATE INDEX "IDX_rds_cleaning_result_origin_fidelityStatus" ON "rds_cleaning_result" ("origin", "fidelityStatus")`,
        );
    }

    public async down(queryRunner: QueryRunner): Promise<void> {
        await queryRunner.query(
            `DROP INDEX "IDX_rds_cleaning_result_origin_fidelityStatus"`,
        );
        await queryRunner.query(
            `ALTER TABLE "rds_cleaning_result" DROP COLUMN "fidelityReason"`,
        );
        await queryRunner.query(
            `ALTER TABLE "rds_cleaning_result" DROP COLUMN "fidelityStatus"`,
        );
        await queryRunner.query(
            `ALTER TABLE "rds_cleaning_result" DROP COLUMN "fidelityValue"`,
        );
        await queryRunner.query(
            `ALTER TABLE "rds_cleaning_result" DROP COLUMN "provenanceSha256"`,
        );
        await queryRunner.query(
            `ALTER TABLE "rds_cleaning_result" DROP COLUMN "provenanceRef"`,
        );
        await queryRunner.query(
            `ALTER TABLE "rds_cleaning_result" DROP COLUMN "origin"`,
        );
    }
}
