/**
 * 验证码的签发与校验(注册 / 登录共用)。
 *
 * 存储放 Redis(配置复用 backend-common 的 redis const), key 一律带 `vcode:` 前缀和 TTL,
 * 不碰别的键。几个刻意为之的点:
 *
 * - **不存明文验证码**, 存 sha256(code:channel:target:purpose)。Redis 里看到的是摘要,
 *   泄了也换不来一个能用的码; 比对用 timingSafeEqual。
 * - **发送失败就地把码删掉**。否则会出现「没收到但库里有个有效码」的状态 —— 用户重试时
 *   冷却期已过, 而旧码还在, 等于窗口被白白拉长。
 * - **冷却期只在发送成功后开始计**。失败还把用户锁 60 秒是最招骂的行为。
 * - **Redis 不可用一律 fail closed**(503), 绝不放行。
 */

import { createHash, randomInt, timingSafeEqual } from 'node:crypto';

import {
    HttpException,
    HttpStatus,
    Injectable,
    Logger,
    ServiceUnavailableException,
} from '@nestjs/common';
import { redis as redisOptions } from '@rslstudio/backend-common/consts';
import { Redis } from 'ioredis';

import { sendSmsCode } from './aliyun-sms.client';
import { codePolicy, smsConfig, smtpConfig } from './config';
import { normalizePhone } from './phone';
import { sendMail } from './smtp.client';

export type Channel = 'sms' | 'email';
export type Purpose = 'register' | 'login';

/** 等 Redis 就绪的上限。超过就当作不可用(fail closed), 不让请求挂在这儿。 */
const REDIS_READY_TIMEOUT_MS = 2000;

/** 管理员「测试发送」的冷却(按管理员算, 不按目标)。 */
const TEST_SEND_COOLDOWN_SECONDS = 60;

export const CHANNELS: readonly Channel[] = ['sms', 'email'];
export const PURPOSES: readonly Purpose[] = ['register', 'login'];

/** 把用户输入的目标统一成入库/比对用的规范形式; 不合法返回 null。 */
export function normalizeTarget(channel: Channel, raw: string): string | null {
    if (channel === 'sms') {
        return normalizePhone(raw);
    }
    const email = (raw ?? '').trim().toLowerCase();
    return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email) ? email : null;
}

@Injectable()
export class VerificationService {
    private readonly logger = new Logger(VerificationService.name);
    private client: Redis | null = null;

    /** 惰性建连: 开关关着的时候不该白白开一条 Redis 连接。 */
    private redis(): Redis {
        if (!this.client) {
            this.client = new Redis({
                host: redisOptions.host,
                port: redisOptions.port,
                // 关掉离线队列: Redis 挂了就立刻报错, 而不是把请求挂在队列里等重连。
                enableOfflineQueue: false,
                maxRetriesPerRequest: 1,
                retryStrategy: (attempt) => Math.min(attempt * 200, 5000),
            });
            // ioredis 的 'error' 事件没人接会直接把进程打挂, 必须接住。
            this.client.on('error', (error: Error) => {
                this.logger.warn(`验证码 Redis 连接异常: ${error.message}`);
            });
        }
        return this.client;
    }

    private async ready(): Promise<Redis> {
        const client = this.redis();
        try {
            // 必须显式等一次就绪: 连接建好之前连 `ping` 都发不出去 ——
            // enableOfflineQueue 关着的时候, 就绪前的命令会被直接拒掉
            // ("Stream isn't writeable and enableOfflineQueue options is false")。
            // 不管这一步的话, 后端每次重启后的**第一条**验证码请求都会回 503。
            if (client.status !== 'ready') {
                await VerificationService.awaitReady(client);
            }
            await client.ping();
        } catch {
            throw new ServiceUnavailableException('验证码服务暂不可用');
        }
        return client;
    }

