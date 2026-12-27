import { MigrationInterface, QueryRunner } from 'typeorm';

export class AddRdsCleaningProvenanceDocument1770000000005
    implements MigrationInterface
{
    name = 'AddRdsCleaningProvenanceDocument1770000000005';

    public async up(queryRunner: QueryRunner): Promise<void> {
        await queryRunner.query(
            `ALTER TABLE "rds_cleaning_result" ADD "provenanceDocument" json`,
        );
    }

    public async down(queryRunner: QueryRunner): Promise<void> {
        await queryRunner.query(
            `ALTER TABLE "rds_cleaning_result" DROP COLUMN "provenanceDocument"`,
        );
    }
}
