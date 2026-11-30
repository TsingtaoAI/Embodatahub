/**
 * 设置里那些密钥(AK/SK、SMTP 密码)的落库加密。
 *
 * 为什么值得加这一层: 不用它, 任何一次手工 `pg_dump` / 备份 / 贴库排障都会把明文密钥带出去。
 * 用了它, 拿到库也只是密文 —— 而密钥本身留在 `.env` 的 `SETTINGS_SECRET` 里。
 *
 * **刻意不复用 `JWT_SECRET` 派生**: 那个密钥排着队要轮换, 一旦轮换就会把所有已存凭证
 * 一起弄坏。两者生命周期不同, 就不该共用一把。
 *
 * 格式 `v1:<iv>:<tag>:<ct>`(都是 base64) —— 带版本前缀是为了将来换算法时能新旧共存。
 * GCM 的认证标签顺带把「密文被改过」变成解密直接失败, 不会静默解出垃圾。
 */

import { createCipheriv, createDecipheriv, randomBytes, scryptSync } from 'node:crypto';

const VERSION = 'v1';
const ALGORITHM = 'aes-256-gcm';
const KEY_BYTES = 32;
const IV_BYTES = 12;
const TAG_BYTES = 16;

/** scrypt 的盐: 固定值即可 —— 它的作用只是把口令撑成 32 字节, 不是防预计算。 */
const SALT = 'rslstudio-settings';

/** `SETTINGS_SECRET` 没配时抛这个, 调用方据此给出「去配环境变量」这种能照做的提示。 */
export class SettingsSecretMissingError extends Error {
    constructor() {
        super(
            '未配置 SETTINGS_SECRET, 无法加解密设置中的密钥字段。请在 .env 中设置后重启后端。',
        );
        this.name = 'SettingsSecretMissingError';
    }
}

let cached: { source: string; key: Buffer } | null = null;

/** 密钥没配时所有密钥类字段都不可用 —— 这一点由调用方显式判断, 不做静默降级。 */
export function hasSecretKey(): boolean {
    return (process.env.SETTINGS_SECRET ?? '').trim().length > 0;
}

/** 派生密钥。跟着 `SETTINGS_SECRET` 的值缓存 —— 值一变(测试里会换)就重新派生。 */
function key(): Buffer {
    const source = (process.env.SETTINGS_SECRET ?? '').trim();
    if (!source) {
        throw new SettingsSecretMissingError();
    }
    if (!cached || cached.source !== source) {
        cached = { source, key: scryptSync(source, SALT, KEY_BYTES) };
    }
    return cached.key;
}

export function encrypt(plain: string): string {
    const iv = randomBytes(IV_BYTES);
    const cipher = createCipheriv(ALGORITHM, key(), iv);
    const ciphertext = Buffer.concat([
        cipher.update(plain, 'utf8'),
        cipher.final(),
    ]);
    const tag = cipher.getAuthTag();
    return [
        VERSION,
        iv.toString('base64'),
        tag.toString('base64'),
        ciphertext.toString('base64'),
    ].join(':');
}

/** 解密失败一律抛(密文被改、密钥换了、格式不对) —— 绝不把坏密文当明文返回。 */
export function decrypt(payload: string): string {
    const parts = payload.split(':');
    if (parts.length !== 4 || parts[0] !== VERSION) {
        throw new Error('设置密文格式无法识别');
    }
    const iv = Buffer.from(parts[1], 'base64');
    const tag = Buffer.from(parts[2], 'base64');
    const ciphertext = Buffer.from(parts[3], 'base64');
    if (iv.length !== IV_BYTES || tag.length !== TAG_BYTES) {
        throw new Error('设置密文格式无法识别');
    }
    const decipher = createDecipheriv(ALGORITHM, key(), iv);
    decipher.setAuthTag(tag);
    return Buffer.concat([
        decipher.update(ciphertext),
        decipher.final(),
    ]).toString('utf8');
}

/** 界面回显用的掩码: 只露头尾各 4 个字符, 短值干脆全遮。 */
export function mask(value: string): string {
    if (value.length <= 8) {
        return '••••';
    }
    return `${value.slice(0, 4)}••••${value.slice(-4)}`;
}
