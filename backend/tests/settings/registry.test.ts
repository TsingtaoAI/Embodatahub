/**
 * 设置注册表: 白名单里有哪 16 个 key、未知 key 拒绝、每个校验器的口径。
 *
 * 纯单元测试。这里刻意把「16 个 key + 每个 key 的 env/type/默认值」逐条钉住 ——
 * 注册表是「界面能改什么」的唯一闸门, 多一个少一个都是行为变化, 不该靠人眼 review。
 */

import {
    GROUPS,
    fieldSpec,
    groupSpec,
    parseBoolean,
} from '@/services/settings/registry';

/** 逐字抄自 registry.ts 的 16 个 key(顺序无关, 但一条都不能少)。 */
const EXPECTED_KEYS = [
    'verification.sms.enabled',
    'verification.sms.accessKeyId',
    'verification.sms.accessKeySecret',
    'verification.sms.signName',
    'verification.sms.templateCode',
    'verification.email.enabled',
    'verification.email.host',
    'verification.email.port',
    'verification.email.secure',
    'verification.email.user',
    'verification.email.password',
    'verification.email.from',
    'verification.code.ttlSeconds',
    'verification.code.cooldownSeconds',
    'verification.code.maxAttempts',
    'verification.code.dailyCap',
] as const;

const CODE_KEYS = [
    'verification.code.ttlSeconds',
    'verification.code.cooldownSeconds',
    'verification.code.maxAttempts',
    'verification.code.dailyCap',
] as const;

