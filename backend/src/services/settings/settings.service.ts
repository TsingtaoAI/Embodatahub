/**
 * 设置项的读写与生效。
 *
 * 关键约束: 配置的消费方 `verification/config.ts` 里 `smsConfig()` / `channelAvailable()`
 * 都是**同步**函数(被 `/auth/available-providers` 直接同步调用)。所以数据库里的值不能
 * 每次现查 —— 启动时一次性灌进一个**模块级缓存**, 写入时就地更新。于是「管理员点保存 →
 * 立即生效」不需要重启, 也不需要把同步接口改成异步。
 *
 * 只有主站后端这一个进程消费这些 key(queueConsumer 不读 `AUTH_*`/`SMTP_*`), 所以不存在
 * 跨进程失效问题。
 */

import { InjectRepository } from '@nestjs/typeorm';
import { Injectable, Logger } from '@nestjs/common';
import { SettingEntity } from '@rslstudio/backend-common/entities/settings/setting.entity';
import { Repository } from 'typeorm';

import { decrypt, encrypt, hasSecretKey, mask } from './crypto';
import { FieldSpec, GROUPS, fieldSpec, groupSpec } from './registry';

export type SettingSource = 'db' | 'env' | 'default';

/**
 * 已生效的值(密钥在这里是明文)。模块级而不是实例级 —— 为了让 `config.ts` 能同步读。
 * 值一律**原样**存用(不 trim): 界面里填的密码就是拿去连 SMTP 的那个, 中间不许悄悄改动。
 */
const cache = new Map<string, string>();

/** 给同步消费方用; 未配置返回 undefined, 由调用方决定怎么回落。 */
export function cachedSetting(key: string): string | undefined {
    return cache.get(key);
}

/**
 * 读一个 key: 数据库 → 环境变量 → 注册表默认值。
 *
 * `.env` 这条兜底是刻意留的: 上一件事的部署方式(改 `.env` 重启)继续有效, 出问题时也能
 * 绕过界面直接改文件。环境变量沿用原来的 trim 口径, 与上一件事完全一致。
 */
export function readSetting(key: string): {
    value: string;
    source: SettingSource;
} {
    const spec = fieldSpec(key);
    const fromDb = cache.get(key);
    if (fromDb !== undefined) {
        return { value: fromDb, source: 'db' };
    }
    const fromEnv = (process.env[spec?.env ?? ''] ?? '').trim();
    if (fromEnv) {
        return { value: fromEnv, source: 'env' };
    }
    return { value: spec?.default ?? '', source: 'default' };
}

export interface FieldView {
    key: string;
    type: FieldSpec['type'];
    /** 当前生效的来源。 */
    source: SettingSource;
    /** 密钥类字段永远拿不到明文, 只给掩码; 未配置时为 null。 */
    masked: string | null;
    hasValue: boolean;
    /** 库里是否有一条显式覆盖(`.env` 兜底时为 false)。 */
    overridden: boolean;
    /** 非密钥字段的明文值; 密钥字段恒为 null。 */
    value: string | null;
}

@Injectable()
export class SettingsService {
    private readonly logger = new Logger(SettingsService.name);

    constructor(
        @InjectRepository(SettingEntity)
        private readonly repository: Repository<SettingEntity>,
    ) {}

    /**
     * 启动时水合缓存。这里**不能让异常冒出去**: 设置是可选功能, 表万一不可用也
     * 必须让后端照常起来(那时退化成纯 `.env` 配置, 与上一件事行为一致)。
     */
    async onModuleInit(): Promise<void> {
        try {
            // `value` 是 select:false, 要显式点名
            const rows = await this.repository.find({
                select: ['key', 'value', 'secret'],
            });
            cache.clear();
            for (const row of rows) {
                const value = this.decode(row);
                if (value !== null) {
                    cache.set(row.key, value);
                }
            }
            this.logger.log(`已加载 ${String(cache.size)} 项数据库设置`);
        } catch (error) {
            this.logger.warn(
                `读取数据库设置失败, 本次退化为仅用环境变量: ${(error as Error).message}`,
            );
        }
    }

