export type CheckState = "ok" | "unavailable";

export interface ReadinessResponse {
  status: "ok" | "degraded";
  checks: Record<string, CheckState>;
}

export interface Membership {
  tenant: { id: string; name: string; slug: string };
  role: "viewer" | "analyst" | "admin" | "owner";
}

export interface Me {
  id: string;
  email: string;
  full_name: string;
  memberships: Membership[];
}

export interface Instrument {
  id: string;
  exchange: string;
  segment: string;
  symbol: string;
  name: string;
  tick_size: string;
  lot_size: number;
  currency: string;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
  ) {
    super(message);
  }
}

function csrfToken(): string {
  const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : "";
}

async function request<T>(path: string, init: RequestInit = {}, tenantId?: string): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");
  if (init.body) headers.set("Content-Type", "application/json");
  if (init.method && init.method !== "GET") headers.set("X-CSRFToken", csrfToken());
  if (tenantId) headers.set("X-Tenant-ID", tenantId);

  const response = await fetch(path, { ...init, headers, credentials: "same-origin" });
  if (response.status === 204) return undefined as T;
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = body?.error ?? {};
    throw new ApiError(response.status, error.code ?? "error", error.message ?? `Request failed (${response.status})`);
  }
  return body as T;
}

/** A 503 still carries a JSON body describing which checks failed. */
export async function fetchReadiness(signal?: AbortSignal): Promise<ReadinessResponse> {
  const response = await fetch("/api/v1/health/ready", { signal });
  if (response.status !== 200 && response.status !== 503) {
    throw new Error(`Unexpected status ${response.status}`);
  }
  return (await response.json()) as ReadinessResponse;
}

export const fetchMe = () => request<Me>("/api/v1/me");

export async function login(email: string, password: string): Promise<Me> {
  await request("/api/v1/auth/csrf");
  return request<Me>("/api/v1/auth/login", { method: "POST", body: JSON.stringify({ email, password }) });
}

export const logout = () => request<void>("/api/v1/auth/logout", { method: "POST" });

export const fetchInstruments = (tenantId: string) =>
  request<{ results: Instrument[] }>("/api/v1/instruments", {}, tenantId).then((r) => r.results);
