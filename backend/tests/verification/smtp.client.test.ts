/**
 * 手写 SMTP 客户端的会话与报文格式。
 *
 * 对着一个本地假 SMTP 服务器跑: 断言命令序列、AUTH 的 base64、以及 DATA 里那封
 * base64 正文能还原出验证码。假服务器**不宣告 STARTTLS**, 走的是明文分支
 * (隐式 TLS / STARTTLS 分支需要可信证书, 见文件末尾的说明)。
 */

import { createServer, type Server, type Socket } from 'node:net';
import type { AddressInfo } from 'node:net';

import {
    buildMessage,
    encodeHeaderValue,
    sendMail,
} from '@/services/verification/smtp.client';
import type { SmtpConfig } from '@/services/verification/config';

interface FakeSmtp {
    server: Server;
    port: number;
    commands: string[];
    data: string[];
    close: () => Promise<void>;
}

const startFakeSmtp = async (): Promise<FakeSmtp> => {
    const commands: string[] = [];
    const data: string[] = [];
    const sockets = new Set<Socket>();
    let authStage = 0;

    const server = createServer((socket: Socket) => {
        sockets.add(socket);
        socket.setEncoding('utf8');
        socket.write('220 fake.example.com ESMTP\r\n');

        let buffer = '';
        let inData = false;

        socket.on('data', (chunk: string) => {
            buffer += chunk;
            let index = buffer.indexOf('\r\n');
            while (index >= 0) {
                const line = buffer.slice(0, index);
                buffer = buffer.slice(index + 2);
                index = buffer.indexOf('\r\n');

                if (inData) {
                    if (line === '.') {
                        inData = false;
                        socket.write('250 OK queued\r\n');
                    } else {
                        // 还原点填充
                        data.push(line.startsWith('..') ? line.slice(1) : line);
                    }
                    continue;
                }

                commands.push(line);
                const upper = line.toUpperCase();
                if (upper.startsWith('EHLO') || upper.startsWith('HELO')) {
                    socket.write('250-fake.example.com\r\n250-SIZE 10240000\r\n250 OK\r\n');
                } else if (upper === 'AUTH LOGIN') {
                    authStage = 1;
                    socket.write('334 VXNlcm5hbWU6\r\n');
                } else if (authStage === 1) {
                    authStage = 2;
                    socket.write('334 UGFzc3dvcmQ6\r\n');
                } else if (authStage === 2) {
                    authStage = 0;
                    socket.write('235 Authentication successful\r\n');
                } else if (upper.startsWith('MAIL FROM')) {
                    socket.write('250 OK\r\n');
                } else if (upper.startsWith('RCPT TO')) {
                    socket.write('250 OK\r\n');
                } else if (upper === 'DATA') {
                    inData = true;
                    socket.write('354 End data with <CR><LF>.<CR><LF>\r\n');
                } else if (upper === 'QUIT') {
                    socket.write('221 Bye\r\n');
                    socket.end();
                } else {
                    socket.write('250 OK\r\n');
                }
            }
        });
        socket.on('error', () => socket.destroy());
    });

    await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve));
    const { port } = server.address() as AddressInfo;
    return {
        server,
        port,
        commands,
        data,
        close: async () => {
            for (const socket of sockets) socket.destroy();
            await new Promise<void>((resolve) => server.close(() => { resolve(); }));
        },
    };
};

const configFor = (port: number): SmtpConfig => ({
    host: '127.0.0.1',
    port,
    secure: false,
    user: 'smtp-user',
    password: 'smtp-pass',
    from: 'Embodatahub <no-reply@example.com>',
});

describe('buildMessage', () => {
    it('正文是 base64, 解出来就是原文', () => {
        const message = buildMessage(configFor(465), {
            to: 'user@example.com',
            subject: 'Embodatahub 验证码',
            text: '您的验证码是 123456，5 分钟内有效。',
        });
        const [, ...bodyLines] = message.split('\r\n\r\n');
        const decoded = Buffer.from(bodyLines.join(''), 'base64').toString('utf8');
        expect(decoded).toBe('您的验证码是 123456，5 分钟内有效。');
    });

    it('非 ASCII 主题按 RFC 2047 编码', () => {
        const encoded = encodeHeaderValue('Embodatahub 验证码');
        expect(encoded).toMatch(/^=\?UTF-8\?B\?.+\?=$/);
        const base64 = encoded.replace(/^=\?UTF-8\?B\?/, '').replace(/\?=$/, '');
        expect(Buffer.from(base64, 'base64').toString('utf8')).toBe('Embodatahub 验证码');
    });

    it('纯 ASCII 主题保持原样(不做无谓编码)', () => {
        expect(encodeHeaderValue('Your verification code')).toBe('Your verification code');
    });

    it('base64 正文按 76 列折行', () => {
        const message = buildMessage(configFor(465), {
            to: 'user@example.com',
            subject: 'code',
            text: 'x'.repeat(500),
        });
        // 折行用的是 CRLF, 不是空行 —— 所以正文整体是「一个」以 \r\n\r\n 分隔的块,
        // 要在块内再按 \r\n 切开看每行长度。
        const body = message.split('\r\n\r\n').slice(1).join('\r\n\r\n');
        const lines = body.split('\r\n');
        expect(lines.length).toBeGreaterThan(1);
        for (const line of lines) {
            expect(line.length).toBeLessThanOrEqual(76);
        }
    });

    it('发件人带显示名时按 RFC 2047 编码显示名', () => {
        const message = buildMessage(
            { ...configFor(465), from: '具身智能数据平台 <no-reply@example.com>' },
            { to: 'user@example.com', subject: 'code', text: 'hi' },
        );
        const from = message.split('\r\n')[0];
        expect(from).toMatch(/^From: =\?UTF-8\?B\?/);
        expect(from).toContain('<no-reply@example.com>');
    });
});