    /**
     * 密文解不开(换过 SECRET、密文被改、格式不对)时**当作未配置**并告警 ——
     * 绝不把坏密文当明文用, 那会变成「用一个看起来像密码的垃圾去连 SMTP」。
     */
    private decode(row: SettingEntity): string | null {
        if (!row.secret) {
            return row.value;
        }
        try {
            return decrypt(row.value);
        } catch (error) {
            this.logger.warn(
                `设置 ${row.key} 解密失败, 已按未配置处理: ${(error as Error).message}`,
            );
            return null;
        }
    }

    /** 该分组每个字段的当前状态, 给管理界面用。密钥只给掩码。 */
    groupView(groupId: string): FieldView[] | null {
        const group = groupSpec(groupId);
        if (!group) {
            return null;
        }
        return group.fields.map((field) => {
            const { value, source } = readSetting(field.key);
            const isSecret = field.type === 'secret';
            const overridden = cache.has(field.key);
            return {
                key: field.key,
                type: field.type,
                source,
                masked: isSecret && value ? mask(value) : null,
                hasValue: value.length > 0,
                overridden,
                value: isSecret ? null : value,
            };
        });
    }

    /**
     * 写一批值。语义刻意区分「不动」和「清除」:
     * - key 缺席      = 不动(界面只提交管理员真正改过的字段)
     * - 空串          = 清除覆盖, 回落到 `.env` / 默认值
     * - 有值          = 写入(密钥类字段先加密)
     */
    async update(
        groupId: string,
        values: Record<string, string>,
        actorUuid: string,
    ): Promise<FieldView[] | null> {
        const group = groupSpec(groupId);
        if (!group) {
            return null;
        }
        const known = new Set(group.fields.map((field) => field.key));
        for (const key of Object.keys(values)) {
            // 不认识这个分组里的 key 就整批拒绝, 免得静默存下一堆没人读的设置
            if (!known.has(key)) throw new UnknownSettingError(key);
        }

        for (const [key, raw] of Object.entries(values)) {
            const spec = fieldSpec(key);
            if (!spec) throw new UnknownSettingError(key);
            // 请求体是外部输入: `Record<string, string>` 只是类型声明, 拦不住 JSON 里的数字/对象
            if (typeof raw !== 'string') {
                throw new InvalidSettingError(key, '值必须是字符串');
            }
            if (raw !== '') {
                const invalid = spec.validate?.(raw) ?? null;
                if (invalid !== null) throw new InvalidSettingError(key, invalid);
            }
            await this.writeOne(spec, raw, actorUuid);
        }
        return this.groupView(groupId);
    }

    private async writeOne(
        spec: FieldSpec,
        raw: string,
        actorUuid: string,
    ): Promise<void> {
        const existing = await this.repository.findOne({
            select: ['uuid', 'key'],
            where: { key: spec.key },
        });

        if (raw === '') {
            if (existing) {
                await this.repository.delete({ uuid: existing.uuid });
            }
            cache.delete(spec.key);
            this.logger.log(`设置 ${spec.key} 的覆盖已清除(回落 .env)`);
            return;
        }

        const secret = spec.type === 'secret';
        const stored = secret ? encrypt(raw) : raw;
        if (existing) {
            await this.repository.update(
                { uuid: existing.uuid },
                { value: stored, secret, updatedBy: actorUuid },
            );
        } else {
            await this.repository.save(
                this.repository.create({
                    key: spec.key,
                    value: stored,
                    secret,
                    updatedBy: actorUuid,
                }),
            );
        }
        cache.set(spec.key, raw);
        // 只记 key 不记值 —— 日志会被看到, 密钥不该进去
        this.logger.log(`设置 ${spec.key} 已由 ${actorUuid} 更新`);
    }

    /** 供界面显示「密钥类字段现在能不能写」。 */
    secretWritable(): boolean {
        return hasSecretKey();
    }

    groupIds(): string[] {
        return GROUPS.map((group) => group.id);
    }
}

export class UnknownSettingError extends Error {
    constructor(key: string) {
        super(`未知的设置项: ${key}`);
        this.name = 'UnknownSettingError';
    }
}

export class InvalidSettingError extends Error {
    constructor(
        readonly key: string,
        message: string,
    ) {
        super(`${key}: ${message}`);
        this.name = 'InvalidSettingError';
    }
}
