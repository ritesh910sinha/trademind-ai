import { useCallback, useEffect, useState } from "react";

import { call, inr, newKey, type Json } from "../client";
import { Badge, Button, Card, ErrorText, Field, Table, inputClass } from "../components/ui";

export default function PaperPage({ tenantId, isAdmin, canTrade }: { tenantId: string; isAdmin: boolean; canTrade: boolean }) {
  const [portfolio, setPortfolio] = useState<Json | null | undefined>(undefined);
  const [orders, setOrders] = useState<Json[]>([]);
  const [trades, setTrades] = useState<Json[]>([]);
  const [cash, setCash] = useState("500000");
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setPortfolio(await call(tenantId, "/paper/account"));
      setOrders(await call(tenantId, "/paper/orders"));
      setTrades(await call(tenantId, "/paper/trades"));
    } catch (e) {
      if ((e as { status?: number }).status === 404) setPortfolio(null);
      else setError(e instanceof Error ? e.message : String(e));
    }
  }, [tenantId]);

  useEffect(() => { load(); }, [load]);

  async function run(fn: () => Promise<unknown>, done?: string) {
    setError(null); setMessage(null);
    try { await fn(); if (done) setMessage(done); await load(); } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
  }

  if (portfolio === undefined) return <p className="text-slate-400">Loading…</p>;
  if (portfolio === null) {
    return (
      <Card title="Start paper trading">
        <p className="text-sm text-slate-400">Practise with virtual money. Orders fill at the next session open with real Indian charges and slippage. No real orders are ever placed.</p>
        {isAdmin ? (
          <div className="mt-3 flex items-end gap-3">
            <Field label="Starting virtual cash (₹)"><input className={inputClass} value={cash} onChange={(e) => setCash(e.target.value)} /></Field>
            <Button onClick={() => run(() => call(tenantId, "/paper/account", { method: "POST", body: { starting_cash: cash } }))}>Open paper account</Button>
          </div>
        ) : <p className="mt-3 text-sm text-amber-300">Ask an admin to open the workspace's paper account.</p>}
        <ErrorText error={error} />
      </Card>
    );
  }

  return (
    <div className="space-y-6">
      <Card title="Paper portfolio" actions={isAdmin ? <Button variant="secondary" onClick={() => run(async () => {
        const r = await call(tenantId, "/paper/process", { method: "POST" });
        setMessage(`Processed ${r.sessions} session(s): ${r.filled} filled, ${r.rejected} rejected, ${r.exits} exits.${r.error ? ` ${r.error}` : ""}`);
      })}>Process now</Button> : null}>
        <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
          {[["Equity", inr(portfolio.equity)], ["Cash", inr(portfolio.cash)], ["Invested", inr(portfolio.invested)],
            ["Return", `${portfolio.total_return_pct}%`], ["Realised P&L", inr(portfolio.realized_pnl)]].map(([k, v]) => (
            <div key={k} className="rounded border border-slate-800 p-2"><div className="text-xs text-slate-400">{k}</div><div className="text-lg">{v}</div></div>
          ))}
        </div>
        <p className="mt-2 text-xs text-slate-500">Last processed session: {portfolio.last_processed_session ?? "none yet"} · Orders fill at the next session's open (processed automatically at 16:50 IST).</p>
        {message && <p className="mt-2 text-sm text-emerald-300">{message}</p>}
        <ErrorText error={error} />
      </Card>

      <Card title="Open positions">
        <Table head={["Symbol", "Qty", "Avg ₹", "Last ₹", "Unrealised ₹", "Stop", "Target", "Held", ""]} empty="No open positions."
          rows={portfolio.positions.map((p: Json) => [
            p.symbol, p.quantity, inr(p.avg_price), inr(p.last_close),
            <span className={Number(p.unrealized_pnl) >= 0 ? "text-emerald-300" : "text-red-300"}>{inr(p.unrealized_pnl)}</span>,
            inr(p.stop), inr(p.target), `${p.sessions_held} sessions`,
            canTrade ? <Button variant="secondary" onClick={() => run(() => call(tenantId, "/paper/orders", { method: "POST", body: { side: "sell", symbol: p.symbol }, idempotencyKey: newKey() }), "Sell order placed for the next open.")}>Sell</Button> : null,
          ])} />
      </Card>

      <Card title="Orders">
        <Table head={["Placed", "Symbol", "Side", "Qty", "Status", "Fill", "Charges ₹", "Note", ""]} empty="No orders yet. Paper trade a signal from the Signals tab."
          rows={orders.map((o) => [
            new Date(o.placed_at).toLocaleDateString(), o.symbol, o.side, o.quantity,
            <Badge tone={o.status === "filled" ? "green" : o.status === "pending" ? "amber" : "red"}>{o.status}</Badge>,
            o.fill_price ? `${inr(o.fill_price)} on ${o.fill_session}` : "—", inr(o.charges), o.reason,
            canTrade && o.status === "pending" ? <Button variant="secondary" onClick={() => run(() => call(tenantId, `/paper/orders/${o.id}/cancel`, { method: "POST" }))}>Cancel</Button> : null,
          ])} />
      </Card>

      <Card title="Closed trades">
        <Table head={["Symbol", "Setup", "Entry", "Exit", "Qty", "Reason", "Charges ₹", "Net P&L ₹", "R"]} empty="No closed trades yet."
          rows={trades.map((t) => [
            t.symbol, t.setup, `${inr(t.entry_price)} (${t.entry_session})`, `${inr(t.exit_price)} (${t.exit_session})`, t.quantity, t.exit_reason,
            inr(t.charges), <span className={Number(t.net_pnl) >= 0 ? "text-emerald-300" : "text-red-300"}>{inr(t.net_pnl)}</span>,
            t.r_multiple ? Number(t.r_multiple).toFixed(2) : "—",
          ])} />
      </Card>
    </div>
  );
}
