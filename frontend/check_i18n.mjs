/**
 * i18n 缺键守卫。
 *
 * 为什么需要它：`boot/i18n.ts` 设了 `fallbackLocale: 'zh-CN'`，所以 en 侧缺 key
 * 时**不会报错**，会静默回落成中文——界面看着「没翻译」，但没有任何信号。
 * 单源字典（`messages.ts` 派生两份 locale）只保证 zh/en 不会互缺，**保证不了
 * 代码里写的 key 拼错了**。这个脚本补上后者。
 *
 * 用法：node check_i18n.mjs [--list-unused]
 *   - 代码引用了但不存在的 key  → 退出码 1
 *   - 字典里存在但没人引用的 key → 仅提示（routes.ts 的 displayName 是动态查表，
 *     静态扫不到，所以「未使用」不能当错误）
 */
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';

const ROOT = new URL('.', import.meta.url).pathname;
const SRC = join(ROOT, 'src');
const MESSAGES = join(SRC, 'i18n/messages.ts');
const ROUTES = join(SRC, 'router/routes.ts');

const KEY_RE = /^\s*'([^']+)':\s*\[/gm;
// 前面加负向断言，避免把 `emit(` / `post(` / `get(` 之类的尾巴当 t() 调用；
// 同时要认模块级 getter 里的 `i18n.global.t('...')` / `global.t('...')`。
const CALL_RE = /(?<![A-Za-z0-9_$.])(?:i18n\.global\.|global\.)?\$?t\(\s*'([^']+)'/g;
const DISPLAY_RE = /displayName:\s*'([^']+)'/g;

const dictionary = new Set();
for (const m of readFileSync(MESSAGES, 'utf8').matchAll(KEY_RE)) {
    dictionary.add(m[1]);
}

const walk = (dir) =>
    readdirSync(dir).flatMap((name) => {
        const p = join(dir, name);
        return statSync(p).isDirectory() ? walk(p) : [p];
    });

const sources = walk(SRC).filter(
    (p) =>
        /\.(vue|ts)$/.test(p) &&
        !p.startsWith(join(SRC, 'i18n')) &&
        !/\.bak[.\d_]*\./.test(p),
);

const referenced = new Map();
for (const p of sources) {
    const rel = relative(ROOT, p);
    for (const m of readFileSync(p, 'utf8').matchAll(CALL_RE)) {
        if (!referenced.has(m[1])) referenced.set(m[1], new Set());
        referenced.get(m[1]).add(rel);
    }
}

// routes.ts 的 displayName 以 ':' 开头的是占位符（运行时会被替换成项目/采集任务
// 等真实名称），其余才是字典 key —— 见 bread-crumb-navigation.vue 的 isPlaceholder。
const routeKeys = new Set();
if (statSync(ROUTES, { throwIfNoEntry: false })) {
    for (const m of readFileSync(ROUTES, 'utf8').matchAll(DISPLAY_RE)) {
        if (!m[1].startsWith(':')) routeKeys.add(m[1]);
    }
}

const missing = [];
for (const [key, files] of [...referenced, ...[...routeKeys].map((k) => [k, new Set(['src/router/routes.ts'])])]) {
    if (!dictionary.has(key)) missing.push([key, files]);
}

console.log(`字典 key ${dictionary.size} 个；代码引用 ${referenced.size} 个；路由 displayName ${routeKeys.size} 个`);

if (missing.length) {
    console.error(`\n❌ 引用了字典里不存在的 key：${missing.length} 个`);
    for (const [key, files] of missing.sort((a, b) => a[0].localeCompare(b[0]))) {
        console.error(`   ${key}  ← ${[...files].join(', ')}`);
    }
    process.exit(1);
}
console.log('✅ 所有被引用的 key 都在字典里');

const unused = [...dictionary].filter((k) => !referenced.has(k) && !routeKeys.has(k));
if (unused.length) {
    console.log(`\n（提示）字典里未被静态引用的 key：${unused.length} 个`);
    if (process.argv.includes('--list-unused')) console.log(unused.sort().join('\n'));
}
