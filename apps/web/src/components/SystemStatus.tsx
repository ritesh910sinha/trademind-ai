import { useEffect, useState } from "react";

import { fetchReadiness, type ReadinessResponse } from "../api";

type State =
  | { kind: "loading" }
  | { kind: "loaded"; data: ReadinessResponse }
  | { kind: "error"; message: string };

export default function SystemStatus() {
  const [state, setState] = useState<State>({ kind: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    fetchReadiness(controller.signal)
      .then((data) => setState({ kind: "loaded", data }))
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setState({ kind: "error", message: err instanceof Error ? err.message : String(err) });
      });
    return () => controller.abort();
  }, []);

  return (
    <section aria-labelledby="status-heading" className="rounded-lg border border-slate-800 p-6">
      <h2 id="status-heading" className="text-lg font-medium">
        System status
      </h2>
      {state.kind === "loading" && <p className="mt-3 text-slate-400">Checking API…</p>}
      {state.kind === "error" && (
        <p role="alert" className="mt-3 text-red-400">
          API unreachable: {state.message}
        </p>
      )}
      {state.kind === "loaded" && (
        <ul className="mt-3 space-y-1">
          {Object.entries(state.data.checks).map(([name, value]) => (
            <li key={name} className="flex justify-between">
              <span className="capitalize">{name}</span>
              <span className={value === "ok" ? "text-emerald-400" : "text-red-400"}>{value}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
