import { render, screen } from "@testing-library/react";
import { afterEach, vi } from "vitest";

import App from "./App";

function mockFetch(status: number, body: unknown) {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue({ status, json: () => Promise.resolve(body) }),
  );
}

afterEach(() => vi.unstubAllGlobals());

test("shows each dependency check", async () => {
  mockFetch(200, { status: "ok", checks: { database: "ok", redis: "ok" } });
  render(<App />);
  expect(await screen.findByText("database")).toBeInTheDocument();
  expect(screen.getAllByText("ok")).toHaveLength(2);
});

test("shows degraded checks from a 503", async () => {
  mockFetch(503, { status: "degraded", checks: { database: "ok", redis: "unavailable" } });
  render(<App />);
  expect(await screen.findByText("unavailable")).toBeInTheDocument();
});

test("shows an error when the API is unreachable", async () => {
  vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("network down")));
  render(<App />);
  expect(await screen.findByRole("alert")).toHaveTextContent("network down");
});
