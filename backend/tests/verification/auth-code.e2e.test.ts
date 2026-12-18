/**
 * 验证码注册/登录的端到端 —— 真的走 HTTP(controller + ValidationPipe + service),
 * 真的落库, 但**不碰生产库、不发真短信、不发真邮件**:
 *
 * - 库: 每次跑之前建一个一次性数据库 `rslstudio_vcode_e2e`(dbuser 是超级用户),
 *       `synchronize: true` 按 ALL_ENTITIES 建全表, 跑完删掉。生产库(DB_DATABASE)只用来
 *       建/删这个库。
 * - 短信: 阿里云端点指到本地 HTTP 桩(ALIYUN_SMS_ENDPOINT), 从桩收到的 query 里取出码。
 * - 邮件: SMTP 指到本地假 SMTP 服务, 从 DATA 的 base64 正文里取出码。
 *
 * 之所以不用跑着的那个后端: `main.ts` 把 3000 端口写死了, 起不了第二个实例; 而直接对着
 * 生产实例测就得往生产库里写用户。
 */

import {
    INestApplication,
    ValidationPipe,
} from '@nestjs/common';
import { ConfigService } from '@nestjs/config';
import { JwtModule } from '@nestjs/jwt';
import { Test } from '@nestjs/testing';
import { getRepositoryToken } from '@nestjs/typeorm';
import { createServer as createHttpServer } from 'node:http';
import type { Server as HttpServer } from 'node:http';
import { createServer } from 'node:net';
import type { AddressInfo, Server, Socket } from 'node:net';
import { Client } from 'pg';
import request from 'supertest';
import { DataSource } from 'typeorm';

import { ALL_ENTITIES, AffiliationGroupService } from '@rslstudio/backend-common';
import { AccessGroupEntity } from '@rslstudio/backend-common/entities/auth/access-group.entity';
import { AccountEntity } from '@rslstudio/backend-common/entities/auth/account.entity';
import { GroupMembershipEntity } from '@rslstudio/backend-common/entities/auth/group-membership.entity';
import { UserEntity } from '@rslstudio/backend-common/entities/user/user.entity';
import env from '@rslstudio/backend-common/environment';
import { UserRole } from '@rslstudio/shared';

import { AuthController } from '@/endpoints/auth/auth.controller';
import { LocalAuthService } from '@/endpoints/auth/local.strategy';
import { AuthService } from '@/services/auth.service';
import { UserService } from '@/services/user.service';
import { VerificationService } from '@/services/verification/verification.service';

const SCRATCH_DB = 'rslstudio_vcode_e2e';
const CODE_RE = /(\d{6})/;

/* ------------------------------------------------------------------ 桩 ---- */

interface SmsStub {
    url: string;
    queries: Record<string, string>[];
    latestCode: () => string | null;
    close: () => Promise<void>;
}

const startSmsStub = async (): Promise<SmsStub> => {
    const queries: Record<string, string>[] = [];
    const server: HttpServer = createHttpServer((request_, res) => {
        const raw = (request_.url ?? '').split('?')[1] ?? '';
        queries.push(Object.fromEntries(new URLSearchParams(raw)));
        res.writeHead(200, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ Code: 'OK' }));
    });
    await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve));
    const { port } = server.address() as AddressInfo;
    return {
        url: `http://127.0.0.1:${String(port)}`,
        queries,
        latestCode: () => {
            const last = queries.at(-1);
            if (!last) return null;
            const parameter = last.TemplateParam;
            if (!parameter) return null;
            try {
                const parsed = JSON.parse(parameter) as { code?: string };
                return parsed.code ?? null;
            } catch {
                return null;
            }
        },
        close: () =>
            new Promise<void>((resolve) => {
                server.close(() => { resolve(); });
            }),
    };
};

interface SmtpStub {
    port: number;
    latestCode: () => string | null;
    close: () => Promise<void>;
}

