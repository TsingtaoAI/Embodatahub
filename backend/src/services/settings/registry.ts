/**
 * 可配置项的白名单。
 *
 * 「通用设置框架」之所以通用是因为表是 key/value, 之所以**不放任**是因为这张注册表:
 * 界面只能读写登记在册的 key, 每个 key 还带着类型、默认值和校验。想加新的配置项 = 在这里
 * 加一条, 表结构、接口、页面都不用改。
 *
 * 每个字段带 `env` 是「界面优先、.env 兜底」那套的落点: 库里没有就读同名环境变量,
 * 再没有才用 `default`。所以上一件事已经上线的 `.env` 配置方式继续有效。
 */

export type FieldType = 'boolean' | 'string' | 'number' | 'secret';

export interface FieldSpec {
    /** 点分 key, 也是前端 i18n 的取值后缀(`settings.field.<key>`)。 */
    key: string;
    /** 兜底用的环境变量名。 */
    env: string;
    type: FieldType;
    /** 库里和环境变量都没有时的值; 空表示「未配置」。 */
    default?: string;
    /** 返回错误文案表示不合法, 返回 null 表示通过。 */
    validate?: (raw: string) => string | null;
}

export interface GroupSpec {
    id: string;
    fields: FieldSpec[];
}

const TRUE_WORDS = new Set(['true', '1', 'yes', 'on']);

/** 与上一件事 config.ts 里 `flag()` 同口径, 免得界面和 `.env` 认的词不一样。 */
export function parseBoolean(raw: string): boolean {
    return TRUE_WORDS.has(raw.trim().toLowerCase());
}

/**
 * 只认纯十进制整数字面量。用 `Number.parseInt` 会把 `'465.5'` / `'465abc'` 悄悄截断成
 * 465 再放行, 存进库的就是个和界面文案「必须是整数」对不上的值。
 */
function positiveInteger(raw: string): number | null {
    const text = raw.trim();
    if (!/^\d+$/.test(text)) {
        return null;
    }
    const parsed = Number(text);
    return Number.isSafeInteger(parsed) && parsed > 0 ? parsed : null;
}

const asPositiveInteger =
    (label: string) =>
    (raw: string): string | null =>
        positiveInteger(raw) === null ? `${label}必须是正整数` : null;

const asBoolean = (raw: string): string | null => {
    const value = raw.trim().toLowerCase();
    const known = [...TRUE_WORDS, 'false', '0', 'no', 'off'];
    return known.includes(value)
        ? null
        : '只接受 true/false(也认 1/0、yes/no、on/off)';
};

const asEmailish =
    (label: string) =>
    (raw: string): string | null =>
        raw.includes('@') ? null : `${label}看起来不是一个邮箱地址`;

const asPort = (raw: string): string | null => {
    const port = positiveInteger(raw);
    return port === null || port > 65_535 ? '端口必须是 1~65535 的整数' : null;
};

export const GROUPS: readonly GroupSpec[] = [
    {
        id: 'verification',
        fields: [
            {
                key: 'verification.sms.enabled',
                env: 'AUTH_SMS_ENABLED',
                type: 'boolean',
                default: 'false',
                validate: asBoolean,
            },
            {
                key: 'verification.sms.accessKeyId',
                env: 'ALIYUN_ACCESS_KEY_ID',
                type: 'secret',
            },
            {
                key: 'verification.sms.accessKeySecret',
                env: 'ALIYUN_ACCESS_KEY_SECRET',
                type: 'secret',
            },
            {
                key: 'verification.sms.signName',
                env: 'ALIYUN_SMS_SIGN_NAME',
                type: 'string',
            },
            {
                key: 'verification.sms.templateCode',
                env: 'ALIYUN_SMS_TEMPLATE_CODE',
                type: 'string',
            },
            // 注意: ALIYUN_SMS_ENDPOINT 故意**不在**这里。它只是测试留的缝, 一旦能由界面改
            // 就等于给管理员一个「让后端带着 AK/SK 请求任意 URL」的口子。它继续只从 .env 读。
            {
                key: 'verification.email.enabled',
                env: 'AUTH_EMAIL_CODE_ENABLED',
                type: 'boolean',
                default: 'false',
                validate: asBoolean,
            },
            {
                key: 'verification.email.host',
                env: 'SMTP_HOST',
                type: 'string',
            },
            {
                key: 'verification.email.port',
                env: 'SMTP_PORT',
                type: 'number',
                default: '465',
                validate: asPort,
            },
            {
                // 默认值取决于端口(465 就隐式 TLS), 所以这里不给 default ——
                // 由 config.ts 在两者都未配置时现场推断。
                key: 'verification.email.secure',
                env: 'SMTP_SECURE',
                type: 'boolean',
                validate: asBoolean,
            },
            {
                key: 'verification.email.user',
                env: 'SMTP_USER',
                type: 'string',
            },
            {
                key: 'verification.email.password',
                env: 'SMTP_PASS',
                type: 'secret',
            },
            {
                key: 'verification.email.from',
                env: 'SMTP_FROM',
                type: 'string',
                validate: asEmailish('发信人'),
            },
            {
                key: 'verification.code.ttlSeconds',
                env: 'AUTH_CODE_TTL_SECONDS',
                type: 'number',
                default: '300',
                validate: asPositiveInteger('有效期'),
            },
            {
                key: 'verification.code.cooldownSeconds',
                env: 'AUTH_CODE_COOLDOWN_SECONDS',
                type: 'number',
                default: '60',
                validate: asPositiveInteger('冷却时间'),
            },
            {
                key: 'verification.code.maxAttempts',
                env: 'AUTH_CODE_MAX_ATTEMPTS',
                type: 'number',
                default: '5',
                validate: asPositiveInteger('最大尝试次数'),
            },
            {
                key: 'verification.code.dailyCap',
                env: 'AUTH_CODE_DAILY_CAP',
                type: 'number',
                default: '10',
                validate: asPositiveInteger('每日上限'),
            },
        ],
    },
];

const BY_KEY = new Map<string, FieldSpec>(
    GROUPS.flatMap((group) => group.fields.map((field) => [field.key, field])),
);

/** 未知 key 返回 undefined —— 调用方据此拒绝写入(而不是悄悄存下一堆没人读的键)。 */
export function fieldSpec(key: string): FieldSpec | undefined {
    return BY_KEY.get(key);
}

export function groupSpec(id: string): GroupSpec | undefined {
    return GROUPS.find((group) => group.id === id);
}
