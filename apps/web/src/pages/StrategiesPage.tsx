import { useCallback, useEffect, useState } from "react";

import { call, waitForRun, type Json } from "../client";
import { Badge, Button, Card, ErrorText, Field, Table, inputClass } from "../components/ui";

export default function StrategiesPage({ tenantId, canEdit, onOpen }: { tenantId: string; canEdit: boolean; onOpen: (tab: string) => void }) {
  const [catalog, setCatalog] = useState<Json[]>([]);
  const [strategies, setStrategies] = useState<Json[]>([]);
  const [name, setName] = useState("trend_pullback");
  const [params, setParams] = useState("{}");
  const [label, setLabel] = useState("");
  const [start, setStart] = useState("2026-01-01");
  const [end, setEnd] = useState(new Date().toISOString().slice(0, 10));
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setStrategies(await call(tenantId, "/strategies"));
  }, [tenantId]);

  useEffect(() => {
    call(tenantId, "/strategies/catalog").then((c) => {
      setCatalog(c);
      if (c[0]) setParams(JSON.stringify(c.find((x: Json) => x.name === name)?.defaults ?? {}, null, 2));
    }).catch((e) => setError(e.message));
    load().catch((e) => setError(e.message));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tenantId, load]);

  function pick(n: string) {
    setName(n);
    setParams(JSON.stringify(catalog.find((x) => x.name === n)?.defaults ?? {}, null, 2));
  }

  async function act(id: string, fn: () => Promise<void>) {
    setBusy(id); setError(null); setMessage(null);
    try { await fn(); } catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { setBusy(null); }
  }

  const create = () => act("create", async () => {
    await call(tenantId, "/strategies", { method: "POST", body: { name, params: JSON.parse(params), label } });
    setMessage("Strategy saved.");
    await load();
  });

  const scan = (id: string) => act(id, async () => {
    const run = await call(tenantId, `/strategies/${id}/runs`, { method: "POST", body: {} });
    const done = await waitForRun(tenantId, `/runs/${run.id}`);
    setMessage(done.status === "succeeded"
      ? `Scan finished: ${done.counts.signals_accepted ?? 0} accepted, ${done.counts.signals_rejected ?? 0} rejected signals.`
      : `Scan ${done.status}: ${done.error || ""}`);
  });

  const backtest = (id: string) => act(id, async () => {
    const run = await call(tenantId, `/strategies/${id}/backtests`, { method: "POST", body: { start, end } });
    const done = await waitForRun(tenantId, `/backtests/${run.id}`, 120000);
    setMessage(done.status === "succeeded" ? "Backtest finished — see the Backtests tab." : `Backtest ${done.status}: ${done.error || ""}`);
    if (done.status === "succeeded") onOpen("backtests");
  });

  return (
    <div className="space-y-6">
      <Card title="Your strategies">
        <Table
          head={["Strategy", "Config", "Scorecard", ""]}
          empty="No strategies yet. Create one below."
          rows={strategies.map((s) => [
            <div><div className="font-medium">{s.label || s.name}</div><div className="text-xs text-slate-500">{s.name} v{s.version}</div></div>,
            <code className="text-xs text-slate-400">{s.config_hash}</code>,
            s.latest_evidence ? <Badge tone={s.latest_evidence.status === "active" ? "green" : s.latest_evidence.status === "under_review" ? "red" : "amber"}>{s.latest_evidence.status} · {s.latest_evidence.n} outcomes</Badge> : <Badge>no outcomes yet</Badge>,
            canEdit ? (
              <div className="flex gap-2">
                <Button onClick={() => scan(s.id)} disabled={busy !== null}>{busy === s.id ? "Working…" : "Run scan"}</Button>
                <Button variant="secondary" onClick={() => backtest(s.id)} disabled={busy !== null}>Backtest</Button>
              </div>
            ) : null,
          ])}
        />
        {canEdit && (
          <div className="mt-4 grid grid-cols-2 gap-3 md:w-1/2">
            <Field label="Backtest from"><input type="date" className={inputClass} value={start} onChange={(e) => setStart(e.target.value)} /></Field>
            <Field label="to"><input type="date" className={inputClass} value={end} onChange={(e) => setEnd(e.target.value)} /></Field>
          </div>
        )}
        {message && <p className="mt-3 text-sm text-emerald-300">{message}</p>}
        <ErrorText error={error} />
      </Card>

      {canEdit && (
        <Card title="Create a strategy">
          <div className="grid gap-3 md:grid-cols-2">
            <Field label="Built-in strategy">
              <select className={inputClass} value={name} onChange={(e) => pick(e.target.value)}>
                {catalog.map((c) => <option key={c.name} value={c.name}>{c.name}</option>)}
              </select>
            </Field>
            <Field label="Label (optional)"><input className={inputClass} value={label} onChange={(e) => setLabel(e.target.value)} /></Field>
          </div>
          <p className="mt-2 text-xs text-slate-400">{catalog.find((c) => c.name === name)?.description}</p>
          <Field label="Parameters (JSON)">
            <textarea className={`${inputClass} h-40 font-mono`} value={params} onChange={(e) => setParams(e.target.value)} />
          </Field>
          <div className="mt-3"><Button onClick={create} disabled={busy !== null}>Save strategy</Button></div>
        </Card>
      )}
    </div>
  );
}
