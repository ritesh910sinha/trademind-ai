import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";

import { call, compactIN, inr, newKey, signed, toTick, tone, type Json } from "../client";
import CandleChart, { type Candle, type Levels } from "../components/CandleChart";
import { Badge, inputClass } from "../components/ui";

type Filter = "all" | "gainers" | "losers" | "signals" | "holdings";
const RANGES = { "1M": 31, "3M": 92, "6M": 183, "1Y": 366 } as const;
type Range = keyof typeof RANGES;

const panel = "rounded-xl border border-slate-800 bg-slate-900/40";

function Sparkline({ points, up }: { points: (number | null)[]; up: boolean }) {
  const vals = points.filter((p): p is number => p !== null);
  if (vals.length < 2) return null;
  const min = Math.min(...vals), max = Math.max(...vals), span = max - min || 1;
  const d = vals.map((v, i) => `${((i / (vals.length - 1)) * 60).toFixed(1)},${(20 - ((v - min) / span) * 18 - 1).toFixed(1)}`).join(" ");
  return (
    <svg viewBox="0 0 60 20" className="h-5 w-14" aria-hidden>
      <polyline points={d} fill="none" stroke={up ? "#10b981" : "#ef4444"} strokeWidth={1.4} />
    </svg>
  );
}

function RangeBar({ low, high, value, label }: { low: number; high: number; value: number; label: string }) {
  const pos = high > low ? Math.min(100, Math.max(0, ((value - low) / (high - low)) * 100)) : 50;
  return (
    <div>
      <div className="flex justify-between text-xs text-slate-400"><span>{label}</span><span>{pos.toFixed(0)}% of range</span></div>
      <div className="relative mt-1.5 h-1.5 rounded-full bg-gradient-to-r from-red-500/60 via-slate-600 to-emerald-500/60">
        <span className="absolute -top-1 h-3.5 w-1 rounded bg-white" style={{ left: `calc(${pos}% - 2px)` }} />
      </div>
      <div className="mt-1 flex justify-between text-xs text-slate-300"><span>{inr(low)}</span><span>{inr(high)}</span></div>
    </div>
  );
}

function Stat({ label, value, hint, className = "" }: { label: string; value: ReactNode; hint?: ReactNode; className?: string }) {
  return (
    <div className="rounded-lg bg-slate-800/40 px-3 py-2">
      <div className="text-xs text-slate-400">{label}</div>
      <div className={`text-sm font-medium ${className}`}>{value}</div>
      {hint && <div className="text-xs text-slate-500">{hint}</div>}
    </div>
  );
}

function rsiLabel(r: number | null) {
  if (r === null) return { text: "—", cls: "" };
  if (r >= 70) return { text: "Overbought", cls: "text-amber-300" };
  if (r <= 30) return { text: "Oversold", cls: "text-sky-300" };
  return { text: "Neutral", cls: "text-slate-300" };
}

const trendTone = (t: string) => (t === "uptrend" ? "green" : t === "downtrend" ? "red" : "slate") as "green" | "red" | "slate";

