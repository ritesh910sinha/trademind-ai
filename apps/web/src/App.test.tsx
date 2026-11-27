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

const overviewRow = {
  id: "i1", symbol: "DEMOALPHA", name: "Demo Alpha (synthetic)", session_date: "2026-11-26", last: "105.00", prev_close: "100.00",
  change: "5.00", change_pct: 5, open: "101.00", high: "106.00", low: "100.50", volume: 250000, avg_volume_20: 200000,
  volume_ratio: 1.25, turnover: "26250000.00", high_52w: "120.00", low_52w: "80.00", sma20: "101.00", sma50: "98.00",
  sma200: null, rsi14: 61.2, atr14: "2.50", atr_pct: 2.38, trend: "uptrend", spark: [98, 99, 100, 105],
};
const overview = {
  status: 200,
  body: {
    as_of: "2026-11-27T10:00:00Z", session_date: "2026-11-26",
    source: { code: "fixture", provider: "x", is_live: false, is_synthetic: true },
    breadth: { advancers: 1, decliners: 0, unchanged: 0, avg_change_pct: 5, above_sma50: 1 },
    instruments: [overviewRow],
  },
};
const candles = {
  status: 200,
  body: { candles: [
    { start_at: "2026-11-25T03:45:00Z", open: "99", high: "101", low: "98", close: "100", volume: 100 },
    { start_at: "2026-11-26T03:45:00Z", open: "101", high: "106", low: "100.5", close: "105", volume: 120 },
  ] },
};
const noAccount = { status: 404, body: { error: { code: "paper_account_required", message: "No paper account yet." } } };

test("signs in and lands on the trade desk with market stats", async () => {
  const calls = mockApi({
    "GET /api/v1/health/ready": ready,
    "GET /api/v1/me": anonymous,
    "GET /api/v1/auth/csrf": { status: 200, body: { csrf_token: "tok" } },
    "POST /api/v1/auth/login": { status: 200, body: me },
    "GET /api/v1/market/overview": overview,
    "GET /api/v1/candles": candles,
    "GET /api/v1/paper/account": noAccount,
    "GET /api/v1/signals": { status: 200, body: { results: [] } },
  });
  render(<App />);

  fireEvent.change(await screen.findByLabelText("Email"), { target: { value: "alice@example.com" } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: "secret" } });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

  expect(await screen.findByRole("heading", { name: "DEMOALPHA" })).toBeInTheDocument();
  expect(screen.getByText("Demo data · synthetic prices")).toBeInTheDocument();
  expect(screen.getByText("Key stats")).toBeInTheDocument();
  expect(await screen.findByRole("button", { name: "Open paper account" })).toBeInTheDocument();
  const overviewCall = calls.find((c) => c.key === "GET /api/v1/market/overview");
  expect(new Headers(overviewCall?.init?.headers).get("X-Tenant-ID")).toBe("t1");
  const loginCall = calls.find((c) => c.key === "POST /api/v1/auth/login");
  expect(new Headers(loginCall?.init?.headers).has("X-CSRFToken")).toBe(true);
});

test("order ticket loads a signal and previews size and charges", async () => {
  const calls = mockApi({
    "GET /api/v1/health/ready": ready,
    "GET /api/v1/me": { status: 200, body: me },
    "GET /api/v1/market/overview": overview,
    "GET /api/v1/candles": candles,
    "GET /api/v1/paper/account": { status: 200, body: { equity: "500000.00", cash: "500000.00", invested: "0.00", total_return_pct: "0.00", realized_pnl: "0", positions: [], pending_orders: 0 } },
    "GET /api/v1/paper/orders": { status: 200, body: [] },
    "GET /api/v1/signals": { status: 200, body: { results: [{ id: "s1", symbol: "DEMOALPHA", session_date: "2026-11-26", status: "accepted", entry_reference: "105.00", stop: "100.00", target: "115.00", quantity: 50, outcome: null }] } },
    "POST /api/v1/paper/orders/preview": { status: 200, body: {
      symbol: "DEMOALPHA", accepted: true, reasons: [], checks: [{ name: "reward_risk", passed: true, value: "2.0", limit: "1.5" }],
      quantity: 50, entry_reference: "105.00", stop: "100.00", target: "115.00", position_value: "5250.00", cash: "500000.00",
      risk_per_share: "5.00", reward_risk: "2.00", buy_charges: "7.10", round_trip_charges_at_target: "37.00",
      net_profit_at_target: "463.00", net_loss_at_stop: "-280.00", fills_at: "next session open" } },
  });
  render(<App />);
  expect(await screen.findByText("Strategy signal · 2026-11-26")).toBeInTheDocument();
  expect(await screen.findByText("Passes all checks", {}, { timeout: 3000 })).toBeInTheDocument();
  expect(screen.getByText("₹463.00")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Buy 50 DEMOALPHA" })).toBeEnabled();
  const preview = calls.find((c) => c.key === "POST /api/v1/paper/orders/preview");
  expect(JSON.parse(String(preview?.init?.body))).toEqual({ signal: "s1" });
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
    "GET /api/v1/market/overview": overview,
    "GET /api/v1/candles": candles,
    "GET /api/v1/paper/account": noAccount,
    "GET /api/v1/signals": { status: 200, body: { results: [] } },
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
    "GET /api/v1/paper/account": noAccount,
    "GET /api/v1/market/overview": overview,
    "GET /api/v1/candles": candles,
  });
  render(<App />);
  await screen.findByText("alice@example.com");

  fireEvent.click(screen.getByRole("tab", { name: "Risk" }));
  expect(await screen.findByText("Risk policy v3")).toBeInTheDocument();
  expect(screen.getByText("ENGAGED")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Release kill switch" })).toBeInTheDocument();

  fireEvent.click(screen.getByRole("tab", { name: "Signals" }));
  expect(await screen.findByText("DEMOALPHA")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("tab", { name: "Portfolio" }));
  expect(await screen.findByText("Start paper trading")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Open paper account" })).toBeInTheDocument();

  const riskCall = calls.find((c) => c.key === "GET /api/v1/risk/policy");
  expect(new Headers(riskCall?.init?.headers).get("X-Tenant-ID")).toBe("t1");
});
