import { useEffect, useState } from "react";

import { fetchInstruments, logout, type Instrument, type Me } from "../api";

export default function Dashboard({ me, onLoggedOut }: { me: Me; onLoggedOut: () => void }) {
  const membership = me.memberships[0];
  const [instruments, setInstruments] = useState<Instrument[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!membership) return;
    fetchInstruments(membership.tenant.id)
      .then(setInstruments)
      .catch((err: unknown) => setError(err instanceof Error ? err.message : String(err)));
  }, [membership]);

  async function signOut() {
    await logout().catch(() => undefined);
    onLoggedOut();
  }

  return (
    <section className="space-y-6">
      <div className="flex items-start justify-between rounded-lg border border-slate-800 p-6">
        <div>
          <p className="text-sm text-slate-400">Signed in as</p>
          <p className="font-medium">{me.email}</p>
          {membership ? (
            <p className="mt-1 text-sm text-slate-400">
              {membership.tenant.name} · <span className="capitalize">{membership.role}</span>
            </p>
          ) : (
            <p className="mt-1 text-sm text-amber-400">You are not a member of any workspace yet.</p>
          )}
        </div>
        <button onClick={signOut} className="rounded border border-slate-700 px-3 py-1.5 text-sm hover:bg-slate-800">
          Sign out
        </button>
      </div>

      {membership && (
        <div className="rounded-lg border border-slate-800 p-6">
          <div className="flex items-center justify-between">
            <h2 className="text-lg font-medium">Instruments</h2>
            <span className="rounded bg-amber-500/15 px-2 py-0.5 text-xs font-medium text-amber-300">
              Synthetic data only
            </span>
          </div>
          {error && (
            <p role="alert" className="mt-3 text-red-400">
              {error}
            </p>
          )}
          {instruments === null && !error && <p className="mt-3 text-slate-400">Loading…</p>}
          {instruments?.length === 0 && (
            <p className="mt-3 text-slate-400">
              No instruments yet. Run <code>python manage.py load_fixture_data</code>.
            </p>
          )}
          {instruments && instruments.length > 0 && (
            <ul className="mt-3 divide-y divide-slate-800">
              {instruments.map((i) => (
                <li key={i.id} className="flex justify-between py-2">
                  <span className="font-mono">{i.symbol}</span>
                  <span className="text-slate-400">{i.name}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}
