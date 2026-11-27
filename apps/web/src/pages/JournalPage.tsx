import { useCallback, useEffect, useState } from "react";

import { call, inr, type Json } from "../client";
import { Badge, Button, Card, ErrorText, Field, Table, inputClass } from "../components/ui";

const EMPTY = { symbol: "", setup: "", entry_date: "", exit_date: "", entry_price: "", exit_price: "", quantity: "", stop: "", notes: "" };

export default function JournalPage({ tenantId }: { tenantId: string }) {
  const [consents, setConsents] = useState<Json[]>([]);
  const [entries, setEntries] = useState<Json[]>([]);
  const [insights, setInsights] = useState<Json | null>(null);
  const [form, setForm] = useState<Record<string, string>>(EMPTY);
  const [error, setError] = useState<string | null>(null);

  const granted = consents.find((c) => c.purpose === "journal_analytics")?.granted ?? false;

  const load = useCallback(async () => {
    const c = await call(tenantId, "/consents");
    setConsents(c.purposes);
    if (c.purposes.find((p: Json) => p.purpose === "journal_analytics")?.granted) {
      setEntries(await call(tenantId, "/journal"));
      setInsights(await call(tenantId, "/insights"));
    } else {
      setEntries([]); setInsights(null);
    }
  }, [tenantId]);

  useEffect(() => { load().catch((e) => setError(e.message)); }, [load]);

  async function run(fn: () => Promise<unknown>) {
    setError(null);
    try { await fn(); await load(); } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
  }

  const setConsent = (purpose: string, value: boolean) => {
    if (!value && purpose === "journal_analytics" && !window.confirm("Turning this off permanently deletes your journal entries. Continue?")) return;
    run(() => call(tenantId, "/consents", { method: "POST", body: { purpose, granted: value } }));
  };

  const add = () => run(async () => {
    const body = Object.fromEntries(Object.entries(form).filter(([, v]) => v !== ""));
    await call(tenantId, "/journal", { method: "POST", body: { ...body, quantity: form.quantity ? Number(form.quantity) : undefined } });
    setForm(EMPTY);
  });

  return (
    <div className="space-y-6">
      <Card title="Privacy and consent">
        <p className="mb-3 text-sm text-slate-400">Each use of your data is separate and optional. You can turn any of them off at any time.</p>
        <ul className="space-y-2">
          {consents.map((c) => (
            <li key={c.purpose} className="flex items-center justify-between gap-3 text-sm">
              <span>{c.description}</span>
              <Button variant={c.granted ? "secondary" : "primary"} onClick={() => setConsent(c.purpose, !c.granted)}>{c.granted ? "Turn off" : "Turn on"}</Button>
            </li>
          ))}
        </ul>
        <ErrorText error={error} />
      </Card>

      {granted && insights && (
        <Card title="Your behaviour insights">
          <p className="mb-3 text-xs text-slate-400">From {insights.closed_trades} closed trades. Each insight appears once it has at least {insights.min_sample} trades behind it. {insights.note}</p>
          <ul className="space-y-2 text-sm">
            {insights.insights.map((i: Json) => (
              <li key={i.key} className="flex items-start justify-between gap-3">
                <div><div className="font-medium">{i.title}</div><div className="text-slate-400">{i.message}</div></div>
                <Badge tone={i.status !== "ok" ? "slate" : i.flag ? "amber" : "green"}>{i.status === "ok" ? `n=${i.sample_size}` : `${i.sample_size}/${i.min_sample}`}</Badge>
              </li>
            ))}
          </ul>
        </Card>
      )}

      {granted && (
        <Card title="Journal">
          <Table head={["Symbol", "Setup", "Entry", "Exit", "Qty", "P&L ₹", "Notes"]} empty="No journal entries yet."
            rows={entries.map((e) => [
              e.symbol || "paper trade", e.setup, e.entry_price ? `${inr(e.entry_price)} (${e.entry_date ?? ""})` : "—",
              e.exit_price ? `${inr(e.exit_price)} (${e.exit_date ?? ""})` : "—", e.quantity ?? "—",
              e.entry_price && e.exit_price && e.quantity ? inr((Number(e.exit_price) - Number(e.entry_price)) * e.quantity - Number(e.charges)) : "—",
              <span className="text-slate-400">{e.notes}</span>,
            ])} />
          <h3 className="mb-2 mt-5 font-medium">Add a trade you made elsewhere</h3>
          <div className="grid gap-3 md:grid-cols-4">
            {Object.keys(EMPTY).filter((k) => k !== "notes").map((k) => (
              <Field key={k} label={k.replaceAll("_", " ")}>
                <input aria-label={k} type={k.endsWith("date") ? "date" : "text"} className={inputClass} value={form[k]} onChange={(e) => setForm({ ...form, [k]: e.target.value })} />
              </Field>
            ))}
          </div>
          <Field label="notes"><textarea className={`${inputClass} h-20`} value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} /></Field>
          <div className="mt-3"><Button onClick={add}>Add to journal</Button></div>
        </Card>
      )}
    </div>
  );
}
