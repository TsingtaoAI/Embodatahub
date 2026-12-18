/**
 * 设置密钥的加解密: 往返、防篡改、防串密钥、掩码格式。
 *
 * 纯单元测试, 不碰数据库也不起 HTTP。`SETTINGS_SECRET` 是进程级环境变量, 所以
 * 每个用例自己摆好再跑, afterAll 原样还原。
 */

import {
    SettingsSecretMissingError,
    decrypt,
    encrypt,
    hasSecretKey,
    mask,
} from '@/services/settings/crypto';

const SECRET_A = 'unit-test-settings-secret-A';
const SECRET_B = 'unit-test-settings-secret-B-different';

const savedSecret = process.env.SETTINGS_SECRET;

const setSecret = (value: string | undefined): void => {
    if (value === undefined) delete process.env.SETTINGS_SECRET;
    else process.env.SETTINGS_SECRET = value;
};

/** 换掉密文中间的一个字符来模拟「被改过」, 保持它仍是合法 base64 形状。 */
const tamperMiddle = (payload: string): string => {
    const parts = payload.split(':');
    const ciphertext = parts[3];
    const index = Math.floor(ciphertext.length / 2);
    const flipped = ciphertext[index] === 'A' ? 'B' : 'A';
    parts[3] = ciphertext.slice(0, index) + flipped + ciphertext.slice(index + 1);
    return parts.join(':');
};

describe('settings/crypto', () => {
    afterAll(() => {
        setSecret(savedSecret);
    });

    describe('加解密往返', () => {
        beforeEach(() => {
            setSecret(SECRET_A);
        });

        it('encrypt → decrypt 拿回原文, 并带 v1 版本前缀', () => {
            const plain = 'wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY';
            const payload = encrypt(plain);

            expect(decrypt(payload)).toBe(plain);
            const parts = payload.split(':');
            expect(parts).toHaveLength(4);
            expect(parts[0]).toBe('v1');
        });

        it('同一段明文两次加密得到不同密文(随机 IV)', () => {
            const plain = 'same-plaintext';
            expect(encrypt(plain)).not.toBe(encrypt(plain));
        });

        it('空串也能往返', () => {
            expect(decrypt(encrypt(''))).toBe('');
        });

        it('中文/emoji 也能往返(UTF-8)', () => {
            const plain = '测试签名-🔐';
            expect(decrypt(encrypt(plain))).toBe(plain);
        });
    });

    describe('decrypt 拒绝坏密文', () => {
        beforeEach(() => {
            setSecret(SECRET_A);
        });

        it('密文被改动一个字符就抛(GCM 认证标签兜底)', () => {
            const payload = encrypt('tamper-me');
            expect(() => decrypt(tamperMiddle(payload))).toThrow();
        });

        it('认证标签被改动也抛', () => {
            const payload = encrypt('tamper-tag');
            const parts = payload.split(':');
            const tag = parts[2];
            parts[2] = (tag.startsWith('A') ? 'B' : 'A') + tag.slice(1);
            expect(() => decrypt(parts.join(':'))).toThrow();
        });

        it('截断的载荷(少一段)抛', () => {
            const payload = encrypt('truncate-me');
            const truncated = payload.split(':').slice(0, -1).join(':');
            expect(() => decrypt(truncated)).toThrow();
        });

        it('完全不成形的字符串抛', () => {
            expect(() => decrypt('')).toThrow();
            expect(() => decrypt('not-a-payload')).toThrow();
            expect(() => decrypt('v2:a:b:c')).toThrow();
        });

        it('用另一把 SETTINGS_SECRET 加密的密文抛(密钥生命周期独立)', () => {
            setSecret(SECRET_A);
            const payload = encrypt('secret-under-A');

            setSecret(SECRET_B);
            expect(() => decrypt(payload)).toThrow();
        });
    });

    describe('mask 格式', () => {
        it('长度 ≤ 8 一律全遮', () => {
            expect(mask('')).toBe('••••');
            expect(mask('abc')).toBe('••••');
            expect(mask('12345678')).toBe('••••');
        });

        it('长度 > 8 露头尾各 4 个字符', () => {
            expect(mask('123456789')).toBe('1234••••6789');
            expect(mask('AKIAIOSFODNN7EXAMPLE')).toBe('AKIA••••MPLE');
        });
    });

    describe('SETTINGS_SECRET 缺失', () => {
        it('未设置时 hasSecretKey() 为 false', () => {
            setSecret(undefined);
            expect(hasSecretKey()).toBe(false);
        });

        it('只填空格也算没配', () => {
            setSecret('   ');
            expect(hasSecretKey()).toBe(false);
        });

        it('未配置时 encrypt 抛 SettingsSecretMissingError', () => {
            setSecret(undefined);
            expect(() => encrypt('no-key')).toThrow(SettingsSecretMissingError);
        });

        it('配好之后 hasSecretKey() 为 true, 能正常加密', () => {
            setSecret(SECRET_A);
            expect(hasSecretKey()).toBe(true);
            expect(decrypt(encrypt('ok'))).toBe('ok');
        });
    });
});
