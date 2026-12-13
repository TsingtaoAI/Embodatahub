export function normalizeFilesystemPath(path: string) {
  return path.trim().replace(/^(['"])(.*)\1$/, "$2").trim();
}

/** Standalone RDS builds follow their Vite base; the host overrides this for embedded use. */
let apiBase = import.meta.env.BASE_URL.replace(/\/$/, "");

/** Set by the host when RDS is mounted directly into the main Vue application. */
export function configureApiBase(base: string) {
  apiBase = base.replace(/\/$/, "");
}

export function apiUrl(path: string): string {
  return `${apiBase}${path}`;
}

let refreshInFlight: Promise<boolean> | null = null;

/**
 * Refresh the shared same-origin host session once after a 401. Concurrent requests
 * reuse the same refresh call before retrying their RDS API request.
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
