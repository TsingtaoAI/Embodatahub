import { MigrationInterface, QueryRunner } from 'typeorm';

export class AddReviewTraceToRdsCleaningResult1770000000001
    implements MigrationInterface
{
    name = 'AddReviewTraceToRdsCleaningResult1770000000001';

    public async up(queryRunner: QueryRunner): Promise<void> {
        await queryRunner.query(
            `ALTER TABLE "rds_cleaning_result" ADD "reviewTrace" json`,
        );
    }

    public async down(queryRunner: QueryRunner): Promise<void> {
        await queryRunner.query(
            `ALTER TABLE "rds_cleaning_result" DROP COLUMN "reviewTrace"`,
        );
    }
}
