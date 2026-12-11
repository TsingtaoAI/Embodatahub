import { MigrationInterface, QueryRunner } from 'typeorm';

export class AddVideoFileType1769600000000 implements MigrationInterface {
    name = 'AddVideoFileType1769600000000';

    public async up(queryRunner: QueryRunner): Promise<void> {
        await queryRunner.query(
            `ALTER TYPE "public"."file_entity_type_enum" ADD VALUE IF NOT EXISTS 'VIDEO'`,
        );
    }

    public async down(): Promise<void> {
        // Postgres enum values are retained on downgrade.
    }
}
