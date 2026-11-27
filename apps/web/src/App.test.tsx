import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, vi } from "vitest";

import App from "./App";

type Route = { status: number; body?: unknown };

/** Route fetch calls by "METHOD path" so each test can describe the API it expects. */
function mockApi(routes: Record<string, Route | Route[]>) {
  const calls: { key: string; init?: RequestInit }[] = [];
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const path = typeof input === "string" ? input : input.toString();
    const key = `${init?.method ?? "GET"} ${path.split("?")[0]}`;
    calls.push({ key, init });
    const entry = routes[key];
    const route = Array.isArray(entry) ? (entry.length > 1 ? entry.shift()! : entry[0]) : entry;
    if (!route) return Promise.reject(new Error(`Unmocked ${key}`));
    return Promise.resolve({
      ok: route.status >= 200 && route.status < 300,
      status: route.status,
      json: () => Promise.resolve(route.body ?? {}),
    } as Response);
  });
  vi.stubGlobal("fetch", fetchMock);
  return calls;
}

const ready = { status: 200, body: { status: "ok", checks: { database: "ok", redis: "ok" } } };
const anonymous = { status: 403, body: { error: { code: "not_authenticated", message: "nope" } } };
const me = {
  id: "u1",
  email: "alice@example.com",
  full_name: "",
  memberships: [{ tenant: { id: "t1", name: "Alice Desk", slug: "alice-desk" }, role: "owner" }],
};
const instruments = {
  status: 200,
  body: { results: [{ id: "i1", symbol: "DEMOALPHA", name: "Demo Alpha (synthetic)" }] },
};

afterEach(() => vi.unstubAllGlobals());

test("shows system status checks", async () => {
  mockApi({ "GET /api/v1/health/ready": ready, "GET /api/v1/me": anonymous });
  render(<App />);
  expect(await screen.findByText("database")).toBeInTheDocument();
  expect(screen.getAllByText("ok")).toHaveLength(2);
});

test("shows degraded checks from a 503", async () => {
  mockApi({
    "GET /api/v1/health/ready": { status: 503, body: { status: "degraded", checks: { database: "ok", redis: "unavailable" } } },
    "GET /api/v1/me": anonymous,
  });
  render(<App />);
  expect(await screen.findByText("unavailable")).toBeInTheDocument();
});

test("signs in, sends tenant header, and lists instruments", async () => {
  const calls = mockApi({
    "GET /api/v1/health/ready": ready,
    "GET /api/v1/me": anonymous,
    "GET /api/v1/auth/csrf": { status: 200, body: { csrf_token: "tok" } },
    "POST /api/v1/auth/login": { status: 200, body: me },
    "GET /api/v1/instruments": instruments,
  });
  render(<App />);

  fireEvent.change(await screen.findByLabelText("Email"), { target: { value: "alice@example.com" } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: "secret" } });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

  expect(await screen.findByText("DEMOALPHA")).toBeInTheDocument();
  expect(screen.getByText("Synthetic data only")).toBeInTheDocument();
  const instrumentCall = calls.find((c) => c.key === "GET /api/v1/instruments");
  expect(new Headers(instrumentCall?.init?.headers).get("X-Tenant-ID")).toBe("t1");
  const loginCall = calls.find((c) => c.key === "POST /api/v1/auth/login");
  expect(new Headers(loginCall?.init?.headers).has("X-CSRFToken")).toBe(true);
});

test("shows a clear message for wrong credentials", async () => {
  mockApi({
    "GET /api/v1/health/ready": ready,
    "GET /api/v1/me": anonymous,
    "GET /api/v1/auth/csrf": { status: 200, body: {} },
    "POST /api/v1/auth/login": { status: 403, body: { error: { code: "invalid_credentials", message: "x" } } },
  });
  render(<App />);
  fireEvent.change(await screen.findByLabelText("Email"), { target: { value: "a@example.com" } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: "bad" } });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
  expect(await screen.findByText("Wrong email or password.")).toBeInTheDocument();
});

test("existing session goes straight to the dashboard and can sign out", async () => {
  mockApi({
    "GET /api/v1/health/ready": ready,
    "GET /api/v1/me": { status: 200, body: me },
    "GET /api/v1/instruments": instruments,
    "POST /api/v1/auth/logout": { status: 204 },
  });
  render(<App />);
  expect(await screen.findByText("alice@example.com")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
  expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
});

test("tabs load each screen with the tenant header", async () => {
  const calls = mockApi({
    "GET /api/v1/health/ready": ready,
    "GET /api/v1/me": { status: 200, body: me },
    "GET /api/v1/instruments": instruments,
    "GET /api/v1/risk/policy": { status: 200, body: { version: 3, capital: "500000.00", risk_per_trade_pct: "1.00", max_position_pct: "20.00", max_open_positions: 5, min_reward_risk: "1.50", max_stop_distance_pct: "10.00", min_price: "20.00", min_avg_turnover: "10000000.00", max_daily_loss_pct: "2.00", kill_switch: true } },
    "GET /api/v1/signals": { status: 200, body: { results: [{ id: "s1", symbol: "DEMOALPHA", session_date: "2026-11-26", status: "accepted", entry_reference: "100.00", stop: "95.00", target: "110.00", quantity: 50, outcome: null }] } },
    "GET /api/v1/paper/account": { status: 404, body: { error: { code: "paper_account_required", message: "No paper account yet." } } },
  });
  render(<App />);
  await screen.findByText("alice@example.com");

  fireEvent.click(screen.getByRole("tab", { name: "Risk" }));
  expect(await screen.findByText("Risk policy v3")).toBeInTheDocument();
  expect(screen.getByText("ENGAGED")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Release kill switch" })).toBeInTheDocument();

  fireEvent.click(screen.getByRole("tab", { name: "Signals" }));
  expect(await screen.findByText("DEMOALPHA")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("tab", { name: "Paper trading" }));
  expect(await screen.findByText("Start paper trading")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Open paper account" })).toBeInTheDocument();

  const riskCall = calls.find((c) => c.key === "GET /api/v1/risk/policy");
  expect(new Headers(riskCall?.init?.headers).get("X-Tenant-ID")).toBe("t1");
});
