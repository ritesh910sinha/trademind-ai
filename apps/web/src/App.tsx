import { useEffect, useState } from "react";

import { fetchMe, type Me } from "./api";
import Dashboard from "./components/Dashboard";
import LoginForm from "./components/LoginForm";
import SystemStatus from "./components/SystemStatus";

type Session = { kind: "checking" } | { kind: "anonymous" } | { kind: "signed-in"; me: Me };

export default function App() {
  const [session, setSession] = useState<Session>({ kind: "checking" });

  useEffect(() => {
    fetchMe()
      .then((me) => setSession({ kind: "signed-in", me }))
      .catch(() => setSession({ kind: "anonymous" }));
  }, []);

  return (
    <main className="mx-auto max-w-3xl space-y-8 px-6 py-16">
      <header>
        <h1 className="text-3xl font-semibold tracking-tight">TradeMind AI</h1>
        <p className="mt-2 text-slate-400">NSE swing-trading research and paper trading.</p>
      </header>

      {session.kind === "checking" && <p className="text-slate-400">Loading…</p>}
      {session.kind === "anonymous" && <LoginForm onLoggedIn={(me) => setSession({ kind: "signed-in", me })} />}
      {session.kind === "signed-in" && (
        <Dashboard me={session.me} onLoggedOut={() => setSession({ kind: "anonymous" })} />
      )}

      <SystemStatus />

      <p className="text-xs text-slate-500">
        Research and education only. Not investment advice. No live orders are placed.
      </p>
    </main>
  );
}
