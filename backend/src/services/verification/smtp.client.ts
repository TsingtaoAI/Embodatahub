/**
 * 最小 SMTP 客户端 —— 只为发一封纯文本验证码邮件。
 *
 * 为什么手写: 仓库里没有 nodemailer(也没有任何邮件库), 而 rslstudio 禁止 `pnpm install`。
 * 发信只需要 SMTP 的一个很小的子集, 与其为了它去动线上 node_modules, 不如把这几十行写清楚:
 *   EHLO → (STARTTLS) → AUTH LOGIN → MAIL FROM → RCPT TO → DATA → QUIT
 *
 * 只认 2xx, 其余一律失败; 任何异常都收敛成 {ok:false} —— 网络问题不该把请求链路炸掉。
 * 邮箱通道对端可以是阿里云邮件推送(smtpdm.aliyuncs.com, 465 隐式 TLS / 80+STARTTLS),
 * 也可以是任何标准 SMTP, 所以两种加密方式都要能走。
 */

import { connect as connectTcp, type Socket } from 'node:net';
import { connect as connectTls } from 'node:tls';
import { hostname } from 'node:os';

import type { SmtpConfig } from './config';

const STEP_TIMEOUT_MS = 5000;

export interface MailMessage {
    to: string;
    subject: string;
    text: string;
}

export interface MailResult {
    ok: boolean;
    message?: string;
}

interface Reply {
    code: number;
    text: string;
}

function bareAddress(address: string): string {
    const match = /<([^>]+)>/.exec(address);
    return (match ? match[1] : address).trim();
}

/** 非 ASCII 的头部(比如中文主题)必须按 RFC 2047 编码, 否则一路乱码。 */
export function encodeHeaderValue(value: string): string {
    if (/^[ -~]*$/.test(value)) {
        return value;
    }
    return `=?UTF-8?B?${Buffer.from(value, 'utf8').toString('base64')}?=`;
}

function formatFrom(value: string): string {
    const match = /^(.*?)\s*<([^>]+)>\s*$/.exec(value);
    if (!match) {
        return value;
    }
    const [, display, address] = match;
    return display ? `${encodeHeaderValue(display)} <${address}>` : `<${address}>`;
}

function wrapBase64(value: string): string {
    return (value.match(/.{1,76}/g) ?? []).join('\r\n');
}

/** 组装 MIME 报文(不含结尾的 CRLF.CRLF, 那一口由会话层补)。 */
export function buildMessage(config: SmtpConfig, message: MailMessage): string {
    const body = wrapBase64(Buffer.from(message.text, 'utf8').toString('base64'));
    return [
        `From: ${formatFrom(config.from)}`,
        `To: ${message.to}`,
        `Subject: ${encodeHeaderValue(message.subject)}`,
        'MIME-Version: 1.0',
        'Content-Type: text/plain; charset=utf-8',
        'Content-Transfer-Encoding: base64',
        '',
        body,
    ].join('\r\n');
}

class SmtpConnection {
    private socket: Socket | null = null;
    private buffer = '';
    private pendingLines: string[] = [];
    // 收到但还没人 await 的应答。问候语可能早于 expect() 到达, 不排队就会丢。
    private queue: Reply[] = [];
    private waiter: { resolve: (reply: Reply) => void; reject: (error: Error) => void } | null =
        null;
    private timer: NodeJS.Timeout | null = null;
    private failure: Error | null = null;

    async open(config: SmtpConfig): Promise<void> {
        const socket = config.secure
            ? connectTls({ host: config.host, port: config.port, servername: config.host })
            : connectTcp({ host: config.host, port: config.port });
        this.socket = socket;
        this.attach(socket);
        await new Promise<void>((resolve, reject) => {
            const done = (error?: Error): void => {
                socket.off('connect', onConnect);
                socket.off('secureConnect', onConnect);
                socket.off('error', onError);
                if (error) {
                    reject(error);
                } else {
                    resolve();
                }
            };
            const onConnect = (): void => { done(); };
            const onError = (error: Error): void => { done(error); };
            socket.once('connect', onConnect);
            socket.once('secureConnect', onConnect);
            socket.once('error', onError);
        });
        await this.expect(220);
    }

    private attach(socket: Socket): void {
        socket.setEncoding('utf8');
        socket.on('data', (chunk: string) => { this.consume(chunk); });
        socket.on('error', (error: Error) => { this.fail(error); });
        socket.on('close', () => { this.fail(new Error('SMTP 连接被关闭')); });
        socket.setTimeout(STEP_TIMEOUT_MS, () => { this.fail(new Error('SMTP 操作超时')); });
    }

