import { MigrationInterface, QueryRunner } from 'typeorm';

/**
 * Adds the HDF5 file type, used by the RDS sub-app to archive QC-approved
 * episodes into object storage.
 *
 * Postgres cannot remove a value from an existing enum, so `down` is a
 * documented no-op. The statement is deliberately the only one here: a new
 * enum label cannot be used in the same transaction that adds it.
 */
export class AddHdf5FileType1769100000000 implements MigrationInterface {
    name = 'AddHdf5FileType1769100000000';

    public async up(queryRunner: QueryRunner): Promise<void> {
        await queryRunner.query(
            `ALTER TYPE "public"."file_entity_type_enum" ADD VALUE IF NOT EXISTS 'HDF5'`,
        );
    }

    public async down(): Promise<void> {
        // Intentionally empty: Postgres has no DROP VALUE for enums.
    }
}
