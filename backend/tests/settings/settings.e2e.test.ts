/**
 * 管理员设置页的端到端 —— 真的走 HTTP(controller + guard + ValidationPipe + service),
 * 真的落库, 但**不碰生产库、不发真短信、不重启后端**:
 *
 * - 库: 一次性数据库 `rslstudio_settings_e2e`(dbuser 是超级用户), `synchronize: true`
 *       按 ALL_ENTITIES 建全表, 跑完删掉。生产库只用来建/删这个库。
 * - 鉴权: 直接往库里塞 ADMIN / USER 两个用户, 用 @nestjs/jwt 各自签一个 cookie
 *         (`authtoken`), 走真实的 JwtStrategy + AdminOnlyGuard。
 * - 短信: `ALIYUN_SMS_ENDPOINT` 指到本地 HTTP 桩, 断言发出去的签名参数与模板变量。
 * - Redis: 只读断言(测试发送不该写验证码), 以及验冷却键。
 *
 * 关键的一条「不重启立即生效」: SettingsService 的缓存是模块级的, PUT 打完就地更新,
 * `/auth/available-providers` 是同步读同一份缓存 —— 所以启用开关后**同一个进程里**
 * 下一次 GET 就该翻成 true。
 */

import {
    INestApplication,
    ValidationPipe,
} from '@nestjs/common';
import { ConfigService } from '@nestjs/config';
import { JwtModule, JwtService } from '@nestjs/jwt';
import { PassportModule } from '@nestjs/passport';
import { Test } from '@nestjs/testing';
import { getRepositoryToken } from '@nestjs/typeorm';
import cookieParser from 'cookie-parser';
import { Redis } from 'ioredis';
import { createServer as createHttpServer } from 'node:http';
import type { Server as HttpServer } from 'node:http';
import type { AddressInfo } from 'node:net';
import { Client } from 'pg';
import request from 'supertest';
import { DataSource } from 'typeorm';

import { ALL_ENTITIES, AffiliationGroupService } from '@rslstudio/backend-common';
import { redis as redisOptions } from '@rslstudio/backend-common/consts';
import { AccessGroupEntity } from '@rslstudio/backend-common/entities/auth/access-group.entity';
import { AccountEntity } from '@rslstudio/backend-common/entities/auth/account.entity';
import { ApiKeyEntity } from '@rslstudio/backend-common/entities/auth/api-key.entity';
import { GroupMembershipEntity } from '@rslstudio/backend-common/entities/auth/group-membership.entity';
import { SettingEntity } from '@rslstudio/backend-common/entities/settings/setting.entity';
import { UserEntity } from '@rslstudio/backend-common/entities/user/user.entity';
import { MissionAccessViewEntity } from '@rslstudio/backend-common/viewEntities/mission-access-view.entity';
import { ProjectAccessViewEntity } from '@rslstudio/backend-common/viewEntities/project-access-view.entity';
import env from '@rslstudio/backend-common/environment';
import { CookieNames, UserRole } from '@rslstudio/shared';

import { AuthController } from '@/endpoints/auth/auth.controller';
import { AdminOnlyGuard } from '@/endpoints/auth/guards';
import { JwtStrategy } from '@/endpoints/auth/jwt.strategy';
import { LocalAuthService } from '@/endpoints/auth/local.strategy';
import { SettingsController } from '@/endpoints/settings/settings.controller';
import { AuthService } from '@/services/auth.service';
import { decrypt } from '@/services/settings/crypto';
import { SettingsService } from '@/services/settings/settings.service';
import { UserService } from '@/services/user.service';
import { VerificationService } from '@/services/verification/verification.service';

const SCRATCH_DB = 'rslstudio_settings_e2e';
const JWT_SECRET = 'e2e-settings-jwt-secret';
const SETTINGS_SECRET = 'e2e-settings-encryption-secret';

const ADMIN_NAME = '设置管理员';
const USER_NAME = '普通用户';

/* ------------------------------------------------------------- 短信桩 ---- */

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
            const parameter = last?.TemplateParam;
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

/* ---------------------------------------------------------------- 环境 -- */

// 测试进程里一个相关的环境变量都不该漏进来: 设置层的三层回落(库 > .env > 默认)
// 只有在「.env 干净」时才测得准。逐条清掉, 只留三个我们自己钉死的。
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
    'AUTH_CODE_TTL_SECONDS',
    'AUTH_CODE_COOLDOWN_SECONDS',
    'AUTH_CODE_MAX_ATTEMPTS',
    'AUTH_CODE_DAILY_CAP',
    'VITE_USE_FAKE_OAUTH_FOR_DEVELOPMENT',
    'JWT_SECRET',
    'SETTINGS_SECRET',
] as const;

