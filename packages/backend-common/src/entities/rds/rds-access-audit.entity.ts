import { BaseEntity } from '@backend-common/entities/base-entity.entity';
import { Column, Entity, Index } from 'typeorm';

@Index('IDX_rds_access_audit_project_createdAt', ['projectUuid', 'createdAt'])
@Entity({ name: 'rds_access_audit' })
export class RdsAccessAuditEntity extends BaseEntity {
    @Column({ type: 'character varying' })
    projectUuid!: string;

    @Column({ type: 'character varying' })
    actorUuid!: string;

    @Column({ type: 'character varying' })
    scope!: string;

    @Column({ type: 'character varying', nullable: true })
    requestedGrade!: string | null;

    @Column({ type: 'character varying', nullable: true })
    source!: string | null;

    @Column({ type: 'text' })
    reason!: string;

    @Column({ type: 'character varying', nullable: true })
    outcome?: string | null;

    @Column({ type: 'character varying', nullable: true })
    bundleId?: string | null;

    @Column({ type: 'character varying', nullable: true })
    artifact?: string | null;
}
