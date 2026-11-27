import { useEffect, useState } from "react";

import { call, type Json } from "../client";
import { Badge, Button, Card, ErrorText, Field, inputClass } from "../components/ui";

const FIELDS: [string, string][] = [
  ["capital", "Capital (₹)"], ["risk_per_trade_pct", "Risk per trade (%)"], ["max_position_pct", "Max position size (% of capital)"],
  ["max_open_positions", "Max open positions"], ["min_reward_risk", "Min reward-to-risk"], ["max_stop_distance_pct", "Max stop distance (%)"],
  ["min_price", "Min share price (₹)"], ["min_avg_turnover", "Min avg daily traded value (₹)"], ["max_daily_loss_pct", "Daily loss limit (% of capital)"],
];

const DEFAULTS: Record<string, string> = {
  capital: "500000", risk_per_trade_pct: "1", max_position_pct: "20", max_open_positions: "5", min_reward_risk: "1.5",
  max_stop_distance_pct: "10", min_price: "20", min_avg_turnover: "10000000", max_daily_loss_pct: "2",
};

export default function RiskPage({ tenantId, canEdit }: { tenantId: string; canEdit: boolean }) {
  const [policy, setPolicy] = useState<Json | null>(null);
  const [form, setForm] = useState<Record<string, string>>(DEFAULTS);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  function show(p: Json) {
    setPolicy(p);
    setForm(Object.fromEntries(FIELDS.map(([k]) => [k, String(p[k])])));
  }

  useEffect(() => {
    call(tenantId, "/risk/policy").then(show).catch((e) => { if (e.status !== 404) setError(e.message); });
  }, [tenantId]);

  async function save() {
    setError(null); setMessage(null);
    try { show(await call(tenantId, "/risk/policy", { method: "PUT", body: form })); setMessage("Saved as a new policy version."); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); }
  }

  async function toggle() {
    setError(null);
    try { show(await call(tenantId, "/risk/kill-switch", { method: "POST", body: { engaged: !policy?.kill_switch } })); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); }
  }

  return (
    <div className="space-y-6">
      <Card title="Kill switch" actions={policy ? <Badge tone={policy.kill_switch ? "red" : "green"}>{policy.kill_switch ? "ENGAGED" : "off"}</Badge> : null}>
        <p className="text-sm text-slate-400">When engaged, every new candidate and paper order is rejected until you release it.</p>
        {canEdit && policy && <div className="mt-3"><Button variant={policy.kill_switch ? "secondary" : "danger"} onClick={toggle}>{policy.kill_switch ? "Release kill switch" : "Engage kill switch"}</Button></div>}
      </Card>
      <Card title={policy ? `Risk policy v${policy.version}` : "Set your risk policy"}>
        {!policy && <p className="mb-3 text-sm text-amber-300">No policy yet. Scans, backtests and paper trading need one.</p>}
        <div className="grid gap-3 md:grid-cols-3">
          {FIELDS.map(([k, label]) => (
            <Field key={k} label={label}>
              <input aria-label={label} className={inputClass} value={form[k] ?? ""} disabled={!canEdit} onChange={(e) => setForm({ ...form, [k]: e.target.value })} />
            </Field>
          ))}
        </div>
        {canEdit && <div className="mt-4"><Button onClick={save}>Save policy</Button></div>}
        {!canEdit && <p className="mt-3 text-xs text-slate-500">Only admins and owners can change the policy.</p>}
        {message && <p className="mt-3 text-sm text-emerald-300">{message}</p>}
        <ErrorText error={error} />
      </Card>
    </div>
  );
}