export default function TradeDesk({ tenantId, canTrade, isAdmin, onGoto }: {
  tenantId: string; canTrade: boolean; isAdmin: boolean; onGoto: (tab: string) => void;
}) {
  const [market, setMarket] = useState<Json | null>(null);
  const [marketError, setMarketError] = useState<string | null>(null);
  const [symbol, setSymbol] = useState<string | null>(null);
  const [range, setRange] = useState<Range>("6M");
  const [candles, setCandles] = useState<Candle[] | null>(null);
  const [portfolio, setPortfolio] = useState<Json | null | undefined>(undefined);
  const [orders, setOrders] = useState<Json[]>([]);
  const [signals, setSignals] = useState<Json[]>([]);
  const [filter, setFilter] = useState<Filter>("all");
  const [query, setQuery] = useState("");
  const [levels, setLevels] = useState<Levels>({});
  const [bottomTab, setBottomTab] = useState<"positions" | "orders">("positions");
  const [flash, setFlash] = useState<string | null>(null);

  const loadMarket = useCallback(() => {
    call(tenantId, "/market/overview").then((m) => { setMarket(m); setMarketError(null); })
      .catch((e) => setMarketError(e instanceof Error ? e.message : String(e)));
  }, [tenantId]);

  const loadAccount = useCallback(async () => {
    try {
      setPortfolio(await call(tenantId, "/paper/account"));
      setOrders(await call(tenantId, "/paper/orders"));
    } catch (e) {
      if ((e as { status?: number }).status === 404) setPortfolio(null);
    }
  }, [tenantId]);

  useEffect(() => {
    loadMarket();
    loadAccount();
    call(tenantId, "/signals?status=accepted").then((r) => setSignals(r.results ?? [])).catch(() => setSignals([]));
    const timer = setInterval(loadMarket, 60_000);
    return () => clearInterval(timer);
  }, [tenantId, loadMarket, loadAccount]);

  const rows: Json[] = useMemo(() => market?.instruments ?? [], [market]);
  const bySymbol = useMemo(() => Object.fromEntries(rows.map((r) => [r.symbol, r])), [rows]);
  const latestSignal = useMemo(() => {
    const map: Record<string, Json> = {};
    for (const s of signals) if (!map[s.symbol] || s.session_date > map[s.symbol].session_date) map[s.symbol] = s;
    return map;
  }, [signals]);
  const positions: Json[] = useMemo(() => portfolio?.positions ?? [], [portfolio]);
  const held = useMemo(() => Object.fromEntries(positions.map((p) => [p.symbol, p])), [positions]);

  useEffect(() => {
    if (symbol || !rows.length) return;
    const pick = positions[0]?.symbol ?? Object.keys(latestSignal).find((s) => bySymbol[s]) ?? rows[0].symbol;
    setSymbol(pick);
  }, [rows, symbol, positions, latestSignal, bySymbol]);

  const row = symbol ? bySymbol[symbol] : undefined;

  useEffect(() => {
    if (!row) return;
    setCandles(null);
    const end = new Date(row.session_date);
    const start = new Date(end.getTime() - RANGES[range] * 86_400_000);
    const iso = (d: Date) => d.toISOString().slice(0, 10);
    call(tenantId, `/candles?instrument=${row.id}&start=${iso(start)}&end=${iso(end)}`)
      .then((r) => setCandles(r.candles.map((c: Json) => ({
        date: c.start_at, open: Number(c.open), high: Number(c.high), low: Number(c.low), close: Number(c.close), volume: Number(c.volume),
      }))))
      .catch(() => setCandles([]));
  }, [tenantId, row?.id, row?.session_date, range]); // eslint-disable-line react-hooks/exhaustive-deps

  const visible = useMemo(() => {
    let list = rows.filter((r) => !query || r.symbol.includes(query.toUpperCase()) || r.name.toUpperCase().includes(query.toUpperCase()));
    if (filter === "gainers") list = list.filter((r) => r.change_pct > 0).sort((a, b) => b.change_pct - a.change_pct);
    if (filter === "losers") list = list.filter((r) => r.change_pct < 0).sort((a, b) => a.change_pct - b.change_pct);
    if (filter === "signals") list = list.filter((r) => latestSignal[r.symbol]);
    if (filter === "holdings") list = list.filter((r) => held[r.symbol]);
    return list;
  }, [rows, query, filter, latestSignal, held]);

  async function act(fn: () => Promise<unknown>, done: string) {
    setFlash(null);
    try { await fn(); if (done) setFlash(done); await loadAccount(); } catch (e) { setFlash(e instanceof Error ? e.message : String(e)); }
  }

  if (marketError) return <div className={`${panel} p-6 text-red-300`}>Could not load market data: {marketError}</div>;
  if (!market) return <div className={`${panel} p-6 text-slate-400`}>Loading market…</div>;
  if (!rows.length) {
    return <div className={`${panel} p-6 text-slate-300`}>No market data yet. Run <code>python manage.py load_fixture_data</code> (the start script does this).</div>;
  }

  const sorted = [...rows].filter((r) => r.change_pct !== null).sort((a, b) => b.change_pct - a.change_pct);
  const gainer = sorted[0], loser = sorted[sorted.length - 1];
  const b = market.breadth;
  const total = b.advancers + b.decliners + b.unchanged || 1;
  const openPnl = positions.reduce((s, p) => s + Number(p.unrealized_pnl), 0);
  const pending = orders.filter((o) => o.status === "pending");

  return (
    <div className="space-y-4">
      {/* Market strip */}
      <div className={`${panel} flex flex-wrap items-center gap-x-6 gap-y-3 px-4 py-3 text-sm`}>
        <div>
          <div className="text-xs text-slate-400">Market · NSE</div>
          <div className="font-medium">{new Date(market.session_date).toLocaleDateString("en-IN", { weekday: "short", day: "2-digit", month: "short" })} close</div>
        </div>
        {market.source.is_synthetic && <Badge tone="amber">Demo data · synthetic prices</Badge>}
        <div className="min-w-44">
          <div className="flex justify-between text-xs"><span className="text-emerald-400">▲ {b.advancers} up</span><span className="text-red-400">{b.decliners} down ▼</span></div>
          <div className="mt-1 flex h-1.5 overflow-hidden rounded-full bg-slate-700">
            <span className="bg-emerald-500" style={{ width: `${(b.advancers / total) * 100}%` }} />
            <span className="bg-slate-500" style={{ width: `${(b.unchanged / total) * 100}%` }} />
            <span className="bg-red-500" style={{ width: `${(b.decliners / total) * 100}%` }} />
          </div>
        </div>
        <div><div className="text-xs text-slate-400">Avg move</div><div className={tone(b.avg_change_pct)}>{signed(b.avg_change_pct)}%</div></div>
        <div><div className="text-xs text-slate-400">Above 50-day avg</div><div>{b.above_sma50} / {rows.length}</div></div>
        {gainer && <button className="text-left" onClick={() => setSymbol(gainer.symbol)}><div className="text-xs text-slate-400">Top gainer</div><div>{gainer.symbol} <span className={tone(gainer.change_pct)}>{signed(gainer.change_pct)}%</span></div></button>}
        {loser && loser !== gainer && <button className="text-left" onClick={() => setSymbol(loser.symbol)}><div className="text-xs text-slate-400">Top loser</div><div>{loser.symbol} <span className={tone(loser.change_pct)}>{signed(loser.change_pct)}%</span></div></button>}
        {portfolio && (
          <div className="ml-auto flex gap-6">
            <div><div className="text-xs text-slate-400">Paper equity</div><div className="font-medium">₹{inr(portfolio.equity)}</div></div>
            <div><div className="text-xs text-slate-400">Cash</div><div>₹{inr(portfolio.cash)}</div></div>
            <div><div className="text-xs text-slate-400">Open P&amp;L</div><div className={tone(openPnl)}>₹{inr(openPnl)}</div></div>
          </div>
        )}
      </div>

      <div className="grid gap-4 xl:grid-cols-[290px_minmax(0,1fr)_340px] lg:grid-cols-[260px_minmax(0,1fr)]">
        {/* Watchlist */}
        <aside className={`${panel} flex max-h-[calc(100vh-220px)] min-h-96 flex-col`}>
          <div className="space-y-2 border-b border-slate-800 p-3">
            <input aria-label="Search stocks" placeholder="Search symbol or name" className={inputClass} value={query} onChange={(e) => setQuery(e.target.value)} />
            <div className="flex flex-wrap gap-1 text-xs">
              {(["all", "gainers", "losers", "signals", "holdings"] as Filter[]).map((f) => (
                <button key={f} onClick={() => setFilter(f)}
                  className={`rounded-full px-2.5 py-1 capitalize ${filter === f ? "bg-emerald-600 text-white" : "bg-slate-800 text-slate-300 hover:bg-slate-700"}`}>{f}</button>
              ))}
            </div>
          </div>
          <ul className="flex-1 divide-y divide-slate-800/70 overflow-y-auto" aria-label="Watchlist">
            {visible.map((r) => (
              <li key={r.symbol}>
                <button onClick={() => setSymbol(r.symbol)}
                  className={`flex w-full items-center gap-2 px-3 py-2.5 text-left hover:bg-slate-800/60 ${r.symbol === symbol ? "bg-slate-800/80" : ""}`}>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5">
                      <span className="font-mono text-sm font-medium">{r.symbol}</span>
                      {latestSignal[r.symbol] && <span className="rounded bg-sky-500/20 px-1 text-[10px] font-semibold text-sky-300">SIGNAL</span>}
                      {held[r.symbol] && <span className="rounded bg-violet-500/20 px-1 text-[10px] font-semibold text-violet-300">HELD</span>}
                    </div>
                    <div className="truncate text-xs text-slate-500">{r.name}</div>
                  </div>
                  <Sparkline points={r.spark} up={(r.change_pct ?? 0) >= 0} />
                  <div className="w-20 text-right">
                    <div className="text-sm">{inr(r.last)}</div>
                    <div className={`text-xs ${tone(r.change_pct)}`}>{signed(r.change_pct)}%</div>
                  </div>
                </button>
              </li>
            ))}
            {!visible.length && <li className="p-4 text-sm text-slate-400">Nothing matches.</li>}
          </ul>
        </aside>

        {/* Chart, stats, positions */}
        <section className="min-w-0 space-y-4">
          {row && (
            <div className={`${panel} p-4`}>
              <div className="flex flex-wrap items-end justify-between gap-3">
                <div>
                  <div className="flex items-center gap-2">
                    <h2 className="font-mono text-2xl font-semibold">{row.symbol}</h2>
                    <Badge tone={trendTone(row.trend)}>{row.trend}</Badge>
                  </div>
                  <div className="text-sm text-slate-400">{row.name} · NSE · EQ</div>
                </div>
                <div className="text-right">
                  <div className="text-3xl font-semibold">₹{inr(row.last)}</div>
                  <div className={`text-sm ${tone(row.change)}`}>{signed(row.change)} ({signed(row.change_pct)}%) <span className="text-slate-500">on {row.session_date}</span></div>
                </div>
              </div>
              <div className="mt-4 flex items-center justify-between">
                <div className="flex gap-1">
                  {(Object.keys(RANGES) as Range[]).map((k) => (
                    <button key={k} onClick={() => setRange(k)}
                      className={`rounded px-2.5 py-1 text-xs ${range === k ? "bg-slate-700 text-white" : "text-slate-400 hover:bg-slate-800"}`}>{k}</button>
                  ))}
                </div>
                <span className="text-xs text-slate-500">Daily candles · closed sessions only</span>
              </div>
              <div className="mt-3">
                {candles === null ? <p className="py-24 text-center text-sm text-slate-400">Loading chart…</p> : <CandleChart candles={candles} levels={levels} />}
              </div>
            </div>
          )}

          {row && (
            <div className={`${panel} p-4`}>
              <h3 className="mb-3 text-sm font-medium text-slate-300">Key stats</h3>
              <div className="grid gap-4 md:grid-cols-2">
                <RangeBar label="Day range" low={Number(row.low)} high={Number(row.high)} value={Number(row.last)} />
                <RangeBar label="52-week range" low={Number(row.low_52w)} high={Number(row.high_52w)} value={Number(row.last)} />
              </div>
              <div className="mt-4 grid grid-cols-2 gap-2 md:grid-cols-4">
                <Stat label="Prev close" value={`₹${inr(row.prev_close)}`} />
                <Stat label="Open" value={`₹${inr(row.open)}`} />
                <Stat label="Volume" value={compactIN(row.volume)} hint={`${row.volume_ratio ?? "—"}× 20-day avg`} />
                <Stat label="Turnover" value={`₹${compactIN(row.turnover)}`} />
                <Stat label="RSI (14)" value={row.rsi14 ?? "—"} hint={rsiLabel(row.rsi14).text} className={rsiLabel(row.rsi14).cls} />
                <Stat label="ATR (14)" value={`₹${inr(row.atr14)}`} hint={row.atr_pct ? `${row.atr_pct}% daily swing` : undefined} />
                <Stat label="20-day avg" value={`₹${inr(row.sma20)}`} hint={row.sma20 ? (Number(row.last) > Number(row.sma20) ? "Price above" : "Price below") : "Needs 20 days"} />
                <Stat label="50 / 200-day avg" value={`₹${inr(row.sma50)} / ${row.sma200 ? `₹${inr(row.sma200)}` : "—"}`}
                  hint={row.sma200 ? undefined : "200-day needs more history"} />
              </div>
            </div>
          )}

          <div className={panel}>
            <div className="flex items-center justify-between border-b border-slate-800 px-4">
              <div className="flex gap-4 text-sm">
                {([["positions", `Positions (${positions.length})`], ["orders", `Open orders (${pending.length})`]] as const).map(([k, label]) => (
                  <button key={k} onClick={() => setBottomTab(k)}
                    className={`border-b-2 py-2.5 ${bottomTab === k ? "border-emerald-500 text-white" : "border-transparent text-slate-400"}`}>{label}</button>
                ))}
              </div>
              <div className="flex items-center gap-2">
                {isAdmin && portfolio && (
                  <button className="rounded border border-slate-700 px-2.5 py-1 text-xs hover:bg-slate-800"
                    onClick={() => act(async () => {
                      const r = await call(tenantId, "/paper/process", { method: "POST" });
                      setFlash(`Processed ${r.sessions} session(s): ${r.filled} filled, ${r.exits} exits.`);
                    }, "")}>Process fills now</button>
                )}
                <button className="text-xs text-slate-400 hover:text-white" onClick={() => onGoto("paper")}>Full portfolio →</button>
              </div>
            </div>
            {flash && <p className="px-4 pt-3 text-sm text-emerald-300">{flash}</p>}
            <div className="overflow-x-auto p-4 pt-2">
              {bottomTab === "positions" && (positions.length ? (
                <table className="w-full text-left text-sm">
                  <thead className="text-xs text-slate-400"><tr>{["Symbol", "Qty", "Avg", "LTP", "P&L", "Stop", "Target", ""].map((h) => <th key={h} className="py-2 pr-3 font-normal">{h}</th>)}</tr></thead>
                  <tbody className="divide-y divide-slate-800">
                    {positions.map((p) => {
                      const pnlPct = (Number(p.last_close) / Number(p.avg_price) - 1) * 100;
                      return (
                        <tr key={p.symbol} className="cursor-pointer hover:bg-slate-800/40" onClick={() => setSymbol(p.symbol)}>
                          <td className="py-2 pr-3 font-mono">{p.symbol}</td><td className="pr-3">{p.quantity}</td>
                          <td className="pr-3">{inr(p.avg_price)}</td><td className="pr-3">{inr(p.last_close)}</td>
                          <td className={`pr-3 ${tone(p.unrealized_pnl)}`}>₹{inr(p.unrealized_pnl)} <span className="text-xs">({signed(pnlPct)}%)</span></td>
                          <td className="pr-3 text-red-300">{inr(p.stop)}</td><td className="pr-3 text-emerald-300">{inr(p.target)}</td>
                          <td>{canTrade && <button className="rounded bg-red-600/80 px-2 py-0.5 text-xs text-white hover:bg-red-500"
                            onClick={(e) => { e.stopPropagation(); act(() => call(tenantId, "/paper/orders", { method: "POST", body: { side: "sell", symbol: p.symbol }, idempotencyKey: newKey() }), `Exit order for ${p.symbol} placed for the next open.`); }}>Exit</button>}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              ) : <p className="py-3 text-sm text-slate-400">No open positions. Pick a stock and use the order ticket.</p>)}
              {bottomTab === "orders" && (pending.length ? (
                <table className="w-full text-left text-sm">
                  <thead className="text-xs text-slate-400"><tr>{["Placed", "Symbol", "Side", "Qty", "Stop", "Target", ""].map((h) => <th key={h} className="py-2 pr-3 font-normal">{h}</th>)}</tr></thead>
                  <tbody className="divide-y divide-slate-800">
                    {pending.map((o) => (
                      <tr key={o.id}>
                        <td className="py-2 pr-3">{new Date(o.placed_at).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" })}</td>
                        <td className="pr-3 font-mono">{o.symbol}</td>
                        <td className={`pr-3 uppercase ${o.side === "buy" ? "text-emerald-400" : "text-red-400"}`}>{o.side}</td>
                        <td className="pr-3">{o.quantity}</td><td className="pr-3">{inr(o.stop)}</td><td className="pr-3">{inr(o.target)}</td>
                        <td>{canTrade && <button className="text-xs text-slate-400 hover:text-white" onClick={() => act(() => call(tenantId, `/paper/orders/${o.id}/cancel`, { method: "POST" }), "Order cancelled.")}>Cancel</button>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : <p className="py-3 text-sm text-slate-400">No pending orders. Orders fill at the next session's open.</p>)}
            </div>
          </div>
        </section>

        {/* Order ticket */}
        <div className="lg:col-span-2 xl:col-span-1">
          {row && (
            <OrderTicket key={`${row.symbol}-${latestSignal[row.symbol]?.id ?? ""}-${held[row.symbol] ? "held" : ""}`} row={row} signal={latestSignal[row.symbol]} position={held[row.symbol]} portfolio={portfolio}
              tenantId={tenantId} canTrade={canTrade} isAdmin={isAdmin} onGoto={onGoto} onLevels={setLevels}
              onPlaced={async (msg) => { setFlash(msg); setBottomTab("orders"); await loadAccount(); }}
              onOpened={loadAccount} />
          )}
        </div>
      </div>
      <p className="text-xs text-slate-500">Paper trading only. Prices are end-of-day; orders fill at the next session open with NSE delivery charges and slippage. Not investment advice.</p>
    </div>
  );
}

function OrderTicket({ row, signal, position, portfolio, tenantId, canTrade, isAdmin, onGoto, onLevels, onPlaced, onOpened }: {
  row: Json; signal?: Json; position?: Json; portfolio: Json | null | undefined; tenantId: string; canTrade: boolean; isAdmin: boolean;
  onGoto: (tab: string) => void; onLevels: (l: Levels) => void; onPlaced: (msg: string) => Promise<void>; onOpened: () => Promise<void>;
}) {
  const last = Number(row.last);
  const atr = Number(row.atr14) || last * 0.02;
  const defaults = () => {
    const stop = Number(toTick(last - 2 * atr));
    return { stop: toTick(last - 2 * atr), target: toTick(last + 2 * (last - stop)) };
  };
  const [side, setSide] = useState<"buy" | "sell">(position && !signal ? "sell" : "buy");
  const [qty, setQty] = useState("");
  const [stop, setStop] = useState(signal ? Number(signal.stop).toFixed(2) : defaults().stop);
  const [target, setTarget] = useState(signal ? Number(signal.target).toFixed(2) : defaults().target);
  const [signalId, setSignalId] = useState<string | null>(signal?.id ?? null);
  const [preview, setPreview] = useState<Json | null>(null);
  const [previewError, setPreviewError] = useState<{ code: string; message: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [cash, setCash] = useState("500000");
  const [showChecks, setShowChecks] = useState(false);

  useEffect(() => {
    onLevels(side === "buy" ? { entry: last, stop: Number(stop) || null, target: Number(target) || null }
      : position ? { entry: Number(position.avg_price), stop: Number(position.stop), target: Number(position.target) } : {});
  }, [side, stop, target, last, position, onLevels]);

  const body = useMemo(() => {
    if (signalId) return { signal: signalId, ...(qty ? { quantity: qty } : {}) };
    return { symbol: row.symbol, stop, target, ...(qty ? { quantity: qty } : {}) };
  }, [signalId, qty, row.symbol, stop, target]);

  useEffect(() => {
    if (side !== "buy" || !portfolio || !(Number(stop) > 0) || !(Number(target) > 0)) { setPreview(null); return; }
    const t = setTimeout(() => {
      call(tenantId, "/paper/orders/preview", { method: "POST", body })
        .then((p) => { setPreview(p); setPreviewError(null); })
        .catch((e) => { setPreview(null); setPreviewError({ code: e.code ?? "error", message: e.message }); });
    }, 350);
    return () => clearTimeout(t);
  }, [body, side, portfolio, tenantId, stop, target]);

  function editLevel(setter: (v: string) => void, v: string) { setter(v); setSignalId(null); }

  async function submit() {
    setBusy(true); setError(null);
    try {
      const payload = side === "sell" ? { side: "sell", symbol: row.symbol, ...(qty ? { quantity: qty } : {}) } : { side: "buy", ...body };
      const o = await call(tenantId, "/paper/orders", { method: "POST", body: payload, idempotencyKey: newKey() });
      if (o.status === "rejected") setError(`Order rejected by the risk gate: ${o.reason}`);
      else await onPlaced(`${o.side === "buy" ? "Buy" : "Sell"} ${o.quantity} ${o.symbol} queued — fills at the next session open.`);
      setQty("");
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  }

  const head = (
    <div className="flex items-baseline justify-between border-b border-slate-800 px-4 py-3">
      <h3 className="font-medium">Order ticket</h3>
      <span className="text-xs text-slate-400">Paper · CNC delivery</span>
    </div>
  );

  if (portfolio === undefined) return <div className={panel}>{head}<p className="p-4 text-sm text-slate-400">Loading account…</p></div>;
  if (portfolio === null) {
    return (
      <div className={panel}>{head}
        <div className="space-y-3 p-4 text-sm">
          <p className="text-slate-300">Open a paper account to start trading with virtual money. Nothing real is ever bought or sold.</p>
          {isAdmin ? (
            <>
              <label className="block"><span className="text-xs text-slate-400">Starting virtual cash (₹)</span>
                <input className={`${inputClass} mt-1`} value={cash} onChange={(e) => setCash(e.target.value)} /></label>
              <button className="w-full rounded-lg bg-emerald-600 py-2 font-medium text-white hover:bg-emerald-500"
                onClick={async () => { try { await call(tenantId, "/paper/account", { method: "POST", body: { starting_cash: cash } }); await onOpened(); } catch (e) { setError(e instanceof Error ? e.message : String(e)); } }}>
                Open paper account</button>
            </>
          ) : <p className="text-amber-300">Ask a workspace admin to open the paper account.</p>}
          {error && <p className="text-red-400">{error}</p>}
        </div>
      </div>
    );
  }

  const rr = Number(stop) > 0 && last > Number(stop) ? (Number(target) - last) / (last - Number(stop)) : null;
  const sideBtn = (s: "buy" | "sell", label: string) => (
    <button onClick={() => setSide(s)} disabled={s === "sell" && !position}
      className={`flex-1 rounded-md py-1.5 text-sm font-semibold disabled:cursor-not-allowed disabled:opacity-40 ${side === s ? (s === "buy" ? "bg-emerald-600 text-white" : "bg-red-600 text-white") : "text-slate-300 hover:bg-slate-800"}`}>
      {label}</button>
  );

  return (
    <div className={`${panel} xl:sticky xl:top-4`}>
      {head}
      <div className="space-y-4 p-4">
        <div className="flex items-center justify-between">
          <div><div className="font-mono text-lg font-semibold">{row.symbol}</div><div className="text-xs text-slate-400">Ref price (last close) ₹{inr(row.last)}</div></div>
          <div className="text-right text-xs text-slate-400">Cash<div className="text-sm text-slate-200">₹{inr(portfolio.cash)}</div></div>
        </div>
        <div className="flex gap-1 rounded-lg bg-slate-800/60 p-1">{sideBtn("buy", "BUY")}{sideBtn("sell", position ? `SELL (${position.quantity})` : "SELL")}</div>

        {side === "buy" && signal && (
          <div className="rounded-lg border border-sky-500/30 bg-sky-500/10 p-3 text-xs">
            <div className="flex items-center justify-between">
              <span className="font-semibold text-sky-300">Strategy signal · {signal.session_date}</span>
              {signalId ? <Badge tone="green">Using signal</Badge> : (
                <button className="text-sky-300 underline" onClick={() => { setStop(Number(signal.stop).toFixed(2)); setTarget(Number(signal.target).toFixed(2)); setSignalId(signal.id); }}>Use these levels</button>
              )}
            </div>
            <div className="mt-1 text-slate-300">Entry ~₹{inr(signal.entry_reference)} · Stop ₹{inr(signal.stop)} · Target ₹{inr(signal.target)} · {signal.quantity} shares</div>
          </div>
        )}

        {side === "buy" ? (
          <>
            <div className="grid grid-cols-2 gap-3">
              <label className="block"><span className="text-xs text-red-300">Stop-loss ₹</span>
                <input aria-label="Stop-loss" inputMode="decimal" className={`${inputClass} mt-1`} value={stop} onChange={(e) => editLevel(setStop, e.target.value)} /></label>
              <label className="block"><span className="text-xs text-emerald-300">Target ₹</span>
                <input aria-label="Target" inputMode="decimal" className={`${inputClass} mt-1`} value={target} onChange={(e) => editLevel(setTarget, e.target.value)} /></label>
            </div>
            <div className="flex flex-wrap gap-1 text-xs">
              {[1.5, 2, 3].map((k) => (
                <button key={k} className="rounded bg-slate-800 px-2 py-1 hover:bg-slate-700" onClick={() => editLevel(setStop, toTick(last - k * atr))}>Stop {k}×ATR</button>
              ))}
              {[2, 3].map((r) => (
                <button key={`r${r}`} className="rounded bg-slate-800 px-2 py-1 hover:bg-slate-700"
                  onClick={() => Number(stop) > 0 && editLevel(setTarget, toTick(last + r * (last - Number(stop))))}>Target {r}R</button>
              ))}
            </div>
            <label className="block"><span className="text-xs text-slate-400">Quantity (blank = size it for me from the risk policy)</span>
              <input aria-label="Quantity" inputMode="numeric" placeholder={preview ? String(preview.quantity) : "auto"} className={`${inputClass} mt-1`}
                value={qty} onChange={(e) => setQty(e.target.value.replace(/\D/g, ""))} /></label>

            <div className="rounded-lg bg-slate-800/40 p-3 text-sm">
              {previewError ? (
                <div className="text-amber-300">
                  {previewError.code === "risk_policy_required" ? (
                    <>Set your risk rules first. <button className="underline" onClick={() => onGoto("risk")}>Open Risk settings</button></>
                  ) : previewError.message}
                </div>
              ) : !preview ? (
                <div className="text-slate-400">{rr !== null ? `Reward : risk ≈ ${rr.toFixed(2)}` : "Enter a stop below the price and a target above it."}</div>
              ) : (
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between">
                    <span className="text-slate-400">Risk gate</span>
                    <Badge tone={preview.accepted ? "green" : "red"}>{preview.accepted ? "Passes all checks" : "Blocked"}</Badge>
                  </div>
                  {[
                    ["Shares", preview.quantity],
                    ["Order value", `₹${inr(preview.position_value)}`],
                    ["Reward : risk", preview.reward_risk ?? "—"],
                    ["Charges (buy)", `₹${inr(preview.buy_charges)}`],
                    ["Net if target hit", <span className="text-emerald-400">₹{inr(preview.net_profit_at_target)}</span>],
                    ["Net if stopped out", <span className="text-red-400">₹{inr(preview.net_loss_at_stop)}</span>],
                  ].map(([k, v]) => (
                    <div key={String(k)} className="flex justify-between"><span className="text-slate-400">{k}</span><span>{v}</span></div>
                  ))}
                  {!preview.accepted && <p className="text-xs text-red-300">{preview.reasons.map((r: string) => r.replaceAll("_", " ")).join(", ")}</p>}
                  <button className="text-xs text-slate-400 underline" onClick={() => setShowChecks((v) => !v)}>{showChecks ? "Hide" : "Show"} all {preview.checks.length} risk checks</button>
                  {showChecks && (
                    <ul className="space-y-0.5 text-xs">
                      {preview.checks.map((c: Json) => (
                        <li key={c.name} className={`flex justify-between gap-2 ${c.passed ? "text-slate-300" : "text-red-300"}`}>
                          <span>{c.passed ? "✓" : "✗"} {c.name.replaceAll("_", " ")}</span><span className="text-slate-500">{c.value} / {c.limit}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </div>
          </>
        ) : position ? (
          <>
            <div className="rounded-lg bg-slate-800/40 p-3 text-sm">
              {[["Holding", `${position.quantity} shares`], ["Avg price", `₹${inr(position.avg_price)}`], ["Last close", `₹${inr(position.last_close)}`],
                ["Unrealised P&L", <span className={tone(position.unrealized_pnl)}>₹{inr(position.unrealized_pnl)}</span>]].map(([k, v]) => (
                <div key={String(k)} className="flex justify-between py-0.5"><span className="text-slate-400">{k}</span><span>{v}</span></div>
              ))}
            </div>
            <label className="block"><span className="text-xs text-slate-400">Quantity to sell (blank = all {position.quantity})</span>
              <input aria-label="Quantity" inputMode="numeric" className={`${inputClass} mt-1`} value={qty} onChange={(e) => setQty(e.target.value.replace(/\D/g, ""))} /></label>
          </>
        ) : <p className="text-sm text-slate-400">You don't hold {row.symbol}.</p>}

        {error && <p role="alert" className="text-sm text-red-400">{error}</p>}
        {canTrade ? (
          <button onClick={submit} disabled={busy || (side === "buy" && !!preview && !preview.accepted) || (side === "sell" && !position)}
            className={`w-full rounded-lg py-2.5 font-semibold text-white disabled:opacity-40 ${side === "buy" ? "bg-emerald-600 hover:bg-emerald-500" : "bg-red-600 hover:bg-red-500"}`}>
            {busy ? "Placing…" : side === "buy" ? `Buy ${qty || preview?.quantity || ""} ${row.symbol}` : `Sell ${qty || position?.quantity || ""} ${row.symbol}`}
          </button>
        ) : <p className="text-sm text-amber-300">Viewers can't place orders. Ask an admin for analyst access.</p>}
        <p className="text-center text-xs text-slate-500">Fills at the next session open · virtual money</p>
      </div>
    </div>
  );
}
