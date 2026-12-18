/**
 * 阿里云短信(Dysmsapi SendSms)客户端 —— 手写 RPC 签名, 不引 SDK。
 *
 * 为什么手写: 仓库里没有 @alicloud/* 也没装 nodemailer, 而 rslstudio 这个仓禁止跑
 * `pnpm install`(会动线上 node_modules)。阿里云这个 RPC 口就是「GET + HMAC-SHA1 签名」,
 * 用 node:crypto 加全局 fetch 足够, 不需要为了拼个签名拉一整个 SDK 进来。
 *
 * 签名口径(官方文档 "RPC 调用机制"):
 *   1. 公共参数 + 业务参数合并, 按 key 排序后用 `k=v` 拼成规范化查询串
 *   2. StringToSign = "GET&%2F&" + percentEncode(规范化查询串)
 *   3. Signature = base64(HMAC-SHA1(accessKeySecret + "&", StringToSign))
 * percentEncode 在 encodeURIComponent 之上还要把 + → %20、* → %2A、%7E → ~ 这三个补正。
 *
 * 任何失败都收敛成 {ok:false}, 绝不把网络/解析异常抛进请求链路。
 */

import { createHmac, randomUUID } from 'node:crypto';

import type { SmsConfig } from './config';

const API_VERSION = '2017-05-25';
const API_ACTION = 'SendSms';
const REGION_ID = 'cn-hangzhou';
const SIGNATURE_METHOD = 'HMAC-SHA1';
const SIGNATURE_VERSION = '1.0';
const REQUEST_TIMEOUT_MS = 5000;

export interface SmsSendResult {
    ok: boolean;
    /** 阿里云的错误码, 例如 isv.SMS_SIGNATURE_ILLEGAL */
    code?: string;
    message?: string;
}

function percentEncode(value: string): string {
    return encodeURIComponent(value)
        .replaceAll('+', '%20')
        .replaceAll('*', '%2A')
        .replaceAll('%7E', '~');
}

/** 阿里云要求 UTC 且形如 2026-09-27T12:00:00Z(不带毫秒)。 */
function utcTimestamp(): string {
    return new Date().toISOString().replace(/\.\d{3}Z$/, 'Z');
}

/**
 * 算出 RPC 签名。抽成导出函数是为了能单测: 固定输入应当得到固定签名。
 */
export function signRpcRequest(
    params: Record<string, string>,
    accessKeySecret: string,
    httpMethod = 'GET',
): string {
    const canonicalized = Object.keys(params)
        .sort()
        .map((key) => `${percentEncode(key)}=${percentEncode(params[key])}`)
        .join('&');
    const stringToSign = `${httpMethod}&${percentEncode('/')}&${percentEncode(canonicalized)}`;
    return createHmac('sha1', `${accessKeySecret}&`)
        .update(stringToSign, 'utf8')
        .digest('base64');
}

export async function sendSmsCode(
    config: SmsConfig,
    phone: string,
    code: string,
): Promise<SmsSendResult> {
    const params: Record<string, string> = {
        Format: 'JSON',
        Version: API_VERSION,
        AccessKeyId: config.accessKeyId,
        SignatureMethod: SIGNATURE_METHOD,
        SignatureVersion: SIGNATURE_VERSION,
        SignatureNonce: randomUUID(),
        Timestamp: utcTimestamp(),
        Action: API_ACTION,
        RegionId: REGION_ID,
        PhoneNumbers: phone,
        SignName: config.signName,
        TemplateCode: config.templateCode,
        TemplateParam: JSON.stringify({ code }),
    };
    params.Signature = signRpcRequest(params, config.accessKeySecret);

    try {
        const response = await fetch(
            `${config.endpoint}?${new URLSearchParams(params).toString()}`,
            { method: 'GET', signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS) },
        );
        const body: unknown = await response.json().catch(() => ({}));
        const payload = (body ?? {}) as { Code?: string; Message?: string };
        if (!response.ok || payload.Code !== 'OK') {
            return {
                ok: false,
                code: payload.Code ?? `HTTP_${String(response.status)}`,
                message: payload.Message ?? '',
            };
        }
        return { ok: true };
    } catch (error) {
        return {
            ok: false,
            message: error instanceof Error ? error.message : String(error),
        };
    }
}
