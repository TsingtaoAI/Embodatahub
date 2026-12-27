import { AddRdsCleaningProvenanceFidelityFields1770000000004 } from '../../migration/migrations/1770000000004-add-rds-cleaning-provenance-fidelity-fields';
import { AddRdsCleaningProvenanceDocument1770000000005 } from '../../migration/migrations/1770000000005-add-rds-cleaning-provenance-document';
import { AddRdsAuthorizationGradeAndAudit1770000000006 } from '../../migration/migrations/1770000000006-add-rds-authorization-grade-and-audit';

describe('RDS cleaning provenance and fidelity migration', () => {
    test('adds nullable classification fields and lookup index without rewriting old rows', async () => {
        const queries: string[] = [];
        const runner = {
            query: jest.fn(async (sql: string) => {
                queries.push(sql);
            }),
        } as any;

        await new AddRdsCleaningProvenanceFidelityFields1770000000004().up(
            runner,
        );

        expect(queries).toEqual([
            'ALTER TABLE "rds_cleaning_result" ADD "origin" character varying',
            'ALTER TABLE "rds_cleaning_result" ADD "provenanceRef" character varying',
            'ALTER TABLE "rds_cleaning_result" ADD "provenanceSha256" character varying',
            'ALTER TABLE "rds_cleaning_result" ADD "fidelityValue" double precision',
            'ALTER TABLE "rds_cleaning_result" ADD "fidelityStatus" character varying',
            'ALTER TABLE "rds_cleaning_result" ADD "fidelityReason" text',
            'CREATE INDEX "IDX_rds_cleaning_result_origin_fidelityStatus" ON "rds_cleaning_result" ("origin", "fidelityStatus")',
        ]);
        expect(queries.some((sql) => /\b(UPDATE|DELETE)\b/i.test(sql))).toBe(
            false,
        );
    });

    test('drops the index and added fields in reverse dependency order', async () => {
        const queries: string[] = [];
        const runner = {
            query: jest.fn(async (sql: string) => {
                queries.push(sql);
            }),
        } as any;

        await new AddRdsCleaningProvenanceFidelityFields1770000000004().down(
            runner,
        );

        expect(queries).toEqual([
            'DROP INDEX "IDX_rds_cleaning_result_origin_fidelityStatus"',
            'ALTER TABLE "rds_cleaning_result" DROP COLUMN "fidelityReason"',
            'ALTER TABLE "rds_cleaning_result" DROP COLUMN "fidelityStatus"',
            'ALTER TABLE "rds_cleaning_result" DROP COLUMN "fidelityValue"',
            'ALTER TABLE "rds_cleaning_result" DROP COLUMN "provenanceSha256"',
            'ALTER TABLE "rds_cleaning_result" DROP COLUMN "provenanceRef"',
            'ALTER TABLE "rds_cleaning_result" DROP COLUMN "origin"',
        ]);
    });
});

describe('RDS cleaning provenance document migration', () => {
    test('adds and drops the nullable document snapshot', async () => {
        const queries: string[] = [];
        const runner = {
            query: jest.fn(async (sql: string) => {
                queries.push(sql);
            }),
        } as any;
        const migration = new AddRdsCleaningProvenanceDocument1770000000005();

        await migration.up(runner);
        await migration.down(runner);

        expect(queries).toEqual([
            'ALTER TABLE "rds_cleaning_result" ADD "provenanceDocument" json',
            'ALTER TABLE "rds_cleaning_result" DROP COLUMN "provenanceDocument"',
        ]);
    });
});

describe('RDS graded authorization migration', () => {
    test('adds a nullable project grade and indexed refusal audit table', async () => {
        const queries: string[] = [];
        const runner = {
            query: jest.fn(async (sql: string) => {
                queries.push(sql);
            }),
        } as any;
        const migration = new AddRdsAuthorizationGradeAndAudit1770000000006();

        await migration.up(runner);
        await migration.down(runner);

        expect(queries[0]).toBe(
            'ALTER TABLE "rds_dataset" ADD "rdsProjectId" character varying',
        );
        expect(queries[1]).toBe(
            'ALTER TABLE "project" ADD "rdsAuthorizationGrade" character varying',
        );
        expect(queries[2]).toContain('CREATE TABLE "rds_access_audit"');
        expect(queries[2]).toContain('"actorUuid" character varying NOT NULL');
        expect(queries[2]).toContain('"requestedGrade" character varying');
        expect(queries[3]).toContain('IDX_rds_access_audit_project_createdAt');
        expect(queries.at(-1)).toBe(
            'ALTER TABLE "project" DROP COLUMN "rdsAuthorizationGrade"',
        );
    });
});
