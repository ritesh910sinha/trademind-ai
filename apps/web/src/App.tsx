import { useEffect, useState } from "react";

import { fetchMe, type Me } from "./api";
import Dashboard from "./components/Dashboard";
import LoginForm from "./components/LoginForm";
import SystemStatus from "./components/SystemStatus";
import BacktestsPage from "./pages/BacktestsPage";
import JournalPage from "./pages/JournalPage";
import PaperPage from "./pages/PaperPage";
import RiskPage from "./pages/RiskPage";
import SignalsPage from "./pages/SignalsPage";
import StrategiesPage from "./pages/StrategiesPage";

type Session = { kind: "checking" } | { kind: "anonymous" } | { kind: "signed-in"; me: Me };

const TABS = [
  ["overview", "Overview"], ["strategies", "Strategies"], ["signals", "Signals"], ["backtests", "Backtests"],
  ["paper", "Paper trading"], ["journal", "Journal"], ["risk", "Risk"],
] as const;
type Tab = (typeof TABS)[number][0];
const RANK = { viewer: 1, analyst: 2, admin: 3, owner: 4 } as const;

export default function App() {
  const [session, setSession] = useState<Session>({ kind: "checking" });
  const [tab, setTab] = useState<Tab>("overview");

  useEffect(() => {
    fetchMe()
      .then((me) => setSession({ kind: "signed-in", me }))
      .catch(() => setSession({ kind: "anonymous" }));
  }, []);

  const membership = session.kind === "signed-in" ? session.me.memberships[0] : undefined;
  const rank = membership ? RANK[membership.role] : 0;
  const tenantId = membership?.tenant.id ?? "";

  return (
    <main className="mx-auto max-w-6xl space-y-6 px-6 py-10">
      <header>
        <h1 className="text-3xl font-semibold tracking-tight">TradeMind AI</h1>
        <p className="mt-1 text-slate-400">NSE swing-trading research and paper trading.</p>
      </header>

      {session.kind === "checking" && <p className="text-slate-400">Loading…</p>}
      {session.kind === "anonymous" && <LoginForm onLoggedIn={(me) => setSession({ kind: "signed-in", me })} />}

      {session.kind === "signed-in" && membership && (
        <nav role="tablist" className="flex flex-wrap gap-1 border-b border-slate-800">
          {TABS.map(([key, label]) => (
            <button key={key} role="tab" aria-selected={tab === key} onClick={() => setTab(key)}
              className={`rounded-t px-3 py-2 text-sm ${tab === key ? "bg-slate-800 text-white" : "text-slate-400 hover:text-white"}`}>
              {label}
            </button>
          ))}
        </nav>
      )}

      {session.kind === "signed-in" && (tab === "overview" || !membership) && (
        <>
          <Dashboard me={session.me} onLoggedOut={() => { setSession({ kind: "anonymous" }); setTab("overview"); }} />
          <SystemStatus />
        </>
      )}
      {session.kind === "signed-in" && membership && tab === "strategies" && <StrategiesPage tenantId={tenantId} canEdit={rank >= 2} onOpen={(t) => setTab(t as Tab)} />}
      {session.kind === "signed-in" && membership && tab === "signals" && <SignalsPage tenantId={tenantId} canTrade={rank >= 2} />}
      {session.kind === "signed-in" && membership && tab === "backtests" && <BacktestsPage tenantId={tenantId} />}
      {session.kind === "signed-in" && membership && tab === "paper" && <PaperPage tenantId={tenantId} isAdmin={rank >= 3} canTrade={rank >= 2} />}
      {session.kind === "signed-in" && membership && tab === "journal" && <JournalPage tenantId={tenantId} />}
      {session.kind === "signed-in" && membership && tab === "risk" && <RiskPage tenantId={tenantId} canEdit={rank >= 3} />}
      {session.kind === "anonymous" && <SystemStatus />}

      <p className="text-xs text-slate-500">Research and education only. Not investment advice. No live orders are placed.</p>
    </main>
  );
}
