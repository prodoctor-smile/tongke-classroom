export class ApiError extends Error {
  constructor(message, status, code, details) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export function path(resource, params = {}) {
  const query = new URLSearchParams(Object.entries(params).filter(([, value]) =>
    value !== undefined && value !== null && value !== ""));
  return resource + (query.size ? "?" + query.toString() : "");
}

export async function api(resource, { method = "GET", data, raw, headers, signal } = {}) {
  let response;
  const body = raw ?? (method === "GET" ? undefined : JSON.stringify(data ?? {}));
  try {
    response = await fetch("/api/v1" + resource, {
      method, credentials: "same-origin", cache: "no-store", signal, body,
      headers: raw == null && body !== undefined ? { "Content-Type": "application/json", ...headers } : headers,
    });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new ApiError("无法连接服务器。请检查网络后重试。", 0, "NETWORK_ERROR");
  }
  if (response.status === 204) return;
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const error = new ApiError(payload?.error?.message || "请求失败（" + response.status + "）。",
      response.status, payload?.error?.code, payload?.error?.details);
    if (!resource.startsWith("/auth/") && (error.status === 401 || error.code === "PASSWORD_CHANGE_REQUIRED")) {
      window.dispatchEvent(new CustomEvent("tongke-session-changed"));
    }
    throw error;
  }
  if (payload === null) throw new ApiError("服务器返回了无法读取的数据。", response.status);
  return payload;
}

export async function all(resource, params = {}, signal) {
  const items = [];
  while (true) {
    const page = await api(path(resource, { ...params, limit: 100, offset: items.length }), { signal });
    items.push(...page.items);
    if (!page.items.length || items.length >= page.total) return items;
  }
}

export const makeKey = () => globalThis.crypto.randomUUID();
