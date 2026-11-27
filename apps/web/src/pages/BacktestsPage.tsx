import { useEffect, useState } from "react";

import { call, inr, pct, type Json } from "../client";
import { Badge, Button, Card, ErrorText, LineChart, Table } from "../components/ui";

const METRICS: [string, string, (v: unknown) => string][] = [
  ["total_return", "Total return", pct], ["cagr", "CAGR", pct], ["sharpe", "Sharpe", (v) => (v == null ? "—" : Number(v).toFixed(2))],
  ["max_drawdown", "Max drawdown", pct], ["avg_exposure", "Avg exposure", pct], ["trades", "Trades", (v) => String(v ?? "—")],
  ["win_rate", "Win rate", pct], ["avg_r", "Avg R", (v) => (v == null ? "—" : Number(v).toFixed(2))],
  ["profit_factor", "Profit factor", (v) => (v == null ? "—" : Number(v).toFixed(2))], ["total_charges_inr", "Charges (₹)", inr],
];

export default function BacktestsPage({ tenantId }: { tenantId: string }) {
  const [runs, setRuns] = useState<Json[]>([]);
  const [detail, setDetail] = useState<Json | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    call(tenantId, "/backtests").then((r) => {
      setRuns(r);
      if (r[0]) call(tenantId, `/backtests/${r[0].id}`).then(setDetail);
    }).catch((e) => setError(e.message));
  }, [tenantId]);

  return (
    <div className="space-y-6">
      <Card title="Backtests">
        <Table
          head={["Created", "Kind", "Period", "Status", "Return", ""]}
          empty="No backtests yet. Start one from the Strategies tab."
          rows={runs.map((r) => [
            new Date(r.created_at).toLocaleString(), r.kind, `${r.start_date} → ${r.end_date}`,
            <Badge tone={r.status === "succeeded" ? "green" : r.status === "failed" ? "red" : "amber"}>{r.status}</Badge>,
            pct(r.metrics?.total_return),
            <Button variant="secondary" onClick={() => call(tenantId, `/backtests/${r.id}`).then(setDetail)}>Open</Button>,
          ])}
        />
        <ErrorText error={error} />
      </Card>

      {detail && detail.kind === "backtest" && detail.status === "succeeded" && (
        <Card title={`Backtest ${detail.start_date} → ${detail.end_date}`}>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
            {METRICS.map(([k, label, fmt]) => (
              <div key={k} className="rounded border border-slate-800 p-2">
                <div className="text-xs text-slate-400">{label}</div>
                <div className="text-lg">{fmt(detail.metrics[k])}</div>
              </div>
            ))}
          </div>
          <h3 className="mb-2 mt-5 font-medium">Equity curve</h3>
          <LineChart points={detail.equity_curve.map((p: Json) => Number(p.equity))} />
          <h3 className="mb-2 mt-5 font-medium">Trades</h3>
          <Table
            head={["Symbol", "Entry", "Exit", "Qty", "Entry ₹", "Exit ₹", "Reason", "Net P&L ₹", "R"]}
            rows={detail.trades.slice(0, 100).map((t: Json) => [
              t.symbol, t.entry_session, t.exit_session, t.quantity, inr(t.entry_price), inr(t.exit_price), t.exit_reason,
              <span className={Number(t.net_pnl) >= 0 ? "text-emerald-300" : "text-red-300"}>{inr(t.net_pnl)}</span>, Number(t.r_multiple).toFixed(2),
            ])}
          />
          <p className="mt-3 text-xs text-slate-500">
            Costs: {detail.manifest.costs?.version} · Data: {detail.manifest.data_source} · Fingerprint {String(detail.manifest.data_fingerprint).slice(0, 12)}… ·
            Simulated past results do not predict future returns.
          </p>
        </Card>
      )}

      {detail && detail.kind === "walk_forward" && detail.status === "succeeded" && (
        <Card title="Walk-forward result">
          <p className="text-sm">Out-of-sample Sharpe {detail.summary.oos_sharpe ?? "—"} · DSR {detail.summary.dsr ?? "—"} · PBO {detail.summary.pbo?.pbo ?? "—"} · {detail.summary.oos_folds_positive}/{detail.summary.folds} folds positive</p>
          <p className="mt-1 text-xs text-slate-400">{detail.summary.interpretation}</p>
        </Card>
      )}
      {detail && detail.status === "failed" && <Card title="Run failed"><p className="text-sm text-red-300">{detail.error}</p></Card>}
    </div>
  );
}
