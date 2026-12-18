/**
 * VerificationService 的行为: 存什么、限什么、失败时怎么收尾。
 *
 * 对着**真的本地 Redis** 跑 —— 这里的正确性有一半在 key 的生命周期上(TTL、冷却、
 * 一次性销毁), 拿内存 map 顶掉 Redis 就等于把被测的东西换掉了。所有测试目标都带
 * 一个本次运行独有的后缀, 跑完按后缀扫一遍删掉, 不碰别人的键。
 *
 * 发送通道用 jest.mock 顶掉: 这一层要验的是「发失败时怎么收尾」, 不需要真发。
 * 真实 HTTP/SMTP 的一路见 auth-code.e2e.test.ts。
 */

import { createHash } from 'node:crypto';

import { HttpException, ServiceUnavailableException } from '@nestjs/common';
import { Redis } from 'ioredis';

import { sendSmsCode } from '@/services/verification/aliyun-sms.client';
import { sendMail } from '@/services/verification/smtp.client';
import {
    normalizeTarget,
    VerificationService,
} from '@/services/verification/verification.service';

jest.mock('@/services/verification/aliyun-sms.client');
jest.mock('@/services/verification/smtp.client');

const mockedSms = jest.mocked(sendSmsCode);
const mockedMail = jest.mocked(sendMail);

const RUN = Date.now().toString(36);
let counter = 0;
const usedTargets: string[] = [];

/** 每个目标都唯一, 免得冷却/当日计数从一个测试串到另一个。 */
const nextPhone = (): string => {
    counter += 1;
    const tail = `${String(Date.now()).slice(-6)}${String(counter).padStart(3, '0')}`;
    return `+8613${tail}`;
};

const nextEmail = (): string => {
    counter += 1;
    return `vcode-${RUN}-${String(counter)}@example.com`;
};

const remember = (target: string): string => {
    usedTargets.push(target);
    return target;
};

/** 与实现独立算一遍摘要, 免得「实现和测试同错」。 */
const digest = (
    code: string,
    purpose: string,
    channel: string,
    target: string,
): string =>
    createHash('sha256')
        .update(`${code}:${channel}:${target}:${purpose}`, 'utf8')
        .digest('hex');

const codeKey = (purpose: string, channel: string, target: string): string =>
    `vcode:${purpose}:${channel}:${target}`;

const cdKey = (target: string): string => `vcode:cd:${target}`;
const dailyKey = (target: string): string => `vcode:daily:${target}`;

const SMS_ENV: Record<string, string> = {
    AUTH_SMS_ENABLED: 'true',
    ALIYUN_ACCESS_KEY_ID: 'testid',
    ALIYUN_ACCESS_KEY_SECRET: 'testsecret',
    ALIYUN_SMS_SIGN_NAME: '测试签名',
    ALIYUN_SMS_TEMPLATE_CODE: 'SMS_123456789',
    ALIYUN_SMS_ENDPOINT: 'http://127.0.0.1:1',
};

const EMAIL_ENV: Record<string, string> = {
    AUTH_EMAIL_CODE_ENABLED: 'true',
    SMTP_HOST: '127.0.0.1',
    SMTP_PORT: '2525',
    SMTP_FROM: 'Embodatahub <no-reply@example.com>',
};

const touchedEnvironment = new Set([
    ...Object.keys(SMS_ENV),
    ...Object.keys(EMAIL_ENV),
    'AUTH_CODE_DAILY_CAP',
    'AUTH_CODE_MAX_ATTEMPTS',
]);

/** 最近一次「发出去」的验证码 —— 从被 mock 的发送函数里抓回来。 */
const codes: string[] = [];

