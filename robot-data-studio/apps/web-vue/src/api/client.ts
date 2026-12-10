export function normalizeFilesystemPath(path: string) {
  return path.trim().replace(/^(['"])(.*)\1$/, "$2").trim();
}

/** 生产环境子应用挂在 /rds/ 下，API 要带同样前缀；dev 下 BASE_URL 为 "/" ⇒ 空前缀 */
export const API_BASE = import.meta.env.BASE_URL.replace(/\/$/, "");

export function apiUrl(path: string): string {
  return `${API_BASE}${path}`;
}

let refreshInFlight: Promise<boolean> | null = null;

/**
 * 子应用的 fetch 不会自动续期:主站的 axios 拦截器只在父页面自己发请求时才刷新,
 * 所以我们停在 iframe 里操作时,authtoken 一过期子应用就全线 401。
 * 这里主动向主站换一次新 token。并发的 401 共用同一个请求,避免打出一串 refresh-token。
 */
function refreshSession(): Promise<boolean> {
  if (!refreshInFlight) {
    refreshInFlight = fetch("/auth/refresh-token", { method: "POST" })
      .then((response) => response.ok)
      .catch(() => false)
      .finally(() => {
        refreshInFlight = null;
      });
  }
  return refreshInFlight;
}

/**
 * 401 时续期一次并重试。"/auth/refresh-token" 是刻意用根绝对路径 ——
 * 它就该命中主站 NestJS(不是 RDS 后端),这也正是本函数存在的理由。
 * 其余所有后端调用仍必须走 apiUrl()。
 */
export async function fetchWithAuth(input: string, init?: RequestInit): Promise<Response> {
  const response = await fetch(input, init);
  if (response.status !== 401 || !(await refreshSession())) {
    return response;
  }
  return fetch(input, init);
}

export async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetchWithAuth(apiUrl(url), {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({ detail: response.statusText }));
    throw new Error(body.detail ?? "Request failed");
  }
  return response.json();
}
