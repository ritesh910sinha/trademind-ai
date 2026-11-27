/* eslint-disable @typescript-eslint/no-explicit-any */
import { ApiError } from "./api";

export type Json = any;

function csrfToken(): string {
  const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : "";
}

export interface CallOptions {
  method?: "GET" | "POST" | "PUT" | "DELETE";
  body?: unknown;
  idempotencyKey?: string;
}

/** Tenant-scoped API call with CSRF, tenant header and the standard error envelope. */
export async function call<T = Json>(tenantId: string, path: string, options: CallOptions = {}): Promise<T> {
  const method = options.method ?? "GET";
  if (method !== "GET" && !csrfToken()) {
    await fetch("/api/v1/auth/csrf", { credentials: "same-origin" }).catch(() => undefined);
  }
  const headers = new Headers({ Accept: "application/json", "X-Tenant-ID": tenantId });
  if (options.body !== undefined) headers.set("Content-Type", "application/json");
  if (method !== "GET") headers.set("X-CSRFToken", csrfToken());
  if (options.idempotencyKey) headers.set("Idempotency-Key", options.idempotencyKey);
  const response = await fetch(`/api/v1${path}`, {
    method,
    headers,
    credentials: "same-origin",
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
  });
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const e = data?.error ?? {};
    const details = e.details && Object.keys(e.details).length ? ` (${JSON.stringify(e.details)})` : "";
    throw new ApiError(response.status, e.code ?? "error", (e.message ?? `Request failed (${response.status})`) + details);
  }
  return data as T;
}

/** Poll a run until it finishes. */
export async function waitForRun(tenantId: string, path: string, timeoutMs = 60000): Promise<Json> {
  const started = Date.now();
  for (;;) {
    const run = await call(tenantId, path);
    if (run.status === "succeeded" || run.status === "failed") return run;
    if (Date.now() - started > timeoutMs) return run;
    await new Promise((r) => setTimeout(r, 1000));
  }
}

export const newKey = () => `${Date.now()}-${Math.random().toString(36).slice(2)}`;

export const inr = (v: unknown) =>
  v === null || v === undefined || v === ""
    ? "—"
    : Number(v).toLocaleString("en-IN", { maximumFractionDigits: 2, minimumFractionDigits: 2 });

export const pct = (v: unknown) => (v === null || v === undefined ? "—" : `${(Number(v) * 100).toFixed(1)}%`);

/** Indian-style compact numbers: 12.3 L, 4.56 Cr. */
export const compactIN = (v: unknown) => {
  if (v === null || v === undefined || v === "") return "—";
  const n = Number(v);
  if (Math.abs(n) >= 1e7) return `${(n / 1e7).toFixed(2)} Cr`;
  if (Math.abs(n) >= 1e5) return `${(n / 1e5).toFixed(2)} L`;
  return n.toLocaleString("en-IN", { maximumFractionDigits: 0 });
};

export const signed = (v: unknown, digits = 2) =>
  v === null || v === undefined || v === "" ? "—" : `${Number(v) > 0 ? "+" : ""}${Number(v).toFixed(digits)}`;

export const tone = (v: unknown) =>
  v === null || v === undefined || Number(v) === 0 ? "text-slate-300" : Number(v) > 0 ? "text-emerald-400" : "text-red-400";

/** Round a price to the NSE tick (0.05 by default). */
export const toTick = (v: number, tick = 0.05) => (Math.round(v / tick) * tick).toFixed(2);