    /** 按 CRLF 切行; `250-x` 是续行, `250 x` 才是应答结束。 */
    private consume(chunk: string): void {
        this.buffer += chunk;
        let index = this.buffer.indexOf('\r\n');
        while (index >= 0) {
            const line = this.buffer.slice(0, index);
            this.buffer = this.buffer.slice(index + 2);
            const match = /^(\d{3})([ -])([\s\S]*)$/.exec(line);
            if (match) {
                this.pendingLines.push(line);
                if (match[2] === ' ') {
                    const reply: Reply = {
                        code: Number(match[1]),
                        text: this.pendingLines.join('\n'),
                    };
                    this.pendingLines = [];
                    this.settle(null, reply);
                }
            }
            index = this.buffer.indexOf('\r\n');
        }
    }

    private settle(error: Error | null, reply?: Reply): void {
        if (error) {
            this.failure = error;
            if (this.waiter) {
                const waiter = this.waiter;
                this.waiter = null;
                this.clearTimer();
                waiter.reject(error);
            }
            return;
        }
        if (!reply) {
            return;
        }
        if (this.waiter) {
            const waiter = this.waiter;
            this.waiter = null;
            this.clearTimer();
            waiter.resolve(reply);
        } else {
            this.queue.push(reply);
        }
    }

    private fail(error: Error): void {
        this.settle(error);
    }

    private clearTimer(): void {
        if (this.timer) {
            clearTimeout(this.timer);
            this.timer = null;
        }
    }

    private async expect(...codes: number[]): Promise<Reply> {
        if (this.failure) {
            throw this.failure;
        }
        const queued = this.queue.shift();
        const reply =
            queued ??
            (await new Promise<Reply>((resolve, reject) => {
                this.waiter = { resolve, reject };
                this.timer = setTimeout(
                    () => { this.fail(new Error('SMTP 操作超时')); },
                    STEP_TIMEOUT_MS,
                );
            }));
        if (!codes.includes(reply.code)) {
            throw new Error(`SMTP 应答 ${String(reply.code)}: ${reply.text}`);
        }
        return reply;
    }

    private socketOrThrow(): Socket {
        if (!this.socket) {
            throw new Error('SMTP 未连接');
        }
        return this.socket;
    }

    private write(text: string): void {
        this.socketOrThrow().write(`${text}\r\n`);
    }

    private async command(text: string, ...codes: number[]): Promise<Reply> {
        this.write(text);
        return await this.expect(...codes);
    }

    async startTls(config: SmtpConfig): Promise<void> {
        await this.command('STARTTLS', 220);
        const plain = this.socketOrThrow();
        // 先摘掉旧 socket 的监听再交给 TLS —— 否则明文连接 close 时会被当成失败。
        // 必须早于 connectTls: 它自己也要往这个 socket 上挂监听。
        plain.removeAllListeners();
        const secured = connectTls({ socket: plain, servername: config.host });
        this.socket = secured;
        this.attach(secured);
        await new Promise<void>((resolve, reject) => {
            secured.once('secureConnect', () => { resolve(); });
            secured.once('error', (error: Error) => { reject(error); });
        });
    }

    async helo(): Promise<Reply> {
        return await this.command(`EHLO ${hostname() || 'rslstudio'}`, 250);
    }

    async authenticate(user: string, password: string): Promise<void> {
        await this.command('AUTH LOGIN', 334);
        await this.command(Buffer.from(user, 'utf8').toString('base64'), 334);
        await this.command(Buffer.from(password, 'utf8').toString('base64'), 235);
    }

    async deliver(config: SmtpConfig, message: MailMessage): Promise<void> {
        await this.command(`MAIL FROM:<${bareAddress(config.from)}>`, 250);
        await this.command(`RCPT TO:<${bareAddress(message.to)}>`, 250, 251);
        await this.command('DATA', 354);
        const body = buildMessage(config, message);
        // base64 里不会有 '.' 打头的行, 这里仍按 RFC 5321 做点填充以免日后换编码踩坑。
        const stuffed = body
            .split('\r\n')
            .map((line) => (line.startsWith('.') ? `.${line}` : line))
            .join('\r\n');
        await this.command(`${stuffed}\r\n.`, 250);
    }

    async quit(): Promise<void> {
        try {
            await this.command('QUIT', 221);
        } catch {
            // 道别失败不影响"信已经发出去了"这个事实。
        }
        this.close();
    }

    close(): void {
        if (this.socket) {
            this.socket.removeAllListeners();
            this.socket.destroy();
            this.socket = null;
        }
        this.clearTimer();
    }

    supportsStartTls(reply: Reply): boolean {
        return /\bSTARTTLS\b/i.test(reply.text);
    }
}

export async function sendMail(config: SmtpConfig, message: MailMessage): Promise<MailResult> {
    const connection = new SmtpConnection();
    try {
        await connection.open(config);
        const greeting = await connection.helo();
        if (!config.secure && connection.supportsStartTls(greeting)) {
            await connection.startTls(config);
        }
        if (config.user) {
            await connection.authenticate(config.user, config.password);
        }
        await connection.deliver(config, message);
        await connection.quit();
        return { ok: true };
    } catch (error) {
        connection.close();
        return {
            ok: false,
            message: error instanceof Error ? error.message : String(error),
        };
    }
}
