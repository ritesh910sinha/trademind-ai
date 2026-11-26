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
