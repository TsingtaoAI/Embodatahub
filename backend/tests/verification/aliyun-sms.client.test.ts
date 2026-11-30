/**
 * 阿里云短信客户端的签名与请求形状。
 *
 * 签名用的是**独立参照实现**: 下面 `referenceSign` 是照着官方文档另写的一份, 不调用 src;
 * 另外两个 golden 是用 Python 的 hmac/urllib 算出来的 —— 跨语言对照, 才不至于把
 * "实现和测试同错"当成通过。
 */

import { createHmac } from 'node:crypto';
import { createServer, type Server } from 'node:http';
import type { AddressInfo } from 'node:net';

import { sendSmsCode, signRpcRequest } from '@/services/verification/aliyun-sms.client';
import type { SmsConfig } from '@/services/verification/config';

const PE_SAFE = /[A-Za-z0-9\-_.!~*'()]/;

/** encodeURIComponent 之上补三个阿里云要求的例外。 */
const referencePercentEncode = (value: string): string => {
    let out = '';
    for (const char of value) {
        if (PE_SAFE.test(char)) {
            out += char;
        } else {
            out += Array.from(Buffer.from(char, 'utf8'))
                .map((byte) => `%${byte.toString(16).toUpperCase().padStart(2, '0')}`)
                .join('');
        }
    }
    return out.replace(/\*/g, '%2A').replace(/\+/g, '%20');
};

const referenceSign = (
    params: Record<string, string>,
    secret: string,
    method = 'GET',
): string => {
    const canonical = Object.keys(params)
        .sort()
        .map((k) => `${referencePercentEncode(k)}=${referencePercentEncode(params[k])}`)
        .join('&');
    const stringToSign = `${method}&${referencePercentEncode('/')}&${referencePercentEncode(canonical)}`;
    return createHmac('sha1', `${secret}&`).update(stringToSign, 'utf8').digest('base64');
};

const FIXED_PARAMS: Record<string, string> = {
    AccessKeyId: 'testid',
    Action: 'SendSms',
    Format: 'JSON',
    PhoneNumbers: '+8613812345678',
    RegionId: 'cn-hangzhou',
    SignName: '测试签名',
    SignatureMethod: 'HMAC-SHA1',
    SignatureNonce: 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
    SignatureVersion: '1.0',
    TemplateCode: 'SMS_123456789',
    TemplateParam: '{"code":"1234"}',
    Timestamp: '2026-09-27T12:00:00Z',
    Version: '2017-05-25',
};

describe('signRpcRequest', () => {
    it('与 Python 参照实现算出的 golden 一致', () => {
        expect(signRpcRequest(FIXED_PARAMS, 'testsecret')).toBe(
            'yKk4Tn+SKkVir6bFRmUntesoAw4=',
        );
    });

    it('特殊字符(~*+/?=)的百分号编码与 golden 一致', () => {
        const params = { SignName: '~*+ a/b?c=d', TemplateParam: '{"code":"000000"}' };
        expect(signRpcRequest(params, 'secret&with&amps')).toBe(
            'GqalhCtyNOpBBWtYU5aJCiyz9FE=',
        );
    });

    it('与独立参照实现逐参数一致(含中文与 JSON)', () => {
        expect(signRpcRequest(FIXED_PARAMS, 'testsecret')).toBe(
            referenceSign(FIXED_PARAMS, 'testsecret'),
        );
    });

    it('对参数顺序不敏感 —— 排序在内部做', () => {
        const shuffled = Object.fromEntries(
            Object.entries(FIXED_PARAMS).reverse(),
        );
        expect(signRpcRequest(shuffled, 'testsecret')).toBe(
            signRpcRequest(FIXED_PARAMS, 'testsecret'),
        );
    });

    it('换密钥就该换签名', () => {
        expect(signRpcRequest(FIXED_PARAMS, 'other')).not.toBe(
            signRpcRequest(FIXED_PARAMS, 'testsecret'),
        );
    });
});

interface Captured {
    query: Record<string, string>;
    rawQuery: string;
}

const startStub = async (
    handler: (captured: Captured) => { status: number; body: unknown },
): Promise<{ server: Server; url: string; last: () => Captured | null }> => {
    let last: Captured | null = null;
    const server = createServer((req, res) => {
        const rawQuery = (req.url ?? '').split('?')[1] ?? '';
        const query: Record<string, string> = {};
        for (const [key, value] of new URLSearchParams(rawQuery)) {
            query[key] = value;
        }
        last = { query, rawQuery };
        const { status, body } = handler(last);
        res.writeHead(status, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify(body));
    });
    await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve));
    const { port } = server.address() as AddressInfo;
    return {
        server,
        url: `http://127.0.0.1:${String(port)}`,
        last: () => last,
    };
};

