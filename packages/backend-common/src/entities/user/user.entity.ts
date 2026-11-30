import { ActionTemplateEntity } from '@backend-common/entities/action/action-template.entity';
import { ActionEntity } from '@backend-common/entities/action/action.entity';
import { AccountEntity } from '@backend-common/entities/auth/account.entity';
import { ApiKeyEntity } from '@backend-common/entities/auth/api-key.entity';
import { GroupMembershipEntity } from '@backend-common/entities/auth/group-membership.entity';
import { BaseEntity } from '@backend-common/entities/base-entity.entity';
import { CategoryEntity } from '@backend-common/entities/category/category.entity';
import { FileEntity } from '@backend-common/entities/file/file.entity';
import { IngestionJobEntity } from '@backend-common/entities/file/ingestion-job.entity';
import { MetadataEntity } from '@backend-common/entities/metadata/metadata.entity';
import { MissionEntity } from '@backend-common/entities/mission/mission.entity';
import { ProjectEntity } from '@backend-common/entities/project/project.entity';
import { UserRole } from '@rslstudio/shared';
import { Column, Entity, JoinColumn, OneToMany, OneToOne } from 'typeorm';
import { ActionTriggerEntity } from '../action/action-trigger.entity';

@Entity({ name: 'user' })
export class UserEntity extends BaseEntity {
    /**
     * The name of the user. This is the name that will be displayed in the UI.
     * The name gets automatically extracted from the oauth provider.
     *
     * @example 'John Doe'
     */
    @Column()
    name!: string;

    /**
     * The email of the user. This is the email that will be displayed in the UI.
     * The email gets automatically extracted from the oauth provider.
     *
     * @example 'john.doe@example.com'
     *
     * The email is unique and cannot be changed.
     *
     */
    @Column({ unique: true, select: false, update: false, nullable: true })
    email?: string;

    /**
     * The phone number of the user, in E.164 form (always `+86...` for mainland China).
     *
     * Nullable -- users who signed up with an email have no phone, and users who signed up
     * with an SMS verification code may have no email (which is why `email` had to become
     * nullable as well). Normalization lives in
     * `backend/src/services/verification/phone.ts`, so `13812345678` and `+8613812345678`
     * cannot turn into two accounts.
     */
    @Column({ unique: true, select: false, nullable: true })
    phone?: string;

    /**
     * When the email address was proven to belong to this user.
     *
     * Set by email-code signup, and also by a successful email-code login (which proves
     * mailbox control just as well). An email merely typed in alongside a phone signup
     * stays null until then.
     *
     * 这只是**记录**, 不是登入门槛: 验证码本身就是控制权的证明 —— 码只发到那个邮箱,
     * 拿不到码就进不去。所以邮箱验证码登录不校验这一列, 只在成功后顺手补上。
     */
    @Column({ type: 'timestamptz', nullable: true })
    emailVerifiedAt?: Date | null;

    /**
     * The role of the user. The role determines what the user can do in the application.
     *
     * @example 'USER'
     *
     * @see UserRole
     *
     */
    @Column({
        select: true,
        type: 'enum',
        enum: UserRole,
        default: UserRole.USER,
    })
    role?: UserRole;

    /**
     * A hidden user is not returned in any search queries.
     * Hidden users may still be accessed by their UUID (e.g., when
     * listing group memberships).
     *
     */
    @Column({
        select: false,
        default: false,
    })
    hidden?: boolean;

    /**
     * The avatar url of the user. This is the url of the avatar that will be displayed in the UI.
     * The avatar url gets automatically extracted from the oauth provider.
     *
     * @example 'https://example.com/avatar.jpg'
     */
    @Column({ nullable: true })
    avatarUrl?: string;

    /**
     * The hashed password for local (email/password) authentication.
     * Nullable -- users created via OAuth will have no password.
     */
    @Column({ select: false, nullable: true })
    password?: string;

    @OneToOne(() => AccountEntity, (account: AccountEntity) => account.user)
    @JoinColumn({ name: 'account_uuid' })
    account?: AccountEntity;

    @OneToMany(
        () => GroupMembershipEntity,
        (membership: GroupMembershipEntity) => membership.user,
        {
            cascade: ['insert'],
        },
    )
    memberships?: GroupMembershipEntity[];

    @OneToMany(() => ProjectEntity, (project: ProjectEntity) => project.creator)
    projects?: ProjectEntity[];

    @OneToMany(() => MissionEntity, (mission: MissionEntity) => mission.creator)
    missions?: MissionEntity[];

    @OneToMany(() => FileEntity, (file: FileEntity) => file.creator)
    files?: FileEntity[];

    @OneToMany(
        () => IngestionJobEntity,
        (queue: IngestionJobEntity) => queue.creator,
    )
    queues?: IngestionJobEntity[];

    @OneToMany(() => ActionEntity, (action: ActionEntity) => action.mission)
    submittedActions?: ActionEntity[];

    @OneToMany(
        () => ActionTemplateEntity,
        (actionTemplate: ActionTemplateEntity) => actionTemplate.creator,
    )
    templates?: ActionTemplateEntity[];

    @OneToMany(() => MetadataEntity, (tag: MetadataEntity) => tag.creator)
    tags?: MetadataEntity[];

    @OneToMany(() => ApiKeyEntity, (apikey: ApiKeyEntity) => apikey.user)

    // eslint-disable-next-line @typescript-eslint/naming-convention
    api_keys?: ApiKeyEntity[];

    @OneToMany(
        () => CategoryEntity,
        (category: CategoryEntity) => category.creator,
    )
    categories?: CategoryEntity[];

    @OneToMany(
        () => ActionTriggerEntity,
        (actionTrigger: ActionTriggerEntity) => actionTrigger.creator,
    )
    triggers?: ActionTriggerEntity[];
}
