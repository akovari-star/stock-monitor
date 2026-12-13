// Thin fetch wrapper: JSON, CSRF header, auth handling, request de-duplication for GETs.

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

type Listener = () => void;
const unauthListeners = new Set<Listener>();
export function onUnauthorized(fn: Listener) {
  unauthListeners.add(fn);
  return () => unauthListeners.delete(fn);
}

const inflight = new Map<string, Promise<any>>();

async function request<T>(method: string, url: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const headers: Record<string, string> = { "X-Requested-With": "StockMonitor" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const res = await fetch(url, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
    credentials: "same-origin",
    signal,
  });
  if (res.status === 401 && !url.startsWith("/api/auth/")) {
    unauthListeners.forEach((f) => f());
  }
  if (!res.ok) {
    let msg = res.statusText;
    try {
      const j = await res.json();
      msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch {
      /* ignore */
    }
    throw new ApiError(res.status, msg);
  }
  return res.json() as Promise<T>;
}

export const api = {
  get<T>(url: string, signal?: AbortSignal): Promise<T> {
    if (signal) return request<T>("GET", url, undefined, signal);
    const existing = inflight.get(url);
    if (existing) return existing;
    const p = request<T>("GET", url).finally(() => inflight.delete(url));
    inflight.set(url, p);
    return p;
  },
  post<T>(url: string, body?: unknown, signal?: AbortSignal) {
    return request<T>("POST", url, body ?? {}, signal);
  },
  put<T>(url: string, body?: unknown) {
    return request<T>("PUT", url, body ?? {});
  },
  patch<T>(url: string, body?: unknown) {
    return request<T>("PATCH", url, body ?? {});
  },
  del<T>(url: string) {
    return request<T>("DELETE", url);
  },
};

export const enc = encodeURIComponent;
