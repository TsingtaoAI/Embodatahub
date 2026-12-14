import { MigrationInterface, QueryRunner } from 'typeorm';

export class AddRdsProvenanceFields1770000000000 implements MigrationInterface {
    name = 'AddRdsProvenanceFields1770000000000';

    public async up(queryRunner: QueryRunner): Promise<void> {
        await queryRunner.query(`ALTER TABLE "rds_dataset" ADD "origin" character varying`);
        await queryRunner.query(
            `ALTER TABLE "rds_dataset" ADD "provenanceRef" character varying`,
        );
        await queryRunner.query(
            `ALTER TABLE "rds_dataset" ADD "provenanceSha256" character varying`,
        );
        await queryRunner.query(`ALTER TABLE "rds_episode" ADD "origin" character varying`);
        await queryRunner.query(
            `ALTER TABLE "rds_episode" ADD "provenanceRef" character varying`,
        );
        await queryRunner.query(
            `ALTER TABLE "rds_episode" ADD "provenanceSha256" character varying`,
        );
    }

    public async down(queryRunner: QueryRunner): Promise<void> {
        await queryRunner.query(
            `ALTER TABLE "rds_episode" DROP COLUMN "provenanceSha256"`,
        );
        await queryRunner.query(
            `ALTER TABLE "rds_episode" DROP COLUMN "provenanceRef"`,
        );
        await queryRunner.query(`ALTER TABLE "rds_episode" DROP COLUMN "origin"`);
        await queryRunner.query(
            `ALTER TABLE "rds_dataset" DROP COLUMN "provenanceSha256"`,
        );
        await queryRunner.query(
            `ALTER TABLE "rds_dataset" DROP COLUMN "provenanceRef"`,
        );
        await queryRunner.query(`ALTER TABLE "rds_dataset" DROP COLUMN "origin"`);
    }
}
