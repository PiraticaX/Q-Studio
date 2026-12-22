// Typed fetch wrapper for the Q-Studio REST API. Cookies carry the session; the CSRF
// token from /auth/session (or the qs_csrf cookie) is sent on state-changing requests.
export class ApiError extends Error {
  status: number; code: string; details: any; diagnosticId?: string;
  constructor(status: number, code: string, message: string, details?: any, diagnosticId?: string) {
    super(message); this.status = status; this.code = code; this.details = details; this.diagnosticId = diagnosticId;
  }
}

let csrfToken: string | null = null;
export function setCsrf(t: string | null) { csrfToken = t; }
function cookieCsrf(): string | null {
  const m = document.cookie.match(/(?:^|; )qs_csrf=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : null;
}

export type Query = Record<string, string | number | boolean | undefined | null>;

export async function api<T = any>(method: string, path: string, body?: any, query?: Query): Promise<T> {
  const url = new URL("/api/v1" + path, window.location.origin);
  if (query) for (const [k, v] of Object.entries(query)) if (v !== undefined && v !== null && v !== "") url.searchParams.set(k, String(v));
  const headers: Record<string, string> = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET") { const t = csrfToken || cookieCsrf(); if (t) headers["X-CSRF-Token"] = t; }
  let res: Response;
  try {
    // A local SQLite lock or stopped desktop runtime must never leave the UI
    // waiting forever. The caller can retry while the server keeps job state.
    res = await fetch(url.toString(), { method, headers, body: body !== undefined ? JSON.stringify(body) : undefined, credentials: "same-origin", signal: AbortSignal.timeout(12_000) });
  } catch (error) {
    if (error instanceof DOMException && error.name === "TimeoutError")
      throw new ApiError(408, "request_timeout", "Q-Studio took too long to respond. The local runtime may be busy; please retry.");
    throw new ApiError(0, "network", "Cannot reach the Q-Studio server. Check your connection.");
  }
  const text = await res.text();
  let data: any = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = null; }
  if (!res.ok) {
    const e = data?.error || {};
    throw new ApiError(res.status, e.code || "http_" + res.status, e.message || `Request failed (${res.status})`, e.details, e.diagnostic_id);
  }
  return data as T;
}

export const get = <T = any>(p: string, q?: Query) => api<T>("GET", p, undefined, q);
export const post = <T = any>(p: string, b?: any, q?: Query) => api<T>("POST", p, b ?? {}, q);
export const put = <T = any>(p: string, b?: any, q?: Query) => api<T>("PUT", p, b ?? {}, q);
export const patch = <T = any>(p: string, b?: any) => api<T>("PATCH", p, b ?? {});
export const del = <T = any>(p: string, q?: Query) => api<T>("DELETE", p, undefined, q);

/** Download an API resource as a file (exports). */
export async function download(path: string, query?: Query, fallbackName = "download") {
  const url = new URL("/api/v1" + path, window.location.origin);
  if (query) for (const [k, v] of Object.entries(query)) if (v != null) url.searchParams.set(k, String(v));
  const res = await fetch(url.toString(), { credentials: "same-origin" });
  if (!res.ok) {
    let msg = `Export failed (${res.status})`;
    try { msg = (await res.json()).error.message; } catch { /* binary */ }
    throw new ApiError(res.status, "export_failed", msg);
  }
  const blob = await res.blob();
  const cd = res.headers.get("content-disposition") || "";
  const name = /filename="([^"]+)"/.exec(cd)?.[1] || fallbackName;
  saveBlob(blob, name);
  return { fidelity: res.headers.get("x-qstudio-fidelity"), name };
}

export function saveBlob(blob: Blob, name: string) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = name;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

export function fmtDate(s?: string | null) {
  if (!s) return "—";
  const d = new Date(s);
  return d.toLocaleString(undefined, { year: "numeric", month: "short", day: "2-digit", hour: "2-digit", minute: "2-digit" });
}
export function ago(s?: string | null) {
  if (!s) return "—";
  const sec = (Date.now() - new Date(s).getTime()) / 1000;
  if (sec < 60) return "just now";
  if (sec < 3600) return `${Math.floor(sec / 60)} min ago`;
  if (sec < 86400) return `${Math.floor(sec / 3600)} h ago`;
  return `${Math.floor(sec / 86400)} d ago`;
}
export function bytes(n?: number | null) {
  if (n == null) return "—";
  const u = ["B", "KB", "MB", "GB"]; let i = 0; let v = n;
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
  return `${v.toFixed(i ? 1 : 0)} ${u[i]}`;
}