/** 最小的假 SMTP: 不宣告 STARTTLS, 于是客户端走明文分支。 */
const startSmtpStub = async (): Promise<SmtpStub> => {
    const received: string[] = [];
    const sockets = new Set<Socket>();
    let authStage = 0;

    const server: Server = createServer((socket: Socket) => {
        sockets.add(socket);
        socket.setEncoding('utf8');
        socket.write('220 fake.example.com ESMTP\r\n');

        let buffer = '';
        let inData = false;
        let lines: string[] = [];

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
                        const raw = lines.join('\r\n');
                        const [, ...body] = raw.split('\r\n\r\n');
                        received.push(
                            Buffer.from(body.join(''), 'base64').toString('utf8'),
                        );
                        lines = [];
                        socket.write('250 OK queued\r\n');
                    } else {
                        lines.push(line.startsWith('..') ? line.slice(1) : line);
                    }
                    continue;
                }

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
        port,
        latestCode: () => {
            const last = received.at(-1);
            if (!last) return null;
            const match = CODE_RE.exec(last);
            return match ? match[1] : null;
        },
        close: async () => {
            for (const socket of sockets) socket.destroy();
            await new Promise<void>((resolve) => server.close(() => { resolve(); }));
        },
    };
};

/* ------------------------------------------------------------------ 环境 -- */

const MANAGED_ENV = [
    'AUTH_SMS_ENABLED',
    'AUTH_EMAIL_CODE_ENABLED',
    'ALIYUN_ACCESS_KEY_ID',
    'ALIYUN_ACCESS_KEY_SECRET',
    'ALIYUN_SMS_SIGN_NAME',
    'ALIYUN_SMS_TEMPLATE_CODE',
    'ALIYUN_SMS_ENDPOINT',
    'SMTP_HOST',
    'SMTP_PORT',
    'SMTP_SECURE',
    'SMTP_USER',
    'SMTP_PASS',
    'SMTP_FROM',
    'VITE_USE_FAKE_OAUTH_FOR_DEVELOPMENT',
] as const;

const savedEnvironment = new Map<string, string | undefined>();

const setEnvironment = (key: string, value: string | undefined): void => {
    if (!savedEnvironment.has(key)) savedEnvironment.set(key, process.env[key]);
    if (value === undefined) delete process.env[key];
    else process.env[key] = value;
};

/* ------------------------------------------------------------- 用例数据 --- */

// 冷却键是按**目标**(不分用途)算的, 且默认 60 秒。所以每个「要发两次码」的场景
// (注册完再登录)必须换目标, 否则第二次发码会被自己的冷却挡住 —— 那样测出来的 429
// 会伪装成别的失败。需要「已有账号」的用例干脆直接往库里塞一行, 比等 60 秒干净。
const PHONE_SIGNUP = '13812345678';
const PHONE_WITH_EMAIL = '13912345678';
const PHONE_LOGIN = '13412345678';
const PHONE_TAKEN = '13112345678';
const PHONE_ENUM = '13212345678';
const PHONE_WRONG_CODE = '13712345678';
const PHONE_REUSE = '13612345678';
const PHONE_COOLDOWN = '13512345678';
const PHONE_UNKNOWN = '13312345678';
const EMAIL_SIGNUP = 'code-signup@example.com';
const EMAIL_LOGIN = 'code-login@example.com';

const adminConnection = (): Client =>
    new Client({
        host: env.DB_HOST,
        port: env.DB_PORT,
        user: env.DB_USER,
        password: env.DB_PASSWORD,
        database: env.DB_DATABASE,
    });

/** WITH (FORCE) 是 PG13+ 的写法: 上一次跑挂掉时可能还有连接挂着, 不踢掉就删不动。 */
const dropScratch = async (admin: Client): Promise<void> => {
    await admin.query(`DROP DATABASE IF EXISTS "${SCRATCH_DB}" WITH (FORCE)`);
};

