import { BaseEntity } from '@backend-common/entities/base-entity.entity';
import { Column, Entity } from 'typeorm';

/**
 * 平台的可配置项, 一条一个 key。注册表(backend/src/services/settings/registry.ts)是白名单:
 * 只有登记在册的 key 才读得到、写得进。
 *
 * `value` 特意 `select: false` —— 任何「顺手 select 一下 setting 表」的代码都不会把
 * 密钥带出来, 要用必须显式点名。密钥类字段的 value 是密文(见 settings/crypto.ts)。
 */
@Entity({ name: 'setting' })
export class SettingEntity extends BaseEntity {
    /** 点分命名空间, 形如 `verification.sms.accessKeyId`。 */
    @Column({ name: 'setting_key', unique: true })
    key!: string;

    /** 明文或密文; 是否加密看 `secret`。 */
    @Column({ type: 'text', select: false })
    value!: string;

    /** value 是否为密文。 */
    @Column({ default: false })
    secret!: boolean;

    /** 最后改它的管理员 uuid(审计用, 不建外键: 用户被删不该让配置行跟着塌)。 */
    @Column({ type: 'uuid', nullable: true })
    updatedBy?: string;
}