const savedEnvironment = new Map<string, string | undefined>();

const setEnvironment = (key: string, value: string | undefined): void => {
    if (!savedEnvironment.has(key)) savedEnvironment.set(key, process.env[key]);
    if (value === undefined) delete process.env[key];
    else process.env[key] = value;
};

/* ------------------------------------------------------------ 用例数据 --- */

const SMOKE_PHONE = '13812345678';
const SMOKE_PHONE_E164 = '+8613812345678';

const CREDS = {
    'verification.sms.accessKeyId': 'AKIAIOSFODNN7EXAMPLE',
    'verification.sms.accessKeySecret':
        'wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY',
    'verification.sms.signName': '测试签名',
    'verification.sms.templateCode': 'SMS_123456789',
} as const;

const SMS_ENABLED = 'verification.sms.enabled';

const adminConnection = (): Client =>
    new Client({
        host: env.DB_HOST,
        port: env.DB_PORT,
        user: env.DB_USER,
        password: env.DB_PASSWORD,
        database: env.DB_DATABASE,
    });

const dropScratch = async (admin: Client): Promise<void> => {
    await admin.query(`DROP DATABASE IF EXISTS "${SCRATCH_DB}" WITH (FORCE)`);
};

describe('管理员设置 (端到端)', () => {
    let app: INestApplication;
    let dataSource: DataSource;
    let sms: SmsStub;
    let redis: Redis;
    let jwtService: JwtService;
    let settingsService: SettingsService;
    let adminToken: string;
    let userToken: string;
    let adminUuid: string;

    const server = () => app.getHttpServer();
    const settingRepo = () => dataSource.getRepository(SettingEntity);
    const cookie = (token: string): string =>
        `${CookieNames.AUTH_TOKEN}=${token}`;

    const getAs = (path: string, token?: string) => {
        const request_ = request(server()).get(path);
        return token === undefined ? request_ : request_.set('Cookie', cookie(token));
    };
    const putAs = (
        path: string,
        token: string | undefined,
        body: Record<string, unknown>,
    ) => {
        const request_ = request(server()).put(path);
        if (token !== undefined) request_.set('Cookie', cookie(token));
        return request_.send(body);
    };
    const postAs = (
        path: string,
        token: string | undefined,
        body: Record<string, unknown>,
    ) => {
        const request_ = request(server()).post(path);
        if (token !== undefined) request_.set('Cookie', cookie(token));
        return request_.send(body);
    };

    interface FieldView {
        key: string;
        type: string;
        source: string;
        masked: string | null;
        hasValue: boolean;
        overridden: boolean;
        value: string | null;
    }
    const field = (
        body: { fields: FieldView[] },
        key: string,
    ): FieldView => {
        const found = body.fields.find((item) => item.key === key);
        expect(found).toBeDefined();
        return found!;
    };

    /**
     * 每个用例前把自己造的状态清干净: 清空 setting 表、清掉可能被改过的 env、
     * 重新水合缓存。不这么做的话, 上一用例写进模块级缓存的值会串到下一用例 ——
     * 而「串状态」正是这套测试最想抓的 bug。
     */
    const resetSettings = async (): Promise<void> => {
        await settingRepo().clear();
        // 「测试发送」的冷却是按管理员 uuid 计的、TTL 60 秒。不清掉的话, 同一进程里
        // 下一个用例的第一发就会被上一发的冷却挡成 429 —— 那是测试串状态, 不是被测行为。
        try {
            await redis.del(`vcode:test:${adminUuid}`);
        } catch {
            // 连接还没就绪时跳过; 那些键自带 60s TTL。
        }
        for (const key of MANAGED_ENV) setEnvironment(key, undefined);
        setEnvironment('JWT_SECRET', JWT_SECRET);
        setEnvironment('SETTINGS_SECRET', SETTINGS_SECRET);
        setEnvironment('VITE_USE_FAKE_OAUTH_FOR_DEVELOPMENT', 'false');
        await settingsService.onModuleInit();
    };

    beforeAll(async () => {
        for (const key of MANAGED_ENV) savedEnvironment.set(key, process.env[key]);

        const admin = adminConnection();
        await admin.connect();
        await dropScratch(admin);
        await admin.query(`CREATE DATABASE "${SCRATCH_DB}"`);
        await admin.end();

        sms = await startSmsStub();

        setEnvironment('JWT_SECRET', JWT_SECRET);
        setEnvironment('SETTINGS_SECRET', SETTINGS_SECRET);
        setEnvironment('VITE_USE_FAKE_OAUTH_FOR_DEVELOPMENT', 'false');
        for (const key of MANAGED_ENV) {
            if (
                key !== 'JWT_SECRET' &&
                key !== 'SETTINGS_SECRET' &&
                key !== 'VITE_USE_FAKE_OAUTH_FOR_DEVELOPMENT'
            ) {
                setEnvironment(key, undefined);
            }
        }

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
                PassportModule.register({ defaultStrategy: 'jwt' }),
                JwtModule.register({
                    secret: JWT_SECRET,
                    signOptions: { expiresIn: '60m' },
                }),
            ],
            controllers: [SettingsController, AuthController],
            providers: [
                SettingsService,
                VerificationService,
                AuthService,
                AffiliationGroupService,
                LocalAuthService,
                JwtStrategy,
                AdminOnlyGuard,
                UserService,
                { provide: DataSource, useValue: dataSource },
                {
                    provide: getRepositoryToken(SettingEntity),
                    useValue: dataSource.getRepository(SettingEntity),
                },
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
                {
                    provide: getRepositoryToken(ApiKeyEntity),
                    useValue: dataSource.getRepository(ApiKeyEntity),
                },
                {
                    provide: getRepositoryToken(ProjectAccessViewEntity),
                    useValue: dataSource.getRepository(ProjectAccessViewEntity),
                },
                {
                    provide: getRepositoryToken(MissionAccessViewEntity),
                    useValue: dataSource.getRepository(MissionAccessViewEntity),
                },
                // AuthService 构造时就要读它; 给空配置即可, 与这套用例无关。
                {
                    provide: ConfigService,
                    useValue: {
                        get: (key: string) =>
                            key === 'accessConfig'
                                ? { emails: [], access_groups: [] }
                                : undefined,
                    },
                },
            ],
        }).compile();

        app = moduleReference.createNestApplication();
        // 生产 main.ts 里就这么挂的 —— JwtStrategy 从 cookie 里取 token。
        app.use(cookieParser());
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

        jwtService = app.get(JwtService);
        settingsService = app.get(SettingsService);

        const userRepo = dataSource.getRepository(UserEntity);
        const adminUser = await userRepo.save(
            userRepo.create({
                name: ADMIN_NAME,
                role: UserRole.ADMIN,
                avatarUrl: '',
            }),
        );
        const normalUser = await userRepo.save(
            userRepo.create({
                name: USER_NAME,
                role: UserRole.USER,
                avatarUrl: '',
            }),
        );
        adminUuid = adminUser.uuid;
        adminToken = jwtService.sign({ uuid: adminUser.uuid });
        userToken = jwtService.sign({ uuid: normalUser.uuid });

        redis = new Redis({
            host: redisOptions.host,
            port: redisOptions.port,
            enableOfflineQueue: false,
            maxRetriesPerRequest: 1,
        });

        await resetSettings();
    }, 60_000);

    afterAll(async () => {
        if (redis) {
            try {
                await redis.del(`vcode:test:${adminUuid}`);
            } catch {
                // 连接没就绪就算了, 键本身带 60s TTL。
            }
            redis.disconnect();
        }
        if (app) await app.close();
        if (dataSource?.isInitialized) await dataSource.destroy();
        if (sms) await sms.close();

        const admin = adminConnection();
        await admin.connect();
        await dropScratch(admin);
        await admin.end();

        for (const [key, value] of savedEnvironment) {
            if (value === undefined) delete process.env[key];
            else process.env[key] = value;
        }
    }, 60_000);

    beforeEach(async () => {
        await resetSettings();
    });

    /* ------------------------------------------------------------ 鉴权 ---- */

    it('没有 cookie 一律 401', async () => {
        expect((await getAs('/settings/groups')).status).toBe(401);
        expect((await getAs('/settings/groups/verification')).status).toBe(401);
        expect(
            (
                await putAs('/settings/groups/verification', undefined, {
                    values: {},
                })
            ).status,
        ).toBe(401);
        expect(
            (
                await postAs('/settings/verification/test', undefined, {
                    channel: 'sms',
                    target: SMOKE_PHONE,
                })
            ).status,
        ).toBe(401);
    });

    it('普通用户 403(菜单隐藏不是安全边界, guard 才是)', async () => {
        expect((await getAs('/settings/groups', userToken)).status).toBe(403);
        expect(
            (await getAs('/settings/groups/verification', userToken)).status,
        ).toBe(403);
        expect(
            (
                await putAs('/settings/groups/verification', userToken, {
                    values: { [SMS_ENABLED]: 'true' },
                })
            ).status,
        ).toBe(403);
        expect(
            (
                await postAs('/settings/verification/test', userToken, {
                    channel: 'sms',
                    target: SMOKE_PHONE,
                })
            ).status,
        ).toBe(403);
    });

    it('管理员 200, 分组视图形状正确', async () => {
        const groups = await getAs('/settings/groups', adminToken);
        expect(groups.status).toBe(200);
        expect(groups.body).toEqual({ ids: ['verification'] });

        const view = await getAs('/settings/groups/verification', adminToken);
        expect(view.status).toBe(200);
        expect(view.body.id).toBe('verification');
        expect(view.body.fields).toHaveLength(16);
        expect(view.body.secretWritable).toBe(true);
        expect(typeof view.body.smsAvailable).toBe('boolean');
        expect(typeof view.body.emailAvailable).toBe('boolean');
    });

    it('未知分组 404', async () => {
        expect((await getAs('/settings/groups/nope', adminToken)).status).toBe(
            404,
        );
        expect(
            (
                await putAs('/settings/groups/nope', adminToken, {
                    values: {},
                })
            ).status,
        ).toBe(404);
    });

    /* -------------------------------------------------- 密钥只落密文 ---- */

    it('写凭证: 响应只给掩码, 库里存的是密文', async () => {
        const put = await putAs('/settings/groups/verification', adminToken, {
            values: CREDS,
        });
        expect(put.status).toBe(200);

        // 响应里: 密钥字段只有 masked, value 恒为 null; 非密钥字段给明文。
        for (const [key, plain] of Object.entries(CREDS)) {
            const view = field(put.body, key);
            expect(view.source).toBe('db');
            expect(view.overridden).toBe(true);
            expect(view.hasValue).toBe(true);
            if (view.type === 'secret') {
                expect(view.value).toBeNull();
                expect(view.masked).not.toBeNull();
                expect(view.masked).not.toContain(plain);
            } else {
                expect(view.value).toBe(plain);
            }
        }
        expect(field(put.body, 'verification.sms.accessKeyId').masked).toBe(
            'AKIA••••MPLE',
        );

        // 随后的 GET 也一样。
        const view = await getAs('/settings/groups/verification', adminToken);
        expect(view.status).toBe(200);
        for (const [key, plain] of Object.entries(CREDS)) {
            const read = field(view.body, key);
            expect(read.value).toBe(read.type === 'secret' ? null : plain);
        }
        expect(field(view.body, 'verification.sms.signName').masked).toBeNull();

        // 原始响应文本里绝不能出现**密钥**明文(不是只看解析后的字段)。
        const raw = view.text;
        for (const [key, plain] of Object.entries(CREDS)) {
            if (field(put.body, key).type === 'secret') {
                expect(raw).not.toContain(plain);
            }
        }
        expect(raw).not.toContain(CREDS['verification.sms.accessKeySecret']);

        // 库里: value 是 v1 密文, decrypt 能还原, 明文不在列里。
        const rows = await settingRepo().find({
            select: ['key', 'value', 'secret'],
            where: Object.keys(CREDS).map((key) => ({ key })),
        });
        expect(rows).toHaveLength(4);
        for (const row of rows) {
            const plain = CREDS[row.key as keyof typeof CREDS];
            if (row.secret) {
                expect(row.value.startsWith('v1:')).toBe(true);
                expect(row.value).not.toBe(plain);
                expect(row.value).not.toContain(plain);
                expect(decrypt(row.value)).toBe(plain);
            } else {
                expect(row.value).toBe(plain);
            }
        }
    });

    /* --------------------------------------- 头条: 不重启立即生效 ---- */

    it('开关关着且没凭证 → sms:false; 存凭证后打开开关 → 同一进程立即 sms:true; 清掉覆盖 → 回落默认 false', async () => {
        expect(process.env.AUTH_SMS_ENABLED).toBeUndefined();

        const before = await getAs('/auth/available-providers');
        expect(before.status).toBe(200);
        expect(before.body).toMatchObject({ sms: false });

        // 先存凭证: 通道仍不可用, 因为开关还没开。
        const creds = await putAs('/settings/groups/verification', adminToken, {
            values: CREDS,
        });
        expect(creds.status).toBe(200);
        const withCreds = await getAs('/auth/available-providers');
        expect(withCreds.body).toMatchObject({ sms: false });

        // 打开开关 —— 不重启, 下一次 GET 就该翻。
        const enabled = await putAs('/settings/groups/verification', adminToken, {
            values: { [SMS_ENABLED]: 'true' },
        });
        expect(enabled.status).toBe(200);
        expect(field(enabled.body, SMS_ENABLED)).toMatchObject({
            source: 'db',
            overridden: true,
            hasValue: true,
            value: 'true',
        });

        const on = await getAs('/auth/available-providers');
        expect(on.body).toMatchObject({ sms: true });

        // 清掉覆盖(= 空串), env 也没有 → 回落到注册表默认值 false。
        const cleared = await putAs(
            '/settings/groups/verification',
            adminToken,
            { values: { [SMS_ENABLED]: '' } },
        );
        expect(cleared.status).toBe(200);
        expect(field(cleared.body, SMS_ENABLED)).toMatchObject({
            source: 'default',
            overridden: false,
            value: 'false',
        });

        const off = await getAs('/auth/available-providers');
        expect(off.body).toMatchObject({ sms: false });

        // 库里那条覆盖行确实被删了。
        const row = await settingRepo().findOne({
            select: ['uuid', 'key'],
            where: { key: SMS_ENABLED },
        });
        expect(row).toBeNull();
    });

    /* ------------------------------------------------------- 三层回落 ---- */

    it('env 有值时 source:env, 写库后翻成 db 且库里的值赢', async () => {
        setEnvironment('SMTP_HOST', 'smtp.env.example.com');

        const fromEnvironment = await getAs('/settings/groups/verification', adminToken);
        expect(field(fromEnvironment.body, 'verification.email.host')).toMatchObject({
            source: 'env',
            overridden: false,
            hasValue: true,
            value: 'smtp.env.example.com',
        });

        const written = await putAs('/settings/groups/verification', adminToken, {
            values: { 'verification.email.host': 'smtp.db.example.com' },
        });
        expect(written.status).toBe(200);
        expect(field(written.body, 'verification.email.host')).toMatchObject({
            source: 'db',
            overridden: true,
            value: 'smtp.db.example.com',
        });

        const readBack = await getAs('/settings/groups/verification', adminToken);
        expect(field(readBack.body, 'verification.email.host')).toMatchObject({
            source: 'db',
            value: 'smtp.db.example.com',
        });

        // 清掉覆盖 → 又回到 .env。
        const cleared = await putAs('/settings/groups/verification', adminToken, {
            values: { 'verification.email.host': '' },
        });
        expect(field(cleared.body, 'verification.email.host')).toMatchObject({
            source: 'env',
            overridden: false,
            value: 'smtp.env.example.com',
        });
    });

    it('端口: 库 > env > 默认值', async () => {
        // 三处都没有 → 注册表默认 465
        expect(
            field(
                (await getAs('/settings/groups/verification', adminToken)).body,
                'verification.email.port',
            ),
        ).toMatchObject({ source: 'default', value: '465', overridden: false });

        setEnvironment('SMTP_PORT', '2525');
        expect(
            field(
                (await getAs('/settings/groups/verification', adminToken)).body,
                'verification.email.port',
            ),
        ).toMatchObject({ source: 'env', value: '2525' });

        await putAs('/settings/groups/verification', adminToken, {
            values: { 'verification.email.port': '587' },
        });
        expect(
            field(
                (await getAs('/settings/groups/verification', adminToken)).body,
                'verification.email.port',
            ),
        ).toMatchObject({ source: 'db', value: '587' });

        await putAs('/settings/groups/verification', adminToken, {
            values: { 'verification.email.port': '' },
        });
        expect(
            field(
                (await getAs('/settings/groups/verification', adminToken)).body,
                'verification.email.port',
            ),
        ).toMatchObject({ source: 'env', value: '2525' });
    });

    /* ------------------------------------------------------ PUT 语义 ---- */

    it('缺席的 key 不动, 空串清除覆盖', async () => {
        await putAs('/settings/groups/verification', adminToken, {
            values: {
                'verification.email.host': 'keep.example.com',
                'verification.email.port': '2525',
            },
        });

        // 只提交 host: port 应原样保留。
        const onlyHost = await putAs('/settings/groups/verification', adminToken, {
            values: { 'verification.email.host': 'changed.example.com' },
        });
        expect(onlyHost.status).toBe(200);
        expect(field(onlyHost.body, 'verification.email.host')).toMatchObject({
            source: 'db',
            value: 'changed.example.com',
        });
        expect(field(onlyHost.body, 'verification.email.port')).toMatchObject({
            source: 'db',
            overridden: true,
            value: '2525',
        });

        // 空串清除 port 的覆盖 → 回默认 465。
        const cleared = await putAs('/settings/groups/verification', adminToken, {
            values: { 'verification.email.port': '' },
        });
        expect(field(cleared.body, 'verification.email.port')).toMatchObject({
            source: 'default',
            overridden: false,
            value: '465',
        });
        expect(field(cleared.body, 'verification.email.host')).toMatchObject({
            source: 'db',
            value: 'changed.example.com',
        });
    });

    /* ------------------------------------------------------- 参数校验 ---- */

    it('未知 key / 非法值 / 非字符串值都是 400', async () => {
        const unknown = await putAs('/settings/groups/verification', adminToken, {
            values: { 'verification.sms.endpoint': 'http://evil.example.com' },
        });
        expect(unknown.status).toBe(400);

        const badPort = await putAs('/settings/groups/verification', adminToken, {
            values: { 'verification.email.port': '70000' },
        });
        expect(badPort.status).toBe(400);

        const zeroPort = await putAs('/settings/groups/verification', adminToken, {
            values: { 'verification.email.port': '0' },
        });
        expect(zeroPort.status).toBe(400);

        const badBoolean = await putAs(
            '/settings/groups/verification',
            adminToken,
            { values: { [SMS_ENABLED]: 'maybe' } },
        );
        expect(badBoolean.status).toBe(400);

        // JSON 数字: DTO 上只写了 `Record<string, string>` 的类型声明, 拦不住运行时的数字 ——
        // service 里的 typeof 检查是最后一道闸。
        const numeric = await putAs('/settings/groups/verification', adminToken, {
            values: { 'verification.email.host': 12_345 },
        });
        expect(numeric.status).toBe(400);

        // 400 之后什么都没写进去。
        expect(await settingRepo().count()).toBe(0);
    });

    /* ------------------------------------------------------- 测试发送 ---- */

    it('测试发送: 开关还关着也能发, 桩收到 6 位码, 第二次 429, 且不写验证码到 Redis', async () => {
        setEnvironment('ALIYUN_SMS_ENDPOINT', sms.url);

        // 凭证齐了, 但开关故意不打开。
        await putAs('/settings/groups/verification', adminToken, {
            values: CREDS,
        });
        expect(process.env.AUTH_SMS_ENABLED).toBeUndefined();

        const first = await postAs('/settings/verification/test', adminToken, {
            channel: 'sms',
            target: SMOKE_PHONE,
        });
        // Nest 对 POST 的默认状态码是 201。
        expect(first.status).toBe(201);
        expect(first.body).toMatchObject({ ok: true });

        const query = sms.queries.at(-1);
        expect(query).toBeDefined();
        expect(query?.Action).toBe('SendSms');
        expect(query?.PhoneNumbers).toBe(SMOKE_PHONE_E164);
        expect(query?.SignName).toBe(CREDS['verification.sms.signName']);
        expect(query?.TemplateCode).toBe(
            CREDS['verification.sms.templateCode'],
        );
        const code = sms.latestCode();
        expect(code).toMatch(/^\d{6}$/);

        // 冷却按管理员算: 立刻再来一发就是 429。
        const second = await postAs('/settings/verification/test', adminToken, {
            channel: 'sms',
            target: SMOKE_PHONE,
        });
        expect(second.status).toBe(429);

        // 测试发送不走 issue(), 所以 Redis 里不该有验证码(也没有那个 target 的冷却键)。
        expect(await redis.exists(`vcode:register:sms:${SMOKE_PHONE_E164}`)).toBe(
            0,
        );
        expect(await redis.exists(`vcode:login:sms:${SMOKE_PHONE_E164}`)).toBe(0);
    });

    it('测试发送: 目标格式不对 400, 凭证不全 503', async () => {
        const badTarget = await postAs('/settings/verification/test', adminToken, {
            channel: 'sms',
            target: '12345',
        });
        expect(badTarget.status).toBe(400);

        // 没写凭证时 smsConfig(false) 仍是 null → 503(而不是 400/500)。
        const noCreds = await postAs('/settings/verification/test', adminToken, {
            channel: 'sms',
            target: SMOKE_PHONE,
        });
        expect(noCreds.status).toBe(503);
    });
});
