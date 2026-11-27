import { useEffect, useState } from "react";

import { fetchMe, logout, type Me } from "./api";
import Dashboard from "./components/Dashboard";
import LoginForm from "./components/LoginForm";
import SystemStatus from "./components/SystemStatus";
import BacktestsPage from "./pages/BacktestsPage";
import JournalPage from "./pages/JournalPage";
import PaperPage from "./pages/PaperPage";
import RiskPage from "./pages/RiskPage";
import SignalsPage from "./pages/SignalsPage";
import StrategiesPage from "./pages/StrategiesPage";
import TradeDesk from "./pages/TradeDesk";

type Session = { kind: "checking" } | { kind: "anonymous" } | { kind: "signed-in"; me: Me };

const TABS = [
  ["desk", "Trade"], ["signals", "Signals"], ["strategies", "Strategies"], ["backtests", "Backtests"],
  ["paper", "Portfolio"], ["journal", "Journal"], ["risk", "Risk"], ["overview", "Account"],
] as const;
type Tab = (typeof TABS)[number][0];
const RANK = { viewer: 1, analyst: 2, admin: 3, owner: 4 } as const;

function Logo() {
  return (
    <div className="flex items-center gap-2">
      <svg viewBox="0 0 24 24" className="h-7 w-7" aria-hidden>
        <rect width="24" height="24" rx="6" fill="#059669" />
        <path d="M5 16l4-5 3 3 6-7" fill="none" stroke="white" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      <span className="text-lg font-semibold tracking-tight">TradeMind <span className="text-emerald-400">AI</span></span>
    </div>
  );
}

export default function App() {
  const [session, setSession] = useState<Session>({ kind: "checking" });
  const [tab, setTab] = useState<Tab>("desk");

  useEffect(() => {
    fetchMe()
      .then((me) => setSession({ kind: "signed-in", me }))
      .catch(() => setSession({ kind: "anonymous" }));
  }, []);

  const membership = session.kind === "signed-in" ? session.me.memberships[0] : undefined;
  const rank = membership ? RANK[membership.role] : 0;
  const tenantId = membership?.tenant.id ?? "";
  const signOut = async () => {
    await logout().catch(() => undefined);
    setSession({ kind: "anonymous" });
    setTab("desk");
  };

  if (session.kind !== "signed-in") {
    return (
      <main className="mx-auto grid min-h-screen max-w-5xl items-center gap-10 px-6 py-10 md:grid-cols-2">
        <div className="space-y-5">
          <Logo />
          <h1 className="text-4xl font-semibold leading-tight tracking-tight">Plan every NSE swing trade before you take it.</h1>
          <ul className="space-y-2 text-slate-300">
            <li>📈 Market snapshot, charts and key stats on one screen</li>
            <li>🎯 Strategy signals with entry, stop-loss and target</li>
            <li>🛡️ Position size and real Indian charges worked out for you</li>
            <li>🧪 Practise with paper money before risking real money</li>
          </ul>
          <p className="text-xs text-slate-500">Research and education only. Not investment advice. No live orders are placed.</p>
        </div>
        <div className="space-y-4">
          {session.kind === "checking" ? <p className="text-slate-400">Loading…</p> : <LoginForm onLoggedIn={(me) => setSession({ kind: "signed-in", me })} />}
          <SystemStatus />
        </div>
      </main>
    );
  }

  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-20 border-b border-slate-800 bg-slate-950/90 backdrop-blur">
        <div className="mx-auto flex max-w-[1600px] flex-wrap items-center gap-x-6 gap-y-2 px-4 py-2.5">
          <Logo />
          {membership && (
            <nav role="tablist" className="flex flex-wrap gap-1">
              {TABS.map(([key, label]) => (
                <button key={key} role="tab" aria-selected={tab === key} onClick={() => setTab(key)}
                  className={`rounded-md px-3 py-1.5 text-sm ${tab === key ? "bg-slate-800 font-medium text-white" : "text-slate-400 hover:text-white"}`}>
                  {label}
                </button>
              ))}
            </nav>
          )}
          <div className="ml-auto flex items-center gap-3 text-sm">
            <div className="text-right leading-tight">
              <div>{session.me.email}</div>
              {membership && <div className="text-xs text-slate-400">{membership.tenant.name} · <span className="capitalize">{membership.role}</span></div>}
            </div>
            <button onClick={signOut} className="rounded-md border border-slate-700 px-3 py-1.5 hover:bg-slate-800">Sign out</button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-[1600px] space-y-6 px-4 py-5">
        {!membership && <p className="text-amber-400">You are not a member of any workspace yet.</p>}
        {membership && tab === "desk" && <TradeDesk tenantId={tenantId} canTrade={rank >= 2} isAdmin={rank >= 3} onGoto={(t) => setTab(t as Tab)} />}
        {membership && tab === "overview" && (
          <div className="mx-auto max-w-4xl space-y-6">
            <Dashboard me={session.me} onLoggedOut={() => { setSession({ kind: "anonymous" }); setTab("desk"); }} />
            <SystemStatus />
          </div>
        )}
        <div className="mx-auto max-w-6xl">
          {membership && tab === "strategies" && <StrategiesPage tenantId={tenantId} canEdit={rank >= 2} onOpen={(t) => setTab(t as Tab)} />}
          {membership && tab === "signals" && <SignalsPage tenantId={tenantId} canTrade={rank >= 2} />}
          {membership && tab === "backtests" && <BacktestsPage tenantId={tenantId} />}
          {membership && tab === "paper" && <PaperPage tenantId={tenantId} isAdmin={rank >= 3} canTrade={rank >= 2} />}
          {membership && tab === "journal" && <JournalPage tenantId={tenantId} />}
          {membership && tab === "risk" && <RiskPage tenantId={tenantId} canEdit={rank >= 3} />}
        </div>
      </main>
    </div>
  );
}