describe('验证码注册 / 登录 (端到端)', () => {
    let app: INestApplication;
    let dataSource: DataSource;
    let sms: SmsStub;
    let smtp: SmtpStub;

    const post = (path: string, body: Record<string, unknown>) =>
        request(app.getHttpServer()).post(path).send(body);

    const userRepo = () => dataSource.getRepository(UserEntity);

    /** 直接往库里放一个「已有账号」, 免得为了登录用例先走一遍注册再等冷却。 */
    const seedUser = async (fields: Partial<UserEntity>): Promise<void> => {
        const repo = userRepo();
        await repo.save(
            repo.create({ name: '预置用户', role: UserRole.USER, avatarUrl: '', ...fields }),
        );
    };

    beforeAll(async () => {
        const admin = adminConnection();
        await admin.connect();
        await dropScratch(admin);
        await admin.query(`CREATE DATABASE "${SCRATCH_DB}"`);
        await admin.end();

        sms = await startSmsStub();
        smtp = await startSmtpStub();

        for (const key of MANAGED_ENV) savedEnvironment.set(key, process.env[key]);

        setEnvironment('AUTH_SMS_ENABLED', 'true');
        setEnvironment('ALIYUN_ACCESS_KEY_ID', 'testid');
        setEnvironment('ALIYUN_ACCESS_KEY_SECRET', 'testsecret');
        setEnvironment('ALIYUN_SMS_SIGN_NAME', '测试签名');
        setEnvironment('ALIYUN_SMS_TEMPLATE_CODE', 'SMS_123456789');
        setEnvironment('ALIYUN_SMS_ENDPOINT', sms.url);

        setEnvironment('AUTH_EMAIL_CODE_ENABLED', 'true');
        setEnvironment('SMTP_HOST', '127.0.0.1');
        setEnvironment('SMTP_PORT', String(smtp.port));
        setEnvironment('SMTP_SECURE', 'false');
        setEnvironment('SMTP_USER', 'smtp-user');
        setEnvironment('SMTP_PASS', 'smtp-pass');
        setEnvironment('SMTP_FROM', 'Embodatahub <no-reply@example.com>');
        // available-providers 会读这个键, 缺了会 throw
        setEnvironment('VITE_USE_FAKE_OAUTH_FOR_DEVELOPMENT', 'false');

        // 手搓 DataSource 而不是用 TypeOrmModule.forRoot: forRoot 在 @nestjs/testing
        // 里会因为 ModuleRef 解析不到而炸(TypeOrmCoreModule 的第二个构造参数),
        // 显式给 repository 反而更直白, 也和线上跑的是同一套实体定义。
        dataSource = new DataSource({
            type: 'postgres',
            host: env.DB_HOST,
            port: env.DB_PORT,
            username: env.DB_USER,
            password: env.DB_PASSWORD,
            database: SCRATCH_DB,
            entities: ALL_ENTITIES,
            synchronize: true,
            logging: false,
        });
        await dataSource.initialize();

        const moduleReference = await Test.createTestingModule({
            imports: [
                JwtModule.register({
                    secret: 'e2e-secret',
                    signOptions: { expiresIn: '60m' },
                }),
            ],
            controllers: [AuthController],
            providers: [
                AuthService,
                AffiliationGroupService,
                LocalAuthService,
                VerificationService,
                { provide: DataSource, useValue: dataSource },
                {
                    provide: getRepositoryToken(UserEntity),
                    useValue: dataSource.getRepository(UserEntity),
                },
                {
                    provide: getRepositoryToken(AccountEntity),
                    useValue: dataSource.getRepository(AccountEntity),
                },
                {
                    provide: getRepositoryToken(AccessGroupEntity),
                    useValue: dataSource.getRepository(AccessGroupEntity),
                },
                {
                    provide: getRepositoryToken(GroupMembershipEntity),
                    useValue: dataSource.getRepository(GroupMembershipEntity),
                },
                // 两个数组都给空: 注册收尾那步不建附属组, 少一层无关依赖
                // (注意 `emails` 这个键不能少 —— addToAffiliationGroups 直接 .map 它)
                {
                    provide: ConfigService,
                    useValue: {
                        get: (key: string) =>
                            key === 'accessConfig' ? { emails: [], access_groups: [] } : undefined,
                    },
                },
                // 只有 refresh-token 用到; 这组用例不走它
                { provide: UserService, useValue: { findOneByUUID: () => Promise.resolve(null) } },
            ],
        }).compile();

        app = moduleReference.createNestApplication();
        app.useGlobalPipes(
            new ValidationPipe({
                whitelist: true,
                forbidNonWhitelisted: true,
                forbidUnknownValues: true,
                transform: true,
                transformOptions: { enableImplicitConversion: true },
            }),
        );
        await app.init();
    }, 60_000);

    afterAll(async () => {
        if (app) await app.close();
        if (dataSource?.isInitialized) await dataSource.destroy();
        if (sms) await sms.close();
        if (smtp) await smtp.close();

        const admin = adminConnection();
        await admin.connect();
        await dropScratch(admin);
        await admin.end();

        for (const [key, value] of savedEnvironment) {
            if (value === undefined) delete process.env[key];
            else process.env[key] = value;
        }
    }, 60_000);

    it('开关与通道可用性如实反映在 available-providers 上', async () => {
        const on = await request(app.getHttpServer()).get('/auth/available-providers');
        expect(on.status).toBe(200);
        expect(on.body).toMatchObject({ sms: true, emailCode: true });

        setEnvironment('AUTH_SMS_ENABLED', undefined);
        setEnvironment('AUTH_EMAIL_CODE_ENABLED', undefined);
        const off = await request(app.getHttpServer()).get('/auth/available-providers');
        expect(off.body).toMatchObject({ sms: false, emailCode: false });

        setEnvironment('AUTH_SMS_ENABLED', 'true');
        setEnvironment('AUTH_EMAIL_CODE_ENABLED', 'true');
    });

    it('手机号验证码注册: 发码 → 注册 → 落库是归一化后的号码', async () => {
        const sent = await post('/auth/send-code', {
            channel: 'sms',
            target: PHONE_SIGNUP,
            purpose: 'register',
        });
        expect(sent.status).toBe(200);
        expect(sent.body).toEqual({ sent: true, cooldownSeconds: 60 });

        // 桩收到的是结构正确的阿里云请求
        const query = sms.queries.at(-1);
        expect(query).toBeDefined();
        expect(query?.Action).toBe('SendSms');
        expect(query?.Version).toBe('2017-05-25');
        expect(query?.PhoneNumbers).toBe('+8613812345678');
        expect(query?.SignName).toBe('测试签名');
        expect(query?.TemplateCode).toBe('SMS_123456789');
        expect(typeof query?.Signature).toBe('string');
        expect((query?.Signature ?? '').length).toBeGreaterThan(0);

        const code = sms.latestCode();
        expect(code).toMatch(/^\d{6}$/);

        const registered = await post('/auth/register-with-code', {
            name: '手机用户',
            channel: 'sms',
            target: PHONE_SIGNUP,
            code,
        });
        expect(registered.status).toBe(201);
        expect(registered.body).toEqual({ message: '注册成功' });
        // 与 /auth/register 同一套 cookie
        const cookies = registered.headers['set-cookie'] as unknown as string[];
        expect(cookies.join(';')).toContain('authtoken=');

        // email / phone 都是 select: false 的列, 不显式 select 就查不出来。
        const user = await userRepo().findOne({
            where: { phone: '+8613812345678' },
            select: ['uuid', 'name', 'phone', 'email', 'emailVerifiedAt'],
        });
        expect(user).not.toBeNull();
        expect(user?.phone).toBe('+8613812345678');
        expect(user?.email ?? null).toBeNull();
        expect(user?.emailVerifiedAt ?? null).toBeNull();
        expect(user?.name).toBe('手机用户');
    });

    it('手机号注册可以带邮箱和密码, 之后就能用邮箱+密码登录', async () => {
        await post('/auth/send-code', {
            channel: 'sms',
            target: PHONE_WITH_EMAIL,
            purpose: 'register',
        });
        const code = sms.latestCode();

        const registered = await post('/auth/register-with-code', {
            name: '带邮箱的用户',
            channel: 'sms',
            target: PHONE_WITH_EMAIL,
            code,
            email: 'Mixed.Case@Example.COM',
            password: 'passw0rd!',
        });
        expect(registered.status).toBe(201);

        const user = await userRepo().findOneOrFail({
            where: { email: 'mixed.case@example.com' },
            select: ['uuid', 'email', 'phone', 'emailVerifiedAt', 'password'],
        });
        expect(user.email).toBe('mixed.case@example.com');
        expect(user.phone).toBe('+8613912345678');
        // 只是「顺手填的邮箱」, 没被验证过, 不该盖时间戳
        expect(user.emailVerifiedAt ?? null).toBeNull();
        expect(user.password).toBeTruthy();

        const login = await post('/auth/login', {
            email: 'mixed.case@example.com',
            password: 'passw0rd!',
        });
        expect(login.status).toBe(200);
    });

    it('手机号验证码登录(免密码)', async () => {
        // 直接塞一行已有用户, 免得为了「先注册再登录」等 60 秒冷却。
        await seedUser({ name: '已有手机用户', phone: '+8613412345678' });

        const sent = await post('/auth/send-code', {
            channel: 'sms',
            target: PHONE_LOGIN,
            purpose: 'login',
        });
        expect(sent.status).toBe(200);

        const login = await post('/auth/login-with-code', {
            channel: 'sms',
            target: PHONE_LOGIN,
            code: sms.latestCode(),
        });
        expect(login.status).toBe(200);
        const cookies = login.headers['set-cookie'] as unknown as string[];
        expect(cookies.join(';')).toContain('refreshtoken=');
    });

    it('邮箱验证码注册: 发码 → 注册 → 记下验证时间', async () => {
        const sent = await post('/auth/send-code', {
            channel: 'email',
            target: EMAIL_SIGNUP,
            purpose: 'register',
        });
        expect(sent.status).toBe(200);

        const code = smtp.latestCode();
        expect(code).toMatch(/^\d{6}$/);

        const registered = await post('/auth/register-with-code', {
            name: '邮箱用户',
            channel: 'email',
            target: EMAIL_SIGNUP,
            code,
        });
        expect(registered.status).toBe(201);

        const user = await userRepo().findOneOrFail({
            where: { email: EMAIL_SIGNUP },
            select: ['uuid', 'email', 'phone', 'password', 'emailVerifiedAt'],
        });
        expect(user.email).toBe(EMAIL_SIGNUP);
        expect(user.phone ?? null).toBeNull();
        expect(user.emailVerifiedAt).toBeInstanceOf(Date);
        expect(user.password ?? null).toBeNull();
    });

    it('邮箱验证码登录不会覆盖首次验证时间', async () => {
        const seeded = new Date('2026-01-01T00:00:00.000Z');
        await seedUser({ name: '已有邮箱用户', email: EMAIL_LOGIN, emailVerifiedAt: seeded });

        const sent = await post('/auth/send-code', {
            channel: 'email',
            target: EMAIL_LOGIN,
            purpose: 'login',
        });
        expect(sent.status).toBe(200);

        const login = await post('/auth/login-with-code', {
            channel: 'email',
            target: EMAIL_LOGIN,
            code: smtp.latestCode(),
        });
        expect(login.status).toBe(200);

        const after = await userRepo().findOneOrFail({ where: { email: EMAIL_LOGIN } });
        expect(after.emailVerifiedAt?.getTime()).toBe(seeded.getTime());
    });

    it('原有的邮箱+密码注册/登录照旧(registerLocal 被重构过, 这里兜一道)', async () => {
        const registered = await post('/auth/register', {
            name: '密码用户',
            email: 'password-path@example.com',
            password: 'passw0rd!',
        });
        expect(registered.status).toBe(201);
        const cookies = registered.headers['set-cookie'] as unknown as string[];
        expect(cookies.join(';')).toContain('authtoken=');

        const login = await post('/auth/login', {
            email: 'password-path@example.com',
            password: 'passw0rd!',
        });
        expect(login.status).toBe(200);

        // 密码至少 8 位(DTO 校验), 所以「错」要错得像密码, 否则先被 ValidationPipe 拦成 400
        const wrong = await post('/auth/login', {
            email: 'password-path@example.com',
            password: 'wrongpassword',
        });
        expect(wrong.status).toBe(401);

        // 重复注册仍然 409
        const dupe = await post('/auth/register', {
            name: '密码用户',
            email: 'password-path@example.com',
            password: 'passw0rd!',
        });
        expect(dupe.status).toBe(409);

        // 走这条路注册的用户没有 phone, 也不该被盖上 emailVerifiedAt
        const user = await userRepo().findOneOrFail({
            where: { email: 'password-path@example.com' },
            select: ['uuid', 'phone', 'emailVerifiedAt'],
        });
        expect(user.phone ?? null).toBeNull();
        expect(user.emailVerifiedAt ?? null).toBeNull();
    });

    it('邮箱+密码注册带的选填手机号: 归一化落库、同号 409、格式错 400', async () => {
        const email = 'password-phone@example.com';

        const registered = await post('/auth/register', {
            name: '留了手机号的用户',
            email,
            password: 'passw0rd!',
            phone: '13800001111',
        });
        expect(registered.status).toBe(201);

        const user = await userRepo().findOneOrFail({
            where: { email },
            select: ['uuid', 'phone', 'emailVerifiedAt'],
        });
        // 喂进去的是 13800001111, 存下来必须是 +8613800001111
        expect(user.phone).toBe('+8613800001111');
        // 只是收集, 不是验证: 邮箱也没被证明过
        expect(user.emailVerifiedAt ?? null).toBeNull();

        // 同一个号换个人再注册 → 409
        const samePhone = await post('/auth/register', {
            name: '想抢同一个号',
            email: 'password-phone-2@example.com',
            password: 'passw0rd!',
            phone: '13800001111',
        });
        expect(samePhone.status).toBe(409);

        // 换个写法(+86 前缀)也算同一个号 —— 归一化的意义就在这
        const samePhonePlus = await post('/auth/register', {
            name: '想抢同一个号',
            email: 'password-phone-3@example.com',
            password: 'passw0rd!',
            phone: '+8613800001111',
        });
        expect(samePhonePlus.status).toBe(409);

        // 格式不对 → 400, 而不是默默存下去
        const badPhone = await post('/auth/register', {
            name: '格式不对',
            email: 'password-phone-4@example.com',
            password: 'passw0rd!',
            phone: '12345',
        });
        expect(badPhone.status).toBe(400);
        expect(String(badPhone.body.message)).toContain('手机号格式不正确');

        // 上面被拒的那两条都不该建号
        expect(
            await userRepo().findOne({ where: { email: 'password-phone-2@example.com' } }),
        ).toBeNull();
        expect(
            await userRepo().findOne({ where: { email: 'password-phone-4@example.com' } }),
        ).toBeNull();
    });

    it('短信通道关着也能收下手机号(这个字段存在的全部理由)', async () => {
        setEnvironment('AUTH_SMS_ENABLED', undefined);
        try {
            const res = await post('/auth/register', {
                name: '通道关着',
                email: 'password-phone-off@example.com',
                password: 'passw0rd!',
                phone: '13800002222',
            });
            expect(res.status).toBe(201);

            const user = await userRepo().findOneOrFail({
                where: { email: 'password-phone-off@example.com' },
                select: ['uuid', 'phone'],
            });
            expect(user.phone).toBe('+8613800002222');
        } finally {
            setEnvironment('AUTH_SMS_ENABLED', 'true');
        }
    });

    it('码错了就 401, 而且不会建号', async () => {
        await post('/auth/send-code', {
            channel: 'sms',
            target: PHONE_WRONG_CODE,
            purpose: 'register',
        });
        const good = sms.latestCode();
        const wrong = good === '000000' ? '111111' : '000000';

        const failed = await post('/auth/register-with-code', {
            name: '不该存在',
            channel: 'sms',
            target: PHONE_WRONG_CODE,
            code: wrong,
        });
        expect(failed.status).toBe(401);
        expect(await userRepo().findOne({ where: { phone: '+8613712345678' } })).toBeNull();
    });

    it('同一个码不能用第二次', async () => {
        await post('/auth/send-code', {
            channel: 'sms',
            target: PHONE_REUSE,
            purpose: 'register',
        });
        const code = sms.latestCode();

        const first = await post('/auth/register-with-code', {
            name: '复用一个码',
            channel: 'sms',
            target: PHONE_REUSE,
            code,
        });
        expect(first.status).toBe(201);

        const second = await post('/auth/login-with-code', {
            channel: 'sms',
            target: PHONE_REUSE,
            code,
        });
        expect(second.status).toBe(401);
    });

    it('冷却期内重复发码是 429', async () => {
        const first = await post('/auth/send-code', {
            channel: 'sms',
            target: PHONE_COOLDOWN,
            purpose: 'register',
        });
        expect(first.status).toBe(200);

        const second = await post('/auth/send-code', {
            channel: 'sms',
            target: PHONE_COOLDOWN,
            purpose: 'register',
        });
        expect(second.status).toBe(429);
    });

    it('对已注册的手机号发注册码是 409', async () => {
        await seedUser({ name: '已被占用', phone: '+8613112345678' });

        const conflict = await post('/auth/send-code', {
            channel: 'sms',
            target: PHONE_TAKEN,
            purpose: 'register',
        });
        expect(conflict.status).toBe(409);
    });

    it('目标格式不对是 400', async () => {
        const badPhone = await post('/auth/send-code', {
            channel: 'sms',
            target: '12345',
            purpose: 'register',
        });
        expect(badPhone.status).toBe(400);

        const badEmail = await post('/auth/send-code', {
            channel: 'email',
            target: 'nope',
            purpose: 'register',
        });
        expect(badEmail.status).toBe(400);
    });

    it('DTO 校验挡住非法的 channel / purpose', async () => {
        const badChannel = await post('/auth/send-code', {
            channel: 'telegram',
            target: PHONE_COOLDOWN,
            purpose: 'register',
        });
        expect(badChannel.status).toBe(400);

        const badPurpose = await post('/auth/send-code', {
            channel: 'sms',
            target: PHONE_COOLDOWN,
            purpose: 'reset-password',
        });
        expect(badPurpose.status).toBe(400);
    });

    it('通道关着时 503(而不是 500)', async () => {
        setEnvironment('AUTH_SMS_ENABLED', undefined);

        const sent = await post('/auth/send-code', {
            channel: 'sms',
            target: PHONE_COOLDOWN,
            purpose: 'login',
        });
        expect(sent.status).toBe(503);

        const registered = await post('/auth/register-with-code', {
            name: 'x',
            channel: 'sms',
            target: PHONE_COOLDOWN,
            code: '123456',
        });
        expect(registered.status).toBe(503);

        setEnvironment('AUTH_SMS_ENABLED', 'true');
    });

    it('没注册过的号也能要登录码, 但登录时 401 且不泄漏账号是否存在', async () => {
        const sent = await post('/auth/send-code', {
            channel: 'sms',
            target: PHONE_UNKNOWN,
            purpose: 'login',
        });
        expect(sent.status).toBe(200);

        const unknown = await post('/auth/login-with-code', {
            channel: 'sms',
            target: PHONE_UNKNOWN,
            code: sms.latestCode(),
        });
        expect(unknown.status).toBe(401);

        // 「码不对」这件事要换一个目标试: 同一个目标在冷却期内发不出第二条码。
        await seedUser({ name: '存在的用户', phone: '+8613212345678' });
        await post('/auth/send-code', {
            channel: 'sms',
            target: PHONE_ENUM,
            purpose: 'login',
        });
        const wrongCode = await post('/auth/login-with-code', {
            channel: 'sms',
            target: PHONE_ENUM,
            code: '000000',
        });
        expect(wrongCode.status).toBe(401);
        // 两种情况回同一句话 —— 否则这个端点就成了账号枚举器
        expect(unknown.body).toEqual(wrongCode.body);
    });
});
