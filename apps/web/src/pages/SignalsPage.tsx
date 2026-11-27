import { useEffect, useState } from "react";

import { call, inr, type Json } from "../client";
import { Badge, Button, Card, ErrorText, Table } from "../components/ui";

export default function SignalsPage({ tenantId, canTrade }: { tenantId: string; canTrade: boolean }) {
  const [signals, setSignals] = useState<Json[]>([]);
  const [selected, setSelected] = useState<Json | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  useEffect(() => {
    call(tenantId, "/signals").then((r) => setSignals(r.results)).catch((e) => setError(e.message));
  }, [tenantId]);

  async function open(id: string) {
    setMessage(null);
    try { setSelected(await call(tenantId, `/signals/${id}`)); } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
  }

  async function paperTrade(id: string) {
    setError(null); setMessage(null);
    try {
      const order = await call(tenantId, "/paper/orders", { method: "POST", body: { signal: id }, idempotencyKey: `signal-${id}` });
      setMessage(order.status === "pending" ? `Paper order for ${order.quantity} shares placed; it fills at the next session open.` : `Order ${order.status}: ${order.reason}`);
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
  }

  return (
    <div className="space-y-6">
      <Card title="Signals">
        <Table
          head={["Symbol", "Session", "Risk gate", "Ref", "Stop", "Target", "Qty", "Outcome", ""]}
          empty="No signals yet. Run a scan from the Strategies tab."
          rows={signals.map((s) => [
            <span className="font-mono">{s.symbol}</span>, s.session_date,
            <Badge tone={s.status === "accepted" ? "green" : "red"}>{s.status}</Badge>,
            inr(s.entry_reference), inr(s.stop), inr(s.target), s.quantity,
            s.outcome ? `${s.outcome.status}${s.outcome.realized_r ? ` (${Number(s.outcome.realized_r).toFixed(2)}R)` : ""}` : "—",
            <Button variant="secondary" onClick={() => open(s.id)}>Details</Button>,
          ])}
        />
        <ErrorText error={error} />
      </Card>

      {selected && (
        <Card title={`${selected.symbol} · ${selected.session_date}`} actions={
          canTrade && selected.status === "accepted" ? <Button onClick={() => paperTrade(selected.id)}>Paper trade</Button> : null
        }>
          {message && <p className="mb-3 text-sm text-emerald-300">{message}</p>}
          <div className="grid gap-6 md:grid-cols-2">
            <div>
              <h3 className="mb-2 font-medium">Strategy conditions</h3>
              <ul className="space-y-1 text-sm">
                {(selected.evidence.conditions ?? []).map((c: Json) => (
                  <li key={c.name} className="flex justify-between gap-3">
                    <span>{c.passed ? "✓" : "✗"} {c.name.replaceAll("_", " ")}</span>
                    <span className="text-slate-400">{c.value !== null ? Number(c.value).toFixed(2) : "—"} {c.threshold}</span>
                  </li>
                ))}
              </ul>
            </div>
            <div>
              <h3 className="mb-2 font-medium">Risk checks (policy v{selected.risk_policy_version})</h3>
              <ul className="space-y-1 text-sm">
                {selected.risk_checks.map((c: Json) => (
                  <li key={c.name} className={`flex justify-between gap-3 ${c.passed ? "" : "text-red-300"}`}>
                    <span>{c.passed ? "✓" : "✗"} {c.name.replaceAll("_", " ")}</span>
                    <span className="text-slate-400">{c.value} ({c.limit})</span>
                  </li>
                ))}
              </ul>
              <p className="mt-3 text-sm text-slate-400">Size {selected.quantity} shares · ₹{inr(selected.position_value)} · risk ₹{inr(selected.risk_amount)}</p>
            </div>
          </div>
          <div className="mt-6">
            <h3 className="mb-2 font-medium">AI explanation</h3>
            {selected.analyses.length === 0 && <p className="text-sm text-slate-400">AI explanations are turned off (set LLM_PROVIDER to enable).</p>}
            {selected.analyses.map((a: Json, i: number) => (
              <div key={i} className="text-sm">
                <Badge tone={a.status === "ok" ? "green" : "amber"}>{a.provider} · {a.status}</Badge>
                {a.output ? (
                  <div className="mt-2 space-y-2">
                    <p>{a.output.summary}</p>
                    <ul className="list-disc pl-5 text-slate-300">{a.output.supporting_points.map((p: string) => <li key={p}>{p}</li>)}</ul>
                    <ul className="list-disc pl-5 text-amber-200">{a.output.risks.map((p: string) => <li key={p}>{p}</li>)}</ul>
                  </div>
                ) : <p className="mt-1 text-slate-400">{a.error}</p>}
              </div>
            ))}
          </div>
        </Card>
      )}
    </div>
  );
}