    /** 等到 'ready'(或失败/超时)。并发调用各挂各的监听, 互不影响。 */
    private static awaitReady(client: Redis): Promise<void> {
        return new Promise<void>((resolve, reject) => {
            let timer: ReturnType<typeof setTimeout> | null = null;
            const finish = (): void => {
                if (timer !== null) clearTimeout(timer);
                client.off('ready', onReady);
                client.off('error', onFailed);
                client.off('end', onFailed);
            };
            const onReady = (): void => {
                finish();
                resolve();
            };
            const onFailed = (): void => {
                finish();
                reject(new Error('Redis 未就绪'));
            };
            client.once('ready', onReady);
            client.once('error', onFailed);
            client.once('end', onFailed);

            // 刚查完 status 到这里之间就绪的话, 'ready' 不会再触发一次。
            if (client.status === 'ready') {
                finish();
                resolve();
                return;
            }
            timer = setTimeout(() => {
                finish();
                reject(new Error('Redis 连接超时'));
            }, REDIS_READY_TIMEOUT_MS);
        });
    }

    private static codeKey(purpose: Purpose, channel: Channel, target: string): string {
        return `vcode:${purpose}:${channel}:${target}`;
    }

    private static attemptKey(purpose: Purpose, channel: Channel, target: string): string {
        return `${VerificationService.codeKey(purpose, channel, target)}:attempts`;
    }

    private static cooldownKey(target: string): string {
        return `vcode:cd:${target}`;
    }

    private static dailyKey(target: string): string {
        return `vcode:daily:${target}`;
    }

    private static hash(code: string, purpose: Purpose, channel: Channel, target: string): string {
        return createHash('sha256')
            .update(`${code}:${channel}:${target}:${purpose}`, 'utf8')
            .digest('hex');
    }

    /** 这个通道现在能不能用(开关开 + 凭证齐)。 */
    channelAvailable(channel: Channel): boolean {
        return channel === 'sms' ? smsConfig() !== null : smtpConfig() !== null;
    }

    /** 两个通道的错误形状不一样, 在这里统一成 {ok, detail} 再交给调用方。 */
    private async deliver(
        channel: Channel,
        target: string,
        code: string,
        ttlSeconds: number,
        requireEnabled = true,
    ): Promise<{ ok: boolean; detail: string }> {
        if (channel === 'sms') {
            const config = smsConfig(requireEnabled);
            if (!config) {
                throw new ServiceUnavailableException(
                    requireEnabled ? '短信通道未启用' : '短信凭证不完整，无法测试',
                );
            }
            const result = await sendSmsCode(config, target, code);
            return {
                ok: result.ok,
                detail: [result.code, result.message].filter(Boolean).join(' '),
            };
        }
        const config = smtpConfig(requireEnabled);
        if (!config) {
            throw new ServiceUnavailableException(
                requireEnabled ? '邮箱通道未启用' : '邮箱凭证不完整，无法测试',
            );
        }
        const minutes = Math.max(1, Math.round(ttlSeconds / 60));
        const result = await sendMail(config, {
            to: target,
            subject: 'Embodatahub 验证码',
            text: `您的验证码是 ${code}，${String(minutes)} 分钟内有效。请勿转告他人。`,
        });
        return { ok: result.ok, detail: result.message ?? '' };
    }

