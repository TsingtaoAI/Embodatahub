import { BaseEntity } from '@backend-common/entities/base-entity.entity';
import { ProjectEntity } from '@backend-common/entities/project/project.entity';
import {
    Column,
    Entity,
    JoinColumn,
    ManyToOne,
    OneToMany,
    OneToOne,
} from 'typeorm';
import { CollectionTaskEntity } from '../collection-task/collection-task.entity';
import { RdsCleaningResultEntity } from './rds-cleaning-result.entity';
import { RdsEpisodeEntity } from './rds-episode.entity';
import { RdsFilterResultEntity } from './rds-filter-result.entity';

@Entity({ name: 'rds_dataset' })
export class RdsDatasetEntity extends BaseEntity {
    /** Dataset lifecycle gate for collection upload and validation. */
    @Column({ type: 'character varying', default: 'ready' })
    status!: 'draft' | 'ready';

    /** 数据集名称（通常为目录名或文件名） */
    @Column()
    name!: string;

    /** 数据集在文件系统上的路径 */
    @Column({ type: 'text', nullable: true })
    path!: string | null;

    /** 数据格式标识 (lerobot_v2_1, act_hdf5, robomimic_hdf5, umi_zarr 等) */
    @Column({ type: 'character varying', nullable: true })
    format!: string | null;

    /** 格式版本号 */
    @Column({ type: 'character varying', nullable: true })
    version!: string | null;

    /** Episode 总数 */
    @Column({ type: 'int', default: 0 })
    totalEpisodes!: number;

    /** 所有 Episode 的总帧数 */
    @Column({ type: 'int', default: 0 })
    totalFrames!: number;

    /** 数据集帧率 (Hz) */
    @Column({ type: 'float', default: 0 })
    fps!: number;

    /** 机器人类型名称 */
    @Column({ default: '' })
    robotType!: string;

    /** 数据来源：real / synthetic / mixed；旧记录为 null，读取时表示为 unclassified */
    @Column({ type: 'character varying', nullable: true })
    origin!: string | null;

    /** provenance 工件引用 */
    @Column({ type: 'character varying', nullable: true })
    provenanceRef!: string | null;

    /** provenance 工件内容 SHA-256 */
    @Column({ type: 'character varying', nullable: true })
    provenanceSha256!: string | null;

    /** RDS project key used to read archive bundle metadata and artifacts. */
    @Column({ type: 'character varying', nullable: true })
    rdsProjectId!: string | null;

    /** 场景标识；旧记录为 null，读取时表示未记录 */
    @Column({ type: 'character varying', nullable: true })
    scene!: string | null;

    /** 任务定义版本；旧记录为 null，读取时表示未记录 */
    @Column({ type: 'character varying', nullable: true })
    taskVersion!: string | null;

    /** 合成/混合数据的生成器版本；旧记录为 null，读取时表示未记录 */
    @Column({ type: 'character varying', nullable: true })
    generatorVersion!: string | null;

    /** 视频流 keys (JSON 数组字符串) */
    @Column({ type: 'simple-json', nullable: true })
    videoKeys!: string[] | null;

    /** 特征 schema (JSON 对象) */
    @Column({ type: 'simple-json', nullable: true })
    features!: Record<string, unknown> | null;

    /** 逐集模型调用成本汇总 */
    @Column({ type: 'float', nullable: true })
    totalCost!: number | null;

    /** 所属 RSLStudio 项目 */
    @ManyToOne(() => ProjectEntity, { nullable: false, onDelete: 'CASCADE' })
    project!: ProjectEntity;

    @OneToOne(
        () => CollectionTaskEntity,
        (task: CollectionTaskEntity) => task.dataset,
        { nullable: false, onDelete: 'CASCADE' },
    )
    @JoinColumn({ name: 'collectionTaskUuid' })
    collectionTask!: CollectionTaskEntity;

    /** 关联的 Episode 列表 */
    @OneToMany(
        () => RdsEpisodeEntity,
        (episode: RdsEpisodeEntity) => episode.dataset,
        {
            cascade: true,
        },
    )
    episodes?: RdsEpisodeEntity[];

    /** 关联的清洗结果 */
    @OneToMany(
        () => RdsCleaningResultEntity,
        (result: RdsCleaningResultEntity) => result.dataset,
        { cascade: true },
    )
    cleaningResults?: RdsCleaningResultEntity[];

    /** 关联的过滤结果 */
    @OneToMany(
        () => RdsFilterResultEntity,
        (result: RdsFilterResultEntity) => result.dataset,
        { cascade: true },
    )
    filterResults?: RdsFilterResultEntity[];
}