describe('VerificationService', () => {
    let service: VerificationService;
    let client: Redis;

    beforeAll(() => {
        mockedSms.mockImplementation((_config, _phone, code) => {
            codes.push(code);
            return Promise.resolve({ ok: true });
        });
        mockedMail.mockImplementation((_config, message) => {
            const match = /(\d{6})/.exec(message.text);
            if (match) codes.push(match[1]);
            return Promise.resolve({ ok: true });
        });
    });

    beforeEach(async () => {
        for (const [key, value] of Object.entries({ ...SMS_ENV, ...EMAIL_ENV })) {
            process.env[key] = value;
        }
        delete process.env.AUTH_CODE_DAILY_CAP;
        delete process.env.AUTH_CODE_MAX_ATTEMPTS;
        codes.length = 0;
        service = new VerificationService();
        // 断言用的连接不关离线队列: 这里只想发命令, 不想在冷连接上被拒。
        client = new Redis({ host: process.env.REDIS_HOST ?? 'localhost', port: 6379 });
        client.on('error', () => {});
        await client.ping();
    });

    afterEach(async () => {
        await service.onModuleDestroy();
    });

    afterAll(async () => {
        // 只删带本次 RUN 后缀的键; `vcode:*` 前缀是本模块独有的, 但别人的键里也不会
        // 出现我们的 RUN, 所以这个过滤是安全的。
        const keys = await client.keys('vcode:*');
        const mine = keys.filter((key) =>
            usedTargets.some((target) => key.includes(target)),
        );
        if (mine.length > 0) await client.del(...mine);
        await client.quit();
        for (const key of touchedEnvironment) delete process.env[key];
    });

    describe('normalizeTarget', () => {
        it('手机号归一化到 E.164 并拒绝非法号', () => {
            expect(normalizeTarget('sms', '13812345678')).toBe('+8613812345678');
            expect(normalizeTarget('sms', '138 1234 5678')).toBe('+8613812345678');
            expect(normalizeTarget('sms', '12812345678')).toBeNull();
            expect(normalizeTarget('sms', '')).toBeNull();
        });

        it('邮箱去空白转小写, 并拒绝没有 @ 的串', () => {
            expect(normalizeTarget('email', '  User@Example.COM ')).toBe(
                'user@example.com',
            );
            expect(normalizeTarget('email', 'not-an-email')).toBeNull();
            expect(normalizeTarget('email', 'a@b')).toBeNull();
        });
    });

    describe('channelAvailable', () => {
        it('跟着开关走', () => {
            expect(service.channelAvailable('sms')).toBe(true);
            expect(service.channelAvailable('email')).toBe(true);

            delete process.env.AUTH_SMS_ENABLED;
            expect(service.channelAvailable('sms')).toBe(false);
            expect(service.channelAvailable('email')).toBe(true);
        });

        it('开关开着但凭证不齐也算不可用(不给前端一个点了必失败的表单)', () => {
            delete process.env.ALIYUN_SMS_SIGN_NAME;
            expect(service.channelAvailable('sms')).toBe(false);
        });
    });

    describe('issue', () => {
        it('存的是摘要不是明文, 且摘要的拼法是 code:channel:target:purpose', async () => {
            const target = remember(nextPhone());
            const { cooldownSeconds } = await service.issue('register', 'sms', target);
            expect(cooldownSeconds).toBe(60);
            expect(codes).toHaveLength(1);

            const stored = await client.get(codeKey('register', 'sms', target));
            expect(stored).not.toBeNull();
            expect(stored).not.toBe(codes[0]);
            expect(stored).toMatch(/^[0-9a-f]{64}$/);
            expect(stored).toBe(digest(codes[0], 'register', 'sms', target));
        });

        it('码和冷却键都有 TTL, 不会留下永久键', async () => {
            const target = remember(nextPhone());
            await service.issue('register', 'sms', target);

            const codeTtl = await client.ttl(codeKey('register', 'sms', target));
            const cdTtl = await client.ttl(cdKey(target));
            expect(codeTtl).toBeGreaterThan(0);
            expect(codeTtl).toBeLessThanOrEqual(300);
            expect(cdTtl).toBeGreaterThan(0);
            expect(cdTtl).toBeLessThanOrEqual(60);
        });

        it('冷却期内再发就是 429, 且旧码不受影响', async () => {
            const target = remember(nextPhone());
            await service.issue('register', 'sms', target);
            const before = await client.get(codeKey('register', 'sms', target));

            await expect(
                service.issue('register', 'sms', target),
            ).rejects.toMatchObject({ status: 429 });

            expect(await client.get(codeKey('register', 'sms', target))).toBe(before);
            // 第二次没发出去, 所以只该有一次投递
            expect(codes).toHaveLength(1);
        });

        it('超过当日上限就是 429(即使冷却已过)', async () => {
            const target = remember(nextPhone());
            process.env.AUTH_CODE_DAILY_CAP = '3';
            await client.set(dailyKey(target), '3', 'EX', 86_400);

            await expect(
                service.issue('register', 'sms', target),
            ).rejects.toMatchObject({ status: 429 });
            expect(codes).toHaveLength(0);
        });

        it('发送失败时回 502, 并且当场退掉码和冷却键(不把用户锁 60 秒)', async () => {
            const target = remember(nextPhone());
            mockedSms.mockImplementationOnce(() =>
                Promise.resolve({ ok: false, code: 'isv.SMS_SIGNATURE_ILLEGAL', message: '签名不合法' }),
            );

            await expect(service.issue('register', 'sms', target)).rejects.toMatchObject({
                status: 502,
            });

            // 这条断言才是重点: 没发出去的码不能留着(那是个「看不见但有效」的窗口),
            // 冷却键也必须退掉, 否则重试会被自己上一次的失败挡住。
            expect(await client.get(codeKey('register', 'sms', target))).toBeNull();
            expect(await client.get(cdKey(target))).toBeNull();
        });

        it('通道没开时 503, 且不留下任何键', async () => {
            const target = remember(nextPhone());
            delete process.env.AUTH_SMS_ENABLED;

            await expect(service.issue('register', 'sms', target)).rejects.toBeInstanceOf(
                ServiceUnavailableException,
            );
            expect(await client.get(cdKey(target))).toBeNull();
        });

        it('邮箱通道走 SMTP, 正文里带着码', async () => {
            const target = remember(nextEmail());
            await service.issue('register', 'email', target);

            expect(mockedMail).toHaveBeenCalledTimes(1);
            const message = mockedMail.mock.calls[0][1];
            expect(message.to).toBe(target);
            expect(message.text).toContain(codes[0]);
        });
    });

    describe('verify', () => {
        it('没签发过的目标直接为假', async () => {
            expect(
                await service.verify('login', 'sms', remember(nextPhone()), '123456'),
            ).toBe(false);
        });

        it('码不对时为假并累计尝试次数, 码对时为真且一次性销毁', async () => {
            const target = remember(nextPhone());
            await service.issue('register', 'sms', target);
            const code = codes[0];

            expect(await service.verify('register', 'sms', target, '000000')).toBe(false);
            expect(await client.get(`${codeKey('register', 'sms', target)}:attempts`)).toBe('1');

            expect(await service.verify('register', 'sms', target, code)).toBe(true);
            // 一次性: 同一个码不能再用第二次
            expect(await service.verify('register', 'sms', target, code)).toBe(false);
            expect(await client.get(codeKey('register', 'sms', target))).toBeNull();
        });

        it('两侧空格不影响(用户从短信里复制粘贴常带空格)', async () => {
            const target = remember(nextPhone());
            await service.issue('register', 'sms', target);
            expect(
                await service.verify('register', 'sms', target, ` ${codes[0]} `),
            ).toBe(true);
        });

        it('连错到上限就把码删掉, 逼用户重新要一个', async () => {
            const target = remember(nextPhone());
            process.env.AUTH_CODE_MAX_ATTEMPTS = '3';
            await service.issue('register', 'sms', target);
            const code = codes[0];

            expect(await service.verify('register', 'sms', target, '111111')).toBe(false);
            expect(await service.verify('register', 'sms', target, '222222')).toBe(false);
            // 第三次错: 到上限, 码该没了
            expect(await service.verify('register', 'sms', target, '333333')).toBe(false);
            expect(await client.get(codeKey('register', 'sms', target))).toBeNull();

            // 于是即使拿对码也进不去 —— 必须重新签发
            expect(await service.verify('register', 'sms', target, code)).toBe(false);
        });

        it('不同用途的码不通用', async () => {
            const target = remember(nextPhone());
            await service.issue('register', 'sms', target);
            expect(await service.verify('login', 'sms', target, codes[0])).toBe(false);
        });

        it('不同目标的码不通用', async () => {
            const first = remember(nextPhone());
            const second = remember(nextPhone());
            await service.issue('register', 'sms', first);
            expect(await service.verify('register', 'sms', second, codes[0])).toBe(false);
        });
    });

    describe('Redis 不可用', () => {
        it('fail closed: 发不出去也校验不了, 一律 503', async () => {
            const broken = new VerificationService();
            // 白盒: 把惰性连接换成一个指向死端口的客户端, 且不重连。
            const dead = new Redis({
                host: '127.0.0.1',
                port: 1,
                enableOfflineQueue: false,
                maxRetriesPerRequest: 1,
                retryStrategy: () => null,
            });
            dead.on('error', () => {});
            (broken as unknown as { client: Redis }).client = dead;

            await expect(
                broken.issue('register', 'sms', remember(nextPhone())),
            ).rejects.toBeInstanceOf(ServiceUnavailableException);
            await expect(
                broken.verify('register', 'sms', remember(nextPhone()), '123456'),
            ).rejects.toBeInstanceOf(ServiceUnavailableException);

            dead.disconnect();
            await broken.onModuleDestroy();
        });
    });

    it('429 用的是带状态码的 HttpException', async () => {
        const target = remember(nextPhone());
        await service.issue('register', 'sms', target);
        const error = await service
            .issue('register', 'sms', target)
            .then(() => null)
            .catch((error_: unknown) => error_);
        expect(error).toBeInstanceOf(HttpException);
        expect((error as HttpException).getStatus()).toBe(429);
    });
});