describe('sendMail', () => {
    let fake: FakeSmtp | null = null;

    afterEach(async () => {
        if (fake) {
            await fake.close();
            fake = null;
        }
    });

    it('走完 EHLO/AUTH/MAIL/RCPT/DATA/QUIT 并把验证码发出去', async () => {
        fake = await startFakeSmtp();
        const result = await sendMail(configFor(fake.port), {
            to: 'user@example.com',
            subject: 'Embodatahub 验证码',
            text: '您的验证码是 246810，5 分钟内有效。',
        });
        expect(result).toEqual({ ok: true });

        const upperCommands = fake.commands.map((c) => c.toUpperCase());
        expect(upperCommands[0]).toMatch(/^EHLO /);
        expect(upperCommands[1]).toBe('AUTH LOGIN');
        // 用户名/口令的 base64
        expect(Buffer.from(fake.commands[2], 'base64').toString('utf8')).toBe('smtp-user');
        expect(Buffer.from(fake.commands[3], 'base64').toString('utf8')).toBe('smtp-pass');
        expect(fake.commands[4]).toBe('MAIL FROM:<no-reply@example.com>');
        expect(fake.commands[5]).toBe('RCPT TO:<user@example.com>');
        expect(fake.commands[6]).toBe('DATA');
        expect(fake.commands.at(-1)).toBe('QUIT');

        const body = fake.data.join('\r\n');
        const [, ...bodyLines] = body.split('\r\n\r\n');
        const decoded = Buffer.from(bodyLines.join(''), 'base64').toString('utf8');
        expect(decoded).toContain('246810');
        expect(body).toContain('Subject: =?UTF-8?B?');
        expect(body).toContain('Content-Transfer-Encoding: base64');
    });

    it('没有凭据时不发 AUTH', async () => {
        fake = await startFakeSmtp();
        const config = { ...configFor(fake.port), user: '', password: '' };
        const result = await sendMail(config, {
            to: 'user@example.com',
            subject: 'code',
            text: 'code 111111',
        });
        expect(result.ok).toBe(true);
        expect(fake.commands.some((c) => c.toUpperCase() === 'AUTH LOGIN')).toBe(false);
    });

    it('对端拒绝收件人时 ok=false, 不抛异常', async () => {
        const server = createServer((socket: Socket) => {
            socket.setEncoding('utf8');
            socket.write('220 fake\r\n');
            let buffer = '';
            socket.on('data', (chunk: string) => {
                buffer += chunk;
                let index = buffer.indexOf('\r\n');
                while (index >= 0) {
                    const line = buffer.slice(0, index);
                    buffer = buffer.slice(index + 2);
                    index = buffer.indexOf('\r\n');
                    const upper = line.toUpperCase();
                    if (upper.startsWith('EHLO')) socket.write('250 fake\r\n');
                    else if (upper.startsWith('RCPT')) socket.write('550 No such user\r\n');
                    else socket.write('250 OK\r\n');
                }
            });
            socket.on('error', () => socket.destroy());
        });
        await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve));
        const { port } = server.address() as AddressInfo;
        try {
            // 不带凭据: 上面这个桩只回了 250, 没有实现 AUTH LOGIN 的 334 挑战,
            // 带凭据会让客户端在 AUTH 那步就先失败, 看不到 RCPT 的 550。
            const result = await sendMail({ ...configFor(port), user: '', password: '' }, {
                to: 'user@example.com',
                subject: 'code',
                text: 'code 111111',
            });
            expect(result.ok).toBe(false);
            expect(result.message).toContain('550');
        } finally {
            await new Promise<void>((resolve) => server.close(() => { resolve(); }));
        }
    });

    it('连不上时不抛异常, 只回 ok=false', async () => {
        const result = await sendMail(configFor(1), {
            to: 'user@example.com',
            subject: 'code',
            text: 'code 111111',
        });
        expect(result.ok).toBe(false);
        expect(typeof result.message).toBe('string');
    });

    // 说明: config.secure=true(465 隐式 TLS)与明文+STARTTLS 两条分支没有自动化覆盖 ——
    // 它们需要一张受信任的证书(客户端不做 rejectUnauthorized=false), 本地起不来。
    // 生产用的正是隐式 TLS, 所以启用邮箱通道时应先手工发一封验证。
});