const configFor = (endpoint: string): SmsConfig => ({
    accessKeyId: 'testid',
    accessKeySecret: 'testsecret',
    signName: '测试签名',
    templateCode: 'SMS_123456789',
    endpoint,
});

describe('sendSmsCode', () => {
    let env: Awaited<ReturnType<typeof startStub>> | null = null;

    afterEach(async () => {
        if (env) {
            await new Promise<void>((resolve) => env?.server.close(() => resolve()));
            env = null;
        }
    });

    it('发出去的请求签名正确、参数齐全, 且验证码在 TemplateParam 里', async () => {
        env = await startStub(() => ({ status: 200, body: { Code: 'OK' } }));

        const result = await sendSmsCode(configFor(env.url), '+8613812345678', '654321');
        expect(result).toEqual({ ok: true });

        const captured = env.last();
        expect(captured).not.toBeNull();
        const { query } = captured as Captured;

        expect(query.Action).toBe('SendSms');
        expect(query.Version).toBe('2017-05-25');
        expect(query.SignatureMethod).toBe('HMAC-SHA1');
        expect(query.SignatureVersion).toBe('1.0');
        expect(query.RegionId).toBe('cn-hangzhou');
        expect(query.Format).toBe('JSON');
        expect(query.PhoneNumbers).toBe('+8613812345678');
        expect(query.SignName).toBe('测试签名');
        expect(query.TemplateCode).toBe('SMS_123456789');
        expect(JSON.parse(query.TemplateParam)).toEqual({ code: '654321' });
        expect(query.Timestamp).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/);
        expect(query.SignatureNonce).toMatch(/^[0-9a-f-]{36}$/);

        // 服务端能凭 query 里的签名参数重算出同一个 Signature —— 这才叫"签对了"。
        const withoutSignature = { ...query };
        delete withoutSignature.Signature;
        expect(query.Signature).toBe(referenceSign(withoutSignature, 'testsecret'));
    });

    it('每次请求的 SignatureNonce 都不同', async () => {
        env = await startStub(() => ({ status: 200, body: { Code: 'OK' } }));
        await sendSmsCode(configFor(env.url), '+8613812345678', '111111');
        const first = env.last()?.query.SignatureNonce;
        await sendSmsCode(configFor(env.url), '+8613812345678', '222222');
        const second = env.last()?.query.SignatureNonce;
        expect(first).not.toBe(second);
    });

    it('阿里云返回业务错误时 ok=false 且带上错误码', async () => {
        env = await startStub(() => ({
            status: 200,
            body: { Code: 'isv.SMS_SIGNATURE_ILLEGAL', Message: '签名不合法' },
        }));

        const result = await sendSmsCode(configFor(env.url), '+8613812345678', '123456');
        expect(result.ok).toBe(false);
        expect(result.code).toBe('isv.SMS_SIGNATURE_ILLEGAL');
        expect(result.message).toBe('签名不合法');
    });

    it('HTTP 非 200 也算失败', async () => {
        env = await startStub(() => ({ status: 502, body: {} }));
        const result = await sendSmsCode(configFor(env.url), '+8613812345678', '123456');
        expect(result.ok).toBe(false);
        expect(result.code).toBe('HTTP_502');
    });

    it('端点不通时不抛异常, 只回 ok=false', async () => {
        // 127.0.0.1:1 上不会有人监听
        const result = await sendSmsCode(
            configFor('http://127.0.0.1:1'),
            '+8613812345678',
            '123456',
        );
        expect(result.ok).toBe(false);
        expect(typeof result.message).toBe('string');
    });

    it('响应不是 JSON 时也不抛异常', async () => {
        const server = createServer((_req, res) => {
            res.writeHead(200, { 'Content-Type': 'text/html' });
            res.end('<html>gateway error</html>');
        });
        await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve));
        const { port } = server.address() as AddressInfo;
        try {
            const result = await sendSmsCode(
                configFor(`http://127.0.0.1:${String(port)}`),
                '+8613812345678',
                '123456',
            );
            expect(result.ok).toBe(false);
        } finally {
            await new Promise<void>((resolve) => server.close(() => resolve()));
        }
    });
});
