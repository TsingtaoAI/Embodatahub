/**
 * 「用户使用了哪个功能模块」的**唯一判定来源**。
 *
 * 输入是原始路径 —— 既可能是前端路由(`/projects`、`/admin/settings`), 也可能是后端接口
 * 路径(`/settings/groups`、`/api/streams`; nginx 是原样透传, 不带重写, 见
 * `deploy/public/default.conf` 里那条 `location ~ ^/(api|auth|...|settings)` 正则)。
 * 所以这张表要同时覆盖两套命名空间。
 *
 * 只对外给 id; 显示名在前端 i18n(`frontend/src/i18n/messages.ts` 的 `usage.module.<id>`,
 * 缺 key 时回落显示 id 原文) —— 与 `settings.group.<id>` 同一套路。
 */

export interface UsageModuleSpec {
    readonly id: string;
    readonly pathPrefixes: readonly string[];
}

export const USAGE_MODULES: readonly UsageModuleSpec[] = [
    { id: 'dashboard', pathPrefixes: ['/dashboard'] },
    { id: 'datatable', pathPrefixes: ['/datatable'] },
    { id: 'upload', pathPrefixes: ['/upload'] },
    { id: 'file', pathPrefixes: ['/files'] },
    { id: 'project', pathPrefixes: ['/projects', '/project/', '/oldProject'] },
    { id: 'mission', pathPrefixes: ['/mission', '/missions'] },
    { id: 'action', pathPrefixes: ['/actions', '/action/', '/templates'] },
    { id: 'queue', pathPrefixes: ['/queue'] },
    { id: 'worker', pathPrefixes: ['/worker'] },
    { id: 'user', pathPrefixes: ['/user-profile', '/user'] },
    {
        id: 'access',
        pathPrefixes: ['/access', '/access-groups', '/access-group/'],
    },
    { id: 'settings', pathPrefixes: ['/admin/settings', '/settings'] },
    {
        id: 'robot-data-studio',
        pathPrefixes: ['/robot-data-studio', '/rds'],
    },
    { id: 'spark-studio', pathPrefixes: ['/spark-studio', '/spark'] },
    { id: 'world-model', pathPrefixes: ['/world-model'] },
    {
        id: 'stream-monitor',
        pathPrefixes: ['/stream-monitor', '/api/streams'],
    },
    { id: 'tag', pathPrefixes: ['/tag', '/tagType'] },
    { id: 'topic', pathPrefixes: ['/topic'] },
    { id: 'category', pathPrefixes: ['/category'] },
    {
        id: 'integration',
        pathPrefixes: ['/integrations', '/graphql', '/swagger', '/hooks'],
    },
    { id: 'auth', pathPrefixes: ['/auth'] },
    { id: 'metrics', pathPrefixes: ['/metrics'] },
    { id: 'about', pathPrefixes: ['/about'] },
];

export const UNKNOWN_MODULE = 'other';

/**
 * 前缀长度降序展开一次, 使匹配天然是「最长前缀优先」:
 * `/access-groups` 不会被 `/access` 这类更短的规则截胡(两者同模块时无所谓, 但
 * `/settings` 与 `/admin/settings` 这种跨来源的复用就不会互相干扰)。
 */
const FLAT_PREFIXES: readonly { prefix: string; id: string }[] = USAGE_MODULES.flatMap(
    (module) => module.pathPrefixes.map((prefix) => ({ prefix, id: module.id })),
).sort((a, b) => b.prefix.length - a.prefix.length);

/** 去掉 query/hash, 只留路径。 */
const pathOnly = (path: string): string => {
    const cut = path.search(/[?#]/);
    return cut === -1 ? path : path.slice(0, cut);
};

/**
 * 路径 → 模块 id, 认不出就回 `'other'`(不抛错, 也不猜)。
 *
 * 前缀必须落在边界上: `/user-profile` 不该被 `/userx` 之类匹配, 所以命中后还要求
 * 下一个字符是结尾或 `/`。
 */
export const resolveModule = (path: string): string => {
    const normalized = pathOnly(path);

    for (const { prefix, id } of FLAT_PREFIXES) {
        if (!normalized.startsWith(prefix)) continue;

        const rest = normalized.slice(prefix.length);
        if (rest === '' || rest.startsWith('/')) return id;
    }

    return UNKNOWN_MODULE;
};

export const moduleIds = (): string[] =>
    USAGE_MODULES.map((module) => module.id);
