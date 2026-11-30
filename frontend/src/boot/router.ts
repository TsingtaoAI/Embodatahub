// @ts-ignore
import { defineBoot } from '#q-app/wrappers';
import ROUTES, { PUBLIC_ROUTES } from 'src/router/routes';
import { isAuthenticated } from 'src/services/auth';
import { reportPageView } from 'src/services/usage';
import { Router } from 'vue-router';

/**
 * 前端重建后, 旧 index.html 引用的 hash 分片会 404, 懒加载路由会静默中止。
 * Vite 在动态 import 失败时抛 vite:preloadError —— 自动刷新一次去拿新入口。
 */
const PRELOAD_RELOAD_KEY = 'rsl:preload-reload-at';
const PRELOAD_RELOAD_COOLDOWN_MS = 60_000;

globalThis.addEventListener?.('vite:preloadError', () => {
    try {
        const now = Date.now();
        const last = Number(sessionStorage.getItem(PRELOAD_RELOAD_KEY) ?? '0');
        if (now - last < PRELOAD_RELOAD_COOLDOWN_MS) {
            return;
        }
        sessionStorage.setItem(PRELOAD_RELOAD_KEY, String(now));
    } catch {
        // 存不了状态就不刷 —— 否则分片真缺失时会无限刷新。
        return;
    }
    globalThis.location.reload();
});

/** 同一路径 5 秒内只上报一次 —— q-table 翻页、重渲染不该被算成多次浏览。 */
const PAGE_VIEW_DEDUP_MS = 5000;
let lastPageViewPath: string | null = null;
let lastPageViewAt = 0;

const reportPageViewOnce = (path: string): void => {
    const now = Date.now();
    if (path === lastPageViewPath && now - lastPageViewAt < PAGE_VIEW_DEDUP_MS) {
        return;
    }
    lastPageViewPath = path;
    lastPageViewAt = now;

    // 旁路: 离线/被拦截器吞掉都只当没发生, 绝不能影响导航。
    void reportPageView(path).catch(() => undefined);
};

let routerInstance: Router;
// eslint-disable-next-line @typescript-eslint/no-unsafe-call
export default defineBoot(({ router }: { router: Router }) => {
    routerInstance = router;

    routerInstance.afterEach(async (to) => {
        const auth = await isAuthenticated();
        if (auth && to.path === ROUTES.HOME.path) {
            return routerInstance.push(ROUTES.DASHBOARD.path);
        }

        // 只报已登录用户的真实路由; 登录页/落地页不是「使用」。
        if (auth && !PUBLIC_ROUTES.some((route) => route.path === to.path)) {
            reportPageViewOnce(to.path);
        }
    });

    routerInstance.beforeEach(async (to) => {
        // check if it's a public route
        if (PUBLIC_ROUTES.some((route) => route.path === to.path)) {
            return;
        }

        // check if the user is authenticated, if not redirect to login page
        const auth = await isAuthenticated();
        if (!auth && to.path !== ROUTES.LOGIN.path) {
            // Save the target route to redirect after login
            localStorage.setItem('redirectAfterLogin', to.fullPath);
            return ROUTES.LOGIN.path;
        }

        if (to.path === ROUTES.LANDING.path) {
            const redirectAfterLogin =
                localStorage.getItem('redirectAfterLogin');
            if (redirectAfterLogin) {
                // If a target after login is saved, redirect to it
                return redirectAfterLogin;
            }
        }
        if (auth && to.path === ROUTES.LOGIN.path) {
            return ROUTES.DASHBOARD.path;
        }
    });
});

export { routerInstance };
