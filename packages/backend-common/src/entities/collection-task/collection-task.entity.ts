import { BaseEntity } from '@backend-common/entities/base-entity.entity';
import { MissionEntity } from '@backend-common/entities/mission/mission.entity';
import { ProjectEntity } from '@backend-common/entities/project/project.entity';
import { UserEntity } from '@backend-common/entities/user/user.entity';
import { Column, Entity, Index, ManyToOne, OneToOne } from 'typeorm';
import { RdsDatasetEntity } from '../rds/rds-dataset.entity';

export type CollectionTaskStatus =
    | 'draft'
    | 'uploading'
    | 'paused'
    | 'validating'
    | 'processing'
    | 'ready'
    | 'failed'
    | 'cancelled';

@Index('unique_collection_task_request_key', ['requestKey'], {
    unique: true,
    where: '"requestKey" IS NOT NULL',
})
@Entity({ name: 'collection_task' })
export class CollectionTaskEntity extends BaseEntity {
    @Column()
    name!: string;

    @ManyToOne(() => ProjectEntity, { nullable: false, onDelete: 'CASCADE' })
    project!: ProjectEntity;

    @Column({ type: 'character varying' })
    sourceType!: string;

    @Column({ type: 'jsonb', nullable: true })
    sourceRef!: Record<string, unknown> | null;

    @Column({ type: 'jsonb', default: () => "'{}'::jsonb" })
    config!: Record<string, unknown>;

    @Column({ type: 'jsonb', nullable: true })
    manifest!: Record<string, unknown> | null;

    @Column({ type: 'character varying', default: 'draft' })
    status!: CollectionTaskStatus;

    @Column({ type: 'float', default: 0 })
    progress!: number;

    @Column({ type: 'text', nullable: true })
    error!: string | null;

    @ManyToOne(() => MissionEntity, { nullable: true, onDelete: 'SET NULL' })
    archiveMission!: MissionEntity | null;

    @Column({ type: 'character varying', nullable: true })
    requestKey!: string | null;

    @ManyToOne(() => UserEntity, { nullable: true, onDelete: 'SET NULL' })
    creator!: UserEntity | null;

    @OneToOne(
        () => RdsDatasetEntity,
        (dataset: RdsDatasetEntity) => dataset.collectionTask,
    )
    dataset?: RdsDatasetEntity;
}