describe('settings/registry', () => {
    it('16 个 key 都能通过 fieldSpec 解析出来, 且 key/env/type 形状正确', () => {
        for (const key of EXPECTED_KEYS) {
            const spec = fieldSpec(key);
            expect(spec).toBeDefined();
            expect(spec?.key).toBe(key);
            expect(typeof spec?.env).toBe('string');
            expect((spec?.env ?? '').length).toBeGreaterThan(0);
            expect(['boolean', 'string', 'number', 'secret']).toContain(
                spec?.type,
            );
        }
    });

    it('注册表里正好这 16 个 key, 且没有重复', () => {
        const fields = GROUPS.flatMap((group) => group.fields);
        expect(fields).toHaveLength(16);
        expect(new Set(fields.map((field) => field.key)).size).toBe(16);
        expect(new Set(fields.map((field) => field.key))).toEqual(
            new Set(EXPECTED_KEYS),
        );
    });

    it('未知 key 返回 undefined(而不是悄悄造一个默认)', () => {
        expect(fieldSpec('nope')).toBeUndefined();
        expect(fieldSpec('verification.sms.nope')).toBeUndefined();
        expect(fieldSpec('')).toBeUndefined();
        expect(fieldSpec('verification.sms.enabled ')).toBeUndefined();
    });

    it('分组: verification 存在, 别的不存在', () => {
        const group = groupSpec('verification');
        expect(group).toBeDefined();
        expect(group?.id).toBe('verification');
        expect(group?.fields).toHaveLength(16);
        expect(groupSpec('nope')).toBeUndefined();
        expect(GROUPS).toHaveLength(1);
    });

    describe('boolean 校验器', () => {
        const spec = fieldSpec('verification.sms.enabled');

        it('认 true/false/1/0/yes/no/on/off(大小写与空白不敏感)', () => {
            for (const ok of [
                'true',
                'false',
                'TRUE',
                'False',
                '1',
                '0',
                'yes',
                'no',
                'on',
                'off',
                ' true ',
            ]) {
                expect(spec?.validate?.(ok)).toBeNull();
            }
        });

        it('拒绝别的字符串', () => {
            for (const bad of ['maybe', '', '2', 'tru', 'truthy', 'y']) {
                expect(spec?.validate?.(bad)).not.toBeNull();
            }
        });

        it('非 boolean 字段没有布尔校验器', () => {
            expect(fieldSpec('verification.sms.signName')?.type).toBe('string');
            expect(
                fieldSpec('verification.sms.signName')?.validate,
            ).toBeUndefined();
        });
    });

    describe('端口校验器', () => {
        const spec = fieldSpec('verification.email.port');

        it('1~65535 的整数放行', () => {
            for (const ok of ['1', '25', '465', '587', '65535', ' 465 ']) {
                expect(spec?.validate?.(ok)).toBeNull();
            }
        });

        it('0 / 70000 / abc / 负数都不行', () => {
            for (const bad of ['0', '70000', 'abc', '-1', '']) {
                expect(spec?.validate?.(bad)).not.toBeNull();
            }
        });

        it('小数 / 带尾巴的都不行(不能靠 parseInt 截断蒙混过关)', () => {
            for (const bad of ['465.5', '465abc', '6 5', '+465', '0x1d1']) {
                expect(spec?.validate?.(bad)).not.toBeNull();
            }
        });
    });

    describe('正整数校验器(码策略)', () => {
        it('ttl/cooldown/maxAttempts/dailyCap 都拒绝非正数与非数字', () => {
            for (const key of CODE_KEYS) {
                const spec = fieldSpec(key);
                expect(spec?.type).toBe('number');
                expect(spec?.validate?.('1')).toBeNull();
                expect(spec?.validate?.('300')).toBeNull();
                for (const bad of ['0', '-5', 'abc', '']) {
                    expect(spec?.validate?.(bad)).not.toBeNull();
                }
            }
        });

        it('小数不被接受', () => {
            for (const key of CODE_KEYS) {
                expect(fieldSpec(key)?.validate?.('3.5')).not.toBeNull();
            }
        });
    });

    describe('发信人校验器', () => {
        const spec = fieldSpec('verification.email.from');

        it('含 @ 就行(容忍 "名字 <addr>" 形式)', () => {
            expect(spec?.validate?.('no-reply@example.com')).toBeNull();
            expect(
                spec?.validate?.('Embodatahub <no-reply@example.com>'),
            ).toBeNull();
        });

        it('不含 @ 就拒绝', () => {
            expect(spec?.validate?.('nope')).not.toBeNull();
            expect(spec?.validate?.('')).not.toBeNull();
        });
    });

    describe('默认值', () => {
        it('开关默认关(短信/邮件都是 false)', () => {
            expect(fieldSpec('verification.sms.enabled')?.default).toBe('false');
            expect(fieldSpec('verification.email.enabled')?.default).toBe(
                'false',
            );
        });

        it('端口/码策略有默认值', () => {
            expect(fieldSpec('verification.email.port')?.default).toBe('465');
            expect(fieldSpec('verification.code.ttlSeconds')?.default).toBe(
                '300',
            );
            expect(
                fieldSpec('verification.code.cooldownSeconds')?.default,
            ).toBe('60');
            expect(fieldSpec('verification.code.maxAttempts')?.default).toBe(
                '5',
            );
            expect(fieldSpec('verification.code.dailyCap')?.default).toBe('10');
        });

        it('凭证/发信人这些「没填就是没配」的字段不给默认值', () => {
            for (const key of [
                'verification.sms.accessKeyId',
                'verification.sms.accessKeySecret',
                'verification.sms.signName',
                'verification.sms.templateCode',
                'verification.email.host',
                'verification.email.user',
                'verification.email.password',
                'verification.email.from',
            ]) {
                expect(fieldSpec(key)?.default).toBeUndefined();
            }
        });

        it('email.secure 故意不给默认值(取决于端口, 由 config.ts 现场推断)', () => {
            expect(fieldSpec('verification.email.secure')?.default).toBeUndefined();
        });
    });

    describe('parseBoolean 口径', () => {
        it('与 config.ts 的 flag() 同口径', () => {
            for (const on of ['true', '1', 'yes', 'on', 'TRUE', ' On ']) {
                expect(parseBoolean(on)).toBe(true);
            }
            for (const off of [
                'false',
                '0',
                'no',
                'off',
                '',
                'nope',
                '2',
            ]) {
                expect(parseBoolean(off)).toBe(false);
            }
        });
    });

    it('ALIYUN_SMS_ENDPOINT 故意不注册 —— 不给界面「让后端带 AK/SK 请求任意 URL」的口子', () => {
        expect(fieldSpec('verification.sms.endpoint')).toBeUndefined();
        const fields = GROUPS.flatMap((group) => group.fields);
        expect(fields.some((field) => field.env === 'ALIYUN_SMS_ENDPOINT')).toBe(
            false,
        );
        expect(fields.some((field) => /endpoint/i.test(field.key))).toBe(false);
    });
});
