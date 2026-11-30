/**
 * 验证码通道的开关与凭证。
 *
 * 来源分三层, **界面优先、`.env` 兜底**: 数据库(管理员在设置页填的) → 环境变量 →
 * 默认值。取值一律走 `settings/settings.service.ts` 的同步缓存, 所以本文件保持同步签名
 * —— 上一件事里的 `channelAvailable()` 和 `/auth/available-providers` 因此零改动。
 *
 * 刻意不放进 backend-common/environment.ts: 那边的 getter 缺变量会直接 throw, 且它被
 * queueConsumer 共用 —— 而这里的口径必须是「缺变量 = 通道关闭」。原因是阿里云短信的签名
 * 和模板要过审, 代码要先上线、开关后开: 凭证没配的时候后端必须照常起来。
 *
 * 对外的可用性一律以 smsAvailable() / emailAvailable() 为准, 它们是「开关开了 **且** 凭证齐了」,
 * 而不是单看开关 —— 否则前端会显示一个点了必然失败的死表单。
 */

import { parseBoolean } from '@/services/settings/registry';
import { readSetting } from '@/services/settings/settings.service';

export interface SmsConfig {
    accessKeyId: string;
    accessKeySecret: string;
    signName: string;
    templateCode: string;
    endpoint: string;
}

export interface SmtpConfig {
    host: string;
    port: number;
    secure: boolean;
    user: string;
    password: string;
    from: string;
}

export interface CodePolicy {
    ttlSeconds: number;
    cooldownSeconds: number;
    maxAttempts: number;
    dailyCap: number;
}

const DEFAULT_SMS_ENDPOINT = 'https://dysmsapi.aliyuncs.com';
const DEFAULT_SMTP_PORT = 465;

function flag(key: string, fallback = false): boolean {
    // 拿到空串只可能是「库、.env、注册表默认值三处都没有」——这时才轮到调用方的动态兜底
    // (只有 SMTP_SECURE 用到: 它的默认值取决于端口)。其余情况的默认值由注册表给。
    const { value } = readSetting(key);
    return value === '' ? fallback : parseBoolean(value);
}

function text(key: string): string {
    return readSetting(key).value;
}

function positiveInteger(key: string, fallback: number): number {
    const parsed = Number.parseInt(text(key), 10);
    return Number.isSafeInteger(parsed) && parsed > 0 ? parsed : fallback;
}

/**
 * 只从 `.env` 读, 故意**不走设置层**: 这个端点是给测试留的缝, 一旦管理员能在界面上改,
 * 就等于让他把带着 AK/SK 的请求指到任意 URL。它不对界面开放。
 */
function envOnly(name: string): string {
    return (process.env[name] ?? '').trim();
}

/**
 * 短信配置; 开关关着或凭证不全返回 null(= 通道不可用)。
 *
 * `requireEnabled=false` 只给管理员的「测试发送」用: 正确的工作流是先填凭证、测通了
 * 再打开开关, 所以测试那一步不能反过来被开关挡住。凭证不全时依然返回 null。
 */
export function smsConfig(requireEnabled = true): SmsConfig | null {
    if (requireEnabled && !flag('verification.sms.enabled')) {
        return null;
    }
    const accessKeyId = text('verification.sms.accessKeyId');
    const accessKeySecret = text('verification.sms.accessKeySecret');
    const signName = text('verification.sms.signName');
    const templateCode = text('verification.sms.templateCode');
    if (!accessKeyId || !accessKeySecret || !signName || !templateCode) {
        return null;
    }
    return {
        accessKeyId,
        accessKeySecret,
        signName,
        templateCode,
        // 可覆盖是为了留个测试缝: 指到本地桩就能断言发出去的签名和参数, 不用真发短信。
        endpoint: envOnly('ALIYUN_SMS_ENDPOINT') || DEFAULT_SMS_ENDPOINT,
    };
}

/** 邮箱配置; 开关关着或缺少 host/from 返回 null(= 通道不可用)。语义同 `smsConfig`。 */
export function smtpConfig(requireEnabled = true): SmtpConfig | null {
    if (requireEnabled && !flag('verification.email.enabled')) {
        return null;
    }
    const host = text('verification.email.host');
    const from = text('verification.email.from');
    if (!host || !from) {
        return null;
    }
    const port = positiveInteger('verification.email.port', DEFAULT_SMTP_PORT);
    return {
        host,
        port,
        secure: flag('verification.email.secure', port === 465),
        user: text('verification.email.user'),
        password: text('verification.email.password'),
        from,
    };
}

export function codePolicy(): CodePolicy {
    return {
        ttlSeconds: positiveInteger('verification.code.ttlSeconds', 300),
        cooldownSeconds: positiveInteger(
            'verification.code.cooldownSeconds',
            60,
        ),
        maxAttempts: positiveInteger('verification.code.maxAttempts', 5),
        dailyCap: positiveInteger('verification.code.dailyCap', 10),
    };
}

export const smsAvailable = (): boolean => smsConfig() !== null;
export const emailAvailable = (): boolean => smtpConfig() !== null;