    /** 签发并发送。成功返回冷却秒数; 限流/通道未开/发送失败都会抛 HTTP 异常。 */
    async issue(
        purpose: Purpose,
        channel: Channel,
        target: string,
    ): Promise<{ cooldownSeconds: number }> {
        const client = await this.ready();
        const policy = codePolicy();

        // SET NX 一步同时完成「查冷却」和「占冷却」, 不会有并发窗口。
        const claimed = await client.set(
            VerificationService.cooldownKey(target),
            '1',
            'EX',
            policy.cooldownSeconds,
            'NX',
        );
        if (claimed === null) {
            throw new HttpException(
                '验证码发送过于频繁，请稍后再试',
                HttpStatus.TOO_MANY_REQUESTS,
            );
        }

        try {
            const daily = await client.incr(VerificationService.dailyKey(target));
            if (daily === 1) {
                await client.expire(VerificationService.dailyKey(target), 86_400);
            }
            if (daily > policy.dailyCap) {
                throw new HttpException(
                    '今日验证码发送次数已达上限，请明天再试',
                    HttpStatus.TOO_MANY_REQUESTS,
                );
            }

            const code = String(randomInt(100_000, 1_000_000));
            const key = VerificationService.codeKey(purpose, channel, target);
            await client.set(
                key,
                VerificationService.hash(code, purpose, channel, target),
                'EX',
                policy.ttlSeconds,
            );

            const result = await this.deliver(channel, target, code, policy.ttlSeconds);
            if (!result.ok) {
                this.logger.warn(
                    `验证码发送失败 channel=${channel} ${result.detail}`,
                );
                throw new HttpException(
                    '验证码发送失败，请稍后重试',
                    HttpStatus.BAD_GATEWAY,
                );
            }
            return { cooldownSeconds: policy.cooldownSeconds };
        } catch (error) {
            // 任何失败路径都要退掉码和冷却键: 没发出去的码是「看不见但有效」的窗口,
            // 而拿一次超额/失败请求把用户锁 60 秒是最招骂的行为。
            await client.del(
                VerificationService.codeKey(purpose, channel, target),
                VerificationService.cooldownKey(target),
            );
            throw error;
        }
    }

    /**
     * 管理员在设置页点「测试发送」时走这条: 真的发一条, 但**不签发**验证码。
     *
     * 刻意不复用 `issue()` —— 那会在 Redis 里留下一个「管理员没看见、但确实有效」的验证码,
     * 而测试的目的只是验证签名/模板/发信地址通不通。
     *
     * 冷却只在**发送成功**后才占住(和 `issue()` 同一个道理): 凭证填错时管理员需要立刻改了
     * 再试, 拿一次失败把他锁 60 秒最招骂; 而发失败本身也刷不出短信。
     */
    async testSend(
        channel: Channel,
        target: string,
        actorUuid: string,
    ): Promise<{ ok: boolean; detail: string }> {
        const client = await this.ready();
        const key = `vcode:test:${actorUuid}`;

        const claimed = await client.set(
            key,
            '1',
            'EX',
            TEST_SEND_COOLDOWN_SECONDS,
            'NX',
        );
        if (claimed === null) {
            throw new HttpException(
                '测试发送过于频繁，请稍后再试',
                HttpStatus.TOO_MANY_REQUESTS,
            );
        }

        const code = String(randomInt(100_000, 1_000_000));
        try {
            const result = await this.deliver(
                channel,
                target,
                code,
                codePolicy().ttlSeconds,
                // 允许在开关打开之前测试 —— 先验通再启用才是正常顺序
                false,
            );
            if (!result.ok) {
                await client.del(key);
            }
            return result;
        } catch (error) {
            await client.del(key);
            throw error;
        }
    }

    /** 校验验证码。成功即销毁(一次性); 连续错超上限也销毁, 逼用户重新要码。 */
    async verify(
        purpose: Purpose,
        channel: Channel,
        target: string,
        code: string,
    ): Promise<boolean> {
        const client = await this.ready();
        const policy = codePolicy();
        const key = VerificationService.codeKey(purpose, channel, target);

        const stored = await client.get(key);
        if (!stored) {
            return false;
        }

        const given = Buffer.from(
            VerificationService.hash(code.trim(), purpose, channel, target),
            'utf8',
        );
        const expected = Buffer.from(stored, 'utf8');
        if (given.length === expected.length && timingSafeEqual(given, expected)) {
            await client.del(key, VerificationService.attemptKey(purpose, channel, target));
            return true;
        }

        const attemptKey = VerificationService.attemptKey(purpose, channel, target);
        const attempts = await client.incr(attemptKey);
        if (attempts === 1) {
            await client.expire(attemptKey, policy.ttlSeconds);
        }
        if (attempts >= policy.maxAttempts) {
            await client.del(key, attemptKey);
        }
        return false;
    }

    async onModuleDestroy(): Promise<void> {
        if (this.client) {
            try {
                await this.client.quit();
            } catch {
                this.client.disconnect();
            }
            this.client = null;
        }
    }
}
