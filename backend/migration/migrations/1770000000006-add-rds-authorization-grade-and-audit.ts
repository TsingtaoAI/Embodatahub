import { MigrationInterface, QueryRunner } from 'typeorm';

export class AddRdsAuthorizationGradeAndAudit1770000000006 implements MigrationInterface {
    name = 'AddRdsAuthorizationGradeAndAudit1770000000006';

    public async up(queryRunner: QueryRunner): Promise<void> {
        await queryRunner.query(
            `ALTER TABLE "rds_dataset" ADD "rdsProjectId" character varying`,
        );
        await queryRunner.query(
            `ALTER TABLE "project" ADD "rdsAuthorizationGrade" character varying`,
        );
        await queryRunner.query(`
            CREATE TABLE "rds_access_audit" (
                "uuid" uuid NOT NULL DEFAULT uuid_generate_v4(),
                "createdAt" TIMESTAMP NOT NULL DEFAULT now(),
                "updatedAt" TIMESTAMP NOT NULL DEFAULT now(),
                "deletedAt" TIMESTAMP,
                "projectUuid" character varying NOT NULL,
                "actorUuid" character varying NOT NULL,
                "scope" character varying NOT NULL,
                "requestedGrade" character varying,
                "source" character varying,
                "reason" text NOT NULL,
                "outcome" character varying,
                "bundleId" character varying,
                "artifact" character varying,
                CONSTRAINT "PK_rds_access_audit_uuid" PRIMARY KEY ("uuid")
            )
        `);
        await queryRunner.query(
            `CREATE INDEX "IDX_rds_access_audit_project_createdAt" ON "rds_access_audit" ("projectUuid", "createdAt")`,
        );
        await queryRunner.query(
            `CREATE INDEX "IDX_rds_access_audit_deletedAt" ON "rds_access_audit" ("deletedAt")`,
        );
    }

    public async down(queryRunner: QueryRunner): Promise<void> {
        await queryRunner.query(`DROP INDEX "IDX_rds_access_audit_deletedAt"`);
        await queryRunner.query(
            `DROP INDEX "IDX_rds_access_audit_project_createdAt"`,
        );
        await queryRunner.query(`DROP TABLE "rds_access_audit"`);
        await queryRunner.query(
            `ALTER TABLE "rds_dataset" DROP COLUMN "rdsProjectId"`,
        );
        await queryRunner.query(
            `ALTER TABLE "project" DROP COLUMN "rdsAuthorizationGrade"`,
        );
    }
}
